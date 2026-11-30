# 复现脚本：按论文分析顺序执行，最后做断言式校验。
# 用法： .\reproduce.ps1
$ErrorActionPreference = "Stop"
$env:PYTHONIOENCODING = "utf-8"
Set-Location $PSScriptRoot

$steps = @(
  @{ name = "1/8 信度分析 (alpha + 共识集)"; py = "scripts/t2/t2_agreement_v2.py" },
  @{ name = "2/8 消融";                    py = "scripts/t2/t2_ablation.py" },
  @{ name = "3/8 主分析 (bootstrap/S1/分层)"; py = "scripts/t2/t2_final_analysis.py" },
  @{ name = "4/8 逐案例表";                py = "scripts/t2/t2_per_case.py" },
  @{ name = "5/8 回归测试 R1-R6";           py = "scripts/t2/t2_regression.py" },
  @{ name = "6/8 引擎自检";                 py = "scripts/t2/t2_oracle_check.py" },
  @{ name = "7/8 生成结果图";               py = "scripts/t2/make_fig_results.py" }
)

foreach ($s in $steps) {
  Write-Host ""
  Write-Host ("=" * 70) -ForegroundColor Cyan
  Write-Host $s.name -ForegroundColor Cyan
  Write-Host ("=" * 70) -ForegroundColor Cyan
  python $s.py
  if ($LASTEXITCODE -ne 0) { throw "步骤失败：$($s.py)" }
}

Write-Host ""
Write-Host ("=" * 70) -ForegroundColor Green
Write-Host "8/8 论文数字校验" -ForegroundColor Green
Write-Host ("=" * 70) -ForegroundColor Green
python verify/verify_paper_numbers.py
if ($LASTEXITCODE -ne 0) { throw "校验未通过" }

Write-Host ""
Write-Host "全部完成。图与日志见 results/。" -ForegroundColor Green
