#!/usr/bin/env bash
set -euo pipefail
project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ "$project_dir" == *' '* ]]; then
  source_project="$project_dir"
  project_dir=/mnt/dada-woa
  mkdir -p "$project_dir"
  if ! mountpoint -q "$project_dir"; then
    mount --bind "$source_project" "$project_dir"
  fi
  [[ "$(stat -c '%d:%i' "$source_project/AGENTS.md")" == "$(stat -c '%d:%i' "$project_dir/AGENTS.md")" ]]
fi
build_label="${1:?Pass an explicit candidate label, such as r4.}"
[[ "$build_label" =~ ^r[0-9]+$ ]] || { printf '%s\n' 'Use a build label such as r1 or r2.' >&2; exit 1; }
log_dir="$project_dir/logs/restart-build-$build_label"
artifact_dir="$project_dir/artifacts/dada-woa-$build_label"
source_dir="$project_dir/sources/uefi-sm8750-woa"
source_commit="$(git -C "$source_dir" rev-parse HEAD)"
# Keep the build/dependency cache on the Linux filesystem in a dedicated area.
# Each source revision has its own checkout; no old project tree is removed.
repo_dir="/root/dada-woa-environment/restart/$source_commit"
mkdir -p "$(dirname "$repo_dir")"
if [[ ! -d "$repo_dir/.git" ]]; then
  git clone --no-hardlinks --no-checkout "$source_dir" "$repo_dir"
  git -C "$repo_dir" checkout --detach "$source_commit"
fi
[[ "$(git -C "$repo_dir" rev-parse HEAD)" == "$source_commit" ]]
export PATH="$project_dir/environment/venv/bin:$project_dir/environment/tools/usr/bin:$PATH"
export CLANGPDB_AARCH64_PREFIX=aarch64-linux-gnu-
export PYTHON_COMMAND="$project_dir/environment/venv/bin/python3"
export PYTHONUNBUFFERED=1
mkdir -p "$log_dir" "$artifact_dir"
cd "$repo_dir"
python3 "$project_dir/tools/prepare_build_templates.py" "$repo_dir"
# Local, ignored hardware input; the original backup remains untouched.
cp "$project_dir/backups/device-20261114/live.dtb" Resources/DTBs/dada.dtb
# An explicitly supplied prior fixed checkout can provide matching tool caches.
# Copy only absent caches with identical dependency definitions; update verifies
# their state again. Never modify the prior checkout or replace an existing cache.
dependency_cache_commit="${DADA_DEP_CACHE_COMMIT:-}"
if [[ -n "$dependency_cache_commit" ]]; then
  [[ "$dependency_cache_commit" =~ ^[0-9a-f]{40}$ ]]
  cache_bin="/root/dada-woa-environment/restart/$dependency_cache_commit/Mu_Basecore/BaseTools/Bin"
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
  python3 Platforms/Xiaomi/dadaPkg/DeviceBuild.py --setup -t RELEASE
  python3 Platforms/Xiaomi/dadaPkg/DeviceBuild.py --update -t RELEASE
} 2>&1 | tee "$log_dir/environment.log"
if ! python3 build_uefi.py -d dada -r RELEASE > "$log_dir/build.log" 2>&1; then
  grep -E 'error:|error [0-9]|CRITICAL|Exception' "$log_dir/build.log" | tail -n 20 || true
  exit 1
fi
printf '%s\n' "dada RELEASE build completed; full output saved in $log_dir/build.log"
cp dada.img "$artifact_dir/boot.img"
cp Build/dadaPkg/RELEASE_CLANGPDB/FV/DADA_UEFI.fd "$artifact_dir/DADA_UEFI.fd"
cp BootShim/BootShim.bin "$artifact_dir/BootShim.bin"
sha256sum "$artifact_dir/boot.img" "$artifact_dir/DADA_UEFI.fd"
