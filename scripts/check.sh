#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
prek run --all-files
docker compose --env-file /dev/null -f compose.yaml --profile '*' config --no-env-resolution -q
node --check src/web.mjs
node --check scripts/check-runtime.mjs
python3 -B -m unittest discover -s tests -v
