#!/bin/sh
# Rebuild desktop/ui/vendor/codemirror.js (the code editor of custom steps and the notebook) from npm, offline after
# the first install. The app has no bundler: this one file is the only built JavaScript it loads.
#   sh desktop/ui/vendor/build-codemirror.sh
set -e
here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
cp "$here/codemirror-entry.js" "$tmp/entry.js"
cd "$tmp"
npm init -y >/dev/null
npm install --silent --no-audit --no-fund codemirror@6.0.2 @codemirror/view@6.44.3 @codemirror/state@6.7.6 \
  @codemirror/commands@6.11.2 @codemirror/language@6.13.1 @codemirror/autocomplete@6.20.4 @codemirror/search@6.7.3 \
  @codemirror/lang-python@6.2.1 @lezer/highlight@1.2.5 style-mod@4.1.5 esbuild@0.28.2
./node_modules/.bin/esbuild entry.js --bundle --format=esm --minify --legal-comments=none --target=es2020 \
  --outfile="$here/codemirror.js"
rm -rf "$tmp"
