# -*- coding: utf-8 -*-
"""最终分析套件：bootstrap / S1 / S2 / P1p 覆盖率 / M 的错误归因。

对应协议 论文/实验协议_主分析与敏感性_v1.0.md
"""
import collections
import json
import os
import random
import re

T2 = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "t2")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEV = {"G01", "G08", "G14"}
MODELS = ["qwen3.8-flash", "qwen3.8-max", "kimi-k2.6", "deepseek-v4.1-flash"]
MOD = re.compile(r"(应当|必须|不得|应予|须|应)")

atoms = {}
for l in open(os.path.join(ROOT, "gate2a_v3", "atoms.jsonl"), encoding="utf-8"):
    if l.strip():
        a = json.loads(l)
        atoms[a["atom_id"]] = a

gold = json.load(open(os.path.join(T2, "agreement_v2.json"), encoding="utf-8"))["gold"]
BY = {}
for k, v in gold.items():
    c, r = k.split("|", 1)
    BY.setdefault(c, {})[r] = v
EVAL = [c for c in sorted(BY) if c not in DEV]

DATA = {}
for m in MODELS:
    p = os.path.join(T2, "batch_%s.jsonl" % m.replace("/", "_"))
    if not os.path.exists(p):
        continue
    DATA[m] = {json.loads(l)["case_id"]: json.loads(l)
               for l in open(p, encoding="utf-8") if l.strip()}

# S1 单元集合（冻结规则）
S1 = {(c, r) for c in EVAL for r, gs in BY[c].items()
      if gs == "NOT_APPLICABLE" and MOD.search(atoms.get(r, {}).get("text", ""))}


def pair_hits(rec, cond, cases):
    """返回 [(case, hit, tot)]，仅统计该 cond 有输出的单元。"""
    out = []
    for c in cases:
        pred = (rec.get(c, {}) or {}).get(cond) or {}
        h = t = 0
        for r, gs in BY[c].items():
            if r in pred:
                t += 1
                h += (pred[r] == gs)
        out.append((c, h, t))
    return out


def boot_delta(m1, m2, cond1, cond2, cases, n=10000, seed=20261025):
    """案例级配对 bootstrap：Δ = acc(cond1) − acc(cond2)。"""
    r1 = pair_hits(DATA[m1], cond1, cases)
    r2 = pair_hits(DATA[m2], cond2, cases)
    d = {c: (a, b, x, y) for (c, a, b), (_, x, y) in zip(r1, r2)}

    def delta(sample):
        h1 = t1 = h2 = t2 = 0
        for c in sample:
            a, b, x, y = d[c]
            h1 += a; t1 += b; h2 += x; t2 += y
        if not t1 or not t2:
            return None
        return h1 / t1 - h2 / t2

    obs = delta(cases)
    rng = random.Random(seed)
    bs = []
    for _ in range(n):
        s = [rng.choice(cases) for _ in range(len(cases))]
        v = delta(s)
        if v is not None:
            bs.append(v)
    bs.sort()
    lo = bs[int(0.025 * len(bs))]
    hi = bs[int(0.975 * len(bs))]
    return obs, lo, hi, len([x for x in bs if x <= 0]) / len(bs)


print("=" * 88)
print("【①】案例级配对 cluster bootstrap：Δ(M − P2a)  评测集 12 例 / 84 单元")
print("=" * 88)
print("  %-24s %10s %22s %10s" % ("模型", "Δ", "95% CI", "P(Δ<=0)"))
print("  " + "-" * 74)
for m in MODELS:
    if m not in DATA:
        continue
    obs, lo, hi, pneg = boot_delta(m, m, "M", "P2a", EVAL)
    print("  %-24s %+9.4f  [%+.4f, %+.4f] %10.4f" % (m, obs, lo, hi, pneg))

