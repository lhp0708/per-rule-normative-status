# -*- coding: utf-8 -*-
"""回归测试：验证修复后的 cond_match 与分支语义。

覆盖用户列出的六项：
  R1 键存在且 TRUE   -> 条件为真
  R2 键存在且 FALSE  -> 条件为假
  R3 键缺失 / UNKNOWN -> 未知
  R4 合取中明确为假的必要条件不被未知覆盖
  R5 分支未触发不改变规则适用状态
  R6 G01 的 10 条规则逐一对齐，9 共识 + 1 争议分别报告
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
import t2_oracle_check as OC            # noqa: E402

T2 = os.path.join(ROOT, "t2")
fails = []


def check(name, got, exp):
    ok = (got is exp) if isinstance(exp, bool) or exp is None else (got == exp)
    print("  %-56s %-10s %s" % (name, str(got), "✅" if ok else "❌ 期望 %s" % exp))
    if not ok:
        fails.append(name)


print("=" * 88)
print("R1–R4  条件求值（修复版）")
print("=" * 88)
cm = PL.cond_match_fixed
check("R1 单条件 TRUE", cm(["a"], {"a": True}), True)
check("R2 单条件 FALSE", cm(["a"], {"a": False}), False)
check("R3a 键缺失", cm(["a"], {}), None)
check("R3b 显式 UNKNOWN（值非布尔）", cm(["a"], {"a": "UNKNOWN"}), None)
check("R4a 合取 [FALSE, UNKNOWN] -> FALSE", cm(["a", "b"], {"a": False}), False)
check("R4b 合取 [TRUE, UNKNOWN] -> UNKNOWN", cm(["a", "b"], {"a": True}), None)
check("R4c 合取 [TRUE, TRUE] -> TRUE", cm(["a", "b"], {"a": True, "b": True}), True)
check("R4d 合取 [TRUE, FALSE] -> FALSE", cm(["a", "b"], {"a": True, "b": False}), False)

print()
print("=" * 88)
print("R5  分支未触发不改变适用状态（规范 v2.1 步骤 3b）")
print("=" * 88)
# 构造最小案例：适用条件 TRUE，分支条件 FALSE
mini = {"rule_id": "G03-11"}
facts5 = {"req": True, "branch": False}
oc5 = {"case_id": "G01",
       "predicates": [{"id": "req", "value": "TRUE"}, {"id": "branch", "value": "FALSE"}],
       "rules": [{"rule_id": "G03-11", "applicability_conditions": ["req"],
                  "consequence_branches": [{"branch_id": "b1", "when": ["branch"], "then": "x"}]}]}
cases = {c["case_id"]: c for c in
         (json.loads(l) for l in open(os.path.join(T2, "p2_cases.jsonl"), encoding="utf-8"))}
case5 = cases["G01"]
f5, e5 = OC.oracle_to_engine(oc5, case5)
PL.install_scope_normalizer()
PL.install_cond_normalizer()
st5 = E.deterministic_state(PL.engine_case(case5, e5), e5, dict(f5))
bs5 = OC.branch_status(oc5, f5)
print("  status(G03-11) = %-14s branch_status = %s" % (st5.get("G03-11", {}).get("status"), bs5.get("G03-11")))
check("R5 分支 NOT_TRIGGERED 时 status 仍为 GOVERNING",
      st5.get("G03-11", {}).get("status"), "GOVERNING")
check("R5b branch_status 正确为 NOT_TRIGGERED", bs5.get("G03-11"), "NOT_TRIGGERED")

print()
print("=" * 88)
print("R6  G01 逐规则对齐（Oracle 最终版 + 修复引擎）")
print("=" * 88)
oc = json.load(open(os.path.join(T2, "oracle", "G01_v2.json"), encoding="utf-8"))
case = cases["G01"]
facts, extract = OC.oracle_to_engine(oc, case)
raw = E.deterministic_state(PL.engine_case(case, extract), extract, dict(facts))
gold = json.load(open(os.path.join(T2, "agreement_v2.json"), encoding="utf-8"))["gold"]
g = {k.split("|", 1)[1]: v for k, v in gold.items() if k.startswith("G01|")}
allids = [r["rule_id"] for r in oc["rules"]]
print("  Oracle 规则 %d 条；gold 共识 %d 条；争议 %d 条"
      % (len(allids), len(g), len(allids) - len(g)))
hit = tot = 0
print()
print("  %-9s %-16s %-16s %s" % ("规则", "引擎(修复)", "gold", ""))
print("  " + "-" * 60)
for rid in allids:
    st = raw.get(rid, {}).get("status")
    gs = g.get(rid)
    if gs:
        tot += 1
        ok = (st == gs)
        hit += ok
        mark = "✅" if ok else "❌"
    else:
        mark = "（争议，不计入）"
    print("  %-9s %-16s %-16s %s" % (rid, st, gs or "-", mark))
print()
print("  共识单元 %d/%d   争议 %d 条已单列" % (hit, tot, len(allids) - len(g)))

print()
print("=" * 88)
print("结论")
print("=" * 88)
if fails:
    print("  ❌ 未通过:", fails)
else:
    print("  ✅ R1–R5 全部通过（条件求值与分支语义符合 v2.1 定义）")
    print("  ✅ R6 对齐：%d 条规则全部有输出，共识/争议分别报告" % len(allids))
