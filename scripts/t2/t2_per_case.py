# -*- coding: utf-8 -*-
"""逐案例结果表（评测集 12 例 + 开发集 3 例）。

输出：
  t2/per_case_results.md
"""
import collections
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
T2 = os.path.join(ROOT, "t2")
DEV = {"G01", "G08", "G14"}
MODELS = ["qwen3.8-flash", "qwen3.8-max", "kimi-k2.6", "deepseek-v4.1-flash"]
CONDS = ["M", "P1p", "P2a", "P2b"]

gold = json.load(open(os.path.join(T2, "agreement_v2.json"), encoding="utf-8"))["gold"]
BY = {}
for k, v in gold.items():
    c, r = k.split("|", 1)
    BY.setdefault(c, {})[r] = v

DATA = {}
for m in MODELS:
    p = os.path.join(T2, "batch_%s.jsonl" % m.replace("/", "_"))
    if os.path.exists(p):
        DATA[m] = {json.loads(l)["case_id"]: json.loads(l)
                   for l in open(p, encoding="utf-8") if l.strip()}

master = {m["gid"]: m for m in
          json.load(open(os.path.join(T2, "cases_final", "_master.json"), encoding="utf-8"))}

EVAL = [c for c in sorted(BY) if c not in DEV]


def acc(rec, cond, cid, missing_as_error=False):
    pred = (rec.get(cid, {}) or {}).get(cond) or {}
    h = t = 0
    for r, gs in BY[cid].items():
        if r in pred:
            t += 1
            h += (pred[r] == gs)
        elif missing_as_error:
            t += 1
    return h, t


lines = []
lines.append("# 逐案例结果（自动生成）\n")
lines.append("> 主分析集与开发集分列。开发集参与表示构造，仅作描述性报告。\n")

for tag, cases in (("评测集（12 例，主分析）", EVAL),
                   ("开发集（3 例，仅描述）", sorted(DEV))):
    lines.append("\n## %s\n" % tag)
    lines.append("| 案例 | 主题 | 变体 | 单元 | " + " | ".join(MODELS) + " |")
    lines.append("|---|---|---|---|" + "---|" * len(MODELS))

    # 每模型一行 M / P2a 组合
    for cid in cases:
        m0 = master[cid]
        n = len(BY[cid])
        cells = []
        for mdl in MODELS:
            rec = DATA.get(mdl, {})
            hm, tm = acc(rec, "M", cid)
            hp, tp = acc(rec, "P2a", cid)
            cells.append("%.2f/%.2f" % (hm / tm if tm else 0, hp / tp if tp else 0))
        lines.append("| %s | %s | %s | %d | %s |"
                     % (cid, m0["topic"], m0["variant"], n, " | ".join(cells)))

    # 合计行
    tot = collections.OrderedDict()
    for mdl in MODELS:
        rec = DATA.get(mdl, {})
        H = {c: 0 for c in CONDS}
        T = {c: 0 for c in CONDS}
        for cid in cases:
            for c in CONDS:
                h, t = acc(rec, c, cid, missing_as_error=(c == "P1p"))
                H[c] += h
                T[c] += t
        tot[mdl] = (H, T)
    lines.append("\n**合计（M / P2a）**\n")
    lines.append("| 模型 | M | P2a | P2b | P1p（缺失计错） |")
    lines.append("|---|---|---|---|---|")
    for mdl in MODELS:
        H, T = tot[mdl]
        cells = []
        for c in ("M", "P2a", "P2b", "P1p"):
            cells.append("%d/%d = %.3f" % (H[c], T[c], H[c] / T[c] if T[c] else 0))
        lines.append("| %s | %s |" % (mdl, " | ".join(cells)))

out = os.path.join(T2, "per_case_results.md")
open(out, "w", encoding="utf-8").write("\n".join(lines) + "\n")
print("\n".join(lines))
print("\n已写出 ->", out)
