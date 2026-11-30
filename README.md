# 复现代码包

对应论文 **Deterministic Composition for Per-Rule Normative Status Reconstruction
in Campus Regulation Question Answering**。

本包包含论文全部实验代码、数据与标注原文件，可离线复现论文中的**每一个数字**。

---

## 1. 快速开始

```powershell
cd code
python -m pip install -r requirements.txt

# 仅校验数字（不联网，约 10 秒）
python verify/verify_paper_numbers.py

# 跑完整分析链（不联网，约 1 分钟）
.\reproduce.ps1
```

`verify_paper_numbers.py` 打印 50 余项 `PASS`，全部通过时退出码为 0。
这是最省事的复现方式。

---

## 2. 目录结构

```
code/
├─ exp0/
│   ├─ run_exp0.py            确定性组合引擎（状态判定 + 理由 + 分支）
│   └─ run_p2.py              LLM 调用与 prompt（P1p / P2a / P2b）
├─ scripts/t2/
│   ├─ t2_pipeline.py         输入规范化层（mutex 分组、UNKNOWN 语义）
│   ├─ t2_oracle_run.py       读 oracle JSON → 引擎 → 状态
│   ├─ t2_run_main.py         条件装配（candidate set / facts 渲染）
│   ├─ t2_to_p2_adapter.py    标注 xlsx + atoms → p2_cases.jsonl
│   ├─ t2_batch.py            【主实验】三条件 × 四模型批量运行
│   ├─ t2_ablation.py         零成本消融（M 的配置变体）
│   ├─ t2_agreement_v2.py     信度分析（Krippendorff α + 共识集）
│   ├─ t2_final_analysis.py   bootstrap / S1 / 分层 / 覆盖率 / 误差归因
│   ├─ t2_per_case.py         逐案例结果表
│   ├─ t2_regression.py       R1–R6 回归测试
│   ├─ t2_oracle_check.py     引擎输出与 gold 对照（诊断用）
│   └─ make_fig_results.py    由冻结数据生成论文结果图
├─ t2/                        【数据】
│   ├─ p2_cases.jsonl         15 个案例的完整输入（117 KB）
│   ├─ oracle/*.json          作者构造的结构化表示（15 例）
│   ├─ batch_*.jsonl          四个模型的冻结输出（各 15 例 × 3 条件）
│   ├─ agreement_v2.json      共识标签 + α 结果
│   ├─ cases_final/           标注员 A1 的 xlsx + _master.json
│   ├─ send_A2/               标注员 A2 的 xlsx
│   ├─ send_A3/               标注员 A3 的 xlsx
│   └─ p2_cache.json          阶段一抽取缓存
├─ gate2a_v3/atoms.jsonl      78 条规则原文（S1 词面代理规则用）
├─ verify/verify_paper_numbers.py
└─ results/                   运行产物（图、日志）
```

---

## 3. 两级复现

### Tier A：离线复现全部报告数字（推荐）

不需要 API key，不需要网络。只读取 `t2/` 下的冻结产物与标注原文件：

```powershell
python verify/verify_paper_numbers.py
```

覆盖：一致率、Δ、bootstrap CI、精确 McNemar、按状态分层、S1 敏感性、
Krippendorff α 与共识集。

### Tier B：重跑 LLM 条件（需要 API）

```powershell
$env:DS_KEY   = "<your-api-key>"
$env:DS_BASE  = "https://dashscope.aliyuncs.com/compatible-mode/v1"
python scripts/t2/t2_batch.py qwen3.8-flash
```

四个模型分别跑一次，每次 15 例 × 3 条件 = 45 次请求。
输出写入 `t2/batch_<model>.jsonl`；脚本会跳过已有记录的案例，可断点续跑。

> 注意：Tier B 会**覆盖** `t2/batch_<model>.jsonl`。若只想校验，请先备份。

---

## 4. 运行顺序（等价于 reproduce.ps1）

| 步骤 | 命令 | 产物 |
|---|---|---|
| 1 | `python scripts/t2/t2_agreement_v2.py` | `t2/agreement_v2.json`，α 与 CI |
| 2 | `python scripts/t2/t2_ablation.py` | 消融表（0.893 / 0.869 / 0.357） |
| 3 | `python scripts/t2/t2_final_analysis.py` | bootstrap、S1、分层、覆盖、归因 |
| 4 | `python scripts/t2/t2_per_case.py` | `t2/per_case_results.md` |
| 5 | `python scripts/t2/t2_regression.py` | R1–R6 回归结果 |
| 6 | `python scripts/t2/t2_oracle_check.py` | 引擎 vs gold 逐条对照 |
| 7 | `python scripts/t2/make_fig_results.py` | `results/fig_results.pdf|png` |
| 8 | `python verify/verify_paper_numbers.py` | 断言式校验 |

