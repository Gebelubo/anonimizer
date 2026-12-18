# Anonymizer installer for Windows.
# Installs into %LOCALAPPDATA%\Anonimizador (no administrator needed)
# and creates shortcuts on the Desktop and in the Start menu.

$ErrorActionPreference = "Continue"   # external commands (pip) write warnings to stderr
$ProgressPreference = "SilentlyContinue"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Host.UI.RawUI.WindowTitle = "Instalando o Anonimizador"

$Src  = Join-Path (Split-Path -Parent $PSScriptRoot) "app"
$Dest = Join-Path $env:LOCALAPPDATA "Anonimizador"

function Step($n, $msg) { Write-Host ""; Write-Host "  [$n/5] $msg" -ForegroundColor Cyan }
function Fail($msg) {
    Write-Host ""; Write-Host "  Não foi possível concluir a instalação." -ForegroundColor Red
    Write-Host "  $msg" -ForegroundColor Red
    Write-Host ""; Read-Host "  Pressione Enter para fechar"; exit 1
}

function Test-Python($exe) {
    try {
        & $exe -c "import sys, venv, ensurepip; sys.exit(0 if (3,11) <= sys.version_info[:2] < (3,15) else 1)" 2>$null
        return ($LASTEXITCODE -eq 0)
    } catch { return $false }
}

function Find-Python {
    foreach ($name in "python", "python3") {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($cmd -and $cmd.Source -notlike "*\WindowsApps\*" -and (Test-Python $cmd.Source)) {
            return $cmd.Source
        }
    }
    $hasPy = Get-Command py -ErrorAction SilentlyContinue
    foreach ($v in "3.12", "3.13", "3.11") {
        if (-not $hasPy) { break }
        try {
            $exe = & py "-$v" -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $exe) { return $exe.Trim() }
        } catch {}
    }
    foreach ($v in "312", "313", "311") {
        $p = Join-Path $env:LOCALAPPDATA "Programs\Python\Python$v\python.exe"
        if (Test-Path $p) { return $p }
        $p = Join-Path $env:ProgramFiles "Python$v\python.exe"
        if (Test-Path $p) { return $p }
    }
    return $null
}

Clear-Host
Write-Host ""
Write-Host "  Anonimizador — instalação" -ForegroundColor White
Write-Host "  Isso leva alguns minutos e só precisa ser feito uma vez." -ForegroundColor Gray

