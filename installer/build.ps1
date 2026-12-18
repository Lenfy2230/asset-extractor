# Builds dist\CityAssetExtractorSetup.exe — run by GitHub Actions (windows-latest) on every new version.
# The installer carries its own private Python with PySide6 and UnityPy pre-installed (Blender is found or downloaded separately), so users need nothing else.
param([string]$Version = "0.0.0")
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$PyVer = "3.12.10"
$Root  = Split-Path -Parent $PSScriptRoot
$Build = Join-Path $Root "build\app"
$Py    = Join-Path $Build "python"
$Dist  = Join-Path $Root "dist"

Remove-Item -Recurse -Force (Join-Path $Root "build"), $Dist -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $Py, $Dist | Out-Null

Write-Host "== Private Python $PyVer"
$zip = Join-Path $env:TEMP "python-embed.zip"
Invoke-WebRequest "https://www.python.org/ftp/python/$PyVer/python-$PyVer-embed-amd64.zip" -OutFile $zip
Expand-Archive $zip -DestinationPath $Py -Force
# let the embedded Python use site-packages
$pth = Get-ChildItem $Py -Filter "python*._pth" | Select-Object -First 1
@("python312.zip", ".", "Lib\site-packages", "import site") | Set-Content -Encoding ascii $pth.FullName
New-Item -ItemType Directory -Force (Join-Path $Py "Lib\site-packages") | Out-Null

Write-Host "== pip"
Invoke-WebRequest "https://bootstrap.pypa.io/get-pip.py" -OutFile (Join-Path $env:TEMP "get-pip.py")
& "$Py\python.exe" (Join-Path $env:TEMP "get-pip.py") --no-warn-script-location
if ($LASTEXITCODE -ne 0) { throw "get-pip failed" }

Write-Host "== Add-ons"
# some add-ons (e.g. UnityPy's tpk_ar) ship only as source; the embedded Python can't build them in an isolated env
& "$Py\python.exe" -m pip install --no-warn-script-location --disable-pip-version-check setuptools wheel
if ($LASTEXITCODE -ne 0) { throw "pip install setuptools failed" }
& "$Py\python.exe" -m pip install --no-warn-script-location --disable-pip-version-check --no-build-isolation -r (Join-Path $Root "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

Write-Host "== App files"
foreach ($f in @("cityx", "assets")) { Copy-Item -Recurse (Join-Path $Root $f) $Build }
foreach ($f in @("City Asset Extractor.pyw", "convert_to_glb.py", "01_inspect.py", "02_extract.py", "requirements.txt", "README.md", "CHANGELOG.md", "LICENSE")) {
    Copy-Item (Join-Path $Root $f) $Build
}

Write-Host "== Slim down"
$sp = Join-Path $Py "Lib\site-packages"
$junk = @("PySide6\translations", "PySide6\qml", "PySide6\include", "PySide6\typesystems", "PySide6\glue",
          "PySide6\examples", "PySide6\scripts")
foreach ($j in $junk) { Remove-Item -Recurse -Force (Join-Path $sp $j) -ErrorAction SilentlyContinue }
Get-ChildItem (Join-Path $sp "PySide6") -Filter "*.exe" -ErrorAction SilentlyContinue | Remove-Item -Force
Get-ChildItem $Build -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force

Write-Host "== Smoke test (the bundled app must start and every part must load)"
$env:QT_QPA_PLATFORM = "offscreen"
& "$Py\python.exe" (Join-Path $PSScriptRoot "smoke_test.py") $Build
if ($LASTEXITCODE -ne 0) { throw "smoke test failed" }
Get-ChildItem $Build -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force

Write-Host "== Installer"
$iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe") |
        Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) {
    choco install innosetup -y --no-progress | Out-Null
    $iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
}
& $iscc "/DAppVersion=$Version" "/DSourceDir=$Build" "/DOutDir=$Dist" (Join-Path $PSScriptRoot "CityAssetExtractor.iss")
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
Get-Item (Join-Path $Dist "CityAssetExtractorSetup.exe") | Format-List Name, Length
