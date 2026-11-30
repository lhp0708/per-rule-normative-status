# -*- coding: utf-8 -*-
"""零成本消融：只改 M 的配置，不调 API。

A1  M-full        ：完整（mutex 冲突裁决 + v2.1 后处理）
A2  M-noConflict  ：关闭 mutex（所有规则独立成组）-> 测冲突裁决的贡献
A3  M-noPostproc  ：关闭 v2.1 后处理（分支 UNKNOWN / 证据不可取得）-> 测语义层的贡献
A4  M-noScope     ：关闭 scope 规范化 -> 测适用范围判定的贡献
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "exp0"))
sys.path.insert(0, HERE)

import run_exp0 as E                    # noqa: E402
import t2_pipeline as PL                # noqa: E402
import t2_oracle_run as OR              # noqa: E402
import t2_run_main as R                 # noqa: E402

T2 = os.path.join(ROOT, "t2")
DEV = {"G01", "G08", "G14"}


def eval_set():
    gold = json.load(open(os.path.join(T2, "agreement_v2.json"), encoding="utf-8"))["gold"]
    by = {}
    for k, v in gold.items():
        c, r = k.split("|", 1)
        by.setdefault(c, {})[r] = v
    return by, [c for c in sorted(by) if c not in DEV]


def run_m(oc, case, mode):
    facts, extract = OR.to_engine(oc)
    # A2：关闭冲突裁决
    if mode == "noConflict":
        for rid in extract:
            extract[rid]["mutex"] = "SOLO::" + rid
    # A4：关闭 scope（清空，使 scope_match 恒真）
    if mode == "noScope":
        for rid in extract:
            extract[rid]["scope"] = {}
    # A5：关闭例外优先
    if mode == "noException":
        for rid in extract:
            extract[rid]["is_exception"] = False
    # A6：关闭条件匹配（置空适用条件集，规则不再按事实分流）
    if mode == "noConditions":
        for rid in extract:
            extract[rid]["conditions"] = []
    eng = PL.engine_case(case, extract)
    st = E.deterministic_state(eng, extract, dict(facts))
    out = {rid: v["status"] for rid, v in st.items()}
    # A3：不做 v2.1 后处理
    if mode == "noPostproc":
        return out
    bs = OR.branch_states(oc, facts)
    unob = set(oc.get("unobtainable") or [])
    for rid in list(out):
        s = out[rid]
        conds = extract[rid]["conditions"]
        if s == "GOVERNING" and bs.get(rid) == "UNKNOWN":
            s = "CONDITIONAL"
        if s == "CONDITIONAL" and any(c in unob for c in conds):
            s = "UNRESOLVED"
        out[rid] = s
    return out


def main():
    PL.install_scope_normalizer()
    PL.install_cond_normalizer()
    cases = {c["case_id"]: c for c in R.load_cases()}
    by, EVAL = eval_set()

    MODES = [("A1 M-full", "full", "完整模型"),
             ("A2 M-noConflict", "noConflict", "关闭冲突裁决(mutex)"),
             ("A3 M-noPostproc", "noPostproc", "关闭 v2.1 后处理"),
             ("A5 M-noException", "noException", "关闭例外优先"),
             ("A6 M-noConditions", "noConditions", "关闭条件匹配"),
             ("A4 M-noScope", "noScope", "关闭适用范围判定（无效消融，scope 字段为空）")]

    print("=" * 88)
    print("零成本消融（M 的配置变体，评测集 12 例 / 84 单元）")
    print("=" * 88)
    print("  %-22s %-30s %10s %10s" % ("变体", "说明", "命中", "准确率"))
    print("  " + "-" * 78)
    base = None
    rows = []
    for tag, mode, desc in MODES:
        hit = tot = 0
        for c in EVAL:
            oc = OR.load_oracle(c)
            m = run_m(oc, cases[c], mode)
            for r, gs in by[c].items():
                if r in m:
                    tot += 1
                    hit += (m[r] == gs)
        acc = hit / tot if tot else 0
        if base is None:
            base = acc
        rows.append((tag, desc, hit, tot, acc))
        print("  %-22s %-30s %3d/%3d %10.4f" % (tag, desc, hit, tot, acc))
    print()
    print("  相对 A1 的变化：")
    for tag, desc, hit, tot, acc in rows[1:]:
        print("    %-22s %+.4f（%+.1f pp）" % (tag, acc - base, 100 * (acc - base)))

    # 与 P2a 的对照
    print()
    print("=" * 88)
    print("各消融变体与 P2a 的差距（评测集）")
    print("=" * 88)
    P2A = {}
    for m in ("qwen3.8-flash", "qwen3.8-max", "kimi-k2.6", "deepseek-v4.1-flash"):
        p = os.path.join(T2, "batch_%s.jsonl" % m.replace("/", "_"))
        if not os.path.exists(p):
            continue
        recs = {json.loads(l)["case_id"]: json.loads(l)
                for l in open(p, encoding="utf-8") if l.strip()}
        h = t = 0
        for c in EVAL:
            pred = recs.get(c, {}).get("P2a") or {}
            for r, gs in by[c].items():
                if r in pred:
                    t += 1
                    h += (pred[r] == gs)
        P2A[m] = h / t if t else 0
    print("  %-22s %10s  %s" % ("M 变体", "准确率", " ".join("%-12s" % m[:12] for m in P2A)))
    for tag, desc, hit, tot, acc in rows:
        ds = " ".join("%+-12.4f" % (acc - v) for v in P2A.values())
        print("  %-22s %10.4f  %s" % (tag, acc, ds))


if __name__ == "__main__":
    main()
