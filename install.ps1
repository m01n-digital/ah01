# Installs ah01 from this checkout as an isolated command line tool on Windows.
# Works in Windows PowerShell 5.1 (powershell.exe) and in PowerShell 7 (pwsh.exe).
#
#   .\install.ps1              install with uv tool, else pipx, else a private venv
#   .\install.ps1 -Editable    editable install (changes in this checkout take effect at once)
#   .\install.ps1 -Force       install although a different command called ah01 already exists, or
#                              although the launcher of an earlier installation was changed
#   .\install.ps1 -Help        show these options
#
# If Windows does not allow scripts:
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
#
# The venv fallback uses $env:AH01_VENV (default %LOCALAPPDATA%\ah01\venv) and copies the launcher
# ah01.exe into $env:AH01_BIN (default %USERPROFILE%\.local\bin), the way uv does it on Windows.
# Afterwards: ah01 --init   and   ah01 --doctor
#
# This file is plain ASCII: Windows PowerShell 5.1 reads a script without a BOM in the ANSI code page.
param([switch]$Editable, [switch]$Force, [switch]$Help)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
# Exit codes of native programs are checked here, also where a PowerShell 7 profile turned this on.
$PSNativeCommandUseErrorActionPreference = $false

function Write-Problem([string[]]$Lines) {
    foreach ($line in $Lines) { [Console]::Error.WriteLine($line) }
}

if ($args.Count -gt 0) {
    Write-Problem "install.ps1: unknown option $($args[0]) (known: -Editable, -Force, -Help)"
    exit 2
}
if ($Help) {
    Write-Output 'Usage: .\install.ps1 [-Editable] [-Force]'
    Write-Output '  -Editable  editable install: changes in this checkout take effect at once'
    Write-Output '  -Force     install although a different ah01 exists or its launcher was changed'
    Write-Output 'Uses uv, else pipx, else a private venv (AH01_VENV, launcher copied into AH01_BIN).'
    exit 0
}
if ($env:OS -ne 'Windows_NT') {
    Write-Problem 'install.ps1: this script is for Windows. Use ./install.sh here.'
    exit 1
}

