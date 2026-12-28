# Build multilingual Quarto site (EN + DE) on PowerShell 7+

$ErrorActionPreference = "Stop"

# -------------------------------------------------------------------

$Langs = @('en', 'de')

# Ask Git for the repo root – works no matter where the script lives
$RepoRoot = (git -C $PSScriptRoot rev-parse --show-toplevel).Trim()

$SrcExt = Join-Path $RepoRoot '_extensions'
$SrcData = Join-Path $RepoRoot 'data'
$SrcImg = Join-Path $RepoRoot 'images'
$SrcJs = Join-Path $RepoRoot 'js'
$Common = @('apa.csl', 'bibliography.bib', '_brand.yml', 'theme.scss', 'quarto-look.scss')
# -------------------------------------------------------------------

Write-Host "→ Compile TypeScript"
Push-Location $RepoRoot
npm ci
if ($LASTEXITCODE) { exit $LASTEXITCODE }
if (Test-Path $SrcJs) { Remove-Item -Recurse -Force $SrcJs }
npm run build
if ($LASTEXITCODE) { exit $LASTEXITCODE }
Pop-Location
Write-Host "✓ TypeScript compiled"

foreach ($Lang in $Langs) {
  $LangDir = Join-Path $RepoRoot $Lang
  if (-not (Test-Path $LangDir)) {
    Write-Error "Language folder '$LangDir' does not exist."; exit 1
  }

  Write-Host "→ Reset $LangDir"
  Remove-Item -Recurse -Force -ErrorAction SilentlyContinue `
        (Join-Path $LangDir '_extensions'),
  (Join-Path $LangDir 'data'),
  (Join-Path $LangDir 'images'),
  (Join-Path $LangDir 'fonts')
  Remove-Item "$LangDir\*.js" -Force -ErrorAction SilentlyContinue
  foreach ($f in $Common) {
    Remove-Item (Join-Path $LangDir $f) -Force -ea SilentlyContinue
  }

  Write-Host "→ Copy assets"
  Copy-Item -Recurse "$SrcExt\"  (Join-Path $LangDir '_extensions') -Force
  Copy-Item -Recurse "$SrcData\" (Join-Path $LangDir 'data')        -Force
  New-Item -ItemType Directory -Path (Join-Path $LangDir 'images') -Force | Out-Null
  Copy-Item "$SrcImg\*.webp"  (Join-Path $LangDir 'images')
  $FontDir = Join-Path $LangDir 'fonts'
  New-Item -ItemType Directory -Path $FontDir -Force | Out-Null
  foreach ($f in @('regular', '700')) {
    Copy-Item "$SrcExt\juba\bookup\fonts\roboto-v29-latin-$f.woff2" $FontDir
  }
  Copy-Item (Join-Path $RepoRoot 'licenses\roboto.txt') (Join-Path $FontDir 'roboto-license.txt')
  Copy-Item "$SrcJs\*.js"     $LangDir
  foreach ($f in $Common) {
    Copy-Item (Join-Path $RepoRoot $f) $LangDir
  }
  # The survey concept has a theme of its own and takes this file as its style sheet
  Copy-Item (Join-Path $RepoRoot 'quarto-look.scss') (Join-Path $LangDir 'quarto-look.css')
}

Push-Location $RepoRoot
python -m tools.site configuration/site.json prepare
if ($LASTEXITCODE) { exit $LASTEXITCODE }
foreach ($Lang in $Langs) {
  Write-Host "→ Render $Lang"
  Push-Location (Join-Path $RepoRoot $Lang)
  quarto render
  if ($LASTEXITCODE) { exit $LASTEXITCODE }
  Pop-Location
}
Write-Host "→ Complete the website"
python -m tools.site configuration/site.json complete
if ($LASTEXITCODE) { exit $LASTEXITCODE }
Pop-Location

Write-Host "✓ All languages built"
