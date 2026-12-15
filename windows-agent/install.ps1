$ErrorActionPreference = "Stop"
$source = Join-Path $PSScriptRoot "Program.cs"
$dest = Join-Path $env:LOCALAPPDATA "ITHelpdeskAgent"
New-Item -ItemType Directory -Force -Path $dest | Out-Null
$framework = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319"
if (-not (Test-Path (Join-Path $framework "csc.exe"))) { $framework = Join-Path $env:WINDIR "Microsoft.NET\Framework\v4.0.30319" }
$csc = Join-Path $framework "csc.exe"
if (-not (Test-Path $csc)) { throw ".NET Framework 4.x 编译器不存在，请安装 .NET Framework 4.8。" }
$out = Join-Path $dest "ITHelpdeskAgent.exe"
& $csc /nologo /target:winexe /out:$out /reference:System.dll /reference:System.Core.dll /reference:System.Web.Extensions.dll /reference:System.Windows.Forms.dll $source
if ($LASTEXITCODE -ne 0) { throw "辅助程序编译失败，退出码：$LASTEXITCODE" }
$key = "HKCU:\Software\Classes\ithelpdesk"
New-Item -Path $key -Force | Out-Null
Set-ItemProperty -Path $key -Name "(default)" -Value "URL:IT Helpdesk Remote Assistance"
New-ItemProperty -Path $key -Name "URL Protocol" -Value "" -PropertyType String -Force | Out-Null
$command = Join-Path $key "shell\open\command"
New-Item -Path $command -Force | Out-Null
Set-ItemProperty -Path $command -Name "(default)" -Value ('"' + $out + '" "%1"')
Write-Host "IT Helpdesk 远程桌面辅助程序安装完成。"
