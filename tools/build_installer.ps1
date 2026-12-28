[CmdletBinding(PositionalBinding = $false)]
param(
    [string]$Version = '',
    [ValidateSet('standard', 'commercial')]
    [string]$Profile = 'standard',
    [switch]$Standard,
    [switch]$Commercial,
    [string]$Python = '.\.venv-test\Scripts\python.exe',
    [string]$Compiler = '.\.build-tools\inno\ISCC.exe',
    [switch]$NoOptimize,
    [switch]$NoObfuscate,
    [switch]$DryRun,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ExtraArguments
)
$ErrorActionPreference = 'Stop'

function Invoke-BuildStep([string]$Name, [string]$Executable, [string[]]$Arguments) {
    Write-Host "[BUILD] $Name" -ForegroundColor Cyan
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Name failed (exit code $LASTEXITCODE)." }
    Write-Host "[OK] $Name" -ForegroundColor Green
}

function Replace-VersionField([string]$Text, [string]$Pattern, [string]$Replacement) {
    $expression = [regex]::new($Pattern)
    if ($expression.Matches($Text).Count -ne 1) {
        throw "Expected exactly one version field matching: $Pattern"
    }
    return $expression.Replace($Text, $Replacement)
}

function Get-SanitizedPyInstallerPath([string]$PathValue) {
    $systemRoot = if ($env:SystemRoot) { $env:SystemRoot } else { 'C:\Windows' }
    $protected = @(
        $systemRoot,
        (Join-Path $systemRoot 'System32'),
        (Join-Path $systemRoot 'SysWOW64')
    ) | ForEach-Object { [IO.Path]::GetFullPath($_).TrimEnd('\').ToLowerInvariant() }
    $kept = New-Object System.Collections.Generic.List[string]
    $removed = New-Object System.Collections.Generic.List[string]
    foreach ($entry in ($PathValue -split ';')) {
        if (-not $entry) { continue }
        $normalized = $entry.TrimEnd('\').ToLowerInvariant()
        try {
            $normalized = [IO.Path]::GetFullPath($entry).TrimEnd('\').ToLowerInvariant()
        } catch { }
        if ($protected -contains $normalized) {
            $kept.Add($entry)
            continue
        }
        $isWpt = $normalized -like '*windows performance toolkit*'
        $hasStub = $false
        if (-not $isWpt -and (Test-Path -LiteralPath $entry -PathType Container)) {
            $stubs = @(Get-ChildItem -LiteralPath $entry -File -ErrorAction SilentlyContinue |
                Where-Object { $_.Name -match '^api-ms-win-(?:crt|core)-.+\.dll$' } |
                Select-Object -First 1)
            $hasStub = ($stubs.Count -gt 0)
        }
        if ($isWpt -or $hasStub) {
            $removed.Add($entry)
        } else {
            $kept.Add($entry)
        }
    }
    return [PSCustomObject]@{
        Path = ($kept -join ';')
        Removed = @($removed)
    }
}

$buildExitCode = 0
Push-Location (Split-Path $PSScriptRoot -Parent)
try {
    # Interactive PowerShell treats --version/--profile/--standard/--commercial differently from powershell -File.
    # Parse them explicitly and never bind stray arguments to Python or Compiler.
    $profileSpecified = $PSBoundParameters.ContainsKey('Profile')
    $versionSpecified = $PSBoundParameters.ContainsKey('Version')
    if ($Standard -and $Commercial) {
        throw 'Supply either -Standard or -Commercial, not both.'
    }
    if ($Standard) {
        if ($profileSpecified -and $Profile -ne 'standard') {
            throw 'Conflicting profile arguments: -Standard cannot be combined with -Profile commercial.'
        }
        $Profile = 'standard'
        $profileSpecified = $true
    }
    if ($Commercial) {
        if ($profileSpecified -and $Profile -ne 'commercial') {
            throw 'Conflicting profile arguments: -Commercial cannot be combined with -Profile standard.'
        }
        $Profile = 'commercial'
        $profileSpecified = $true
    }
    if ($ExtraArguments.Count -gt 0) {
        $usage = 'Usage: build_installer.ps1 [--version LABEL] [-Profile standard|commercial | -Standard | -Commercial] [-Python PATH] [-Compiler PATH] [-NoOptimize] [-NoObfuscate] [-DryRun]'
        for ($i = 0; $i -lt $ExtraArguments.Count; $i++) {
            $arg = $ExtraArguments[$i]
            if ($arg -eq '--version') {
                if ($i + 1 -ge $ExtraArguments.Count) { throw $usage }
                if ($versionSpecified) {
                    throw 'Supply either --version or -Version, not both.'
                }
                $Version = $ExtraArguments[$i + 1]
                $versionSpecified = $true
                $i++
            } elseif ($arg -eq '--profile') {
                if ($i + 1 -ge $ExtraArguments.Count) { throw $usage }
                $requestedProfile = $ExtraArguments[$i + 1].ToLowerInvariant()
                if ($requestedProfile -notin @('standard', 'commercial')) { throw $usage }
                if ($profileSpecified -and $Profile -ne $requestedProfile) {
                    throw "Conflicting profile arguments: $Profile vs $requestedProfile."
                }
                $Profile = $requestedProfile
                $profileSpecified = $true
                $i++
            } elseif ($arg -eq '--standard') {
                if ($profileSpecified -and $Profile -ne 'standard') {
                    throw 'Conflicting profile arguments: --standard cannot be combined with commercial.'
                }
                $Profile = 'standard'
                $profileSpecified = $true
            } elseif ($arg -eq '--commercial') {
                if ($profileSpecified -and $Profile -ne 'commercial') {
                    throw 'Conflicting profile arguments: --commercial cannot be combined with standard.'
                }
                $Profile = 'commercial'
                $profileSpecified = $true
            } else {
                throw $usage
            }
        }
    }
    $Profile = $Profile.ToLowerInvariant()
    $isCommercial = ($Profile -eq 'commercial')
    $utf8 = [System.Text.UTF8Encoding]::new($false)
    $appPath = Join-Path $PWD 'otb_chess/version.py'
    $installerPath = Join-Path $PWD 'packaging/windows-installer.iss'
    $metadataPath = Join-Path $PWD 'packaging/version-info.txt'
    $appText = [IO.File]::ReadAllText($appPath, $utf8)
    if (-not $Version) {
        $match = [regex]::Match($appText, '(?m)^__version__ = "([^"]+)"')
        if (-not $match.Success) { throw 'Cannot read the application version.' }
        $Version = $match.Groups[1].Value
    }
    # Accept release labels freely; keep them safe for filenames and source literals.
    $requestedVersion = $Version
    $Version = [regex]::Replace($Version.Trim(), '[^a-zA-Z0-9._+-]', '-')
    if (-not $Version) { $Version = 'build' }
    if ($Version -ne $requestedVersion) {
        Write-Host "[INFO] Using filename-safe version label: $Version"
    }
    # Windows resources require four unsigned 16-bit numbers, independently of
    # the display label. Pad missing numbers and clamp oversized components.
    $parts = @(0, 0, 0, 0)
    $numbers = [regex]::Matches($Version, '[0-9]+')
    for ($index = 0; $index -lt [Math]::Min(4, $numbers.Count); $index++) {
        $digits = $numbers[$index].Value.TrimStart([char]'0')
        if (-not $digits) { $digits = '0' }
        $parts[$index] = if ($digits.Length -gt 5) { 65535 } else { [Math]::Min(65535, [int]$digits) }
    }
    $windowsVersion = $parts -join '.'
    $tupleVersion = $parts -join ','

    # Validate every replacement before changing any source file.
    $appText = Replace-VersionField $appText '(?m)^__version__ = "[^"]+"' "__version__ = `"$Version`""
    $installerText = [IO.File]::ReadAllText($installerPath, $utf8)
    $installerText = Replace-VersionField $installerText '(?m)^#define AppVersion "[^"]+"' "#define AppVersion `"$Version`""
    $installerText = Replace-VersionField $installerText '(?m)^VersionInfoVersion=[^\r\n]+' "VersionInfoVersion=$windowsVersion"
    $metadataText = [IO.File]::ReadAllText($metadataPath, $utf8)
    foreach ($field in @('filevers', 'prodvers')) {
        $metadataText = Replace-VersionField $metadataText "$field=\([^)]*\)" "$field=($tupleVersion)"
    }
    foreach ($field in @('FileVersion', 'ProductVersion')) {
        $metadataText = Replace-VersionField $metadataText "StringStruct\('$field', '[^']+'\)" "StringStruct('$field', '$Version')"
    }
    $outputPath = Join-Path $PWD "installer-output/OTBMaster3D-$Version-Setup.exe"
    $optimizeEnabled = if ($isCommercial) { -not $NoOptimize } else { $false }
    $obfuscateEnabled = if ($isCommercial) { -not $NoObfuscate } else { $false }
    Write-Host "Building OTBMaster3D $Version"
    Write-Host "Build profile: $Profile $(if ($isCommercial) { '(obfuscated, optimized native Cython release)' } else { '(default: fast recompilation, pure-Python PYZ bundle)' })"
    Write-Host "Windows numeric version: $windowsVersion"
    Write-Host "Native Cython: $(if ($isCommercial) { 'ON (compile otb_chess/ and otb_chess_core/ to .pyd)' } else { 'OFF (skipped for fast recompilation)' })"
    Write-Host "Optimization: $(if ($optimizeEnabled) { 'ON (/O2 /Ob3 /GL /Zc:inline /LTCG /OPT:ICF=5 + PyInstaller -OO)' } else { 'OFF' })"
    Write-Host "Obfuscation:  $(if ($obfuscateEnabled) { 'ON (AST strip + opaque C IDs + path scrub + CFG + /DEBUG:NONE + export audit)' } else { 'OFF' })"
    Write-Host "Installer compression: $(if ($isCommercial) { 'lzma2 (solid, max size reduction)' } else { 'zip/1 (non-solid, fast packaging)' })"
    Write-Host "Installer: $outputPath"
    if ($DryRun) {
        Write-Host '[OK] Dry run: version fields validated; no files changed and no build started.' -ForegroundColor Green
    } else {
        foreach ($command in @($Python, $Compiler)) {
            if (-not (Get-Command $command -ErrorAction SilentlyContinue)) {
                throw "Build tool not found: $command"
            }
        }
        Invoke-BuildStep 'Python 3.13 runtime check' $Python @('-c', "import sys; assert sys.version_info[:2] == (3, 13), 'Build with Python 3.13'")
        Invoke-BuildStep 'Tcl/Tk initialization' $Python @('-c', 'import tkinter; tkinter.Tcl()')
        [IO.File]::WriteAllText($appPath, $appText, $utf8)
        [IO.File]::WriteAllText($installerPath, $installerText, $utf8)
        [IO.File]::WriteAllText($metadataPath, $metadataText, $utf8)
        Write-Host "[OK] Version files updated to $Version" -ForegroundColor Green
        $previousProfile = $env:OTB_BUILD_PROFILE
        $previousUseNative = $env:OTB_USE_NATIVE
        $previousRequireNative = $env:OTB_REQUIRE_NATIVE
        $previousOptimize = $env:OTB_BUILD_OPTIMIZE
        $previousObfuscate = $env:OTB_BUILD_OBFUSCATE
        $env:OTB_BUILD_PROFILE = $Profile
        $env:OTB_USE_NATIVE = if ($isCommercial) { '1' } else { '0' }
        $env:OTB_REQUIRE_NATIVE = if ($isCommercial) { '1' } else { '0' }
        $env:OTB_BUILD_OPTIMIZE = if ($optimizeEnabled) { '1' } else { '0' }
        $env:OTB_BUILD_OBFUSCATE = if ($obfuscateEnabled) { '1' } else { '0' }
        try {
            Invoke-BuildStep 'Stockfish setup' $Python @('tools/install_stockfish.py')
            Invoke-BuildStep 'Fairy-Stockfish setup' $Python @('tools/install_fairy_stockfish.py')
            Invoke-BuildStep 'Rodent IV setup' $Python @('tools/install_rodent.py', '--ensure')
            $glfwArgs = if ($isCommercial) { @('tools/build_native_runtime.py') } else { @('tools/build_native_runtime.py', '--ensure') }
            Invoke-BuildStep 'Native GLFW build' $Python $glfwArgs
            $iconArgs = if ($isCommercial) { @('tools/build_icon.py') } else { @('tools/build_icon.py', '--ensure') }
            Invoke-BuildStep 'Icon build' $Python $iconArgs
            if ($isCommercial) {
                $nativeArgs = @(
                    'tools/compile_native_modules.py',
                    '--clean',
                    $(if ($optimizeEnabled) { '--optimize' } else { '--no-optimize' }),
                    $(if ($obfuscateEnabled) { '--obfuscate' } else { '--no-obfuscate' })
                )
                Invoke-BuildStep 'Native module compilation' $Python $nativeArgs
            } else {
                Write-Host '[SKIP] Native module compilation (standard profile: fast pure-Python PYZ bundle)' -ForegroundColor Yellow
            }
            $pyiWorkDir = Join-Path $PWD 'build/windows-folder'
            $pyiMarker = Join-Path $pyiWorkDir '.build-profile'
            $lastProfile = if (Test-Path -LiteralPath $pyiMarker -PathType Leaf) {
                ([IO.File]::ReadAllText($pyiMarker, $utf8)).Trim()
            } else {
                ''
            }
            $useCleanPyInstaller = $isCommercial -or ($lastProfile -ne 'standard')
            $pyiArgs = @('-m', 'PyInstaller', '--noconfirm')
            if ($useCleanPyInstaller) {
                $pyiArgs += '--clean'
            }
            $pyiArgs += 'packaging/windows-folder.spec'
            $previousPath = $env:PATH
            $sanitized = Get-SanitizedPyInstallerPath $previousPath
            if ($sanitized.Removed.Count -gt 0) {
                Write-Host "[INFO] Filtered UCRT stub PATH entries for PyInstaller: $($sanitized.Removed -join '; ')" -ForegroundColor Yellow
            }
            $env:PATH = $sanitized.Path
            try {
                Invoke-BuildStep 'Application build' $Python $pyiArgs
            } finally {
                $env:PATH = $previousPath
            }
            if (Test-Path -LiteralPath $pyiWorkDir -PathType Container) {
                [IO.File]::WriteAllText($pyiMarker, $Profile, $utf8)
            }
        } finally {
            foreach ($pair in @(
                @('OTB_BUILD_PROFILE', $previousProfile),
                @('OTB_USE_NATIVE', $previousUseNative),
                @('OTB_REQUIRE_NATIVE', $previousRequireNative),
                @('OTB_BUILD_OPTIMIZE', $previousOptimize),
                @('OTB_BUILD_OBFUSCATE', $previousObfuscate)
            )) {
                if ($null -eq $pair[1]) {
                    Remove-Item "Env:$($pair[0])" -ErrorAction SilentlyContinue
                } else {
                    Set-Item "Env:$($pair[0])" $pair[1]
                }
            }
        }
        Invoke-BuildStep 'Commercial EULA and licence staging' $Python @('tools/prepare_installer_payload.py', '--profile', $Profile)
        Invoke-BuildStep 'External runtime policy check' $Python @('tools/check_external_runtime.py', 'dist/OTBMaster3D')
        Invoke-BuildStep 'Distribution payload audit' $Python @('tools/audit_dist.py', '--profile', $Profile, 'dist/OTBMaster3D')
        Invoke-BuildStep 'Frozen smoke test' $Python @('tools/run_frozen_smoke.py', 'dist/OTBMaster3D')
        Invoke-BuildStep 'Installer compilation' $Compiler @("/DBuildProfile=$Profile", 'packaging/windows-installer.iss')
        if (-not (Test-Path -LiteralPath $outputPath -PathType Leaf)) {
            throw "Compiler completed but the installer was not found: $outputPath"
        }
        Write-Host "[SUCCESS] Installer created: $outputPath" -ForegroundColor Green
    }
} catch {
    $buildExitCode = 1
    [Console]::Error.WriteLine("[ERROR] Installer build failed: " + $_.Exception.Message)
} finally {
    Pop-Location
}
exit $buildExitCode
