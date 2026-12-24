#!/usr/bin/env bash
# Build English at / and German at /de/. Preview does not run results notebooks.
set -euo pipefail
cd "$(dirname "$0")"
case "$*" in
  '') set -- ;;
  --preview) set -- --profile preview ;;
  *) echo 'Usage: bash build-all.sh [--preview]' >&2; exit 2 ;;
esac

npm ci
rm -rf js _site
npm run build
export PYTHONPATH="$PWD/py${PYTHONPATH:+:$PYTHONPATH}"
for lang in en de; do
  echo "Building $lang"
  rm -rf "$lang/_extensions" "$lang/data" "$lang/images" "$lang/fonts" "$lang"/*.js
  cp -R _extensions data "$lang/"
  mkdir -p "$lang/images" "$lang/fonts"
  cp images/*.webp "$lang/images/"
  cp _extensions/juba/bookup/fonts/roboto-v29-latin-{regular,700}.woff2 "$lang/fonts/"
  cp licenses/roboto.txt "$lang/fonts/roboto-LICENSE.txt"
  cp js/*.js apa.csl bibliography.bib styles.css theme.scss "$lang/"
  touch "$lang/index.qmd"
  (cd "$lang" && quarto render "$@")
done
# Quarto can copy excluded navbar targets as raw source files.
if [[ $# -gt 0 ]]; then
  rm -f _site/results.qmd _site/de/results.qmd
fi
