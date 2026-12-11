<#
  Windows install of socrtl / SoC Builder, with VHDL (GHDL) enabled.

  On Windows the pyghdl wheel ships libghdl together with its own GNAT runtime (libgnat-*.dll), so VHDL works without
  any system package - unlike old Linux hosts (glibc 2.28) where the wheels do not load.

    powershell -ExecutionPolicy Bypass -File install_windows.ps1                  # venv in %USERPROFILE%\hdlbox-venv
    powershell -ExecutionPolicy Bypass -File install_windows.ps1 -Venv D:\hb-venv -Demo C:\hdlbox-demo
    ... -PyghdlWheel C:\wheels\pyghdl-....whl      # offline / your own wheel
    ... -SkipVhdl                                  # SystemVerilog only

  The venv is created on a LOCAL disk (fast); HDL_BOX itself may stay on the network share (installed in editable mode).
  -Demo copies the showcase SoC to a local folder and compiles it. A 'SoC Builder' icon is put on the desktop and in the
  Start menu (-NoShortcuts to skip): it opens the app window with no project (File > Open Project); drop a project.yaml on it to open one.
  Uninstall: delete the venv folder, %LOCALAPPDATA%\SoCBuilder and the two 'SoC Builder' shortcuts.
#>
param(
    [string]$Venv = "$env:USERPROFILE\hdlbox-venv",
    [string]$Python = "",
    [string]$PyghdlWheel = "",
    [string]$Demo = "",
    [switch]$SkipVhdl,
    [switch]$NoShortcuts
)
$ErrorActionPreference = "Continue"   # native tools write warnings to stderr: exit codes are checked instead
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

function Step($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }

# ---------------------------------------------------------------------------------------------- python >= 3.12
$PyExe = $Python; $PyArgs = @()
if (-not $Python) {
    foreach ($v in "3.13", "3.12") {
        if (Get-Command py -ErrorAction SilentlyContinue) {
            & py "-$v" -c "import sys" 2>$null | Out-Null
            if ($LASTEXITCODE -eq 0) { $Python = "py -$v"; $PyExe = "py"; $PyArgs = @("-$v"); break }
        }
    }
}
if (-not $Python) {   # no launcher: a python / python3 on PATH that is new enough
    foreach ($c in "python", "python3") {
        $cmd = Get-Command $c -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source -notmatch "WindowsApps") {
            & $cmd.Source -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" 2>$null
            if ($LASTEXITCODE -eq 0) { $Python = $cmd.Source; $PyExe = $cmd.Source; break }
        }
    }
}
if (-not $Python) {   # Pythons installed by uv (uv python install 3.12): not on PATH, no launcher entry
    $uvDirs = @("$env:APPDATA\uv\python", "$env:LOCALAPPDATA\uv\python") | Where-Object { Test-Path $_ }
    $cands = foreach ($d in $uvDirs) { Get-ChildItem $d -Directory -Filter "cpython-3.1*" -ErrorAction SilentlyContinue }
    foreach ($c in ($cands | Sort-Object Name -Descending)) {
        $exe = Join-Path $c.FullName "python.exe"
        if (Test-Path $exe) {
            & $exe -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" 2>$null
            if ($LASTEXITCODE -eq 0) { $Python = $exe; $PyExe = $exe; break }
        }
    }
}
if (-not $Python) {
    Write-Host "Python 3.12 or 3.13 was not found (looked at: the 'py' launcher, python on PATH, Pythons installed by uv)." -ForegroundColor Red
    Write-Host "The 'python' / 'py' in ...\WindowsApps are only Microsoft Store shortcuts, not an installed Python."
    Write-Host "Install one for your user (no admin needed):  winget install -e --id Python.Python.3.12 --scope user"
    Write-Host "  (or from python.org, or: uv python install 3.12), then run this script again - or pass -Python C:\path\python.exe"
    exit 1
}
Step "Python: $Python"

# ---------------------------------------------------------------------------------------------- venv + socrtl
if (-not (Test-Path "$Venv\Scripts\python.exe")) {
    Step "creating the venv $Venv"
    & $PyExe @PyArgs -m venv $Venv
    if ($LASTEXITCODE -ne 0) { throw "venv creation failed" }
}
$Py = "$Venv\Scripts\python.exe"
& $Py -m pip install --quiet --upgrade pip
Step "installing socrtl from $Root (editable: edits to HDL_BOX are picked up)"
& $Py -m pip install --quiet -e "$Root[dev,api,vhdl,equiv]"
if ($LASTEXITCODE -ne 0) { throw "pip install of socrtl failed" }