try {
    # 1. Python ------------------------------------------------------------
    Step 1 "Verificando o Python"
    $py = Find-Python
    if (-not $py) {
        Write-Host "      Python não encontrado. Instalando o Python 3.12…"
        $winget = Get-Command winget -ErrorAction SilentlyContinue
        if ($winget) {
            & winget install --id Python.Python.3.12 -e --scope user --silent `
                --accept-package-agreements --accept-source-agreements | Out-Null
        }
        $py = Find-Python
        if (-not $py) {
            $arch = if ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") { "arm64" } else { "amd64" }
            $url = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-$arch.exe"
            $tmp = Join-Path $env:TEMP "python-installer.exe"
            Invoke-WebRequest $url -OutFile $tmp -UseBasicParsing -ErrorAction Stop
            Start-Process $tmp -ArgumentList "/quiet InstallAllUsers=0 PrependPath=0 Include_launcher=1 Include_test=0" -Wait
            $py = Find-Python
        }
        if (-not $py) { Fail "Instale o Python 3.12 em python.org e rode este instalador de novo." }
    }
    Write-Host "      Usando $py" -ForegroundColor Gray

    # 2. Files ------------------------------------------------------------
    Step 2 "Copiando os arquivos do programa"
    New-Item -ItemType Directory -Force -Path $Dest -ErrorAction Stop | Out-Null
    # remove files of older versions, keep only the Python environment (.venv)
    Get-ChildItem -Path $Dest -Force | Where-Object { $_.Name -ne ".venv" } | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Copy-Item -Path (Join-Path $Src "*") -Destination $Dest -Recurse -Force -ErrorAction Stop

    # 3. Dependencies --------------------------------------------------
    Step 3 "Instalando os componentes (pode demorar alguns minutos)"
    $venvPy = Join-Path $Dest ".venv\Scripts\python.exe"
    $venvOk = (Test-Path $venvPy) -and (Test-Path (Join-Path $Dest ".venv\pyvenv.cfg"))
    if ($venvOk) { & $venvPy -m pip --version *> $null; $venvOk = ($LASTEXITCODE -eq 0) }
    if (-not $venvOk) {
        Remove-Item (Join-Path $Dest ".venv") -Recurse -Force -ErrorAction SilentlyContinue
        & $py -m venv (Join-Path $Dest ".venv")
    }
    if (-not (Test-Path $venvPy)) { Fail "Não foi possível criar o ambiente do programa." }
    & $venvPy -m pip install --upgrade pip --quiet --disable-pip-version-check
    & $venvPy -m pip install -r (Join-Path $Dest "requirements.txt") --quiet --disable-pip-version-check
    if ($LASTEXITCODE -ne 0) { Fail "Falha ao instalar os componentes. Verifique a internet e tente de novo." }

    # 4. Portuguese model ------------------------------------------------
    Step 4 "Baixando o modelo de português (cerca de 550 MB, só desta vez)"
    & $venvPy -c "import spacy.util, sys; sys.exit(0 if spacy.util.is_package('pt_core_news_lg') else 1)" 2>$null
    if ($LASTEXITCODE -ne 0) {
        & $venvPy -m spacy download pt_core_news_lg
        if ($LASTEXITCODE -ne 0) { Fail "Falha ao baixar o modelo. Verifique a internet e tente de novo." }
    }

    # 5. Shortcuts ---------------------------------------------------------
    Step 5 "Criando os atalhos"
    $pyw  = Join-Path $Dest ".venv\Scripts\pythonw.exe"
    $icon = Join-Path $Dest "icons\anonymizer.ico"
    $shell = New-Object -ComObject WScript.Shell -ErrorAction Stop

    $uninstall = Join-Path $Dest "Desinstalar.ps1"
    @'
$d = Join-Path $env:LOCALAPPDATA "Anonimizador"
Remove-Item (Join-Path ([Environment]::GetFolderPath("Desktop")) "Anonimizador.lnk") -ErrorAction SilentlyContinue
Remove-Item (Join-Path ([Environment]::GetFolderPath("Programs")) "Anonimizador") -Recurse -ErrorAction SilentlyContinue
Start-Process cmd -ArgumentList "/c timeout /t 2 >nul & rmdir /s /q `"$d`"" -WindowStyle Hidden
'@ | Set-Content -Path $uninstall -Encoding UTF8

    $menu = Join-Path ([Environment]::GetFolderPath("Programs")) "Anonimizador"
    New-Item -ItemType Directory -Force -Path $menu | Out-Null
    $targets = @(
        (Join-Path ([Environment]::GetFolderPath("Desktop")) "Anonimizador.lnk"),
        (Join-Path $menu "Anonimizador.lnk")
    )
    foreach ($lnkPath in $targets) {
        $s = $shell.CreateShortcut($lnkPath)
        $s.TargetPath = $pyw
        $s.Arguments = "`"$(Join-Path $Dest 'app.py')`""
        $s.WorkingDirectory = $Dest
        $s.IconLocation = "$icon,0"
        $s.Description = "Remove dados pessoais de textos, sem internet"
        $s.Save()
    }
    $s = $shell.CreateShortcut((Join-Path $menu "Desinstalar o Anonimizador.lnk"))
    $s.TargetPath = "powershell.exe"
    $s.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$uninstall`""
    $s.IconLocation = "$icon,0"
    $s.Save()
}
catch {
    Fail $_.Exception.Message
}

Write-Host ""
Write-Host "  Pronto! O ícone do Anonimizador está na sua Área de Trabalho." -ForegroundColor Green
Write-Host "  Abrindo o programa…" -ForegroundColor Gray
Start-Process -FilePath $pyw -ArgumentList "`"$(Join-Path $Dest 'app.py')`"" -WorkingDirectory $Dest
Start-Sleep -Seconds 4
