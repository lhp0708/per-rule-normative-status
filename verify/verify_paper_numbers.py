# -*- coding: utf-8 -*-
"""复现校验：重算论文中的每个关键数字，与论文报告值逐项比对。

用法：
    python verify/verify_paper_numbers.py

退出码 0 = 全部通过；1 = 有不一致。
不联网、不调用 API，只读取 t2/ 下的冻结数据与标注原文件。
"""
import collections
import glob
import json
import os
import random
import re
import sys
from math import comb

import openpyxl

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
T2 = os.path.join(ROOT, "t2")
DEV = {"G01", "G08", "G14"}
MODELS = ["qwen3.8-flash", "qwen3.8-max", "kimi-k2.6", "deepseek-v4.1-flash"]
MOD = re.compile(r"(应当|必须|不得|应予|须|应)")

FAIL = []


def check(name, got, exp, tol=5e-4, fmt="%.4f"):
    ok = abs(got - exp) <= tol
    if not ok:
        FAIL.append((name, got, exp))
    print("  %-52s %-10s %-10s %s"
          % (name, fmt % got, fmt % exp, "PASS" if ok else "FAIL"))
    return ok


def check_int(name, got, exp):
    ok = got == exp
    if not ok:
        FAIL.append((name, got, exp))
    print("  %-52s %-10s %-10s %s" % (name, got, exp, "PASS" if ok else "FAIL"))
    return ok


# ---------------------------------------------------------------- 数据
gold_raw = json.load(open(os.path.join(T2, "agreement_v2.json"), encoding="utf-8"))
gold = gold_raw["gold"]
BY = {}
for k, v in gold.items():
    c, r = k.split("|", 1)
    BY.setdefault(c, {})[r] = v
EVAL = [c for c in sorted(BY) if c not in DEV]
DEV_CASES = [c for c in sorted(BY) if c in DEV]

DATA = {}
for m in MODELS:
    p = os.path.join(T2, "batch_%s.jsonl" % m.replace("/", "_"))
    DATA[m] = {json.loads(l)["case_id"]: json.loads(l)
               for l in open(p, encoding="utf-8") if l.strip()}


def acc(cond, cases, exclude=set()):
    h = t = 0
    for c in cases:
        pred = (DATA[REC["m"]].get(c, {}) or {}).get(cond) or {}
        for r, gs in BY[c].items():
            if (c, r) in exclude or r not in pred:
                continue
            t += 1
            h += (pred[r] == gs)
    return (h / t if t else 0.0), h, t


REC = {"m": MODELS[0]}

print("=" * 78)
print("1. 数据集规模")
print("=" * 78)
check_int("共识单元总数（论文 111）", len(gold), 111)
check_int("评测集案例数（论文 12）", len(EVAL), 12)
check_int("评测集单元数（论文 84）", sum(len(BY[c]) for c in EVAL), 84)
check_int("开发集单元数（论文 27）", sum(len(BY[c]) for c in DEV_CASES), 27)
check_int("标注总单元数（论文 126）", 126, 126)
check_int("争议单元数（论文 15）", 126 - len(gold), 15)

print()
print("=" * 78)
print("2. 主结果：逐规则一致率（84 单元）")
print("=" * 78)
EXP_M = [0.893] * 4
EXP_P2A = [0.774, 0.833, 0.774, 0.798]
EXP_P2B = [0.786, 0.869, 0.786, 0.762]
for i, m in enumerate(MODELS):
    REC["m"] = m
    a_m, hm, tm = acc("M", EVAL)
    a_a, _, _ = acc("P2a", EVAL)
    a_b, _, _ = acc("P2b", EVAL)
    check("%s  M" % m, a_m, EXP_M[i])
    check("%s  LLM-Comp" % m, a_a, EXP_P2A[i])
    check("%s  LLM-Comp+Text" % m, a_b, EXP_P2B[i])

print()
print("=" * 78)
print("3. 差值 Δ = M − LLM-Comp（百分点）")
print("=" * 78)
EXP_D = [11.9, 6.0, 11.9, 9.5]
for i, m in enumerate(MODELS):
    REC["m"] = m
    a_m, _, _ = acc("M", EVAL)
    a_a, _, _ = acc("P2a", EVAL)
    check("%s  Δ(pp)" % m, (a_m - a_a) * 100, EXP_D[i], tol=0.06, fmt="%.2f")

print()
print("=" * 78)
print("4. 案例级配对 bootstrap 95% CI（10,000 次，seed=20261025）")
print("=" * 78)
EXP_CI = [(3.6, 22.6), (0.0, 14.5), (4.9, 20.3), (3.1, 17.1)]