# ---------------------------------------------------------------------------------------------- VHDL (pyghdl)
if ($SkipVhdl) {
    Step "VHDL skipped (-SkipVhdl)"
} else {
    $tag = & $Py -c "import sys; print(f'cp{sys.version_info[0]}{sys.version_info[1]}')"
    $wheels = @()
    if ($PyghdlWheel) { $wheels += $PyghdlWheel }
    $wheels += "https://github.com/ghdl/ghdl/releases/download/v6.1.0/pyghdl-6.1.0-$tag-$tag-win_amd64.whl"
    $ok = $false
    foreach ($w in $wheels) {
        Step "VHDL: trying $w"
        & $Py -m pip install --quiet --force-reinstall --no-deps $w 2>$null
        if ($LASTEXITCODE -ne 0) { Write-Host "    not installable here (no wheel for $tag, or no internet access)"; continue }
        $out = & $Py -c "from socrtl.frontends.ghdl.adapter import _import, GhdlFrontend; _import(); print('libghdl', GhdlFrontend().version())" 2>&1
        if ("$out" -match "^libghdl") { Write-Host "    VHDL enabled: $out" -ForegroundColor Green; $ok = $true; break }
        Write-Host "    installed but does not load: $out"
    }
    if (-not $ok) {
        Write-Host "VHDL is NOT enabled (SystemVerilog is). Download a pyghdl wheel for $tag / win_amd64 from the GHDL releases page and re-run with -PyghdlWheel <file>." -ForegroundColor Yellow
    }
}

# ---------------------------------------------------------------------------------------------- check
Step "socbuilder doctor"
& "$Venv\Scripts\socbuilder.exe" doctor

# ---------------------------------------------------------------------------------------------- demo (optional)
$Exe = "$Venv\Scripts\socbuilder.exe"
if ($Demo) {
    $src = Join-Path $Root "socrtl\tests\regression_designs\showcase_soc"
    $dst = Join-Path $Demo "showcase_soc"
    if (Test-Path $dst) { Step "demo: $dst already exists, keeping it" }
    else {
        Step "demo: copying the showcase SoC and the demo IP catalog to $Demo"
        New-Item -ItemType Directory -Force $Demo | Out-Null
        Copy-Item -Recurse $src $dst
        New-Item -ItemType Directory -Force (Join-Path $Demo "ip_catalog") | Out-Null
        foreach ($ip in "uart", "timer") {       # the real demo IPs (ip_catalog\bad holds broken manifests for the tests)
            Copy-Item -Recurse (Join-Path $Root "socrtl\tests\ip_catalog\$ip") (Join-Path $Demo "ip_catalog\$ip")
        }
        Add-Content -Path "$dst\project.yaml" -Value "`nip:`n  catalogs:`n    - ../ip_catalog`n"   # IP > Add IP finds the demo IPs
    }
    Step "demo: compiling (the database goes to the per-user app folder, not next to the RTL)"
    $code = "from pathlib import Path; from socrtl.apps.desktop import compile_into, project_dir, remember; " +
            "p = Path(r'$dst\project.yaml'); compile_into(p, project_dir(p) / 'design.db'); remember(p)"
    & $Py -c $code
}

# ---------------------------------------------------------------------------------------------- shortcuts
if (-not $NoShortcuts) {
    Step "shortcuts: 'SoC Builder' on the desktop and in the Start menu"
    $shell = New-Object -ComObject WScript.Shell
    # the SoC Builder logo, copied locally so the icon shows even when the share is not reachable
    $icon = "$env:SystemRoot\System32\imageres.dll,150"
    $icoSrc = Join-Path $Root "socrtl\assets\socbuilder.ico"
    if (Test-Path $icoSrc) {
        $icoDir = Join-Path $env:LOCALAPPDATA "SoCBuilder"
        New-Item -ItemType Directory -Force $icoDir | Out-Null
        Copy-Item -Force $icoSrc (Join-Path $icoDir "socbuilder.ico")
        $icon = (Join-Path $icoDir "socbuilder.ico") + ",0"
    }
    $places = @([Environment]::GetFolderPath("Desktop"), (Join-Path ([Environment]::GetFolderPath("Programs")) "SoC Builder"))
    foreach ($dir in $places) {
        New-Item -ItemType Directory -Force $dir | Out-Null
        $lnk = $shell.CreateShortcut((Join-Path $dir "SoC Builder.lnk"))
        $lnk.TargetPath = $Exe
        $lnk.Arguments = "app"                   # no project (File > Open Project); drop a project.yaml on the icon to open one
        $lnk.WorkingDirectory = $env:USERPROFILE
        $lnk.WindowStyle = 7                     # the console (server log) starts minimised; the app window is the GUI
        $lnk.IconLocation = $icon
        $lnk.Description = "SoC Builder (drop a project.yaml on this icon to open it)"
        $lnk.Save()
    }
}

Write-Host ""
Write-Host "Done." -ForegroundColor Green
if (-not $NoShortcuts) { Write-Host "  Double-click 'SoC Builder' on the desktop (or Start menu): it opens in its own window; File > Open Project lists the demo and recent projects." }
Write-Host "  Your own design: in the app, File > Open Project... (a project.yaml) or File > New Project from Filelist... (a .f + top)"
Write-Host "  Command line: $Exe (help: $Exe --help)"
