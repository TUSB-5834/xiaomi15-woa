#!/usr/bin/env bash
set -euo pipefail
project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ "$project_dir" == *' '* ]]; then
  printf '%s\n' 'EDK2 requires a project path without spaces; use a Linux filesystem checkout.' >&2
  exit 1
fi
build_label="${1:?Pass an explicit candidate label, such as r4.}"
[[ "$build_label" =~ ^r[0-9]+$ ]] || { printf '%s\n' 'Use a build label such as r1 or r2.' >&2; exit 1; }
log_dir="$project_dir/logs/restart-build-$build_label"
artifact_dir="$project_dir/artifacts/dada-woa-$build_label"
source_dir="$project_dir/sources/uefi-sm8750-woa"
source_commit="$(git -C "$source_dir" rev-parse HEAD)"
[[ -z "$(git -C "$source_dir" status --porcelain)" ]] || {
  printf '%s\n' 'Commit firmware source changes before building a fixed checkout.' >&2
  exit 1
}
dtb_path="${DADA_DTB_PATH:-$project_dir/backups/device-20261114/live.dtb}"
[[ -f "$dtb_path" ]] || { printf 'Missing dada DTB: %s\n' "$dtb_path" >&2; exit 1; }
dtb_path="$(realpath "$dtb_path")"
python_bin="${DADA_PYTHON:-$project_dir/environment/venv/bin/python3}"
[[ -x "$python_bin" ]] || { printf 'Missing build Python: %s\n' "$python_bin" >&2; exit 1; }
[[ ! -e "$artifact_dir" && ! -e "$log_dir" ]] || {
  printf '%s\n' 'Candidate output already exists; choose a new rN label.' >&2
  exit 1
}
# Keep the build/dependency cache on the Linux filesystem in a dedicated area.
# Each source revision has its own checkout; no old project tree is removed.
build_root="${DADA_BUILD_ROOT:-$project_dir/environment/uefi-build}"
repo_dir="$build_root/$source_commit"
[[ "$repo_dir" != *' '* ]] || { printf '%s\n' 'Build path must not contain spaces.' >&2; exit 1; }
mkdir -p "$(dirname "$repo_dir")"
if [[ ! -d "$repo_dir/.git" ]]; then
  git clone --no-hardlinks --no-checkout "$source_dir" "$repo_dir"
  git -C "$repo_dir" checkout --detach "$source_commit"
fi
[[ "$(git -C "$repo_dir" rev-parse HEAD)" == "$source_commit" ]]
export PATH="$(dirname "$python_bin"):$project_dir/environment/tools/usr/bin:$PATH"
export CLANGPDB_AARCH64_PREFIX=aarch64-linux-gnu-
export PYTHON_COMMAND="$python_bin"
export PYTHONUNBUFFERED=1
dada_cli="$project_dir/tools/dada-cli/target/release/dada-cli"
if [[ ! -x "$dada_cli" ]]; then
  cargo build --release --manifest-path "$project_dir/tools/dada-cli/Cargo.toml"
fi
mkdir -p "$log_dir" "$artifact_dir"
cd "$repo_dir"
"$dada_cli" check-memory "$dtb_path" \
  "$source_dir/Platforms/Xiaomi/dadaPkg/Library/MemoryMapLib/MemoryMapLib.c" \
  | tee "$log_dir/memory-check.txt"
"$dada_cli" prepare-templates "$repo_dir"
# Local, ignored hardware input; the original backup remains untouched.
cp "$dtb_path" Resources/DTBs/dada.dtb
# An explicitly supplied prior fixed checkout can provide matching tool caches.
# Copy only absent caches with identical dependency definitions; update verifies
# their state again. Never modify the prior checkout or replace an existing cache.
dependency_cache_commit="${DADA_DEP_CACHE_COMMIT:-}"
cache_bin="${DADA_DEP_CACHE_DIR:-}"
if [[ -n "$dependency_cache_commit" && -z "$cache_bin" ]]; then
  [[ "$dependency_cache_commit" =~ ^[0-9a-f]{40}$ ]]
  cache_bin="$build_root/$dependency_cache_commit/Mu_Basecore/BaseTools/Bin"
fi
if [[ -n "$cache_bin" ]]; then
  for spec in basetoolsbin_ext_dep.yaml:Mu-Basetools_extdep nasm_ext_dep.yaml:mu_nasm_extdep; do
    metadata="${spec%%:*}"
    cache_name="${spec#*:}"
    target_bin="$repo_dir/Mu_Basecore/BaseTools/Bin"
    if [[ ! -e "$target_bin/$cache_name" && -d "$cache_bin/$cache_name" ]] &&
       cmp -s "$cache_bin/$metadata" "$target_bin/$metadata"; then
      cp -a "$cache_bin/$cache_name" "$target_bin/$cache_name"
      diff -qr "$cache_bin/$cache_name" "$target_bin/$cache_name"
      printf '%s\n' "Reused matching dedicated cache: $cache_name"
    fi
  done
fi
{
  "$python_bin" Platforms/Xiaomi/dadaPkg/DeviceBuild.py --setup -t RELEASE
  "$python_bin" Platforms/Xiaomi/dadaPkg/DeviceBuild.py --update -t RELEASE
} 2>&1 | tee "$log_dir/environment.log"
if ! "$python_bin" build_uefi.py -d dada -r RELEASE > "$log_dir/build.log" 2>&1; then
  grep -E 'error:|error [0-9]|CRITICAL|Exception' "$log_dir/build.log" | tail -n 20 || true
  exit 1
fi
printf '%s\n' "dada RELEASE build completed; full output saved in $log_dir/build.log"
cp dada.img "$artifact_dir/boot.img"
cp Build/dadaPkg/RELEASE_CLANGPDB/FV/DADA_UEFI.fd "$artifact_dir/DADA_UEFI.fd"
cp BootShim/BootShim.bin "$artifact_dir/BootShim.bin"
sha256sum "$artifact_dir/boot.img" "$artifact_dir/DADA_UEFI.fd"
"$python_bin" - "$project_dir" "$source_commit" "$dtb_path" "$artifact_dir" <<'PY'
import hashlib
import importlib.metadata
import json
import platform
import sys
from datetime import datetime
from pathlib import Path

root, commit, dtb, output = sys.argv[1:]
root, dtb, output = map(Path, (root, dtb, output))
def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()
locked = json.loads((root / 'sources.lock.json').read_text())
receipt = {
    'builtAt': datetime.now().astimezone().isoformat(),
    'firmwareSourceCommit': commit, 'firmwareSourceDirty': False,
    'buildScriptSha256': sha(root / 'tools/build-dada.sh'),
    'host': platform.platform(), 'python': platform.python_version(),
    'pythonPackages': {name: importlib.metadata.version(name) for name in
                       ('edk2-pytool-library', 'edk2-pytool-extensions', 'Pillow')},
    'dtbPath': str(dtb), 'dtbSha256': sha(dtb),
    'dtbMatchesLockedReference': sha(dtb) == locked['hardware']['sha256'],
    'outputs': {name: {'bytes': (output / name).stat().st_size,
                       'sha256': sha(output / name)}
                for name in ('boot.img', 'DADA_UEFI.fd', 'BootShim.bin')},
    'hardwareTested': False, 'windowsVerified': False,
}
(output / 'build.json').write_text(json.dumps(receipt, indent=2) + '\n')
PY