print()
print("=" * 88)
print("【②】S1 敏感性：剔除 %d 个词面代理单元" % len(S1))
print("=" * 88)
EVAL_S1 = [c for c in EVAL if any((c, r) in S1 for r in BY[c])]
print("  受影响案例: %s" % {c: sum(1 for r in BY[c] if (c, r) in S1) for c in EVAL_S1})
print()
print("  %-24s %-22s %-22s %s" % ("模型", "全 84 单元 Δ", "剔除后 %d 单元 Δ" % (84 - len(S1)), "变化"))
print("  " + "-" * 80)
for m in MODELS:
    if m not in DATA:
        continue
    rec = DATA[m]
    def acc(cond, exclude=set()):
        h = t = 0
        for c in EVAL:
            pred = rec.get(c, {}).get(cond) or {}
            for r, gs in BY[c].items():
                if (c, r) in exclude or r not in pred:
                    continue
                t += 1
                h += (pred[r] == gs)
        return h / t if t else 0, h, t
    a_m, hm, tm = acc("M")
    a_p, hp, tp = acc("P2a")
    b_m, _, _ = acc("M", S1)
    b_p, _, _ = acc("P2a", S1)
    print("  %-24s %+.4f (M %.3f/P2a %.3f)  %+.4f (M %.3f/P2a %.3f)  %+.4f"
          % (m, a_m - a_p, a_m, a_p, b_m - b_p, b_m, b_p, (b_m - b_p) - (a_m - a_p)))

print()
print("=" * 88)
print("【③】S2 按 gold 状态分层（M vs P2a）")
print("=" * 88)
ST = ["GOVERNING", "DEFEATED", "NOT_APPLICABLE", "CONDITIONAL", "UNRESOLVED"]
for m in MODELS:
    if m not in DATA:
        continue
    print("\n  -- %s" % m)
    print("     %-16s %5s %10s %10s %10s" % ("gold 状态", "n", "M", "P2a", "Δ"))
    for s in ST:
        hm = tm = hp = tp = 0
        for c in EVAL:
            for r, gs in BY[c].items():
                if gs != s:
                    continue
                pm = (DATA[m][c].get("M") or {}).get(r) if c in DATA[m] else None
                pp = (DATA[m][c].get("P2a") or {}).get(r) if c in DATA[m] else None
                if pm:
                    tm += 1; hm += (pm == gs)
                if pp:
                    tp += 1; hp += (pp == gs)
        if tm or tp:
            am = hm / tm if tm else 0
            ap = hp / tp if tp else 0
            print("     %-16s %5d %10.3f %10.3f %+10.3f" % (s, tm, am, ap, am - ap))
        else:
            print("     %-16s %5d %10s %10s %10s" % (s, 0, "-", "-", "-"))

print()
print("=" * 88)
print("【④】P1p 覆盖率与两种口径")
print("=" * 88)
print("  %-24s %-28s %-24s" % ("模型", "有效输出口径(命中/覆盖)", "缺失视为错误(命中/84)"))
print("  " + "-" * 78)
for m in MODELS:
    if m not in DATA:
        continue
    h = t = 0
    for c in EVAL:
        pred = DATA[m][c].get("P1p") or {}
        for r, gs in BY[c].items():
            if r in pred:
                t += 1; h += (pred[r] == gs)
    print("  %-24s %-28s %d/84 = %.4f"
          % (m, "%d/%d = %.4f" % (h, t, h / t if t else 0), h, h / 84))

print()
print("=" * 88)
print("【⑤】M 的 9 个错误逐条归因（评测集）")
print("=" * 88)
m0 = MODELS[0]
print("  %-6s %-9s %-16s %-16s %s" % ("案例", "规则", "M", "gold", "归因"))
print("  " + "-" * 82)
cnt = collections.Counter()
for c in EVAL:
    for r, gs in BY[c].items():
        pm = (DATA[m0][c].get("M") or {}).get(r) if c in DATA[m0] else None
        if pm and pm != gs:
            if gs == "NOT_APPLICABLE" and MOD.search(atoms.get(r, {}).get("text", "")):
                why = "定义分歧(义务条款)"
            elif gs == "DEFEATED":
                why = "引擎优先级顺序限制"
            elif pm == "GOVERNING" and gs == "NOT_APPLICABLE":
                why = "要件层次判断"
            else:
                why = "其他"
            cnt[why] += 1
            print("  %-6s %-9s %-16s %-16s %s" % (c, r, pm, gs, why))
print()
print("  归因汇总:", dict(cnt))
