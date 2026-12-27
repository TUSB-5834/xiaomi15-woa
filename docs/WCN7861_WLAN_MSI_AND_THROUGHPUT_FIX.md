# WCN7861 Wi-Fi (`dada_wlan.sys` `26.12.14.1`) 中断卡死修复与吞吐/延迟优化记录

- **日期**：2026-12-14
- **平台**：Xiaomi 15 (`dada`, SM8750 / WCN7861 PEACH, `ACPI\DADW7861`), Windows 11 ARM64 `26300.9974`
- **驱动版本**：`dada_wlan.sys` `26.12.02.1` → **`26.12.14.1`**（`oem144.inf`，commit `4f548bb`）

---

## 1. 问题现象与根因

用户反馈 5GHz Wi-Fi（802.11ac 协商速率 866.7 Mbps，RSSI -65 dBm）下 Moonlight 串流卡顿、上传极慢。实测修复前基准：
- **局域网 Ping**：`14 ms → 34 → 55 → 78 → 98 → 124 → 24 ms` 周期锯齿（平均 `68.7 ms`，最大 `156.9 ms`）；
- **TCP 上传（手机 → 电脑）**：**`3.39 Mbps`**；
- **TCP 下载（电脑 → 手机）**：`64.10 Mbps`；
- **UDP 上传（1300B Moonlight 同款包）**：`38.99 Mbps`（每 100 ms 间歇突发停顿）。

通过 `\\.\DadaWlanDiag`（IOCTL `0x00222004`）实测确认核心根因：
1. **硬件 MSI 中断（`IRQ 173`）永久卡死**：`interrupts` 长期停在 `7,784`（5 分钟内、30 次 ping 与 2 MB 连续传输期间增量为 `+0`）。
   - `WcnEvtIsr`（[driver.c](../sources/woa-oneplus-ace5-pro/src/qcom-wlan/driver.c)）写 `DBI_MSI_INTR0_STATUS`（W1C）后未做回读屏障即返回，电平触发线未在 GIC EOI 前退下会导致虚假重入并返回 `FALSE`，长期累积触发 Windows HAL 中断风暴屏蔽；且未主动关闭/清空 DWC MSI Controller 1..7。
   - 中断失效后，工作线程退化为依赖 `WcnWait(Dev, 100)` 每 **100 ms** 超时轮询一次，直接制造了 100 ms RTT 锯齿与 3.39 Mbps TCP 上传天花板。
2. **热路径多余的每包全缓冲区清零**：
   - `stage7-dp.c` 在每包 TX 完成（`DtxDone`）时执行 `RtlSecureZeroMemory(..., 2048)`，在每包 RX 回收（`Drefill`）时执行 `RtlZeroMemory(..., 2048)`；
   - `stage8-queue.cpp` 在持有 `S->Lock` 自旋锁期间对每包普通数据帧执行 `RtlSecureZeroMemory(..., 1540)`。
3. **副卡次要 STA（`WLAN 4`）每 60 秒离线扫描抖动**：
   - 事件日志 `WLAN-AutoConfig/Operational` 显示 `Qualcomm WCN7861 Wi-Fi Adapter #4`（Secondary STA）每 60 秒尝试自动连接 `7Night_5G` 并失败，期间触发跨信道扫描，会造成约 2~3 秒的瞬时吞吐跌落（如从 98 Mbps 短暂掉到 ~2 Mbps）。

---

## 2. 核心修复与优化（`26.12.14.1`）

1. **DWC MSI 中断防挂死与守护**（[driver.c](../sources/woa-oneplus-ace5-pro/src/qcom-wlan/driver.c)）：
   - 初始化阶段关闭并清除 DWC MSI Controller 1..7（`0x834..0x884`）；
   - `WcnEvtIsr` 改为最多 8 轮循环排空 `DBI_MSI_INTR0_STATUS`，返回前强制执行 `(VOID)WcnDbiRead(Dev, DBI_MSI_INTR0_STATUS)` 回读屏障，确保电平线在 GIC EOI 前彻底拉低；
   - `WcnThread` 在超时唤醒时检查并自愈 `DBI_MSI_INTR0_ENABLE / MASK / STATUS`。
2. **活跃数据路径自适应唤醒与 Burst 排空**（[driver.c](../sources/woa-oneplus-ace5-pro/src/qcom-wlan/driver.c)、[wcn7861.h](../sources/woa-oneplus-ace5-pro/src/qcom-wlan/wcn7861.h)）：
   - 追踪 `TxInFlight` 与 `LastActivityAt`：空闲时维持 `100 ms` 休眠零额外功耗；活跃收发期间超时兜底降至 `1 ms`，并支持连续最多 3 轮 `WcnStage7DpPoll + WcnStage8Service` 突发排空。
3. **DP 与 NetAdapterCx 热路径优化**（[stage7-dp.c](../sources/woa-oneplus-ace5-pro/src/qcom-wlan/stage7-dp.c)、[stage8-queue.cpp](../sources/woa-oneplus-ace5-pro/src/qcom-wlan/stage8-queue.cpp)）：
   - DP 完成环中断合并阈值从 `8 entries / 64 µs` 调优为 `4 entries / 32 µs`；空环跳过无效 `Dpublish` MMIO 写；
   - TX DMA 槽位改为 `O(1)` 游标分配（`TxCursor`）；
   - 仅对 EAPOL 帧保留完整 `RtlSecureZeroMemory`，普通数据帧免除自旋锁内与 TX 完成时的全包清零；RX 回收仅清零 392 字节硬件描述符头（`S6_QCC_DESCRIPTOR_BYTES`）。

---

## 3. 真机复测对比（小米 15，5GHz `7Night_5G`）

| 指标 | 修复前 (`26.12.02.1`) | 修复后 (`26.12.14.1`) | 提升 |
| :--- | :--- | :--- | :--- |
| 局域网 Ping 延迟 | `68.7 ms` avg (`14~157 ms` 锯齿) | **`3.5~7.8 ms`**（无锯齿） | 延迟下降 **>10×** |
| TCP 上传（手机 → 电脑） | `3.39 Mbps` | **`66.5 ~ 69.9 Mbps`**（`total_retrans=0`） | **20.6×** |
| TCP 下载（电脑 → 手机） | `64.10 Mbps` | **`97.86 Mbps`**（`total_retrans=0`） | **+53%** |
| UDP 上传（1300B） | `38.99 Mbps`（100ms 停顿） | **`76.60 Mbps`**（连续流） | **2.0×** |
| `DadaInterrupts` 中断活跃度 | 卡死 `7,784`（`+0`） | 持续活跃增长（单轮测试 `+29,815`，`runtimeErrors=0`） | 彻底恢复 |
