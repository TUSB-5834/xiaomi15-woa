# Adreno UMD (`qcegparm64x.dll`) 官方原神 DX11 游戏配置启用记录

## 1. 背景与发现
离线分析高通 UMD 游戏配置模块 `qcegparm64x.dll`（与设备 `C:\Dada\M3\vulkan\qcegparm64x.dll` SHA-256 一致：`ffa6a3e5f2f3e5e7f64acbce224e252c3b66621eb74a06b3eda49da35ea5a8e6`）发现：

- 高通内置 DX11 游戏配置表（`0x1803e3df0`）中包含国际服 **`genshinimpact`**（CRC-64 `0xf0e22c2a3de2fbbb`，246 字节 protobuf blob 位于 `0x1802d9530`），但**未收录国服 `yuanshen`**（CRC-64 `0x82a6d97218bf19a1`），也没有 alias 映射。
- 因此国服 `YuanShen.exe` 启动时完全吃不到高通官方为原神准备的 DX11 渲染与多线程着色器编译优化。
- 解密（256 字节循环 XOR key 位于 `0x1802e8600`）后，`genshinimpact` 的 `GraphicsProfilePrivate` 包含 5 项 DX11 配置：
  1. `RenderMode = DirectRender`（直渲染模式，避免移动端默认 Binning/GMEM 额外开销）
  2. `EnableShaderCompilationThreadPool = TRUE`
  3. `NumThreadsForShaderCompilation = 4`
  4. `EnableMTShaderCompilation = TRUE`
  5. `EnableStageShaderCompilation = TRUE`

## 2. 外部配置加载机制（零魔改 UMD、无需重启系统）
`qcdx11arm64xum.dll` 在创建 DX11 设备时调用 `qcegparm64x.dll!ApplyApplicationProfile`（`0x180004f40`），其无条件执行 `AppProfApplyNonEmbeddedProfiles`（`0x1800061c0`）：

1. 读取 `HKCU\Software\QCOM\AdrenoControlPanel\ProfilePath`（`REG_SZ`）。
   - 小米 15 设备上该值已指向：`C:\Users\night\AppData\Local\Packages\AdrenoControlPanel_qej3vay549n00\LocalState\AppProfiles`。
2. 调用 `GetModuleFileNameW(NULL)` 转 UTF-8（保留大小写），并以 `CreateFileW` + `GetFileTime(..., &ftCreation, NULL, NULL)` + `FileTimeToSystemTime` 格式化 UTC 创建时间为 `"%02d/%02d/%d %02d:%02d:%02d:%03d"`（`MM/DD/YYYY HH:MM:SS:mmm`）。
3. 拼接 `"<full_utf8_path> <timestamp>"`，用 `0x1802f2df0` CRC-64 表（初值 `0xFFFFFFFFFFFFFFFF`）计算 64 位无符号十进制哈希 `<decimalHash>`。
4. 提取不含 `.exe` 后缀的进程名 `<appName>`（保留大小写），打开：
   `<ProfilePath>\<appName>-<decimalHash>.bin`（连接符为 `-`）。
5. **避坑 1（MSVC 文本模式 `0x1A` 截断）**：`qcegparm64x.dll` 使用 `fopen(path, "r")` 文本模式读取 `.bin`，而高通原始 246 字节 `genshinimpact` blob 第 193 字节恰好是 `0x1A`（Ctrl+Z EOF），直接复用会被截断导致 protobuf 解析失败。
6. **避坑 2（`GraphicsProfilePrivate` 内部 CRC-64 校验）**：`0x180007744..0x180007810` 会对反序列化后的 `GraphicsProfilePrivate`（清空 field 4 后重新序列化）重新计算 CRC-64 并与 field 4 比对，不匹配会静默跳过全部配置。
7. **解决方法**：重排 5 条 `KeyValuePair` 顺序并重新计算合法的 field 4 CRC-64（`0xc4ac924ede8447d5`），生成 **247 字节、不含 `0x1A` 且不含 `0x0D`** 的完全等价 `GraphicsProfiles` blob。

## 3. 真机部署与实测验证
- 目标可执行文件：`\\192.168.2.137\Game\miHoYo Launcher\games\Genshin Impact Game\YuanShen.exe`
- UTC 创建时间：`08/12/2026 02:55:14:513`
- 计算结果：`CRC-64 = 0x0b001f847bfd1d61`（十进制 `792668188293537121`）
- 部署路径：
  - 生效路径：`C:\Users\night\AppData\Local\Packages\AdrenoControlPanel_qej3vay549n00\LocalState\AppProfiles\YuanShen-792668188293537121.bin`（247 字节）
  - 备份路径：`C:\Dada\M3\profiles\YuanShen-792668188293537121.bin`
- **真机端到端验证**：编译 ARM64 测试程序 `EgpVerify.exe`，将同一份 247 字节 `.bin` 复制为 `EgpVerify-<hash>.bin` 后直接调用设备上的 `C:\Dada\M3\vulkan\qcegparm64x.dll!ApplyApplicationProfile`（`API=2` DX11）：
  ```text
  [EGP APPLIED] EnableShaderCompilationThreadPool = TRUE (isPrivate=1)
  [EGP APPLIED] RenderMode = DirectRender (isPrivate=1)
  [EGP APPLIED] EnableStageShaderCompilation = TRUE (isPrivate=1)
  [EGP APPLIED] NumThreadsForShaderCompilation = 4 (isPrivate=1)
  [EGP APPLIED] EnableMTShaderCompilation = TRUE (isPrivate=1)
  TOTAL_APPLIED=5
  ```
  验证全部 5 项官方配置 100% 加载并下发给驱动回调，随后清理临时测试文件。

## 3.1 升级至 7 项 DX11 配置（追加 CPU 侧多线程与着色器优先队列）
核验 `qcegparm64x.dll` 全部 `api=2`（DX11）内置配置后确认：`ForceWriteCombineToWriteBack` 仅属于 DX12（`api=3`），而 **`EnableMultithreading = TRUE`** 与 **`EnqueueShaderCompilationToHead = TRUE`** 为高通 DX11 原生支持的 CPU 侧优化项。
- 生成 7 项等价配置（317 字节，无 `0x1A`/`0x0D`，合法内部 CRC-64 `0xd756c7cf19376063`）并覆盖部署至 `YuanShen-792668188293537121.bin`（原 5 项官方版备份于 `C:\Dada\M3\profiles\YuanShen-792668188293537121.official5.bin`）。
- 真机 `EgpVerify.exe` 实测 `TOTAL_APPLIED=7`，全部 7 项通过 `qcegparm64x.dll` 下发。


## 4. Snapdragon Control Panel 异常分析
- 启动报“参数错误”（`0x80070057`）：`C:\Program Files\WindowsApps\AdrenoControlPanel_2026.3.0.0_arm64__qej3vay549n00\microsoft.system.package.metadata` 下缺少合并 PRI 文件，且 `WindowsApps` 目录权限存在继承的 `Everyone:(F)`，导致 `Add-AppxPackage -Register` 在 `PackagesInUseClosed` 阶段返回 `0x80070005`。
- 即使界面可打开，其日志（`SnapdragonControlPanel.txt`）亦证实因小米 15 GPU ACPI ID 为 `ACPI\QCOM0F36\0`（缺少 `DEV_`/`SUBSYS_` 字段），`AdrenoGameSettings.GamesConfig` 无法初始化；但 `qcegparm64x.dll` 外部 `.bin` 加载机制完全不依赖 Control Panel 进程运行。
