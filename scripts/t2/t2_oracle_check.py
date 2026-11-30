# -*- coding: utf-8 -*-
"""在 Oracle 表示上运行引擎，并与 gold 对照（用于核对 Oracle 构造与规范是否自洽）。"""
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


def oracle_to_engine(oc, case):
    facts = {}
    for p in oc["predicates"]:
        v = str(p["value"]).upper()
        if v == "TRUE":
            facts[p["id"]] = True
        elif v == "FALSE":
            facts[p["id"]] = False
        # UNKNOWN -> 不入表

    extract = {}
    for r in oc["rules"]:
        ac = [x for x in (r.get("applicability_conditions") or []) if not str(x).startswith("$NOT:")]
        extract[r["rule_id"]] = {
            "rule_id": r["rule_id"],
            "conditions": ac,
            "conclusion": "",
            "scope": {},
            "is_exception": False,
            "supersedes": [], "depends_on": [],
            "mutex": r.get("mutex_group"),
        }
    return facts, extract


def branch_status(oc, facts):
    """按 v2.1 步骤 3b 计算每条规则的汇总 branch_status。"""
    out = {}
    for r in oc["rules"]:
        bl = []
        for b in (r.get("consequence_branches") or []):
            states = []
            for pid in b.get("when") or []:
                neg = str(pid).startswith("$NOT:")
                key = str(pid)[5:] if neg else pid
                if key not in facts and not any(
                        p["id"] == key and p["value"] == "UNKNOWN" for p in oc["predicates"]):
                    states.append(None)
                elif key in facts:
                    val = facts[key]
                    states.append((not val) if neg else val)
                else:
                    states.append(None)
            if any(s is False for s in states):
                bl.append("NOT_TRIGGERED")
            elif any(s is None for s in states):
                bl.append("UNKNOWN")
            else:
                bl.append("TRIGGERED")
        if not bl:
            out[r["rule_id"]] = "NONE"
        elif any(x == "TRIGGERED" for x in bl):
            out[r["rule_id"]] = "TRIGGERED"
        elif all(x == "NOT_TRIGGERED" for x in bl):
            out[r["rule_id"]] = "NOT_TRIGGERED"
        else:
            out[r["rule_id"]] = "UNKNOWN"
    return out


def main():
    PL.install_scope_normalizer()
    oc = json.load(open(os.path.join(T2, "oracle", "G01.json"), encoding="utf-8"))
    cases = {c["case_id"]: c for c in
             (json.loads(l) for l in open(os.path.join(T2, "p2_cases.jsonl"), encoding="utf-8"))}
    case = cases[oc["case_id"]]

    facts, extract = oracle_to_engine(oc, case)
    engc = PL.engine_case(case, extract)
    raw = E.deterministic_state(engc, extract, dict(facts))
    bs = branch_status(oc, facts)

    gold = json.load(open(os.path.join(T2, "agreement_v2.json"), encoding="utf-8"))["gold"]
    g = {k.split("|", 1)[1]: v for k, v in gold.items() if k.startswith(oc["case_id"] + "|")}

    print("=" * 92)
    print("Oracle + v2.1 引擎 vs gold  —— 用于核对「规范定义」与「标注员判断」是否一致")
    print("=" * 92)
    print("  %-9s %-16s %-16s %-16s %s" % ("规则", "引擎 status", "branch_status", "gold", ""))
    print("  " + "-" * 80)
    hit = tot = 0
    conflicts = []
    for r in oc["rules"]:
        rid = r["rule_id"]
        st = raw.get(rid, {}).get("status")
        gs = g.get(rid)
        if gs:
            tot += 1
            ok = (st == gs)
            hit += ok
            if not ok:
                conflicts.append((rid, st, bs.get(rid), gs))
            mark = "✅" if ok else "❌"
        else:
            mark = "(争议)"
        print("  %-9s %-16s %-16s %-16s %s"
              % (rid, st, bs.get(rid, "-"), gs or "-", mark))
    print()
    print("  共识单元上 %d/%d" % (hit, tot))
    print()
    print("=" * 92)
    print("冲突明细（引擎 vs gold）")
    print("=" * 92)
    for rid, st, b, gs in conflicts:
        print("  %-9s 引擎=%-16s branch=%-14s gold=%s" % (rid, st, b, gs))
    print()
    print("  若冲突集中在「适用条件满足但分支未触发」-> 属于定义分歧，不是实现错误")


if __name__ == "__main__":
    main()
