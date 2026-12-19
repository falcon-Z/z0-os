#!/usr/bin/env bash
set -euo pipefail
project=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
staging=$(mktemp -d)
trap 'rm -rf -- "$staging"' EXIT
mkdir "$staging/assets"
cp "$project/cloudflare.config.ts" "$staging/"
cp "$project/../setup.sh" "$staging/assets/install.sh"
cd "$staging"
npm install --no-save --package-lock=false cf
./node_modules/.bin/cf deploy assets "$@"
