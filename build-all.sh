#!/usr/bin/env bash
# Build English at / and German at /de/.
set -euo pipefail
cd "$(dirname "$0")"

npm ci
rm -rf js _site
npm run build
for lang in en de; do
  echo "Preparing $lang"
  rm -rf "$lang/_extensions" "$lang/data" "$lang/images" "$lang/fonts" "$lang"/*.js
  cp -R _extensions data "$lang/"
  mkdir -p "$lang/images" "$lang/fonts"
  cp images/*.webp "$lang/images/"
  cp _extensions/juba/bookup/fonts/roboto-v29-latin-{regular,700}.woff2 "$lang/fonts/"
  cp licenses/roboto.txt "$lang/fonts/roboto-license.txt"
  cp js/*.js apa.csl bibliography.bib _brand.yml theme.scss quarto-look.scss "$lang/"
  # The survey concept has a theme of its own and takes this file as its style sheet
  cp quarto-look.scss "$lang/quarto-look.css"
done
python3 -m tools.site configuration/site.json prepare
for lang in en de; do
  (cd "$lang" && quarto render)
done
python3 -m tools.site configuration/site.json complete
