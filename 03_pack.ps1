<#
.SYNOPSIS
  把 noobai-lora-kit 打成可上传的 zip。

.EXAMPLE
  .\03_pack.ps1

.EXAMPLE
  .\03_pack.ps1 -ScriptsOnly -Out kit-small.zip
#>
param(
  [string]$Out = 'noobai-lora-kit.zip',
  [string]$OutDir = '',
  [switch]$ScriptsOnly
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
if ([string]::IsNullOrWhiteSpace($OutDir)) { $OutDir = (Get-Location).Path }
$stage = Join-Path $env:TEMP ('sdxlkit_pack_' + [guid]::NewGuid().ToString('N').Substring(0, 8))

$scriptFiles = @(
  '00_setup.sh', '01_oneclick.sh', '02_check_persist.sh',
  '10_dataset.py', '11_fix_captions.py', '20_train_lora.sh', '30_infer.py', '40_generate.py',
  '50_server.py', '60_baidu_api.py', '90_doctor.py', '91_venv_escape.sh', '93_parallel_download.py', '94_mount_model.sh', '95_comfyui_adapter.sh', '97_fetch_any.sh', '98_status.sh',
  'prompts.example.txt', 'README.md', 'notebook_cells.md', 'UPLOAD.md',
  '零基础一键.ipynb', '零基础指南.md'
)
$extraDirs = @('dsh-sdxl-kit', 'tools')
$allowedExt = @('.js', '.mjs', '.json', '.yml', '.md', '.svg', '.py')

Write-Host "源目录: $root"
New-Item -ItemType Directory -Path $stage -Force | Out-Null

$count = 0
foreach ($f in $scriptFiles) {
  $src = Join-Path $root $f
  if (Test-Path $src) {
    Copy-Item $src (Join-Path $stage $f) -Force
    $count = $count + 1
  } else {
    Write-Host "  跳过（不存在）: $f" -ForegroundColor DarkYellow
  }
}

if (-not $ScriptsOnly) {
  foreach ($d in $extraDirs) {
    $src = Join-Path $root $d
    if (-not (Test-Path $src)) { continue }
    $dst = Join-Path $stage $d
    New-Item -ItemType Directory -Path $dst -Force | Out-Null
    $files = Get-ChildItem $src -Recurse -File | Where-Object {
      $_.FullName -notmatch '\\(node_modules|__pycache__|\.git)\\' -and ($allowedExt -contains $_.Extension)
    }
    foreach ($file in $files) {
      $rel = $file.FullName.Substring($src.Length).TrimStart('\')
      $target = Join-Path $dst $rel
      New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
      Copy-Item $file.FullName $target -Force
      $count = $count + 1
    }
  }
}

$guide = @(
  '解压后做什么',
  '============',
  '',
  '1) 去 CRLF（Windows 上传的 .sh 必须做）',
  "   sed -i 's/\r`$//' *.sh *.py",
  '',
  '2) 一键装环境（平台官方 external-libraries 方案）',
  '   bash 01_oneclick.sh',
  '',
  '3) 验证持久化（第一次打基线 -> 重启 kernel -> 再跑一次）',
  '   bash 02_check_persist.sh',
  '',
  '4) 数据 -> 训练 -> 出图',
  '   python 10_dataset.py --src ./raw --dst ./dataset --name mystyle --trigger mystyle --dry-run',
  '   bash 20_train_lora.sh noob mystyle',
  '   python 40_generate.py --prompts prompts.txt --seeds 1-4 --unlock --rating explicit --grid --outdir out',
  '',
  '5) 起常驻 API（给 DSH 插件「云端」页签用）',
  '   python 50_server.py --lora-dir output --port 7860 --token TOKEN',
  '',
  '详细说明见 README.md 与 UPLOAD.md。'
)
$guide -join "`r`n" | Set-Content -Path (Join-Path $stage '解压后看这里.txt') -Encoding utf8

$outPath = Join-Path $OutDir $Out
if (Test-Path $outPath) { Remove-Item $outPath -Force }
Compress-Archive -Path (Join-Path $stage '*') -DestinationPath $outPath -CompressionLevel Optimal
Remove-Item $stage -Recurse -Force

$item = Get-Item $outPath
$hash = (Get-FileHash $outPath -Algorithm SHA256).Hash

Write-Host ""
Write-Host "打包完成" -ForegroundColor Green
Write-Host ("  文件   " + $item.FullName)
Write-Host ("  大小   " + [math]::Round($item.Length / 1KB, 1) + " KB")
Write-Host ("  条目   " + $count + " 个源文件")
Write-Host ("  SHA256 " + $hash)

$hashFile = $outPath + '.sha256'
($hash + '  ' + $item.Name) | Set-Content -Path $hashFile -Encoding ascii
Write-Host ("  校验   " + $hashFile)
Write-Host ""
Write-Host "下一步（选一种）:" -ForegroundColor Cyan
Write-Host ("  1. AI Studio 项目页 -> 文件面板 -> 上传 " + $item.Name + " -> 解压")
Write-Host ("  2. Notebook: !unzip -o ~/" + $item.Name + " -d /home/aistudio/sd")
Write-Host "  3. 传公网: wget -O kit.zip <URL> && unzip -o kit.zip -d /home/aistudio/sd"
