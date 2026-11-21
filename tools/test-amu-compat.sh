#!/usr/bin/env bash
set -euo pipefail
source_project="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
project_dir=/mnt/dada-woa
mkdir -p "$project_dir"
if ! mountpoint -q "$project_dir"; then
  mount --bind "$source_project" "$project_dir"
fi
[[ "$(stat -c '%d:%i' "$source_project/AGENTS.md")" == "$(stat -c '%d:%i' "$project_dir/AGENTS.md")" ]]
mkdir -p "$project_dir/build" "$project_dir/logs/restart-build-r13"
cc -Wall -Wextra -Werror -fsanitize=address,undefined \
  "$project_dir/sources/uefi-sm8750-woa/Platforms/Xiaomi/dadaPkg/Tests/AmuMatchTest.c" \
  -o "$project_dir/build/dada-amu-match-test"
"$project_dir/build/dada-amu-match-test" "$project_dir/artifacts/amu-compat-26100/ntoskrnl.exe" \
  | tee "$project_dir/logs/restart-build-r13/amu-predicate-test.txt"
