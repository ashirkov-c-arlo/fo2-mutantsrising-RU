param([string]$Out = "out")
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $outDir = [IO.Path]::GetFullPath((Join-Path $PWD $Out))
    $null = [IO.Directory]::CreateDirectory($outDir)
    $resource = Join-Path $outDir 'patch.zip'
    $program = Join-Path $outDir 'MutantsRising-RU-Setup.exe'
    if ((Test-Path -LiteralPath $program) -or (Test-Path -LiteralPath $resource)) {
        throw 'Select an empty output folder with -Out.'
    }
    $csc = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    if (-not (Test-Path -LiteralPath $csc)) {
        $csc = Join-Path $env:SystemRoot 'Microsoft.NET\Framework\v4.0.30319\csc.exe'
    }
    & python -B install.py --bundle $resource
    if ($LASTEXITCODE -ne 0) { throw 'Patch creation failed.' }
    & $csc /nologo /target:winexe /platform:anycpu /debug- /optimize+ /codepage:65001 `
        /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /reference:System.IO.Compression.dll `
        /win32manifest:windows\app.manifest "/resource:$resource,patch.zip" "/out:$program" `
        windows\Installer.cs windows\Setup.cs
    if ($LASTEXITCODE -ne 0) { throw 'C# compilation failed.' }
    Get-FileHash -LiteralPath $program -Algorithm SHA256
} finally {
    Pop-Location
}
