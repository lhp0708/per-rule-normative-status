#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2: decomposition vs determinism.

Pre-registered in ../08_P2预注册_分解vs确定性.md  (criteria FROZEN before this run).

Design
------
P1'  one-shot : LLM sees raw rule text + case, decides each rule's status.
P2a  two-stage: LLM composes from the CACHED structured extraction only.
P2b  two-stage: LLM composes from cached extraction + raw rule text.
M    two-stage: deterministic code composes from the SAME cached extraction.

P2a / P2b / M share one extraction (the cached `M_extract`), so the only
difference is who executes stage 2.

Primary contrast: M - P2a.  Equivalence margin +-5pp. Cluster unit = case.
"""
import argparse
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

API_BASE = os.environ.get("DS_BASE", "https://dashscope.aliyuncs.com/compatible-mode/v1")
API_KEY = os.environ.get("DS_KEY", "")
WORKERS = int(os.environ.get("WORKERS", "4"))
HERE = os.path.dirname(os.path.abspath(__file__))
CASES = os.path.join(HERE, "data", "exp0_cases.jsonl")
RESULTS = os.path.join(HERE, "data", "exp0_results.jsonl")

STATUSES = ["GOVERNING", "DEFEATED", "NOT_APPLICABLE", "CONDITIONAL", "UNRESOLVED"]

# NOTE: braces in OUTPUT_SPEC are doubled because these strings go through .format()
OUTPUT_SPEC = """对每条规则输出：
- status：GOVERNING（管辖）/ DEFEATED（被其他规则击败）/ NOT_APPLICABLE（不适用）/ CONDITIONAL（事实待定）/ UNRESOLVED（规范无法判定）
- reason：NONE / SUPERSESSION / EXCEPTION / AUTHORITY / SPECIFICITY / TEMPORAL / SCOPE / CONFLICT / INSUFFICIENT_EVIDENCE / DEPENDENCY

