#!/usr/bin/env bash
# End-to-end demo: scan -> report -> scaffold -> build with qcc -> run on QEMU.
# Steps 1-3 run anywhere (no QNX needed). Steps 4-5 need QNX SDP 8.0 + an mkqnximage QEMU VM.
#   QNX_SDP=~/qnx800 QNX_VM_DIR=~/qnxvm ./demo.sh
set -euo pipefail
cd "$(dirname "$0")"
EX=examples/sensor_monitor
step() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }

step "1. Scan the Linux program"
qnx-port-doctor scan "$EX/linux" --fail-on never

step "2. Reports: HTML + SARIF + Markdown"
qnx-port-doctor scan "$EX/linux" -f html  -o "$EX/reports/linux-report.html"  --fail-on never
qnx-port-doctor scan "$EX/linux" -f sarif -o "$EX/reports/linux-report.sarif" --fail-on never
qnx-port-doctor scan "$EX/linux" -f md    -o "$EX/reports/linux-report.md"    --fail-on never
qnx-port-doctor explain QPD002

step "3. Generate the QNX 8.0 build scaffold for the hand-ported program"
qnx-port-doctor scaffold "$EX" --out "$EX/qnx-build" --name sensor_monitor_qnx \
  --sources qnx/sensor_monitor_qnx.c --scan "$EX/linux" --libs slog2
qnx-port-doctor scan "$EX/qnx"   # the port itself: 0 findings

if [ -z "${QNX_HOST:-}" ]; then
  if [ -n "${QNX_SDP:-}" ] && [ -f "$QNX_SDP/qnxsdp-env.sh" ]; then
    # shellcheck disable=SC1091
    source "$QNX_SDP/qnxsdp-env.sh"
  else
    echo; echo "QNX SDP not found (set QNX_SDP=~/qnx800). Stopping before the qcc build."; exit 0
  fi
fi

step "4a. Build with qcc directly"
qcc -V >/dev/null 2>&1 || true
mkdir -p out
qcc -Vgcc_ntox86_64    -Wall -o out/sensor_monitor_qnx.x86_64    "$EX/qnx/sensor_monitor_qnx.c" -l slog2
qcc -Vgcc_ntoaarch64le -Wall -o out/sensor_monitor_qnx.aarch64le "$EX/qnx/sensor_monitor_qnx.c" -l slog2
file out/sensor_monitor_qnx.* || true

step "4b. Build with the generated CMake toolchains"
"$EX/qnx-build/scripts/build-qnx.sh"

step "4c. Build with the generated QNX recursive make tree"
make -C "$EX/qnx-build/build"

step "5. Run on the QEMU target (mkqnximage)"
ARCH_BIN=out/sensor_monitor_qnx.x86_64
[ "${QNX_VM_ARCH:-x86_64}" = aarch64le ] && ARCH_BIN=out/sensor_monitor_qnx.aarch64le
QNX_VM_DIR="${QNX_VM_DIR:-$HOME/qnxvm}" "$EX/qnx-build/scripts/deploy-qemu.sh" "$ARCH_BIN" 20
