# -*- coding: utf-8 -*-
"""T2 → P2 案例格式适配器。

设计（与 P2 保持一致）：
  · 事实：由 FACT_PROMPT 从案情文本抽取一次，**四个系统共用同一份**
  · 规则结构：由 EXTRACT_PROMPT 抽取一次，**P2a / P2b / M 共用同一份**
  => 唯一差异是 stage-2 的"谁来做组合"

本脚本只负责把 15 个 T2 案例转成 P2 的 case schema（不含 facts，facts 由抽取阶段填）。
输出：t2/p2_cases.jsonl
"""
import glob
import json
import os
import re

import openpyxl

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
T2 = os.path.join(BASE, "t2")
OUT = os.path.join(T2, "p2_cases.jsonl")

HIER = {"NAT": "教育部", "UNI": "学校", "COL": "学院"}

atoms = {}
for l in open(os.path.join(BASE, "gate2a_v3", "atoms.jsonl"), encoding="utf-8"):
    if l.strip():
        a = json.loads(l)
        atoms[a["atom_id"]] = a

master = {m["gid"]: m for m in json.load(
    open(os.path.join(T2, "cases_final", "_master.json"), encoding="utf-8"))}


def parse_subject(text):
    """从案情里抽主体画像。缺失字段留空串。"""
    subj = {"college": "", "year": "", "level": "", "major": ""}
    m = re.search(r"([\u4e00-\u9fa5]{2,10}学院)", text)
    if m:
        subj["college"] = m.group(1)
    m = re.search(r"(20\d{2})\s*级", text)
    if m:
        subj["year"] = m.group(1)
    if "研究生" in text:
        subj["level"] = "研究生"
    elif "博士生" in text:
        subj["level"] = "博士研究生"
    elif "本科生" in text or "本科新生" in text:
        subj["level"] = "本科生"
    m = re.search(r"[，,、]\s*([\u4e00-\u9fa5]{3,15}专业)", text)
    if m and not re.search(r"课程|成绩|排名|学分", m.group(1)):
        subj["major"] = m.group(1)
    return subj


def parse_ref_time(text):
    m = re.search(r"参考时间[：:]\s*(\d{4}-\d{2}-\d{2})", text)
    if m:
        return m.group(1)
    m = re.search(r"(\d{4}-\d{2}-\d{2})", text)
    return m.group(1) if m else ""


def load_case(path):
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb["案情"]
    lines = []
    for r in range(1, ws.max_row + 1):
        v = ws.cell(r, 1).value
        if v:
            lines.append(str(v))
    case_text = "\n".join(lines)

    ws2 = wb["状态标注"]
    rids = []
    for r in range(2, ws2.max_row + 1):
        aid = ws2.cell(r, 1).value
        if aid:
            rids.append(str(aid))
    return case_text, rids


rows = []
for p in sorted(glob.glob(os.path.join(T2, "cases_final", "G*.xlsx"))):
    gid = os.path.basename(p)[:3]
    case_text, rids = load_case(p)
    m = master[gid]
    rules = []
    for rid in rids:
        a = atoms[rid]
        h = a["doc_id"].split("_")[0]
        rules.append({
            "rule_id": rid,
            "text": a["text"],
            "doc_id": a["doc_id"],
            "doc_title": a.get("doc_title", ""),
            "issuer": a.get("issuer", ""),
            "hierarchy": h,
            "hierarchy_name": HIER.get(h, h),
            "effective_date": a.get("effective_date", ""),
            "label": a.get("label", ""),
        })
    rows.append({
        "case_id": gid,
        "topic": m["topic"],
        "variant": m["variant"],
        "N": len(rules),
        "subject": parse_subject(case_text),
        "reference_time": parse_ref_time(case_text),
        "case_text": case_text,
        "rules": rules,
        # 以下在抽取阶段填
        "facts": None,
        "extract": None,
    })

with open(OUT, "w", encoding="utf-8") as f:
    for r in rows:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")

print("已写出 %d 例 -> %s" % (len(rows), OUT))
print()
print("%-4s %-10s %-10s %-10s %-6s %-3s %s"
      % ("G", "主题", "参考时间", "学院", "年级", "规则", "专业"))
print("-" * 92)
for r in rows:
    s = r["subject"]
    print("%-4s %-10s %-10s %-10s %-6s %-3d %s"
          % (r["case_id"], r["topic"], r["reference_time"], s["college"][:8],
             s["year"], r["N"], s["major"][:18]))
print()
bad = [r["case_id"] for r in rows if not r["reference_time"] or not r["subject"]["college"]]
print("解析不全的案例:", bad if bad else "无")