只输出 JSON，不要解释：
{{"statuses": {{"R1": {{"status": "...", "reason": "..."}}, ...}}}}"""

RULES_BLOCK = """判定要点：
- 层级更高（NAT>UNI>COL）者优先；同级则例外条款优先，其次条件更具体者，其次施行日期更晚者
- 施行日期晚于查询时间的规则不适用
- 仅在主体不在适用范围时才是 NOT_APPLICABLE/SCOPE
- 若某规则以另一条规则的适用条件成立为前提，而该前提不成立，则本条为 NOT_APPLICABLE/DEPENDENCY
- 同级、同条件、结论互斥且无法按上述顺序消解的，为 UNRESOLVED/CONFLICT"""

P_PROMPT = ("你是法律规范适用性分析专家。请对下面每一条规则，判断它在**查询时间**对**该主体**的规范状态。\n\n"
            "{case}\n\n候选规则：\n{rules}\n\n" + OUTPUT_SPEC + "\n\n" + RULES_BLOCK)

P2A_PROMPT = ("你是法律规范适用性分析专家。下面给出的是一个**已经抽取好的**规则结构化表示，以及案情。\n"
              "请基于这些结构化字段，判断每条规则在**查询时间**对**该主体**的规范状态。\n\n"
              "{case}\n\n规则的**结构化抽取结果**（这是全部可用信息，没有原始条文）：\n{extract}\n\n"
              + OUTPUT_SPEC + "\n\n" + RULES_BLOCK)

P2B_PROMPT = ("你是法律规范适用性分析专家。下面给出规则的**结构化抽取结果**与**原始条文**，以及案情。\n"
              "请判断每条规则在**查询时间**对**该主体**的规范状态。\n\n"
              "{case}\n\n规则的**结构化抽取结果**：\n{extract}\n\n规则的**原始条文**：\n{rules}\n\n"
              + OUTPUT_SPEC + "\n\n" + RULES_BLOCK)


STATS = {"calls": 0, "ok": 0, "fail": 0, "errors": {}, "in_tok": 0, "out_tok": 0}


def call_llm(prompt, model, max_tokens=8000, retries=4, think=None):
    """Returns (content, err). err is None on success, else a short message.

    IMPORTANT: failures are recorded in STATS and must be reported, never
    silently treated as empty output.
    """
    body = {"model": model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens, "temperature": 0.0}
    if think is not None:
        body["thinking"] = {"type": think}
    last = "unknown"
    for a in range(retries):
        STATS["calls"] += 1
        try:
            req = urllib.request.Request(
                API_BASE + "/chat/completions",
                data=json.dumps(body).encode("utf-8"),
                headers={"Authorization": "Bearer " + API_KEY,
                         "Content-Type": "application/json"})
            r = json.loads(urllib.request.urlopen(req, timeout=300).read().decode("utf-8"))
            u = r.get("usage") or {}
            STATS["in_tok"] += u.get("prompt_tokens") or 0
            STATS["out_tok"] += u.get("completion_tokens") or 0
            c = r["choices"][0]["message"].get("content") or ""
            STATS["ok"] += 1
            return c, None
        except urllib.error.HTTPError as e:
            last = "HTTP%d:%s" % (e.code, e.read().decode("utf-8", "ignore")[:120])
        except Exception as e:
            last = "%s:%s" % (type(e).__name__, str(e)[:100])
        time.sleep(1.5 * (a + 1))
    STATS["fail"] += 1
    STATS["errors"][last] = STATS["errors"].get(last, 0) + 1
    return "", last


def extract_json(txt):
    if not txt:
        return None
    s = txt.strip()
    if s.startswith("```"):
        parts = s.split("```")
        if len(parts) > 1:
            s = parts[1]
            if s.lstrip().startswith("json"):
                s = s.lstrip()[4:]
    i, j = s.find("{"), s.rfind("}")
    if i < 0 or j < 0:
        return None
    try:
        return json.loads(s[i:j + 1])
    except Exception:
        return None


def serialize_rules(case):
    out = []
    for r in case["rules"]:
        sc = r.get("scope") or {}
        sc_txt = "、".join(f"{k}={v}" for k, v in sc.items() if v) or "无额外限定"
        out.append(f"[{r['rule_id']}] 文件：{r['doc_title']}｜发布机关：{r['issuer']}"
                   f"｜层级：{r['hierarchy_name']}({r['hierarchy']})"
                   f"｜施行日期：{r['effective_date']}｜适用范围：{sc_txt}\n{r['text']}")
    return "\n\n".join(out)


def serialize_case(case):
    s = case["subject"]
    facts = sorted(case["facts"].keys())
    return (f"查询时间：{case['reference_time']}\n"
            f"主体：{s['level']}，{s['year']}，{s['college']}，{s['major']}\n"
            f"已确认成立的事实：{'、'.join(facts) if facts else '（无）'}\n"
            f"未在事实中出现的条件一律视为无法确认。")


def serialize_extract(extract_map, case):
    out = []
    for r in case["rules"]:
        e = extract_map.get(r["rule_id"])
        if not isinstance(e, dict):
            continue
        sc = e.get("scope") or {}
        sc_txt = "、".join(f"{k}={v}" for k, v in sc.items() if v) or "无额外限定"
        out.append(f"[{r['rule_id']}] 层级={e.get('hierarchy')}｜施行日期={e.get('effective_date')}"
                   f"｜适用范围={sc_txt}｜适用条件={e.get('conditions')}"
                   f"｜结论={e.get('conclusion')}｜明文废止={e.get('supersedes')}"
                   f"｜依赖前提={e.get('depends_on')}｜例外条款={e.get('is_exception')}")
    return "\n".join(out)


def parse_statuses(txt):
    obj = extract_json(txt)
    res = {}
    if isinstance(obj, dict):
        src = obj.get("statuses", obj)
        if isinstance(src, dict):
            for rid, v in src.items():
                if isinstance(v, dict) and v.get("status"):
                    res[rid] = {"status": str(v["status"]).strip().upper(),
                                "reason": str(v.get("reason", "")).strip().upper()}
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", default="")
    ap.add_argument("--conds", default="P1p,P2a,P2b")
    ap.add_argument("--think", default=None,
                    help="None=不传该参数; 'disabled'/'enabled'=传 thinking")
    ap.add_argument("--token-budget", type=int, default=0,
                    help="累计 token 超过此值则中止并保存已完成部分; 0=不限")
    ap.add_argument("--case-ids", default="",
                    help="只跑指定 case_id，逗号分隔（用于分层探针）")
    a = ap.parse_args()

    if not API_KEY:
        print("ERROR: DS_KEY not set")
        sys.exit(1)

    conds = [c.strip() for c in a.conds.split(",") if c.strip()]
    cases = [json.loads(l) for l in open(CASES, encoding="utf-8") if l.strip()]
    results = {json.loads(l)["case_id"]: json.loads(l)
               for l in open(RESULTS, encoding="utf-8") if l.strip()}
    if a.limit:
        cases = cases[:a.limit]
    if a.case_ids:
        want = set(x.strip() for x in a.case_ids.split(",") if x.strip())
        cases = [c for c in cases if c["case_id"] in want]
        print("selected case_ids: %s" % [c["case_id"] for c in cases])
    print("cases=%d  model=%s  conds=%s  workers=%d  think=%s  budget=%s"
          % (len(cases), a.model, conds, WORKERS, a.think, a.token_budget or "unlimited"))

    def work(case):
        cid = case["case_id"]
        ext = results[cid]["M_extract"]
        rules_txt = serialize_rules(case)
        case_txt = serialize_case(case)
        ext_txt = serialize_extract(ext, case)
        out = {"case_id": cid, "model": a.model, "n_rules": len(case["rules"])}
        plan = []
        if "P1p" in conds:
            plan.append(("P1p", P_PROMPT.format(case=case_txt, rules=rules_txt)))
        if "P2a" in conds:
            plan.append(("P2a", P2A_PROMPT.format(case=case_txt, extract=ext_txt)))
        if "P2b" in conds:
            plan.append(("P2b", P2B_PROMPT.format(case=case_txt, extract=ext_txt, rules=rules_txt)))
        for name, prompt in plan:
            txt, err = call_llm(prompt, a.model, think=a.think)
            st = parse_statuses(txt)
            out[name] = st
            out[name + "_raw_len"] = len(txt)
            out[name + "_parsed"] = len(st)
            out[name + "_err"] = err
        return out

    t0 = time.time()
    rows = []
    report_every = 1 if len(cases) <= 10 else 5
    aborted = False
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(work, c): c for c in cases}
        for k, f in enumerate(as_completed(futs), 1):
            rows.append(f.result())
            used = STATS["in_tok"] + STATS["out_tok"]
            if k % report_every == 0 or k == len(cases):
                print("  %d/%d  %.1fs  api ok=%d fail=%d  tokens=%d (in=%d out=%d)"
                      % (k, len(cases), time.time() - t0, STATS["ok"], STATS["fail"],
                         used, STATS["in_tok"], STATS["out_tok"]), flush=True)
            if a.token_budget and used >= a.token_budget:
                print("  !!! token budget %d reached (used %d) -- aborting, saving %d rows"
                      % (a.token_budget, used, len(rows)), flush=True)
                for g in futs:
                    g.cancel()
                aborted = True
                break
    print("done%s in %.1fs" % (" (ABORTED)" if aborted else "", time.time() - t0))

    # ---- integrity report (must be checked before any analysis) ----
    print("\n=== API / 解析完整性 ===")
    print("  API 调用 %d 次：成功 %d，最终失败 %d" % (STATS["calls"], STATS["ok"], STATS["fail"]))
    print("  token 用量：输入 %d，输出 %d，合计 %d"
          % (STATS["in_tok"], STATS["out_tok"], STATS["in_tok"] + STATS["out_tok"]))
    if STATS["errors"]:
        print("  失败原因分布：")
        for msg, n in sorted(STATS["errors"].items(), key=lambda x: -x[1])[:8]:
            print("     %4d x %s" % (n, msg))
    print("\n  %-22s %8s %8s %8s" % ("条件/规模", "案例数", "解析完整", "解析为0"))
    for name in conds:
        for n_r in sorted(set(c["n_rules"] for c in rows)):
            sub = [r for r in rows if r["n_rules"] == n_r]
            full = sum(1 for r in sub if r.get(name + "_parsed", 0) == n_r)
            zero = sum(1 for r in sub if r.get(name + "_parsed", 0) == 0)
            print("  %-22s %8d %8d %8d" % ("%s / N=%d" % (name, n_r), len(sub), full, zero))

    out = a.out or os.path.join(HERE, "data", "exp0_p2_%s.jsonl" % a.model.replace("/", "_"))
    with open(out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("\nwrote", out)


if __name__ == "__main__":
    main()
