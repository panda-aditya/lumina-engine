#!/usr/bin/env bash
# Regenerate the pinned, hash-checked lockfiles from requirements*.txt, for
# every supported Python (3.11 on) and platform. Needs uv
# (https://docs.astral.sh/uv/). Existing pins are kept unless the inputs
# need otherwise; pass --upgrade to move every pin to the latest allowed.
#
#   ./scripts/lock.sh            # after editing requirements*.txt
#   ./scripts/lock.sh --upgrade
set -euo pipefail
cd "$(dirname "$0")/.."

for name in requirements requirements-dev; do
  uv pip compile "$name.txt" --universal --python-version 3.11 --generate-hashes --no-header --quiet "$@" -o "$name.lock"
done
echo "Wrote requirements.lock and requirements-dev.lock"
