# Dada Development Workflow

## Working branch

All subsequent fixes use `night/dada-fix` in this repository and both source
submodules. The branch starts from each repository's `fix/dada-display` baseline.
Keep earlier feature branches for history; continue new repairs on the unified
branch. LTPO experiments remain on `fix/dada-ltpo`.

The active local checkout is `/home/night/AI/Codex/WOA/xiaomi15-woa`.
Run all development commands there. Use ordinary checkouts for the parent and
source submodules; do not create separate worktrees for subsequent repairs.
The former worktree and top-level migration backup directories have been
removed. Historical local build receipts retain their originally recorded paths;
use the primary checkout for all new builds and repairs.

After checking for local changes, switch an existing checkout with:

```bash
git switch night/dada-fix
git submodule update --init --recursive
git -C sources/woa-oneplus-ace5-pro switch night/dada-fix
git -C sources/uefi-sm8750-woa switch night/dada-fix
```

The submodule commits recorded by the parent define reproducible inputs. Review
pointer changes explicitly; do not replace them with an unreviewed remote tip.

## Validation and commits

Use the component's existing host tests and build verifier. Keep device logs,
firmware files, Windows media, signed outputs and private keys in ignored local
directories. Record tested source commits and payload hashes in validation JSON.
Host checks and hardware acceptance are separate results.

For submodule changes, commit the affected child first, then update its commit
and branch in `sources.lock.json`. Commit the parent pointer together with its
tools, validation records and documentation. Run `git diff --check` in each
affected repository and inspect the staged files before committing.

Current stable device inputs are R49 and display driver `26.11.24.20`. Driver
updates normally install within Windows; system image preparation is a separate
workflow documented in `tools/windows11/README.md`. For the complete team guide
covering host environment setup, exact tool versions, UEFI/driver/OS build
pipelines, non-`sda35`/`sda36` partition layout adaptation, driver deployment,
testing and multi-stage rollback, see [`docs/DEVELOPER_GUIDE.md`](docs/DEVELOPER_GUIDE.md).

## Remote publication

Every push requires the user's explicit consent, including pushes of source
submodules. This branch is local until publication is authorized. Publish the
child commits before the parent that references them. Keep commit messages
focused and describe the resulting behavior and verification.
