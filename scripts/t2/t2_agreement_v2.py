# -*- coding: utf-8 -*-
"""T2 信度分析（修正版）。

修正内容：原 scripts/t2/t2_agreement.py 与 t2_agreement_diag.py 的 α 实现有误——
其 De 取的是「期望一致」Σn_c(n_c-1)/(N(N-1))，而 α 公式要求「期望不一致」。
本脚本改用 Gate 2A 已验证正确的重合矩阵实现（scripts/gate2a/gate2a_analyze.py）。

产出：
  1. α（三人 / A2+A3 / A1+A2 / A1+A3）+ 案例级聚类 bootstrap 95% CI
  2. 不同粒度下的 α（5/4/3/2 类）
  3. A2×A3 混淆矩阵
  4. 共识 gold 规模与分布
  5. 与设计意图对照
"""
import collections
import glob
import json
import os
import random

import openpyxl

BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "t2")
DIRS = {
    "A1": os.path.join(BASE, "cases_final"),
    "A2": os.path.join(BASE, "send_A2"),
    "A3": os.path.join(BASE, "send_A3"),
}
MASTER = {m["gid"]: m for m in json.load(
    open(os.path.join(DIRS["A1"], "_master.json"), encoding="utf-8"))}
STATUSES = ["GOVERNING", "DEFEATED", "NOT_APPLICABLE", "CONDITIONAL", "UNRESOLVED"]


def load(d):
    out = {}
    for p in sorted(glob.glob(os.path.join(d, "G*.xlsx"))):
        gid = os.path.basename(p)[:3]
        ws = openpyxl.load_workbook(p, data_only=True)["状态标注"]
        rec = {}
        for r in range(2, ws.max_row + 1):
            aid = ws.cell(r, 1).value
            if not aid:
                continue
            rec[str(aid)] = ws.cell(r, 5).value
        out[gid] = rec
    return out


DATA = {k: load(v) for k, v in DIRS.items()}
CASES = sorted(DATA["A1"])
UNITS = [(g, a) for g in CASES for a in DATA["A1"][g]]


def alpha_nominal(units, raters):
    """Krippendorff's α（名义），使用重合矩阵 —— 与 Gate 2A 实现一致。"""
    pairs = collections.defaultdict(float)
    n_total = 0
    for g, a in units:
        vals = [DATA[r][g].get(a) for r in raters]
        vals = [v for v in vals if v]
        m = len(vals)
        if m < 2:
            continue
        n_total += m
        for i in range(m):
            for j in range(m):
                if i != j:
                    pairs[(vals[i], vals[j])] += 1.0 / (m - 1)
    if n_total < 2:
        return float("nan")
    cats = sorted({c for c, _ in pairs})
    nc = {c: sum(v for (x, y), v in pairs.items() if x == c) for c in cats}
    Do = sum(v for (x, y), v in pairs.items() if x != y)
    De = sum(nc[x] * nc[y] for x in cats for y in cats if x != y) / (n_total - 1)
    if De == 0:
        return 1.0 if Do == 0 else float("nan")
    return 1.0 - Do / De


def boot_ci(units, raters, n=10000, seed=20261025):
    rng = random.Random(seed)
    a0 = alpha_nominal(units, raters)
    by_case = collections.defaultdict(list)
    for u in units:
        by_case[u[0]].append(u)
    boot = []
    for _ in range(n):
        samp = []
        for _ in range(len(by_case)):
            c = rng.choice(CASES)
            samp.extend(by_case[c])
        v = alpha_nominal(samp, raters)
        if v == v:
            boot.append(v)
    boot.sort()
    return a0, boot[int(0.025 * len(boot))], boot[int(0.975 * len(boot))]


print("=" * 82)
print("【1】Krippendorff's α（名义）与案例级聚类 bootstrap 95% CI")
print("     * 已修正原实现的 De 错误（原值括号内附注）")
print("=" * 82)
OLD = {("A2", "A3"): 0.7063, ("A1", "A2", "A3"): 0.7936,
       ("A1", "A2"): 0.9044, ("A1", "A3"): 0.7663}
for label, raters in [
        ("A2 × A3（独立双人，探针 gold 依据）", ("A2", "A3")),
        ("A1 × A2", ("A1", "A2")),
        ("A1 × A3", ("A1", "A3")),
        ("三人 A1+A2+A3", ("A1", "A2", "A3"))]:
    a, lo, hi = boot_ci(UNITS, raters)
    old = OLD.get(raters)
    print("  %-34s α = %.4f  95%% CI [%.4f, %.4f]%s"
          % (label, a, lo, hi, ("   （原报 %.4f）" % old) if old else ""))

