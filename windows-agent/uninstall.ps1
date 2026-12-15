$key = "HKCU:\Software\Classes\ithelpdesk"
if (Test-Path $key) { Remove-Item $key -Recurse -Force }
$dest = Join-Path $env:LOCALAPPDATA "ITHelpdeskAgent"
if (Test-Path $dest) { Remove-Item $dest -Recurse -Force }
Write-Host "IT Helpdesk 远程桌面辅助程序已卸载。"
