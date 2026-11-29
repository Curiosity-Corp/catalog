#!/bin/sh
# Build the curiosity.workstation collection reproducibly (catalog#6,
# docs/collection-artifact.md).
#
#   scripts/build-collection.sh [OUTPUT_DIR]
#
# Run from the repository root. Builds the collection twice, each time from a
# fresh export of the committed tree (git archive HEAD), so no untracked file,
# CI job artifact or local state can get into it. The second build runs in
# another directory with another umask and time zone. Both are normalised
# (scripts/normalize_collection_artifact.py, SOURCE_DATE_EPOCH, default 0) and
# must be byte for byte the same. Writes the artifact and
# collection-artifact.sha256 (sha256sum format) to OUTPUT_DIR (default: .).
set -eu

out="${1:-.}"
python="${PYTHON:-python3}"
for tool in git ansible-galaxy tar sha256sum "$python"; do
  command -v "$tool" >/dev/null 2>&1 || {
    echo "build-collection: $tool not found" >&2
    exit 2
  }
done
[ -f galaxy.yml ] || {
  echo "build-collection: run from the repository root (no galaxy.yml here)" >&2
  exit 2
}
root="$(pwd)"
SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-0}"
export SOURCE_DATE_EPOCH

# The CI checkout belongs to the runner user; say it is safe on this command
# line only, so no git configuration is written.
g() { git -c safe.directory="$root" -C "$root" "$@"; }
commit="$(g rev-parse --verify HEAD)"
if [ -n "$(g status --porcelain --untracked-files=no)" ]; then
  echo "build-collection: tracked files differ from HEAD; the build uses the committed tree ($commit)" >&2
fi

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT INT TERM

# build NAME UMASK TZ: export HEAD into $work/NAME/src, build, normalise.
build() {
  dir="$work/$1"
  mkdir -p "$dir/src" "$dir/out"
  (
    umask "$2"
    g archive --format=tar "$commit" | tar -x -C "$dir/src"
    cd "$dir/src"
    TZ="$3" ansible-galaxy collection build --output-path "$dir/out"
  ) >"$dir/build.log" 2>&1 || {
    cat "$dir/build.log" >&2
    echo "build-collection: build $1 failed" >&2
    exit 1
  }
  set -- "$dir/out"/*.tar.gz
  [ "$#" -eq 1 ] && [ -f "$1" ] || {
    echo "build-collection: build in $dir wrote no single artifact" >&2
    exit 1
  }
  "$python" "$root/scripts/normalize_collection_artifact.py" "$1"
}

build first 022 UTC
build second 077 Pacific/Kiritimati
first="$(ls "$work/first/out"/*.tar.gz)"
second="$(ls "$work/second/out"/*.tar.gz)"
name="$(basename "$first")"
first_sum="$(sha256sum "$first" | cut -d' ' -f1)"
second_sum="$(sha256sum "$second" | cut -d' ' -f1)"
if [ "$first_sum" != "$second_sum" ]; then
  echo "build-collection: two builds of $commit differ ($first_sum, $second_sum):" >&2
  tar -tvzf "$first" >"$work/first.list"
  tar -tvzf "$second" >"$work/second.list"
  diff "$work/first.list" "$work/second.list" >&2 || true
  exit 1
fi

mkdir -p "$out"
cp "$first" "$out/$name"
(cd "$out" && sha256sum "$name" >collection-artifact.sha256)
echo "build-collection: $name from $commit, built twice, SHA-256 $first_sum"
