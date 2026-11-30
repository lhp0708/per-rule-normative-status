# -*- coding: utf-8 -*-
"""批量运行：15 例 × 3 条件（P1p / P2a / P2b）+ M（无 API）。

用法：python t2_batch.py qwen3.8-flash
输出：t2/batch_<model>.jsonl（逐例记录）+ 控制台汇总
"""
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "exp0"))
sys.path.insert(0, HERE)

import run_exp0 as E                    # noqa: E402
import run_p2 as P                      # noqa: E402
import t2_pipeline as PL                # noqa: E402
import t2_oracle_run as OR              # noqa: E402
import t2_run_main as R                 # noqa: E402

T2 = os.path.join(ROOT, "t2")
DEV = {"G01", "G08", "G14"}
STATUSES = {"GOVERNING", "DEFEATED", "NOT_APPLICABLE", "CONDITIONAL", "UNRESOLVED"}
WORKERS = 3


def run_case(cid, model):
    oc = OR.load_oracle(cid)
    case = {c["case_id"]: c for c in R.load_cases()}[cid]
    facts, extract = OR.to_engine(oc)
    ci = R.controlled_input(case, facts)
    etxt = PL.serialize_extract_fair(case, extract)
    rtxt = R.rules_txt(case)

    rec = {"case_id": cid, "model": model, "n_rules": len(case["rules"])}
    # M
    try:
        eng = PL.engine_case(case, extract)
        st = E.deterministic_state(eng, extract, dict(facts))
        # M 必须包含 v2.1 后处理：分支 UNKNOWN -> CONDITIONAL；不可取得 -> UNRESOLVED
        bs = OR.branch_states(oc, facts)
        unob = set(oc.get("unobtainable") or [])
        mst = {}
        for rid, v in st.items():
            s2 = v["status"]
            conds = extract[rid]["conditions"]
            if s2 == "GOVERNING" and bs.get(rid) == "UNKNOWN":
                s2 = "CONDITIONAL"
            if s2 == "CONDITIONAL" and any(c in unob for c in conds):
                s2 = "UNRESOLVED"
            mst[rid] = s2
        rec["M"] = mst
    except Exception as ex:
        rec["M"] = None
        rec["M_err"] = "%s: %s" % (type(ex).__name__, ex)

    for name, prompt in (
            ("P1p", E.P_PROMPT.format(case=case["case_text"], rules=rtxt)),
            ("P2a", P.P2A_PROMPT.format(case=ci, extract=etxt)),
            ("P2b", P.P2B_PROMPT.format(case=ci, extract=etxt, rules=rtxt))):
        txt, err = P.call_llm(prompt, model, max_tokens=4000, retries=2, think="disabled")
        parsed = P.parse_statuses(txt) if txt else {}
        rec[name] = {k: v["status"] for k, v in parsed.items()}
        rec[name + "_err"] = err or ""
    return rec


def main():
    model = sys.argv[1] if len(sys.argv) > 1 else "qwen3.8-flash"
    PL.install_scope_normalizer()
    PL.install_cond_normalizer()
    cases = sorted({c["case_id"] for c in R.load_cases()})
    out = os.path.join(T2, "batch_%s.jsonl" % model.replace("/", "_"))
    done = set()
    if os.path.exists(out):
        done = {json.loads(l)["case_id"] for l in open(out, encoding="utf-8") if l.strip()}
    todo = [c for c in cases if c not in done]
    print("model=%s  总例=%d  待跑=%d  workers=%d" % (model, len(cases), len(todo), WORKERS))
    if not todo:
        print("已完成")
    else:
        t0 = time.time()
        with ThreadPoolExecutor(max_workers=WORKERS) as ex:
            futs = {ex.submit(run_case, c, model): c for c in todo}
            for i, fu in enumerate(as_completed(futs), 1):
                rec = fu.result()
                with open(out, "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                ok = [k for k in ("M", "P1p", "P2a", "P2b") if rec.get(k)]
                print("  [%d/%d] %s 输出:%s" % (i, len(todo), rec["case_id"], ",".join(ok)))
        print("耗时 %.1fs" % (time.time() - t0))

    # 评测
    recs = {json.loads(l)["case_id"]: json.loads(l)
            for l in open(out, encoding="utf-8") if l.strip()}
    gold = json.load(open(os.path.join(T2, "agreement_v2.json"), encoding="utf-8"))["gold"]
    by = {}
    for k, v in gold.items():
        c, r = k.split("|", 1)
        by.setdefault(c, {})[r] = v

    print("\n" + "=" * 80)
    print("评测结果  model=%s" % model)
    print("=" * 80)
    for tag, cs in (("评测集(12例)", [c for c in by if c not in DEV]),
                    ("开发集(3例)", [c for c in by if c in DEV]),
                    ("全部(15例)", list(by))):
        print("\n[%s]" % tag)
        for cond in ("M", "P1p", "P2a", "P2b"):
            hit = tot = 0
            for cid in cs:
                pred = recs.get(cid, {}).get(cond) or {}
                for rid, gs in by[cid].items():
                    ps = pred.get(rid)
                    if ps:
                        tot += 1
                        hit += (ps == gs)
            if tot:
                print("   %-4s %3d/%3d = %.4f" % (cond, hit, tot, hit / tot))


if __name__ == "__main__":
    main()