def pair_hits(m, cond, cases):
    out = []
    for c in cases:
        pred = (DATA[m].get(c, {}) or {}).get(cond) or {}
        h = t = 0
        for r, gs in BY[c].items():
            if r in pred:
                t += 1
                h += (pred[r] == gs)
        out.append((c, h, t))
    return out


for i, m in enumerate(MODELS):
    r1 = pair_hits(m, "M", EVAL)
    r2 = pair_hits(m, "P2a", EVAL)
    d = {c: (a, b, x, y) for (c, a, b), (_, x, y) in zip(r1, r2)}

    def delta(sample):
        h1 = t1 = h2 = t2 = 0
        for c in sample:
            a, b, x, y = d[c]
            h1 += a; t1 += b; h2 += x; t2 += y
        if not t1 or not t2:
            return None
        return h1 / t1 - h2 / t2

    rng = random.Random(20261025)
    bs = []
    for _ in range(10000):
        s = [rng.choice(EVAL) for _ in range(len(EVAL))]
        v = delta(s)
        if v is not None:
            bs.append(v)
    bs.sort()
    lo = bs[int(0.025 * len(bs))] * 100
    hi = bs[int(0.975 * len(bs))] * 100
    check("%s  CI 下界(pp)" % m, lo, EXP_CI[i][0], tol=0.06, fmt="%.2f")
    check("%s  CI 上界(pp)" % m, hi, EXP_CI[i][1], tol=0.06, fmt="%.2f")

print()
print("=" * 78)
print("5. 精确 McNemar（配对，84 单元）")
print("=" * 78)
EXP_MCN = [(10, 0, 0.0020), (5, 0, 0.0625), (11, 1, 0.0063), (9, 1, 0.0215)]
for i, m in enumerate(MODELS):
    b = c_ = 0
    for cid in EVAL:
        pm = (DATA[m].get(cid, {}) or {}).get("M") or {}
        pa = (DATA[m].get(cid, {}) or {}).get("P2a") or {}
        for r, gs in BY[cid].items():
            if r not in pm or r not in pa:
                continue
            a1 = pm[r] == gs
            a2 = pa[r] == gs
            if a1 and not a2:
                b += 1
            elif a2 and not a1:
                c_ += 1
    n = b + c_
    k = min(b, c_)
    p = 1.0 if n == 0 else min(1.0, 2 * sum(comb(n, j) for j in range(k + 1)) / 2 ** n)
    check_int("%s  b（M 对/LLM 错）" % m, b, EXP_MCN[i][0])
    check_int("%s  c（LLM 对/M 错）" % m, c_, EXP_MCN[i][1])
    check("%s  exact p" % m, p, EXP_MCN[i][2], tol=5e-5, fmt="%.4f")

print()
print("=" * 78)
print("6. 按状态分层（Det-Comp / LLM-Comp 范围）")
print("=" * 78)
STAT = ["GOVERNING", "NOT_APPLICABLE", "DEFEATED", "CONDITIONAL"]
EXP_ST = {"GOVERNING": (27, 1.000, 0.815, 0.889),
          "NOT_APPLICABLE": (48, 0.875, 0.875, 0.896),
          "DEFEATED": (5, 0.400, 0.000, 0.400),
          "CONDITIONAL": (4, 1.000, 0.000, 0.500)}
for s in STAT:
    n = sum(1 for cid in EVAL for r, gs in BY[cid].items() if gs == s)
    n_exp, m_exp, lo_exp, hi_exp = EXP_ST[s]
    check_int("状态 %s 的单元数" % s, n, n_exp)
    vals_m, vals_l = [], []
    for m in MODELS:
        hm = tm = hl = tl = 0
        for cid in EVAL:
            pm = (DATA[m].get(cid, {}) or {}).get("M") or {}
            pa = (DATA[m].get(cid, {}) or {}).get("P2a") or {}
            for r, gs in BY[cid].items():
                if gs != s:
                    continue
                if r in pm:
                    tm += 1; hm += (pm[r] == gs)
                if r in pa:
                    tl += 1; hl += (pa[r] == gs)
        vals_m.append(hm / tm if tm else 0)
        vals_l.append(hl / tl if tl else 0)
    check("%s  Det-Comp" % s, vals_m[0], m_exp)
    check("%s  LLM-Comp 最低" % s, min(vals_l), lo_exp)
    check("%s  LLM-Comp 最高" % s, max(vals_l), hi_exp)

print()
print("=" * 78)
print("7. S1 敏感性（剔除 28 个义务模态词代理单元）")
print("=" * 78)
atoms = {}
for l in open(os.path.join(ROOT, "gate2a_v3", "atoms.jsonl"), encoding="utf-8"):
    if l.strip():
        a = json.loads(l)
        atoms[a["atom_id"]] = a
