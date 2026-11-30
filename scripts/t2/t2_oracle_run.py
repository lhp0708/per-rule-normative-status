# -*- coding: utf-8 -*-
"""通用 Oracle 运行器：Oracle JSON -> 引擎 -> 分支/证据后处理 -> 与 gold 对照。

用法：python t2_oracle_run.py G01 G08 G14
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

T2 = os.path.join(ROOT, "t2")


def load_oracle(cid):
    cand = [os.path.join(T2, "oracle", cid + "_v2.json"),
            os.path.join(T2, "oracle", cid + ".json")]
    p = next(x for x in cand if os.path.exists(x))
    oc = json.load(open(p, encoding="utf-8"))
    # 合并 extra_predicates_needed
    for x in oc.get("extra_predicates_needed") or []:
        if not any(p2["id"] == x["id"] for p2 in oc["predicates"]):
            oc["predicates"].append(x)
    # 若 G08 缺少 p_absent_no_leave，补上
    ids = {p2["id"] for p2 in oc["predicates"]}
    for r in oc["rules"]:
        for c in r.get("applicability_conditions") or []:
            if c not in ids:
                oc["predicates"].append({"id": c, "label": "(未定义谓词)", "value": "UNKNOWN",
                                         "evidence": "构造缺失"})
                ids.add(c)
    return oc


def to_engine(oc):
    facts = {}
    for p in oc["predicates"]:
        v = str(p["value"]).upper()
        if v == "TRUE":
            facts[p["id"]] = True
        elif v == "FALSE":
            facts[p["id"]] = False
    extract = {}
    for r in oc["rules"]:
        extract[r["rule_id"]] = {
            "rule_id": r["rule_id"],
            "conditions": list(r.get("applicability_conditions") or []),
            "conclusion": "", "scope": {}, "is_exception": bool(r.get("is_exception", False)),
            "supersedes": [], "depends_on": [],
            "mutex": r.get("mutex_group"),
        }
    return facts, extract


def branch_states(oc, facts):
    out = {}
    for r in oc["rules"]:
        states = []
        for b in (r.get("consequence_branches") or []):
            st = []
            for pid in b.get("when") or []:
                st.append(None if pid not in facts else facts[pid])
            if any(s is False for s in st):
                states.append("NOT_TRIGGERED")
            elif any(s is None for s in st):
                states.append("UNKNOWN")
            else:
                states.append("TRIGGERED")
        if not states:
            out[r["rule_id"]] = "NONE"
        elif any(s == "TRIGGERED" for s in states):
            out[r["rule_id"]] = "TRIGGERED"
        elif all(s == "NOT_TRIGGERED" for s in states):
            out[r["rule_id"]] = "NOT_TRIGGERED"
        else:
            out[r["rule_id"]] = "UNKNOWN"
    return out


def run(cid, cases, gold_by_case):
    oc = load_oracle(cid)
    case = cases[cid]
    facts, extract = to_engine(oc)
    raw = E.deterministic_state(PL.engine_case(case, extract), extract, dict(facts))
    bs = branch_states(oc, facts)
    unob = set(oc.get("unobtainable") or [])

    # 后处理
    m = {}
    for rid, st in ((k, v.get("status")) for k, v in raw.items()):
        conds = extract[rid]["conditions"]
        if st == "GOVERNING" and bs.get(rid) == "UNKNOWN":
            st = "CONDITIONAL"
        if st == "CONDITIONAL" and any(c in unob for c in conds):
            st = "UNRESOLVED"
        m[rid] = st

    g = gold_by_case.get(cid, {})
    print("\n" + "=" * 84)
    print("案例 %s（%s）" % (cid, oc.get("case_topic", "")))
    print("=" * 84)
    print("  %-9s %-16s %-16s %s" % ("规则", "M(Oracle)", "gold", ""))
    print("  " + "-" * 60)
    hit = tot = 0
    for r in oc["rules"]:
        rid = r["rule_id"]
        gs = g.get(rid)
        mark = ""
        if gs:
            tot += 1
            ok = (m.get(rid) == gs)
            hit += ok
            mark = "✅" if ok else "❌"
        else:
            mark = "(争议/不在gold)"
        print("  %-9s %-16s %-16s %s" % (rid, m.get(rid), gs or "-", mark))
    print("\n  共识单元 %d/%d" % (hit, tot))
    return hit, tot


def main():
    PL.install_scope_normalizer()
    PL.install_cond_normalizer()
    cases = {c["case_id"]: c for c in
             (json.loads(l) for l in open(os.path.join(T2, "p2_cases.jsonl"), encoding="utf-8"))}
    gold = json.load(open(os.path.join(T2, "agreement_v2.json"), encoding="utf-8"))["gold"]
    by = {}
    for k, v in gold.items():
        c, r = k.split("|", 1)
        by.setdefault(c, {})[r] = v
    ids = sys.argv[1:] or ["G01"]
    H = T = 0
    for cid in ids:
        h, t = run(cid, cases, by)
        H += h
        T += t
    print("\n" + "=" * 84)
    print("合计：%d/%d = %.3f" % (H, T, H / T if T else 0))
    print("=" * 84)


if __name__ == "__main__":
    main()