$IsWindowsPlatform = [Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT
$here = $PSScriptRoot
$userHome = $env:USERPROFILE
if (-not $userHome) { $userHome = $HOME }

# The first value that is set, as an absolute path.
function Select-Folder([string[]]$Values) {
    foreach ($value in $Values) {
        if ($value) { return $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($value) }
    }
}

# <base>\<parts>, or nothing if the base is not set.
function Join-Folder([string]$Base, [string[]]$Parts) {
    if (-not $Base) { return '' }
    foreach ($part in $Parts) { $Base = [IO.Path]::Combine($Base, $part) }
    return $Base
}

# The folders on PATH. Relative entries such as "." are left out: what they mean depends on the
# current directory.
function Get-PathFolder {
    foreach ($entry in ([string]$env:PATH).Split([IO.Path]::PathSeparator)) {
        $folder = [Environment]::ExpandEnvironmentVariables($entry.Trim().Trim('"'))
        if ($folder -match '^([A-Za-z]:[\\/]|\\\\)' -or
            (-not $IsWindowsPlatform -and $folder.StartsWith('/'))) { $folder }
    }
}

# What Windows or PowerShell can start under the bare name of a command.
$extensions = @(@(([string]$env:PATHEXT).Split(';')) + @('.COM', '.EXE', '.BAT', '.CMD') |
    Where-Object { $_ -match '^\.\w+$' } | ForEach-Object { $_.ToLowerInvariant() } | Select-Object -Unique)

# Every file <folder>\<name><extension>, in the order of the folders. Links count even if they dangle.
function Find-Program([string]$Name, [string[]]$Folders, [string[]]$Extensions) {
    foreach ($folder in $Folders) {
        foreach ($extension in $Extensions) {
            try { $path = [IO.Path]::Combine($folder, $Name + $extension) } catch { continue }
            $item = Get-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
            if (($null -ne $item) -and (-not $item.PSIsContainer)) { $path }
        }
    }
}

# The first line that uv, pipx or Python prints, or nothing if it fails. They are made to write
# UTF-8, otherwise Windows PowerShell 5.1 garbles a path such as C:\Users\J<o-umlaut>rg.
function Read-Tool([string]$Program, [string[]]$Arguments) {
    # With "Stop", Windows PowerShell 5.1 turns redirected stderr output into an exception.
    $ErrorActionPreference = 'Continue'
    $encoding = $null
    $utf8 = $env:PYTHONUTF8
    try {
        try {
            $encoding = [Console]::OutputEncoding
            [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
        } catch { $encoding = $null }  # no console
        $env:PYTHONUTF8 = '1'
        $lines = @(& $Program @Arguments 2>$null)
        if (($LASTEXITCODE -eq 0) -and ($lines.Count -gt 0)) { return ([string]$lines[0]).Trim() }
    } catch {
        return ''
    } finally {
        $env:PYTHONUTF8 = $utf8
        if ($null -ne $encoding) { try { [Console]::OutputEncoding = $encoding } catch { $encoding = $null } }
    }
    return ''
}

# Runs uv, pipx or Python and passes the output on. $LASTEXITCODE tells whether it worked. Without
# "Continue", `.\install.ps1 2>&1` in Windows PowerShell 5.1 would stop at the first line on stderr,
# in the middle of an installation.
function Invoke-Tool([string]$Program, [string[]]$Arguments) {
    $ErrorActionPreference = 'Continue'
    $global:LASTEXITCODE = 1  # stays if the program cannot be started at all
    try { & $Program @Arguments } catch { Write-Problem "install.ps1: $Program could not be started: $_" }
}

# The real file behind a path, with every symbolic link followed. Nothing for a folder and for a
# dangling or looping link.
function Resolve-File([string]$Path) {
    for ($hops = 0; $hops -le 40; $hops++) {
        $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
        if ($null -eq $item) { return $null }
        if ($item.LinkType -ne 'SymbolicLink') {
            if ($item.PSIsContainer) { return $null }
            return $item.FullName
        }
        $link = ([string]@($item.Target)[0]) -replace '^\\[\\?]\?\\', ''
        if (-not $link) { return $null }
        $Path = [IO.Path]::GetFullPath([IO.Path]::Combine([IO.Path]::GetDirectoryName($item.FullName), $link))
    }
    return $null
}

# SHA-256 of a file the way RECORD states it: URL-safe base64 without padding. Nothing if unreadable.
function Get-RecordHash([string]$Path) {
    try {
        $sha = [Security.Cryptography.SHA256]::Create()
        try { $digest = $sha.ComputeHash([IO.File]::ReadAllBytes($Path)) } finally { $sha.Dispose() }
        return [Convert]::ToBase64String($digest).TrimEnd('=').Replace('+', '-').Replace('/', '_')
    } catch {
        return ''
    }
}

# Compares a launcher file with the Python environment that should have written it:
#   ours     the environment holds this package, and the file has the SHA-256 from its RECORD
#   changed  the environment holds this package, but the file is another one or cannot be verified
#   foreign  the environment is missing or does not hold this package
function Compare-Launcher([string]$File, [string]$Environment) {
    if (-not $Environment) { return 'foreign' }
    if (-not (Test-Path -LiteralPath (Join-Folder $Environment 'pyvenv.cfg') -PathType Leaf)) { return 'foreign' }
    $result = 'foreign'
    $packages = Join-Folder $Environment 'Lib', 'site-packages'
    foreach ($info in @(Get-ChildItem -LiteralPath $packages -Filter 'ah01-*.dist-info' -ErrorAction SilentlyContinue)) {
        try {
            $metadata = [IO.File]::ReadAllLines((Join-Folder $info.FullName 'METADATA'))
            $scripts = [IO.File]::ReadAllLines((Join-Folder $info.FullName 'entry_points.txt'))
        } catch { continue }
        if (-not ($metadata -cmatch '^Name: ah01\s*$')) { continue }
        if (-not ($scripts -cmatch '^ah01\s*=\s*ah01\.cli:main\s*$')) { continue }
        # From here on the environment is one of this package. Whether the launcher is still the file
        # that installation wrote is a separate question.
        $result = 'changed'
        try { $record = [IO.File]::ReadAllLines((Join-Folder $info.FullName 'RECORD')) } catch { continue }
        $actual = Get-RecordHash $File
        foreach ($line in $record) {
            # ../../Scripts/ah01.exe seen from Lib\site-packages. Base64 is case-sensitive, so is -ceq.
            if ($line -match '^(?:\.\.[\\/])+Scripts[\\/]ah01\.exe,sha256=([A-Za-z0-9_-]{43}),\d*\s*$') {
                if ($actual -and ($Matches[1] -ceq $actual)) { return 'ours' }
                break
            }
        }
    }
    return $result
}

# Where a path belongs: origin "ours", "changed" or "foreign" as above, and the real file behind it.
# "Ours" needs a launcher ah01.exe whose content has the SHA-256 that an installer wrote into the RECORD
# of this package. It is either Scripts\ah01.exe inside its environment or, because uv, pipx and the venv
# fallback copy the launcher on Windows, a copy of it: then the environments these three use are compared.
# Only files are read. The command is never run, and what it prints proves nothing.
function Get-Origin([string]$Path) {
    $found = @{ Origin = 'foreign'; File = $Path }
    $file = Resolve-File $Path
    if (-not $file) { return $found }
    $found.File = $file
    if ([IO.Path]::GetFileName($file) -ne 'ah01.exe') { return $found }
    $folder = [IO.Path]::GetDirectoryName($file)
    if ([IO.Path]::GetFileName($folder) -eq 'Scripts') {
        $found.Origin = Compare-Launcher $file ([IO.Path]::GetDirectoryName($folder))
        if ($found.Origin -ne 'foreign') { return $found }
    }
    foreach ($place in $places) {
        $origin = Compare-Launcher $file $place.Environment
        if ($origin -eq 'ours') {
            $found.Origin = 'ours'
            return $found
        }
        # Another file than the one installed from there. That says something only about the place
        # where that installation puts its copy. Anywhere else it is just a foreign program.
        if (($origin -eq 'changed') -and ($folder -eq $place.Bin)) { $found.Origin = 'changed' }
    }
    return $found
}

# Where uv, pipx and the venv fallback keep the environment of ah01 and put its command. The places of
# all three count, whichever installs now: the earlier installation may have used another one.
$pathFolders = @(Get-PathFolder)
$uv = Find-Program 'uv' $pathFolders $extensions | Select-Object -First 1
$pipx = Find-Program 'pipx' $pathFolders $extensions | Select-Object -First 1
$defaultBin = Join-Folder $userHome '.local', 'bin'

$uvTools = ''
$uvBin = ''
if ($uv) {
    $uvTools = Read-Tool $uv 'tool', 'dir'
    $uvBin = Read-Tool $uv 'tool', 'dir', '--bin'
}
$uvTools = Select-Folder $uvTools, $env:UV_TOOL_DIR, (Join-Folder $env:XDG_DATA_HOME 'uv', 'tools'),
    (Join-Folder $env:APPDATA 'uv', 'tools'), (Join-Folder $userHome 'AppData', 'Roaming', 'uv', 'tools')
$uvBin = Select-Folder $uvBin, $env:UV_TOOL_BIN_DIR, $env:XDG_BIN_HOME, $defaultBin

$pipxVenvs = ''
$pipxBin = ''
if ($pipx -and -not $uv) {
    $pipxVenvs = Read-Tool $pipx 'environment', '--value', 'PIPX_LOCAL_VENVS'
    $pipxBin = Read-Tool $pipx 'environment', '--value', 'PIPX_BIN_DIR'
}
$pipxBin = Select-Folder $pipxBin, $env:PIPX_BIN_DIR, $defaultBin
# Without an answer of pipx itself: the folders its versions have used on Windows.
$pipxFolders = @($pipxVenvs, (Join-Folder $env:PIPX_HOME 'venvs'),
    (Join-Folder $env:LOCALAPPDATA 'pipx', 'pipx', 'venvs'), (Join-Folder $userHome '.local', 'pipx', 'venvs'),
    (Join-Folder $userHome 'pipx', 'venvs') | Where-Object { $_ } | ForEach-Object { Select-Folder $_ })

$venv = Select-Folder $env:AH01_VENV, (Join-Folder $env:LOCALAPPDATA 'ah01', 'venv'),
    (Join-Folder $userHome '.local', 'share', 'ah01-venv')
$venvBin = Select-Folder $env:AH01_BIN, $defaultBin

$places = @(@{ Environment = (Join-Folder $uvTools 'ah01'); Bin = $uvBin })
foreach ($folder in $pipxFolders) { $places += @{ Environment = (Join-Folder $folder 'ah01'); Bin = $pipxBin } }
$places += @{ Environment = $venv; Bin = $venvBin }

if ($uv) {
    $method = 'uv'
    $bin = $uvBin
    $environment = Join-Folder $uvTools 'ah01'
} elseif ($pipx) {
    $method = 'pipx'
    $bin = $pipxBin
    $environment = Join-Folder $pipxFolders[0] 'ah01'
} else {
    $method = 'venv'
    $bin = $venvBin
    $environment = $venv
}
$target = Join-Folder $bin 'ah01.exe'
$launcher = Join-Folder $environment 'Scripts', 'ah01.exe'

if (Test-Path -LiteralPath $target -PathType Container) {
    Write-Problem "install.ps1: $target is a directory. Remove it or choose another place with AH01_BIN."
    exit 1
}

# Never replace or shadow somebody else's `ah01`. Checked are all commands of that name on PATH and in the
# folder this installation writes to, which need not be on PATH, and the launcher in the environment that
# gets overwritten. PowerShell also starts ah01.ps1 under the bare name.
$candidates = @(Find-Program 'ah01' ($pathFolders + $bin) ($extensions + '.ps1')) +
    @(Find-Program 'ah01' ([IO.Path]::GetDirectoryName($launcher)) '.exe')
$ours = $false
foreach ($candidate in $candidates) {
    $found = Get-Origin $candidate
    if ($found.Origin -eq 'ours') {
        $ours = $true
    } elseif (-not $Force) {
        if ($found.Origin -eq 'changed') {
            Write-Problem "install.ps1: $candidate belongs to an earlier installation of this package, but its launcher file",
                "$($found.File) is not the one that installation wrote (changed, exchanged, or not verifiable)."
        } else {
            Write-Problem "install.ps1: $candidate already exists and is not an earlier installation of this package."
        }
        Write-Problem "It was left untouched. Run .\install.ps1 -Force to install anyway and replace $target."
        exit 1
    }
}

# Windows does not let anybody overwrite a program that is running. Better to stop here than halfway.
foreach ($file in $target, $launcher) {
    $real = Resolve-File $file
    if (-not $real) { continue }
    try {
        [IO.File]::Open($real, 'Open', 'ReadWrite', 'None').Dispose()
    } catch {
        Write-Problem "install.ps1: $real cannot be replaced. It is in use or write-protected.",
            'Close every running ah01 (board, gallery, web app) and run this script again. Nothing was changed.'
        exit 1
    }
}

# uv copies its launcher over the target and would write through a symbolic link into the file behind it.
# Only the link goes. pipx manages its own links.
function Remove-TargetLink {
    $item = Get-Item -LiteralPath $target -Force -ErrorAction SilentlyContinue
    if (($null -ne $item) -and ($item.LinkType -eq 'SymbolicLink')) { [IO.File]::Delete($target) }
}

$replace = @()
$mode = @()
if ($Editable) { $mode = @('--editable') }

if ($method -eq 'uv') {
    if ($ours -or $Force) {
        $replace = @('--force', '--reinstall')
        Remove-TargetLink
    }
    Invoke-Tool $uv (@('tool', 'install') + $replace + $mode + $here)
    if ($LASTEXITCODE -ne 0) {
        Write-Problem "install.ps1: uv tool install failed (exit code $LASTEXITCODE)."
        exit 1
    }
} elseif ($method -eq 'pipx') {
    if ($ours -or $Force) { $replace = @('--force') }
    Invoke-Tool $pipx (@('install') + $replace + $mode + $here)
    if ($LASTEXITCODE -ne 0) {
        Write-Problem "install.ps1: pipx install failed (exit code $LASTEXITCODE)."
        exit 1
    }
} else {
    # The placeholder python.exe of the Microsoft Store fails this check like a version that is too old.
    $python = ''
    $check = 'import sys; print(sys.version_info >= (3, 10))'
    $names = 'python', 'python3', 'python3.15', 'python3.14', 'python3.13', 'python3.12', 'python3.11', 'python3.10', 'py'
    foreach ($name in $names) {
        foreach ($program in @(Find-Program $name $pathFolders $extensions)) {
            if ((Read-Tool $program '-c', $check) -eq 'True') {
                $python = $program
                break
            }
        }
        if ($python) { break }
    }
    if (-not $python) {
        Write-Problem 'install.ps1: no Python 3.10 or newer found on PATH (tried python, python3, python3.10 to python3.15 and py).'
        exit 1
    }
    Invoke-Tool $python '-m', 'venv', $venv
    if ($LASTEXITCODE -ne 0) {
        Write-Problem "install.ps1: $python could not create the environment $venv."
        exit 1
    }
    $venvPython = Join-Folder $venv 'Scripts', 'python.exe'
    if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
        Write-Problem "install.ps1: $python reported success, but $venvPython does not exist.",
            'The Python of the Microsoft Store redirects folders below AppData. Set AH01_VENV to a folder outside',
            'of AppData, or install uv, and run this script again.'
        exit 1
    }
    Invoke-Tool $venvPython (@('-m', 'pip', 'install', '--quiet', '--upgrade', '--no-deps') + $mode + $here)
    if ($LASTEXITCODE -ne 0) {
        Write-Problem "install.ps1: pip install failed in $venv (exit code $LASTEXITCODE)."
        exit 1
    }
    if ((Compare-Launcher $launcher $venv) -ne 'ours') {
        Write-Problem "install.ps1: $launcher does not match the RECORD that pip wrote. The command was not copied to $bin."
        exit 1
    }
    [void][IO.Directory]::CreateDirectory($bin)
    Remove-TargetLink
    [IO.File]::Copy($launcher, $target, $true)
    Write-Output "ah01 installed in $venv, launcher copied to $target"
}

$normalized = @($pathFolders | ForEach-Object { $_.TrimEnd('\', '/') })
if ($normalized -notcontains $bin.TrimEnd('\', '/')) {
    Write-Output "Note: $bin is not on your PATH."
    if ($method -eq 'uv') { Write-Output 'uv tool update-shell adds it. Open a new terminal afterwards.' }
    if ($method -eq 'pipx') { Write-Output 'pipx ensurepath adds it. Open a new terminal afterwards.' }
}
$first = Find-Program 'ah01' $pathFolders (@('.ps1') + $extensions) | Select-Object -First 1
if ($first -and ($first -ne $target) -and ((Get-Origin $first).Origin -ne 'ours')) {
    Write-Output "Note: $first comes first on your PATH and hides $target."
}
Write-Output 'Next steps: ah01 --init   then   ah01 --doctor'
exit 0
