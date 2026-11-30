# -*- coding: utf-8 -*-
"""由冻结的 batch_*.jsonl 生成论文的单栏结果图（Fig. 2）。

与论文一致：左图三条件的逐规则一致率，右图 Δ 与案例级 bootstrap 95% CI。
数值全部现算，不写死。
"""
import collections
import json
import os
import random

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
T2 = os.path.join(ROOT, "t2")
OUT = os.path.join(ROOT, "results")
os.makedirs(OUT, exist_ok=True)

DEV = {"G01", "G08", "G14"}
MODELS = ["qwen3.8-flash", "qwen3.8-max", "kimi-k2.6", "deepseek-v4.1-flash"]
SHORT = ["qwen3.8\n-flash", "qwen3.8\n-max", "kimi\n-k2.6", "deepseek\n-v4.1"]

gold = json.load(open(os.path.join(T2, "agreement_v2.json"), encoding="utf-8"))["gold"]
BY = {}
for k, v in gold.items():
    c, r = k.split("|", 1)
    BY.setdefault(c, {})[r] = v
EVAL = [c for c in sorted(BY) if c not in DEV]

DATA = {}
for m in MODELS:
    p = os.path.join(T2, "batch_%s.jsonl" % m.replace("/", "_"))
    DATA[m] = {json.loads(l)["case_id"]: json.loads(l)
               for l in open(p, encoding="utf-8") if l.strip()}


def pair_hits(m, cond):
    out = []
    for c in EVAL:
        pred = (DATA[m].get(c, {}) or {}).get(cond) or {}
        h = t = 0
        for r, gs in BY[c].items():
            if r in pred:
                t += 1
                h += (pred[r] == gs)
        out.append((c, h, t))
    return out


M, LLM, LLMT, DL, LO, HI = [], [], [], [], [], []
for m in MODELS:
    r_m = pair_hits(m, "M")
    r_a = pair_hits(m, "P2a")
    r_b = pair_hits(m, "P2b")

    def rate(r):
        h = sum(x[1] for x in r)
        t = sum(x[2] for x in r)
        return h / t if t else 0.0

    M.append(rate(r_m))
    LLM.append(rate(r_a))
    LLMT.append(rate(r_b))

    d = {c: (a, b, x, y) for (c, a, b), (_, x, y) in zip(r_m, r_a)}

    def delta(sample):
        h1 = t1 = h2 = t2 = 0
        for c in sample:
            a, b, x, y = d[c]
            h1 += a; t1 += b; h2 += x; t2 += y
        return (h1 / t1 - h2 / t2) if (t1 and t2) else None

    rng = random.Random(20261025)
    bs = []
    for _ in range(10000):
        s = [rng.choice(EVAL) for _ in range(len(EVAL))]
        v = delta(s)
        if v is not None:
            bs.append(v)
    bs.sort()
    DL.append((M[-1] - LLM[-1]) * 100)
    LO.append(bs[int(0.025 * len(bs))] * 100)
    HI.append(bs[int(0.975 * len(bs))] * 100)

M, LLM, LLMT = map(np.array, (M, LLM, LLMT))
DL, LO, HI = map(np.array, (DL, LO, HI))

plt.rcParams.update({
    "font.family": "serif",
    "font.serif": ["Times New Roman", "DejaVu Serif"],
    "mathtext.fontset": "stix",
    "pdf.fonttype": 42, "ps.fonttype": 42, "axes.linewidth": 0.7,
})
INK, ACCENT, TINT = "#1a1a1a", "#1f5c99", "#eef2f7"
TICK, LAB = 8.0, 8.5

fig, (a1, a2) = plt.subplots(2, 1, figsize=(3.5, 3.5),
                             gridspec_kw={"height_ratios": [1.15, 1]})
x = np.arange(len(MODELS))
a1.plot(x, M, "o", ms=5.0, color=ACCENT, label="Det-Comp", zorder=4)
a1.plot(x, LLM, "s", ms=4.2, mfc="white", mec=INK, mew=0.9, label="LLM-Comp", zorder=3)
a1.plot(x, LLMT, "^", ms=4.2, mfc=TINT, mec=INK, mew=0.9,
        label="LLM-Comp+Text", zorder=3)
a1.set_xticks(x)
a1.set_xticklabels(SHORT, fontsize=TICK)
a1.set_ylabel("Per-rule agreement", fontsize=LAB)
lo_y = min(min(M), min(LLM), min(LLMT))
a1.set_ylim(np.floor(lo_y * 20) / 20 - 0.01, 0.96)
a1.grid(axis="y", ls=":", lw=0.45, color="#bbbbbb", zorder=0)
a1.legend(fontsize=7.5, frameon=False, ncol=3, loc="upper center",
          bbox_to_anchor=(0.5, 1.26), handletextpad=0.3, columnspacing=0.8)
for s in ("top", "right"):
    a1.spines[s].set_visible(False)
a1.tick_params(axis="y", labelsize=TICK)
a1.text(-0.16, 1.16, "(a)", transform=a1.transAxes, fontsize=9, fontweight="bold")

y = np.arange(len(MODELS))[::-1]
a2.axvline(0, color=INK, lw=0.6, ls="--", zorder=1)
a2.errorbar(DL, y, xerr=[DL - LO, HI - DL], fmt="o", ms=4.0, color=ACCENT,
            ecolor=ACCENT, elinewidth=0.9, capsize=2.4, zorder=3)
a2.set_yticks(y)
a2.set_yticklabels([s.replace("\n", " ") for s in SHORT], fontsize=TICK)
a2.set_xlabel(r"$\Delta$ vs LLM-Comp (pp)", fontsize=LAB)
a2.set_xlim(min(-2, LO.min() - 2), HI.max() + 3)
a2.set_ylim(-0.6, len(MODELS) - 0.4)
a2.grid(axis="x", ls=":", lw=0.45, color="#bbbbbb", zorder=0)
for s in ("top", "right"):
    a2.spines[s].set_visible(False)
a2.tick_params(axis="x", labelsize=TICK)
a2.text(-0.16, 1.12, "(b)", transform=a2.transAxes, fontsize=9, fontweight="bold")

fig.tight_layout(pad=0.3, h_pad=1.0)
for ext in ("pdf", "png"):
    fig.savefig(os.path.join(OUT, "fig_results.%s" % ext), dpi=300,
                bbox_inches="tight", pad_inches=0.02, facecolor="white")
plt.close(fig)

print("逐规则一致率：")
for i, m in enumerate(MODELS):
    print("  %-22s M=%.3f  LLM-Comp=%.3f  LLM-Comp+Text=%.3f  Δ=%+.1f pp [%.1f, %.1f]"
          % (m, M[i], LLM[i], LLMT[i], DL[i], LO[i], HI[i]))
print("\n图已写出 -> %s/fig_results.pdf|png" % OUT)
