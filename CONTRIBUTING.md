# 贡献与开发流程

## 分支与子模块

主仓库及两个子模块（`sources/woa-dada`、`sources/uefi-sm8750-woa`）统一在 **`main`** 分支集成维护。克隆或同步工作区：

```bash
git switch main
git submodule update --init --recursive
git -C sources/woa-dada switch main
git -C sources/uefi-sm8750-woa switch main
```

子模块指针决定了可复现的构建输入，更新指针前请先核对子仓提交记录与差异。

## 验证与提交规范

1. **构建与测试**：改动驱动后使用 `dada-cli test <模块>`（或 `make test`）运行主机 ASan/UBSan 回归；涉及 GPU 时运行 `make check-gpu`。主仓保持零 `.py` / `.ps1`，新增构建与签名功能接入 `tools/dada-cli/`；Android 固件打包脚本保留在 `tools/dada-fw-kit/`。
2. **严禁提交私有或专有文件**：原厂固件（`adsp*`、`modem*`、`CAMERA_ICP*`、`gen80000_zap.mbn`、`vpu35_4v.mbn` 等）、单机校准文件（`lightSensorCali.json`）、设备日志、Windows ISO/WIM、构建产物与签名私钥必须放在被 `.gitignore` 忽略的本地目录。
3. **提交顺序**：涉及子模块改动时，先提交子模块，再在主仓库更新子模块指针及配套工具/验证记录。提交前检查 `git status` 与 `git diff --check`。
4. **详细指南**：完整的工具链安装、跨设备分区布局适配、驱动传输与回滚流程请阅读 [docs/DEVELOPER_GUIDE.md](docs/DEVELOPER_GUIDE.md)。

## 远程推送

推送前须先推送已变更的子模块（`sources/woa-dada` / `sources/uefi-sm8750-woa`），再推送主仓库，确保主仓库记录的子模块提交在远程可访问。
