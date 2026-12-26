param(
    [string]$Python = ".\.venv\Scripts\python.exe",
    [string]$MakeNSIS = "makensis.exe",
    [switch]$SignUpdate
)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..\..")).Path
$previousPath = $env:Path
Push-Location -LiteralPath $root
try {
    $Python = (Resolve-Path -LiteralPath $Python).Path
    $env:Path = (Split-Path -Path $Python -Parent) + ";" + $env:Path
    $common = @("-I","-m","PyInstaller","--windowed","--noconfirm","--noupx",
        "--log-level","WARN","--paths",$root,"--icon","$root\data\haidou.ico",
        "--add-data","$root\data\haidou.ico;data",
        "--workpath","build\work","--specpath","build\spec")
    $name = "HaidoOpen"
    $common += @("--version-file","$root\packaging\windows\client_version.txt")
    & $Python @common --onedir --name $name --distpath dist --exclude-module tests --add-data "$root\ocr_bridge.cs;." --hidden-import lxml.etree --hidden-import lxml._elementpath --hidden-import bs4.builder._lxml main.py
    if ($LASTEXITCODE -ne 0) { throw "Client build failed" }
    $out = Join-Path $root "dist\$name"
    $compiler = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
    $updater = Join-Path $out "_internal\HaidoUpdate.exe"
    & $compiler /target:winexe /platform:x64 /optimize+ /nologo /utf8output /codepage:65001 "/out:$updater" "$root\packaging\windows\HaidoUpdate.cs"
    if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $updater -PathType Leaf)) {
        throw "Updater build failed"
    }
    & $Python -I packaging/windows/notices.py "$out\_internal" $MakeNSIS
    if ($LASTEXITCODE -ne 0) { throw "License collection failed" }
    $bad = Get-ChildItem -LiteralPath $out -File -Recurse | Where-Object {
        $_.Name -match '(?i)issuer|\.dpapi$|\.pfx$|\.key$|^preferences\.json$|^\.env$'
    }
    if ($bad) { throw "Unexpected files in installer input" }
    foreach ($asset in "$name.exe","ocr_bridge.cs","qwindows.dll","qwebp.dll","qjpeg.dll","qico.dll","haidou.ico","cacert.pem") {
        if (-not (Get-ChildItem -LiteralPath $out -File -Filter $asset -Recurse)) {
            throw "Missing runtime file $asset"
        }
    }
    & $MakeNSIS /INPUTCHARSET UTF8 /V2 "packaging\windows\$name.nsi"
    if ($LASTEXITCODE -ne 0) { throw "NSIS build failed" }
    $version = (Get-Item -LiteralPath "$out\$name.exe").VersionInfo.ProductVersion
    $file = Get-Item -LiteralPath "dist\Haido-Setup-$version.exe"
    $hash = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    [IO.File]::WriteAllText($file.FullName+".sha256","$hash  $($file.Name)"+[Environment]::NewLine,[Text.Encoding]::ASCII)
    if ($SignUpdate) {
        & $Python -I -X utf8 packaging/windows/sign_update.py
        if ($LASTEXITCODE -ne 0) { throw "Update manifest signing failed" }
    }
    Write-Output $file.FullName
    Write-Output $hash
} finally {
    $env:Path = $previousPath
    Pop-Location
}
