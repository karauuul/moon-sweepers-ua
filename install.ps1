# Ручне встановлення без exe: компілює installer\Installer.cs у пам'яті засобами самої Windows і запускає його.
# Запуск: двічі клацнути install.cmd. Або з консолі: install.cmd -Action install|restore [-Game "тека гри"]
param([ValidateSet('install', 'restore')][string]$Action, [string]$Game)
$ErrorActionPreference = 'Stop'
$ask = -not $Action
function Finish($code) { if ($ask) { Read-Host 'Натисни Enter, щоб закрити' | Out-Null }; exit $code }
if ($PSVersionTable.PSEdition -eq 'Core') { Write-Host 'Потрібен Windows PowerShell 5.1 (powershell.exe), не PowerShell 7.'; Finish 1 }
try {
    if ($ask) {
        switch (Read-Host '1 - встановити переклад, 2 - повернути оригінал') {
            '1' { $Action = 'install' } '2' { $Action = 'restore' } default { Write-Host 'Нічого не змінено.'; Finish 1 }
        }
    }
    [Environment]::CurrentDirectory = $PSScriptRoot   # шляхи нижче відносні, тож пробіли в назві теки не заважають
    $res = 'uk.json,uk.json', 'code.json,code.json', 'installer\strings.json,strings.json'   # той самий список, що в build.ps1
    foreach ($d in 'PlayerContract', 'Amendment', 'Slides', 'IntroSlides') { $res += "uk\$d.russian.txt,$d.russian" }
    foreach ($f in 'Jost-61128', 'Jost-61136') { $res += "fonts\$f.orig.ttf,$f.orig", "fonts\$f.ua.ttf,$f.ua" }
    $cp = New-Object System.CodeDom.Compiler.CompilerParameters
    $cp.GenerateInMemory = $true
    $cp.ReferencedAssemblies.AddRange([string[]]('System.dll', 'System.Core.dll', 'System.Drawing.dll', 'System.Windows.Forms.dll', 'System.Web.Extensions.dll'))
    $cp.CompilerOptions = '/codepage:65001 /optimize+ ' + (($res | ForEach-Object { "/resource:$_" }) -join ' ')
    $built = (New-Object Microsoft.CSharp.CSharpCodeProvider).CompileAssemblyFromFile($cp, 'installer\Installer.cs')
    if ($built.Errors.HasErrors) { throw ($built.Errors | Out-String) }
    $flags = [Reflection.BindingFlags]'Static,Public,NonPublic'
    $find = $built.CompiledAssembly.GetType('Steam').GetMethod('FindGame', $flags)
    if (-not $Game) { $Game = $find.Invoke($null, @()) }
    if (-not $Game -and $ask) { $Game = (Read-Host 'Гру не знайдено. Встав шлях до теки, де лежить MoonSweepers.exe').Trim('" ') }
    if (-not $Game) { throw 'Гру не знайдено.' }
    Write-Host "Гра: $Game"
    Write-Host 'Зачекай, це може тривати до хвилини...'
    $log = [IO.Path]::GetTempFileName()
    $code = $built.CompiledAssembly.GetType('Program').GetMethod('Main', $flags).Invoke($null, (, [string[]]("/$Action", '/path', $Game, '/log', $log)))
    $msg = [IO.File]::ReadAllText($log).Trim(); Remove-Item $log
    if ($code -and $msg -match 'UnauthorizedAccessException') { $msg = 'Windows не дає змінити файли гри. Закрий це вікно, клацни install.cmd правою кнопкою й вибери «Запуск від імені адміністратора».' }
    if (-not $code) { $msg = ($(if ($Action -eq 'install') { 'Готово. Українська вмикається в налаштуваннях гри (Settings -> Language).' } else { 'Оригінал повернуто.' }) + $msg.Substring(2)) }
    Write-Host $msg
} catch { Write-Host "Помилка: $($_.Exception.Message)"; $code = 1 }
Finish $code