可选：从标注原文件重建输入

```powershell
python scripts/t2/t2_to_p2_adapter.py    # cases_final + atoms.jsonl -> t2/p2_cases.jsonl
```

该步不在默认链条内，因为它会**覆盖** `t2/p2_cases.jsonl`。重建结果应与包内一致。

---

## 5. 论文数字与复现命令对照

| 论文中的数字 | 生成脚本 |
|---|---|
| Det-Comp 0.893；LLM-Comp 0.774–0.833；Δ +6.0…+11.9 pp | `t2_ablation.py`、`t2_final_analysis.py` |
| bootstrap CI [+3.6,+22.6] / [0.0,+14.5] / [+4.9,+20.3] / [+3.1,+17.1] | `t2_final_analysis.py` ① |
| McNemar b/c = 10/0, 5/0, 11/1, 9/1；p = .002/.063/.006/.022 | `verify_paper_numbers.py` ⑤（从 batch 现算） |
| 按状态：GOVERNING 27（1.000 vs .815–.889）、NA 48、DEFEATED 5、CONDITIONAL 4 | `t2_final_analysis.py` ③ |
| 消融 0.893 / 0.869 / 0.869 / 0.869 / 0.357 | `t2_ablation.py` |
| S1：28 单元，Δ +17.9/+8.9/+19.6/+14.3 | `t2_final_analysis.py` ② |
| α = 0.7998 [0.684, 0.900]；三人 0.8565 [0.771, 0.930] | `t2_agreement_v2.py` |
| 111 共识 / 15 争议 / 84 评测 / 27 开发 | `t2_agreement_v2.py` |
| 9 笔错误归因（4 相关性 / 3 优先级 / 2 程序相关性） | `t2_final_analysis.py` ⑤ |

---

## 6. 实现要点（与论文 §III 对应）

- **状态判定顺序**：supersession → temporal → scope → condition → mutex 裁决 →
  GOVERNING → 分支后处理（`run_exp0.py`）。
- **理由集**：`NONE / SUPERSESSION / EXCEPTION / AUTHORITY / SPECIFICITY /
  TEMPORAL / SCOPE / CONDITION / FACT_MISSING / CONFLICT / INSUFFICIENT_EVIDENCE`，
  与状态一一对应（`run_exp0.REASONS`）。
- **branch_status** 独立字段；UNKNOWN 且事实可补 → CONDITIONAL，
  已确认不可获得 → UNRESOLVED（`t2_batch.py` 中 M 的后处理与 §III-C 第 5 步一致）。
- **优先级顺序**：层级（NAT > UNI > COL）→ 例外 → 具体性 → 时间。
- **LLM 调用**：DashScope OpenAI 兼容端点；`temperature=0`、
  `max_tokens=4000`、`thinking={"type":"disabled"}`（`run_p2.call_llm`）。
- **输出解析**：去 Markdown 围栏 → 取首个 `{...}` → `json.loads` → 读 `statuses`
  → 状态与理由转大写（`run_p2.parse_statuses`）。

---

## 7. 说明与限制

1. **结构化表示由作者手工构造**（`t2/oracle/*.json`），不是 LLM 抽取。
   每个文件含 `construction_note` 与逐条 `evidence`。
2. `batch_*.jsonl` 是**冻结产物**，日期 2026-10-25。Tier A 完全基于它，
   因此不重跑 API 也能复现全部数字。
3. 评测集 12 例 / 84 单元，开发集 3 例（G01/G08/G14）/ 27 单元。
   开发集只用于诊断，不进入主分析。
4. 评估集不含 UNRESOLVED 单元（5 个全在开发集 G08/G14），
   因此论文不对该状态报告性能。
5. 15 个争议单元被排除在主估计之外；所有一致率都是在
   「A2 与 A3 达成一致」这一条件下测得的。
6. `t2_agreement_v2.py` 与 `t2_per_case.py` 运行时会分别重写
   `t2/agreement_v2.json` 与 `t2/per_case_results.md`。重写后的内容应与包内一致；
   `verify_paper_numbers.py` 会对此做校验。

---

## 8. 环境

- Python 3.10+（开发与验证使用 3.13）
- `openpyxl`（读标注 xlsx）、`matplotlib`（图）、`requests`（仅 `run_exp0` 的可选 LLM 分支）
- 无 GPU，无网络（Tier A）

Windows 上如遇中文路径问题，请确保终端使用 UTF-8：

```powershell
$env:PYTHONIOENCODING = "utf-8"
```
