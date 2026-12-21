# Збирає dist\MoonSweepersUA.exe і dist\SHA256.txt. Потрібна лише Windows 10/11.
$ErrorActionPreference = 'Stop'
$r = $PSScriptRoot; $out = "$r\dist"; New-Item -ItemType Directory -Force $out | Out-Null
$res = @("$r\uk.json,uk.json", "$r\code.json,code.json", "$r\installer\strings.json,strings.json")
foreach ($d in 'PlayerContract.russian','Amendment.russian','Slides.russian','IntroSlides.russian') { $res += "$r\uk\$d.txt,$d" }
foreach ($f in 'Jost-61128','Jost-61136') { $res += "$r\fonts\$f.orig.ttf,$f.orig"; $res += "$r\fonts\$f.ua.ttf,$f.ua" }
$csc = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
& $csc /nologo /codepage:65001 /optimize+ /target:winexe /platform:x64 "/out:$out\MoonSweepersUA.exe" "/win32icon:$r\installer\icon.ico" "/win32manifest:$r\installer\app.manifest" `
  /r:System.Web.Extensions.dll /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:System.Core.dll ($res | ForEach-Object { "/resource:$_" }) "$r\installer\Installer.cs"
if ($LASTEXITCODE) { throw 'csc' }
$h = (Get-FileHash "$out\MoonSweepersUA.exe").Hash.ToLower()
"$h  MoonSweepersUA.exe" | Set-Content "$out\SHA256.txt"
"$h  $((Get-Item "$out\MoonSweepersUA.exe").Length) B"
