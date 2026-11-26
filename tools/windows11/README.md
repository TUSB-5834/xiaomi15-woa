# Dada Windows 11 Preparation

Run preparation commands from the unified `night/dada-fix` checkout at
`~/AI/Codex/WOA/xiaomi15-woa`. The output is an offline system
partition image; preparation does not contact the phone or change its boot store.
Device writes require explicit installation authorization; the user approved the
initial install and, on November 24, a clean reinstall with the known setup fixes.

The source is the verified Microsoft ARM64 Chinese ISO, media build
26300.9457, Professional index 3. Its kernel, UFS driver, and Windows loader match
the binaries already booted with R43. Live SSH inspection on November 24 verified
desktop boot, completed OOBE, running touch/WLAN drivers, and WLAN DNS/public TCP
connectivity. Kernel and installed driver hashes match the deployment. Later
online updates validated battery reporting, Bluetooth pairing, buttons, CPU
frequency control, brightness and fixed 60/90/120 Hz modes. GPU acceleration,
audio, complete charging management and sleep/resume remain incomplete or
unvalidated. Component validation JSONs distinguish these later results from
the initial deployment. Raw device evidence remains local.

```bash
LD_LIBRARY_PATH=environment/tools/lib/x86_64-linux-gnu:environment/tools/usr/lib/x86_64-linux-gnu \
PYTHONPATH=environment/tools/usr/lib/python3/dist-packages \
environment/venv/bin/python3 tools/prepare-dada-windows11.py \
  --iso /mnt/e/others/Windows11_Client_arm64_zh-cn_26300_9457.iso \
  --source artifacts/dada-windows11-reinstall/source-media/install.wim \
  --pe artifacts/dada-wlan-pe14 \
  --bcd artifacts/dada-windows11-reinstall-evidence/BCD \
  --output artifacts/dada-windows11-next/package
```

Use a fresh output directory. The tool verifies source hashes, signed driver
packages, installed payloads, NTFS boot sectors, and the complete gzip round trip.
By default it derives the 4Kn filesystem size and starting sector from
`storage.layout.json`; other developers whose ESP/Windows partitions are not
`sda35`/`sda36`, have different sizes, lack an `ios` partition (`"preserve": []`),
or use 256GB/1TB UFS devices can export a template with `tools/audit_dualboot_layout.py`
and pass `--layout <my-layout.json>` (along with `--touch-signed`, `--wlan-signed`,
`--wlan-helpers`, `--cert`) to both `prepare-dada-windows11.py` and
`prepare-dada-windows11-deployment.py`. Full step-by-step instructions (including
the direct WinPE `dism`/`wimlib` + `bcdboot` workflow) are documented in
[`../../docs/DEVELOPER_GUIDE.md`](../../docs/DEVELOPER_GUIDE.md).
The older full Windows tools contain obsolete hardcoded geometry and are unsuitable
for the current partition layout.

For a reinstall, pass a freshly collected, clean current BCD with `--bcd` and
use a new output directory such as `artifacts/dada-windows11-reinstall/package`.
The existing full Windows loader is accepted only if it already targets the
recorded NTFS partition. Preparation marks the BCD as a system store and rejects
sources with non-pristine setup flags. Before packaging it verifies that Panther
contains only `unattend.xml`, with no old blackboard or logs. Deployment rejects
packages without these checks and removes obsolete BCD transaction logs when
installing the clean committed hive.

The image contains the tested touch package, WLAN13 package, seven device firmware
files, public test certificate, and ARM64 diagnostics. Specialize setup installs
touch first, waits for its service, then installs WLAN. It checks ACPI identities
and the physical disk before importing the certificate. An invalid system clock
is corrected using the installation script's timestamp. WLAN service start and
network diagnostics run asynchronously after the first login, outside specialize.
`C:\Dada\finish-wlan.cmd` can also be run from an elevated desktop console.
Setup creates no account
or password; complete initial account setup with USB input available.

`prepare-dada-windows11-deployment.py` produces a local installation plan and guarded
Android script. After explicit approval, installation replaces only `sda36` and
updates BCD. The ESP test PE, other EFI files, Android, iOS, and GPT boundaries remain.
No ESP or header backup is created. Stale BCD or PE hashes stop the installation.

After verified installation, manually start the accepted R49 `boot.img` and select
`Xiaomi 15 Windows 11 Pro ARM64`. `Dada Touch R35 test PE` remains available for
diagnostics. Setup may restart; if it returns to Android, manually start R49 again.
First-boot logs are in `C:\Dada\logs` and copied to `EFI\DADA\WIN11\logs` when
the guarded ESP lookup succeeds. Validate replacement kernels against UEFI before
applying kernel updates.

If first-boot setup fails in `spbcd.dll` with `BCD: File is not system store`,
the BCD root `Description\System` DWORD must be `1`. A bootable PE store alone
does not establish this marker; new images now validate it during preparation.

After that repair, `Could not locate saved 'MainQueueOnline'` indicates a stale
`C:\Windows\Panther\SetupInfo` blackboard. The installed ARM64 `winsetup.dll`
checks this file's existence to choose continuing versus fresh setup. Resetting
only `SetupType` and `GeneralizationState` leaves it on the continuing path.
For this exact failure before a personal profile exists, stage `fix-setup.cmd`
at `ESP:\EFI\DADA\WIN11\fix-setup.cmd`. From the full Windows error screen,
press Shift+F10, assign the verified ESP a free drive letter, and run the script.
It retains the failed blackboard and spool with `.dada-failed-queue` names,
removes retry markers, and records `C:\Dada\logs\setup-repair3.txt`. Restart
manually only after `DADA_SETUP_FRESH_QUEUE_READY_V3` appears. The device attempt
could not rename the file because setup still held it open. Do not keep retrying
this live repair; a clean reapplication of the verified image was requested.
The clean reinstall subsequently completed specialize/OOBE and passed live WLAN
validation. The accepted installation package was checksum-verified and archived
at `/mnt/d/AI/xiaomi15-woa-win11-wlan-20261124`; obsolete image/build outputs were
removed while retaining R43, current driver packages, PE14, sources, and evidence.

Windows enumerates all six UFS LUNs (Linux `sda`..`sdf` = Disk 0..5) and
auto-assigned `D:` to Android `modem_a` (Disk 4 partition 7, basic-data GPT type,
FAT). `hide-android-firmware-drive.ps1` (dry run by default, `-Apply` to change)
verifies Disk 0 is the C: system LUN and Disk 4 partition 7 is `modem_a`, then
removes the letter, sets Windows read-only on Disk 1..5 and disables their disk
devices (`ConfigFlags=1`, effective after the next manual restart). Only Windows
registry state changes; no GPT or partition content is written. Applied on
2026-11-26 to R49 Windows (log `C:\Dada\logs\hide-android-luns.json`).
`restore-android-firmware-drive.ps1 [-ClearReadOnly]` re-enables the devices.
Disk 0 (`sda`, also holding Android partitions) stays writable: never run
partition tools on it and avoid in-place feature upgrades.
