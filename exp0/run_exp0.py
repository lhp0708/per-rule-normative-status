# -*- coding: utf-8 -*-
"""实验 0 运行器：P（提示词）vs M（抽取 + 确定性传播）

P：把全部规则与案情放进一次上下文，让 LLM 直接输出每条规则的 status/reason
M：LLM 只做离散抽取（每条规则的结构化字段 + 案情事实），
   状态由确定性程序计算（与金标准求值器同一套规则，但输入是**抽取结果**而非 gold）

公平性：P 与 M 看到完全相同的规则文本与案情文本。
差异只在：P 让模型一次算完，M 把"算"交给代码。
"""
import argparse
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

API_BASE = os.environ.get("DS_BASE", "https://dashscope.aliyuncs.com/compatible-mode/v1")
API_KEY = os.environ.get("DS_KEY", "")
MODEL = os.environ.get("DS_MODEL", "qwen3-8b")
WORKERS = int(os.environ.get("WORKERS", "4"))

STATUSES = ["GOVERNING", "DEFEATED", "NOT_APPLICABLE", "CONDITIONAL", "UNRESOLVED"]
REASONS = ["NONE", "SUPERSESSION", "EXCEPTION", "AUTHORITY", "SPECIFICITY",
           "TEMPORAL", "SCOPE", "CONDITION", "FACT_MISSING",
           "CONFLICT", "INSUFFICIENT_EVIDENCE"]

HIER_RANK = {"NAT": 3, "UNI": 2, "COL": 1}


# ---------------------------------------------------------------------------
# 输入序列化（P 与 M 共用同一份文本）
# ---------------------------------------------------------------------------
def serialize_rules(case):
    """P 与 M 共用同一份序列化文本（元数据以结构化字段给出，与真实语料一致）。"""
    out = []
    for r in case["rules"]:
        sc = r.get("scope") or {}
        sc_txt = "、".join(f"{k}={v}" for k, v in sc.items() if v) or "无额外限定"
        out.append(
            f"[{r['rule_id']}] 文件：{r['doc_title']}｜发布机关：{r['issuer']}"
            f"｜层级：{r['hierarchy_name']}({r['hierarchy']})"
            f"｜施行日期：{r['effective_date']}｜适用范围：{sc_txt}\n"
            f"{r['text']}")
    return "\n\n".join(out)


def serialize_case(case):
    """案情以**显式结构化事实**给出，P 与 M 看到完全相同的信息。

    设计说明：本实验测量的是「给定规则与事实后，能否正确判定逐规则状态」，
    不是「能否从自然语言叙述里抽取事实」。因此事实显式给出，
    以免把事实抽取的误差混入被测量的变量。
    条件键若不在已确认事实中，按三值逻辑计为 UNKNOWN -> CONDITIONAL。
    """
    s = case["subject"]
    facts = sorted(case["facts"].keys())
    return (f"查询时间：{case['reference_time']}\n"
            f"主体：{s['level']}，{s['year']}，{s['college']}，{s['major']}\n"
            f"已确认成立的事实：{'、'.join(facts) if facts else '（无）'}\n"
            f"未在事实中出现的条件一律视为无法确认。")


_FIRST_ERR = []


def call_llm(prompt, max_tokens=3000, temperature=0.0):
    body = {"model": MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature, "max_tokens": max_tokens,
            "enable_thinking": False}
    last = ""
    for attempt in range(3):
        try:
            r = requests.post(API_BASE + "/chat/completions",
                              headers={"Authorization": "Bearer " + API_KEY,
                                       "Content-Type": "application/json"},
                              json=body, timeout=180)
            if r.status_code != 200:
                last = "HTTP %d: %s" % (r.status_code, r.text[:300])
                if not _FIRST_ERR:
                    _FIRST_ERR.append(last)
                time.sleep(2 * (attempt + 1))
                continue
            return r.json()["choices"][0]["message"]["content"] or ""
        except Exception as e:
            last = "%s: %s" % (type(e).__name__, e)
            if not _FIRST_ERR:
                _FIRST_ERR.append(last)
            time.sleep(2 * (attempt + 1))
    return ""


