#!/usr/bin/env bash
# Clone pinned vendor trees, apply the local FindMy patch, install deps, fetch CoreADI.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
mkdir -p vendor bin

clone_pin() {
  local dir=$1 url=$2 sha=$3
  if [[ ! -d "$dir/.git" ]]; then
    git clone --filter=blob:none "$url" "$dir"
  fi
  git -C "$dir" fetch --depth 1 origin "$sha"
  git -C "$dir" checkout --force "$sha"
}

clone_pin vendor/FindMy.py https://github.com/malmeloo/FindMy.py.git f2d24c86c3357f93cc19dd605fa9dc34d6d1b1c6
clone_pin vendor/Anisette.py https://github.com/malmeloo/Anisette.py.git 627c9c663062bd872182b653113759c9d66b7e13
clone_pin vendor/os-findmy-e https://github.com/sacca97/os-findmy-e.git d4d2a832baf47d1cf43d989879950ac2aec45f47

git -C vendor/FindMy.py apply --whitespace=nowarn "$ROOT/patches/findmy-gsa-headers.patch"

python3 -m pip install -U pip
python3 -m pip install -e vendor/Anisette.py
python3 -m pip install -e vendor/FindMy.py
python3 -m pip install -e vendor/Anisette.py
python3 -m pip install requests unicorn

if [[ ! -f bin/CoreADI.x86_64 ]]; then
  python3 scripts/fetch_coreadi.py
fi
test -f bin/CoreADI.x86_64
echo "2eafc3c79c7f41a8afbfbeaaf23ee5dab5ad5bda55ec8e54dbc0ddf1d20ce630  bin/CoreADI.x86_64" | sha256sum -c
echo "render build ok"
