# dada 固件与校准打包套件

本目录保留 `night/dada-fix` 的固件打包工具。所有设备操作都需由用户在 Android root 环境明确执行；电脑端驱动构建/签名使用 Rust `dada-cli`。

- `extract_dada_fw.sh`：提取通用固件、本机校准和 Windows 目录覆盖层。
- `extract_device_calib.sh`：只提取本机校准、标识与调制解调器数据。
- `apply_windows_overlay.sh`：将已提取的覆盖层复制到指定的已挂载 Windows 根目录。
- `build_offline_drivers.sh`：以预备的 `base-drivers/` 为输入，将本机数据注入独立 `dada_firmware` 扩展包，仅重签该固件包。
- `setup_firmware.sh`：放入本地 `dada_firmware/` 目录，交互检查、补齐、清理校准或重签；保留分支的 FUSE 路径处理。
- `dada-pack-cat.c` / `dada-pack-cat-arm64`：无 Python 依赖的 INF 生成及 CAT 签名工具；重名文件使用确定性名称避免 INF 冲突。
- `dada_firmware.inf`：固件扩展 INF 模板；GPU/VPU 固件使用驱动子仓的 `qcadreno181_umd.inf` 扩展包。

## 准备自包含固件包

仅在被 Git 忽略的本地目录（例如 `artifacts/firmware-private/`）组装以下结构：

```text
dada_firmware/
├── setup_firmware.sh
└── tools/
    ├── dada-pack-cat-arm64
    ├── dada_firmware.inf.tpl  # 来自本目录的 dada_firmware.inf
    ├── dada-test.der         # 自己的测试证书（DER X.509）
    └── dada-test-key.der     # 对应 RSA 私钥（DER PKCS#1）
```

签名材料必须由包的持有人在本地提供。可用 OpenSSL 将本地 `dada-cli` 使用的 PEM 证书/私钥转换为所需格式：

```bash
openssl x509 -in /private/dada-test.pem -outform DER -out /private/dada-test.der
openssl rsa -in /private/dada-test-key.pem -traditional -outform DER -out /private/dada-test-key.der
chmod 600 /private/dada-test-key.der
```

复制工具及签名材料后，在 Android root 下运行 `sh /path/to/dada_firmware/setup_firmware.sh`。无参数会显示菜单，`--help` 显示选项；具体数据布局与清理行为以脚本说明为准。固件、单机校准和私钥不得提交进源码仓库或公开驱动发布包。

电脑端可用 `cc -O2 dada-pack-cat.c -o dada-pack-cat-host` 编译同一源码，对模拟文件验证 INF/CAT 生成；Android 的执行文件需使用 ARM64 Linux/Android 工具链构建。