def extract_json(txt):
    if not txt:
        return None
    m = re.search(r"```(?:json)?\s*(.*?)```", txt, re.S)
    if m:
        txt = m.group(1)
    depth = 0; start = None
    for i, ch in enumerate(txt):
        if ch in "{[":
            if depth == 0:
                start = i
            depth += 1
        elif ch in "}]":
            depth -= 1
            if depth == 0 and start is not None:
                try:
                    return json.loads(txt[start:i + 1])
                except Exception:
                    start = None
    try:
        return json.loads(txt)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 条件 P：提示词直接判断
# ---------------------------------------------------------------------------
P_PROMPT = """你是法律规范适用性分析专家。请对下面每一条规则，判断它在**查询时间**对**该主体**的规范状态。

{case}

候选规则：
{rules}

对每条规则输出：
- status：GOVERNING（管辖）/ DEFEATED（被其他规则击败）/ NOT_APPLICABLE（不适用）/ CONDITIONAL（事实待定）/ UNRESOLVED（规范无法判定）
- reason：NONE / SUPERSESSION / EXCEPTION / AUTHORITY / SPECIFICITY / TEMPORAL / SCOPE / CONDITION / FACT_MISSING / CONFLICT / INSUFFICIENT_EVIDENCE（11 值，与规范 v2.1 一致）

判定要点：
- 层级更高（NAT>UNI>COL）者优先；同级则例外条款优先，其次条件更具体者，其次施行日期更晚者
- 施行日期晚于查询时间的规则不适用
- 仅在主体不在适用范围时才是 NOT_APPLICABLE/SCOPE
- 规则依赖（depends_on）不属于冻结的 11 值理由集；若输入声明该项，引擎会显式报错
- 同级、同条件、结论互斥且无法按上述顺序消解的，为 UNRESOLVED/CONFLICT

只输出 JSON，不要解释：
{{"statuses": {{"R1": {{"status": "...", "reason": "..."}}, ...}}}}
"""


def run_P(case):
    prompt = P_PROMPT.format(case=serialize_case(case), rules=serialize_rules(case))
    txt = call_llm(prompt, max_tokens=4000)
    obj = extract_json(txt)
    res = {}
    if isinstance(obj, dict):
        src = obj.get("statuses", obj)
        if isinstance(src, dict):
            for rid, v in src.items():
                if isinstance(v, dict) and v.get("status"):
                    st = str(v["status"]).strip().upper()
                    rs = str(v.get("reason", "")).strip().upper()
                    res[rid] = {"status": st, "reason": rs}
    return res


# ---------------------------------------------------------------------------
# 条件 M：抽取 + 确定性传播
# ---------------------------------------------------------------------------
EXTRACT_PROMPT = """从下列规则文本中抽取结构化字段。**只做抽取，不要判断适用性**。

规则：
{rules}

对每条规则输出：
- hierarchy：NAT / UNI / COL（依据文件层级与发布机关）
- effective_date：YYYY-MM-DD（施行日期，取文本或元数据中的日期）
- scope：适用的主体限定，键可为 level（本科生/研究生）、college（学院名）、year（年级），无则 {{}}
- conditions：本条适用所需满足的事实条件，字符串数组（如 ["违纪"]）
- conclusion：本条产生的结论，字符串
- supersedes：本条明文废止的规则编号数组（如 ["R6"]），无则 []
- depends_on：保留字段。本实验不使用；声明非空会被引擎拒绝
- is_exception：布尔，本条是否为"但书/除外"型例外条款

只输出 JSON：
{{"rules": [{{"rule_id": "R1", "hierarchy": "NAT", "effective_date": "2017-09-01",
  "scope": {{}}, "conditions": ["违纪"], "conclusion": "...", "supersedes": [],
  "depends_on": [], "is_exception": false}}, ...]}}
"""

FACT_PROMPT = """从下列案情中抽取**已经明确成立的事实**，以及被明确排除的事实。

{case}

只输出 JSON：
{{"facts": {{"违纪": true}}, "negated": []}}
只把文本中明确陈述的事实列入；文本未提及的一律不要列入。
"""


