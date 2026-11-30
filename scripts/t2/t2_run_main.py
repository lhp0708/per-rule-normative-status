# -*- coding: utf-8 -*-
"""T2 主实验运行器 v2（接入输入规范化层）。

受控设计：
  共享（stage 1，一次，进缓存）
    facts   <- FACT_PROMPT(case_text)            全部系统共用
    extract <- EXTRACT_PROMPT(rules)              P2a / P2b / M 共用
  差异（stage 2，唯一变量）
    P2a : 受控输入(subject+facts) + extract        -> LLM 组合
    M   : 受控输入(subject+facts) + extract        -> 代码组合
    P2b : 受控输入 + extract + 规则原文             -> 增强条件
    P1p : 原始案情全文 + 规则原文                   -> 端到端基线

版本固定；禁止为调分而改提示词。
"""
import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "exp0"))
sys.path.insert(0, HERE)

import run_exp0 as E                      # noqa: E402
import run_p2 as P                        # noqa: E402
import t2_pipeline as PL                  # noqa: E402

VERSION = "t2-main-v2-2026-10-25"
T2 = os.path.join(ROOT, "t2")
CASES = os.path.join(T2, "p2_cases.jsonl")
CACHE = os.path.join(T2, "p2_cache.json")
GOLD = os.path.join(T2, "agreement_v2.json")
WORKERS = int(os.environ.get("WORKERS", "3"))


def load_cases():
    return [json.loads(l) for l in open(CASES, encoding="utf-8") if l.strip()]


def load_cache():
    return json.load(open(CACHE, encoding="utf-8")) if os.path.exists(CACHE) else {}


def save_cache(c):
    tmp = CACHE + ".tmp"
    json.dump(c, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, CACHE)


def facts_render(facts):
    if not isinstance(facts, dict):
        return "已确认成立的事实：（无）\n已明确排除的事实：（无）\n"
    pos = sorted(k for k, v in facts.items() if v is not False)
    neg = sorted(k for k, v in facts.items() if v is False)
    return ("已确认成立的事实：%s\n已明确排除的事实：%s\n"
            % ("、".join(pos) if pos else "（无）",
               "、".join(neg) if neg else "（无）"))


def subject_render(case):
    s = case["subject"]
    return ("主体：%s %s 级%s%s\n参考时间：%s\n"
            % (s.get("college", ""), s.get("year", ""), s.get("level", ""),
               s.get("major", ""), case["reference_time"]))


def controlled_input(case, facts):
    """P2a 与 M 共享的受控输入。"""
    return subject_render(case) + facts_render(facts)


def rules_txt(case):
    return "\n\n".join(
        "[%s] 文件：%s｜发布机关：%s｜层级：%s(%s)｜施行日期：%s\n%s"
        % (r["rule_id"], r["doc_title"], r["issuer"], r["hierarchy_name"],
           r["hierarchy"], r["effective_date"], r["text"]) for r in case["rules"])


def merge_facts(obj):
    """FACT_PROMPT 输出 -> {事实: bool}；negated 合并为 False。"""
    facts = {}
    if isinstance(obj, dict):
        f = obj.get("facts")
        if isinstance(f, dict):
            for k, v in f.items():
                if isinstance(v, str):
                    facts[str(k)] = v.lower() not in ("false", "no", "0", "否")
                else:
                    facts[str(k)] = bool(v)
        for k in (obj.get("negated") or []):
            facts[str(k)] = False
    return facts


def do_extract(case, model):
    ft, ferr = P.call_llm(E.FACT_PROMPT.format(case=case["case_text"]),
                          model, max_tokens=1500, think="disabled")
    facts = merge_facts(E.extract_json(ft))

    extracted, eerr = {}, ""
    rules = case["rules"]
    for i in range(0, len(rules), 8):
        chunk = rules[i:i + 8]
        t = "\n\n".join(
            "[%s] 文件：%s｜发布机关：%s｜层级：%s(%s)｜施行日期：%s\n%s"
            % (r["rule_id"], r["doc_title"], r["issuer"], r["hierarchy_name"],
               r["hierarchy"], r["effective_date"], r["text"]) for r in chunk)
        tx, er = P.call_llm(E.EXTRACT_PROMPT.format(rules=t), model,
                            max_tokens=3000, think="disabled")
        if er:
            eerr = er
        o = E.extract_json(tx)
        if isinstance(o, dict):
            for e in (o.get("rules") or []):
                if isinstance(e, dict) and e.get("rule_id"):
                    extracted[str(e["rule_id"]).strip()] = e
    return facts, extracted, (ferr or eerr)


def stage_extract(args):
    cases = load_cases()
    if args.limit:
        cases = cases[:args.limit]
    cache = load_cache()
    todo = [c for c in cases if args.force or c["case_id"] not in cache]
    print("stage=extract version=%s cases=%d todo=%d model=%s"
          % (VERSION, len(cases), len(todo), args.model))
    if not todo:
        print("缓存已完整"); return

    def work(c):
        f, e, err = do_extract(c, args.model)
        return c["case_id"], f, e, err

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(work, c): c["case_id"] for c in todo}
        for i, fu in enumerate(as_completed(futs), 1):
            cid, f, e, err = fu.result()
            cache[cid] = {"facts": f, "extract": e, "err": err or "",
                          "version": VERSION, "model": args.model}
            print("  [%d/%d] %s facts=%d rules=%d %s"
                  % (i, len(todo), cid, len(f), len(e), ("ERR:" + err[:50]) if err else ""))
            save_cache(cache)
    print("完成 %.1fs" % (time.time() - t0))