print()
print("=" * 82)
print("【2】不同粒度下的 α（检验五分类是否“太细”）")
print("=" * 82)


def merge_map(level):
    if level == 5:
        return {}
    if level == 4:
        return {"UNRESOLVED": "CONDITIONAL"}
    if level == 3:
        return {"UNRESOLVED": "CONDITIONAL", "DEFEATED": "GOVERNING"}
    if level == 2:
        return {"UNRESOLVED": "CONDITIONAL", "DEFEATED": "GOVERNING",
                "CONDITIONAL": "GOVERNING"}
    return {}


A23_MAIN = alpha_nominal(UNITS, ("A2", "A3"))
ORIG = {k: {g: dict(v) for g, v in d.items()} for k, d in DATA.items()}
for level, name in [(5, "5 类（原样）"), (4, "4 类（UNRES→COND）"),
                    (3, "3 类（+DEF→GOV）"), (2, "2 类（GOV / 其他）")]:
    mm = merge_map(level)
    for r in DATA:
        for g in DATA[r]:
            for a in DATA[r][g]:
                v = ORIG[r][g][a]
                DATA[r][g][a] = mm.get(v, v)
    a23g = alpha_nominal(UNITS, ("A2", "A3"))
    a3g = alpha_nominal(UNITS, ("A1", "A2", "A3"))
    print("  %-22s α(A2,A3)=%.4f   α(三人)=%.4f" % (name, a23g, a3g))

# 还原
for r in DATA:
    for g in DATA[r]:
        for a in DATA[r][g]:
            DATA[r][g][a] = ORIG[r][g][a]

print()
print("=" * 82)
print("【3】混淆矩阵 A2（行）× A3（列）")
print("=" * 82)
cm = collections.Counter()
for g, a in UNITS:
    cm[(DATA["A2"][g][a], DATA["A3"][g][a])] += 1
hdr = "  %-16s" % "A2 \\ A3"
for s in STATUSES:
    hdr += " %-10s" % s[:9]
print(hdr)
for s1 in STATUSES:
    row = "  %-16s" % s1[:15]
    for s2 in STATUSES:
        row += " %-10d" % cm.get((s1, s2), 0)
    print(row)

off = sum(v for (a, b), v in cm.items() if a != b)
print("\n  对角（一致）=%d   非对角（分歧）=%d" % (126 - off, off))

print()
print("=" * 82)
print("【4】共识 gold（A2/A3 一致）")
print("=" * 82)
gold = {}
for g, a in UNITS:
    if DATA["A2"][g][a] == DATA["A3"][g][a]:
        gold[(g, a)] = DATA["A2"][g][a]
cnt = collections.Counter(gold.values())
print("  共识单元 %d / 126 = %.1f%%" % (len(gold), 100 * len(gold) / 126))
for s in STATUSES:
    print("    %-16s %3d" % (s, cnt.get(s, 0)))

print()
print("=" * 82)
print("【5】设计目标规则上 A2 / A3 是否复现设计意图")
print("=" * 82)
hit2 = hit3 = 0
for gid in CASES:
    m = MASTER[gid]
    tgt = m["target_rule"].split("/")[0]
    v2 = DATA["A2"][gid].get(tgt)
    v3 = DATA["A3"][gid].get(tgt)
    ok2 = v2 == m["intended_status"]
    ok3 = v3 == m["intended_status"]
    hit2 += ok2
    hit3 += ok3
    flag = "✅" if (ok2 and ok3) else "⚠️"
    print("  %s  %-20s 意图=%-14s A2=%-14s A3=%-14s %s"
          % (gid, m["variant"][:18], m["intended_status"], v2, v3, flag))
print("\n  A2 命中 %d/15   A3 命中 %d/15" % (hit2, hit3))

with open(os.path.join(BASE, "agreement_v2.json"), "w", encoding="utf-8") as f:
    json.dump({"alpha_A2A3": A23_MAIN, "n_units": 126,
               "consensus": len(gold), "dist": dict(cnt),
               "gold": {"%s|%s" % k: v for k, v in gold.items()}},
              f, ensure_ascii=False, indent=1)
print("\n已保存 -> t2/agreement_v2.json")