def run_M(case, batch=8):
    """M：LLM 只抽取**规则结构**；事实直接取自显式给出的已确认事实。"""
    rules = case["rules"]
    extracted = {}
    for i in range(0, len(rules), batch):
        chunk = rules[i:i + batch]
        txt = "\n\n".join(f"[{r['rule_id']}] 文件：{r['doc_title']}｜发布机关：{r['issuer']}"
                          f"｜层级：{r['hierarchy_name']}({r['hierarchy']})"
                          f"｜施行日期：{r['effective_date']}\n{r['text']}" for r in chunk)
        obj = extract_json(call_llm(EXTRACT_PROMPT.format(rules=txt), max_tokens=3000))
        if isinstance(obj, dict):
            for e in (obj.get("rules") or []):
                if isinstance(e, dict) and e.get("rule_id"):
                    extracted[str(e["rule_id"]).strip()] = e

    facts = dict(case["facts"])
    return deterministic_state(case, extracted, facts), extracted


# ---------------------------------------------------------------------------
# 确定性状态计算（输入为抽取结果，不是 gold）
# ---------------------------------------------------------------------------
def _norm_hier(h):
    h = str(h or "").strip().upper()
    return h if h in HIER_RANK else "UNI"


def cond_match(cond_keys, facts):
    if not cond_keys:
        return True
    vals = [None if k not in facts else True for k in cond_keys]
    if any(v is False for v in vals):
        return False
    if any(v is None for v in vals):
        return None
    return True


def scope_match(scope, subject):
    for k, v in (scope or {}).items():
        if v in (None, "", []):
            continue
        if str(subject.get(k)) != str(v):
            return False
    return True


def deterministic_state(case, ext, facts):
    """与 gen_cases.evaluate 同一套裁决顺序，但输入是抽取结果。"""
    subj, t = case["subject"], case["reference_time"]
    R = {}
    for r in case["rules"]:
        e = ext.get(r["rule_id"], {})
        R[r["rule_id"]] = {
            "hierarchy": _norm_hier(e.get("hierarchy") or r["hierarchy"]),
            "eff": str(e.get("effective_date") or r["effective_date"])[:10],
            "scope": e.get("scope") if isinstance(e.get("scope"), dict) else {},
            "conds": [str(x) for x in (e.get("conditions") or [])],
            "supersedes": [str(x) for x in (e.get("supersedes") or [])],
            "depends_on": [str(x) for x in (e.get("depends_on") or [])],
            "is_exception": bool(e.get("is_exception")),
            "mutex": r["mutex"],
        }
    st = {}

    for rid, r in R.items():
        for rid2, r2 in R.items():
            if rid != rid2 and rid in r2["supersedes"] and t >= r2["eff"]:
                st[rid] = ("DEFEATED", "SUPERSESSION"); break

    for rid, r in R.items():
        if rid not in st and t < r["eff"]:
            st[rid] = ("NOT_APPLICABLE", "TEMPORAL")

    for rid, r in R.items():
        if rid not in st and not scope_match(r["scope"], subj):
            st[rid] = ("NOT_APPLICABLE", "SCOPE")

    # 规范 v2.1 的 11 值理由集不含 DEPENDENCY，规则依赖在本实验中未启用。
    # 若输入声明了 depends_on，明确拒绝，而不是静默产出一个 schema 之外的理由。
    for rid, r in R.items():
        if r["depends_on"]:
            raise ValueError(
                "rule %s declares depends_on=%s, but inter-rule dependency is not part "
                "of the frozen 11-value reason schema; remove the dependency or extend "
                "03_状态表示_形式化规范.md first." % (rid, r["depends_on"]))

    for rid, r in R.items():
        if rid in st:
            continue
        v = cond_match(r["conds"], facts)
        if v is False:
            st[rid] = ("NOT_APPLICABLE", "CONDITION")
        elif v is None:
            st[rid] = ("CONDITIONAL", "FACT_MISSING")

    from collections import defaultdict
    groups = defaultdict(list)
    for rid, r in R.items():
        if rid not in st:
            groups[r["mutex"]].append(rid)

    for mutex, ids in groups.items():
        w = list(ids)
        def hrank(i):
            return HIER_RANK[R[i]["hierarchy"]]
        top = max(hrank(i) for i in w)
        for i in w:
            if hrank(i) != top:
                st[i] = ("DEFEATED", "AUTHORITY")
        w = [i for i in w if hrank(i) == top]
        if len(w) == 1:
            st[w[0]] = ("GOVERNING", "NONE"); continue

        exc = [i for i in w if R[i]["is_exception"]]
        if exc and len(exc) < len(w):
            for i in w:
                if not R[i]["is_exception"]:
                    st[i] = ("DEFEATED", "EXCEPTION")
            w = exc
            if len(w) == 1:
                st[w[0]] = ("GOVERNING", "NONE"); continue

        def spec(i):
            return (len(R[i]["conds"]), sum(1 for v in R[i]["scope"].values() if v))
        best = max(spec(i) for i in w)
        for i in w:
            if spec(i) != best:
                st[i] = ("DEFEATED", "SPECIFICITY")
        w = [i for i in w if spec(i) == best]
        if len(w) == 1:
            st[w[0]] = ("GOVERNING", "NONE"); continue

        latest = max(R[i]["eff"] for i in w)
        for i in w:
            if R[i]["eff"] != latest:
                st[i] = ("DEFEATED", "SUPERSESSION")
        w = [i for i in w if R[i]["eff"] == latest]
        if len(w) == 1:
            st[w[0]] = ("GOVERNING", "NONE")
        else:
            for i in w:
                st[i] = ("UNRESOLVED", "CONFLICT")

    for rid in R:
        st.setdefault(rid, ("NOT_APPLICABLE", "SCOPE"))
    return {rid: {"status": s, "reason": r} for rid, (s, r) in st.items()}


# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=os.path.join(os.path.dirname(__file__), "data", "exp0_cases.jsonl"))
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "data", "exp0_results.jsonl"))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--cond", default="PM")
    ap.add_argument("--ns", default="")
    args = ap.parse_args()

    cases = [json.loads(l) for l in open(args.cases, encoding="utf-8") if l.strip()]
    if args.ns:
        want = {int(x) for x in args.ns.split(",")}
        cases = [c for c in cases if c["N"] in want]
    if args.limit:
        cases = cases[:args.limit]
    print("cases=%d  cond=%s  model=%s" % (len(cases), args.cond, MODEL))

    done = {}
    if os.path.exists(args.out):
        for l in open(args.out, encoding="utf-8"):
            if l.strip():
                o = json.loads(l); done[o["case_id"]] = o
    todo = [c for c in cases if c["case_id"] not in done]
    print("todo=%d (cached=%d)" % (len(todo), len(done)))

    def work(c):
        rec = {"case_id": c["case_id"], "N": c["N"], "D": c["D"],
               "gold": c["gold"],
               "skeleton": [r["rule_id"] for r in c["rules"] if r.get("category") != "filler"]}
        if "P" in args.cond:
            rec["P"] = run_P(c)
        if "M" in args.cond:
            st, ext = run_M(c)
            rec["M"] = st
            rec["M_extract"] = ext
        return rec

    f = open(args.out, "a", encoding="utf-8")
    ok = err = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(work, c): c for c in todo}
        for i, fu in enumerate(as_completed(futs), 1):
            try:
                rec = fu.result()
                f.write(json.dumps(rec, ensure_ascii=False) + "\n"); f.flush()
                ok += 1
            except Exception as e:
                err += 1
                if err <= 3:
                    print("  ERR:", e)
            if i % 10 == 0:
                print("  %d/%d  ok=%d err=%d" % (i, len(todo), ok, err))
    f.close()
    if _FIRST_ERR:
        print("首次错误: %s" % _FIRST_ERR[0])
    print("done ok=%d err=%d -> %s" % (ok, err, args.out))


if __name__ == "__main__":
    main()
