#!/system/bin/sh
# Read-only Android baseline. Never writes USB/PMIC registers or changes roles.
set -eu
output="${1:?Pass a dedicated output directory}"
case "$output" in /data/local/tmp/dada-otg-20[0-9]*) ;; *) exit 2 ;; esac
mkdir -p "$output"
test ! -e "$output/started.txt"
mount_path="$output/debugfs"
mkdir -p "$mount_path"
mounted=0
cleanup() {
  if test "$mounted" = 1; then umount "$mount_path"; fi
}
trap cleanup EXIT HUP INT TERM
echo "$$" > "$output/pid.txt"
date > "$output/started.txt"
if mount -t debugfs -o ro debugfs "$mount_path"; then mounted=1; fi

snapshot() {
  phase="$1"
  date > "$output/$phase-time.txt"
  for attr in data_role power_role port_type power_operation_mode orientation; do
    path="/sys/class/typec/port0/$attr"
    if test -f "$path"; then echo "$attr"; cat "$path"; fi
  done > "$output/$phase-typec.txt"
  if test "$mounted" = 1; then
    cat "$mount_path/gpio" > "$output/$phase-gpio.txt" 2>&1 || true
    cat "$mount_path/regmap/0-07/registers" > "$output/$phase-pmih0108-registers.txt" 2>&1 || true
  fi
  for device in /sys/bus/usb/devices/*; do
    test -f "$device/idVendor" || continue
    echo "$device"
    for attr in idVendor idProduct product manufacturer speed bDeviceClass bNumConfigurations; do
      test ! -f "$device/$attr" || { echo "$attr"; cat "$device/$attr"; }
    done
  done > "$output/$phase-usb.txt"
  dmesg | grep -Ei 'otg|boost|ovp|ucsi|usb [0-9]+-|eUSB2|typec' | tail -n 160 > "$output/$phase-kernel.txt" || true
}

snapshot computer
echo ready > "$output/ready.txt"
count=0
while test "$count" -lt 180; do
  if grep -q '\[host\]' /sys/class/typec/port0/data_role &&
     grep -q '\[source\]' /sys/class/typec/port0/power_role; then
    sleep 3
    snapshot keyboard
    sleep 10
    snapshot keyboard-settled
    cleanup
    mounted=0
    echo 'captured Android host/source keyboard state' > "$output/done.txt"
    exit 0
  fi
  sleep 1
  count=$((count + 1))
done
snapshot timeout
cleanup
mounted=0
echo 'timeout: host/source not observed' > "$output/done.txt"
