# SPDX-License-Identifier: GPL-3.0-or-later
# Xiaomi 15 (dada / SM8750-AB) Windows on ARM — Zero-Python / Zero-PowerShell Build Entrypoint

CLI := tools/dada-cli/target/release/dada-cli
DRIVER ?= sensors
OUT ?= artifacts/build-$(DRIVER)
SIGNED_OUT ?= artifacts/signed-$(DRIVER)
LABEL ?= r72

.PHONY: help cli list build build-all build-setup sign test check-gpu uefi clean

help:
	@echo "Xiaomi 15 (dada) Windows on ARM — Makefile"
	@echo "  make cli                                        Build zero-dependency Rust CLI (dada-cli)"
	@echo "  make list                                       List all drivers, sign targets, and host tests"
	@echo "  make build DRIVER=qcdxkm8750                    Cross-compile a single ARM64 driver"
	@echo "  make build-all                                  Cross-compile all ARM64 drivers + dada-setup.exe"
	@echo "  make build-setup                                Cross-compile native ARM64 dada-setup.exe"
	@echo "  make sign DRIVER=sensors BUILD=... OUT=...      Test-sign driver PE + generate/verify .cat"
	@echo "  make test                                       Run all 14 host ASan/UBSan regression tests"
	@echo "  make check-gpu                                  Run qcdxkm8750 ABI + WDK + invariant checks"
	@echo "  make uefi LABEL=r72                             Build UEFI firmware boot.img (via tools/build-dada.sh)"

cli:
	cargo build --release --manifest-path tools/dada-cli/Cargo.toml

list: cli
	$(CLI) list

build: cli
	$(CLI) build $(DRIVER) --output $(OUT)

build-all: cli
	$(CLI) build all --output artifacts/build-all

build-setup: cli
	$(CLI) build-setup --output artifacts/dada-setup

sign: cli
	$(CLI) sign $(DRIVER) --build $(if $(BUILD),$(BUILD),$(OUT)) --output $(SIGNED_OUT)

test: cli
	$(CLI) test all

check-gpu: cli
	$(CLI) check-gpu

uefi: cli
	./tools/build-dada.sh $(LABEL)

clean:
	rm -rf tools/dada-cli/target artifacts/_host-tests artifacts/_check-gpu