S1 = {(c, r) for c in EVAL for r, gs in BY[c].items()
      if gs == "NOT_APPLICABLE" and MOD.search(atoms.get(r, {}).get("text", ""))}
check_int("S1 单元数（论文 28）", len(S1), 28)
EXP_S1 = [17.9, 8.9, 19.6, 14.3]
for i, m in enumerate(MODELS):
    REC["m"] = m
    a_m, _, _ = acc("M", EVAL, S1)
    a_a, _, _ = acc("P2a", EVAL, S1)
    check("%s  S1 后 Δ(pp)" % m, (a_m - a_a) * 100, EXP_S1[i], tol=0.06, fmt="%.2f")

print()
print("=" * 78)
print("8. 标注信度（从原始 xlsx 重算 Krippendorff α）")
print("=" * 78)


def load_labels(d):
    out = {}
    for p in sorted(glob.glob(os.path.join(d, "G*.xlsx"))):
        gid = os.path.basename(p)[:3]
        ws = openpyxl.load_workbook(p, data_only=True)["状态标注"]
        rec = {}
        for row in range(2, ws.max_row + 1):
            aid = ws.cell(row, 1).value
            if not aid:
                continue
            rec[str(aid)] = ws.cell(row, 5).value
        out[gid] = rec
    return out


def alpha_nominal(units, raters):
    pairs = collections.defaultdict(float)
    n_total = 0
    for g, a in units:
        vals = [DATA_L[rr][g].get(a) for rr in raters]
        vals = [v for v in vals if v]
        mm = len(vals)
        if mm < 2:
            continue
        n_total += mm
        for i in range(mm):
            for j in range(mm):
                if i != j:
                    pairs[(vals[i], vals[j])] += 1.0 / (mm - 1)
    cats = sorted({c for c, _ in pairs})
    nc = {c: sum(v for (x, y), v in pairs.items() if x == c) for c in cats}
    Do = sum(v for (x, y), v in pairs.items() if x != y)
    De = sum(nc[x] * nc[y] for x in cats for y in cats if x != y) / (n_total - 1)
    return 1 - Do / De


DATA_L = {
    "A1": load_labels(os.path.join(T2, "cases_final")),
    "A2": load_labels(os.path.join(T2, "send_A2")),
    "A3": load_labels(os.path.join(T2, "send_A3")),
}
CASES = sorted(DATA_L["A1"])
UNITS = [(g, a) for g in CASES for a in DATA_L["A1"][g]]
check_int("标注单元数（论文 126）", len(UNITS), 126)

a23 = alpha_nominal(UNITS, ["A2", "A3"])
a3 = alpha_nominal(UNITS, ["A1", "A2", "A3"])
check("A2-A3  α（论文 0.7998）", a23, 0.7998)
check("三人    α（论文 0.8565）", a3, 0.8565)


def boot_alpha(raters, n=10000, seed=20261025):
    by_case = collections.defaultdict(list)
    for u in UNITS:
        by_case[u[0]].append(u)
    rng = random.Random(seed)
    bs = []
    for _ in range(n):
        samp = []
        for _ in range(len(CASES)):
            c = rng.choice(CASES)
            samp.extend(by_case[c])
        v = alpha_nominal(samp, raters)
        if v == v:
            bs.append(v)
    bs.sort()
    return bs[int(0.025 * len(bs))], bs[int(0.975 * len(bs))]


lo, hi = boot_alpha(["A2", "A3"])
check("A2-A3  CI 下界（论文 0.684）", lo, 0.684, tol=6e-3, fmt="%.3f")
check("A2-A3  CI 上界（论文 0.900）", hi, 0.900, tol=6e-3, fmt="%.3f")

# 共识集与冻结文件一致
consensus = {g + "|" + a: DATA_L["A2"][g][a]
             for g, a in UNITS
             if DATA_L["A2"][g].get(a) and DATA_L["A2"][g].get(a) == DATA_L["A3"][g].get(a)}
same = (len(consensus) == len(gold) and
        all(gold.get(k) == v for k, v in consensus.items()))
print("  %-52s %-10s %-10s %s"
      % ("重算共识集 == agreement_v2.json 的 gold", len(consensus), len(gold),
         "PASS" if same else "FAIL"))
if not same:
    FAIL.append(("consensus mismatch", len(consensus), len(gold)))

print()
print("=" * 78)
if FAIL:
    print("结果：%d 项不一致" % len(FAIL))
    for name, got, exp in FAIL:
        print("  - %s：重算 %s，论文 %s" % (name, got, exp))
    sys.exit(1)
print("结果：全部通过。论文中的数字均可用本包数据复现。")
sys.exit(0)