def stage_run(args):
    cache = load_cache()
    cases = [c for c in load_cases() if c["case_id"] in cache]
    if args.limit:
        cases = cases[:args.limit]
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    print("stage=run version=%s cases=%d models=%s" % (VERSION, len(cases), models))

    for model in models:
        out = os.path.join(T2, "p2_results_%s.jsonl" % model.replace("/", "_"))
        done = set()
        if os.path.exists(out):
            done = {json.loads(l)["case_id"] for l in open(out, encoding="utf-8") if l.strip()}
        todo = [c for c in cases if c["case_id"] not in done]
        print("\n-- %s todo=%d/%d" % (model, len(todo), len(cases)))
        if not todo:
            continue

        def work(c):
            cid = c["case_id"]
            facts = cache[cid]["facts"]
            extract = cache[cid]["extract"]
            ci = controlled_input(c, facts)
            etxt = PL.serialize_extract_fair(c, extract)
            rec = {"case_id": cid, "model": model, "n_rules": len(c["rules"]),
                   "version": VERSION}
            try:
                engc = PL.engine_case(c, extract)
                rec["M"] = E.deterministic_state(engc, extract, dict(facts))
            except Exception as ex:
                rec["M"] = None
                rec["M_err"] = "%s: %s" % (type(ex).__name__, ex)

            if "P1p" in args.conds:
                t, er = P.call_llm(E.P_PROMPT.format(case=c["case_text"], rules=rules_txt(c)),
                                   model, max_tokens=4000, think="disabled")
                rec["P1p"] = P.parse_statuses(t); rec["P1p_err"] = er
            if "P2a" in args.conds:
                t, er = P.call_llm(P.P2A_PROMPT.format(case=ci, extract=etxt),
                                   model, max_tokens=4000, think="disabled")
                rec["P2a"] = P.parse_statuses(t); rec["P2a_err"] = er
            if "P2b" in args.conds:
                t, er = P.call_llm(P.P2B_PROMPT.format(case=ci, extract=etxt, rules=rules_txt(c)),
                                   model, max_tokens=4000, think="disabled")
                rec["P2b"] = P.parse_statuses(t); rec["P2b_err"] = er
            return rec

        t0 = time.time()
        with ThreadPoolExecutor(max_workers=WORKERS) as ex:
            futs = [ex.submit(work, c) for c in todo]
            for i, fu in enumerate(as_completed(futs), 1):
                rec = fu.result()
                with open(out, "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                got = [k for k in ("M", "P1p", "P2a", "P2b") if rec.get(k)]
                print("  [%d/%d] %s 输出:%s" % (i, len(todo), rec["case_id"], ",".join(got)))
        print("  %s 完成 %.1fs" % (model, time.time() - t0))


def stage_eval(args):
    import glob
    gd = json.load(open(GOLD, encoding="utf-8"))
    g = {}
    for k, v in gd["gold"].items():
        cid, rid = k.split("|", 1)
        g.setdefault(cid, {})[rid] = v
    print("gold 单元 = %d（A2/A3 一致子集）" % len(gd["gold"]))
    for p in sorted(glob.glob(os.path.join(T2, "p2_results_*.jsonl"))):
        recs = {json.loads(l)["case_id"]: json.loads(l)
                for l in open(p, encoding="utf-8") if l.strip()}
        model = next(iter(recs.values())).get("model", os.path.basename(p))
        print("\n== %s ==" % model)
        for cond in ("M", "P1p", "P2a", "P2b"):
            hit = tot = 0
            per = {}
            for cid, gr in g.items():
                pred = recs.get(cid, {}).get(cond)
                if not pred:
                    continue
                for rid, gs in gr.items():
                    ps = pred.get(rid)
                    if isinstance(ps, dict):
                        ps = ps.get("status")
                    if not ps:
                        continue
                    tot += 1
                    hit += (ps == gs)
                    per.setdefault(gs, [0, 0])
                    per[gs][0] += (ps == gs)
                    per[gs][1] += 1
            if tot:
                d = "  ".join("%s %d/%d" % (s[:5], v[0], v[1]) for s, v in sorted(per.items()))
                print("   %-4s %3d/%3d = %.4f   [%s]" % (cond, hit, tot, hit / tot, d))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["extract", "run", "eval"], required=True)
    ap.add_argument("--model", default="qwen3.8-flash")
    ap.add_argument("--models", default="")
    ap.add_argument("--conds", default="P1p,P2a,P2b")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    if a.stage == "extract":
        stage_extract(a)
    elif a.stage == "run":
        stage_run(a)
    else:
        stage_eval(a)
