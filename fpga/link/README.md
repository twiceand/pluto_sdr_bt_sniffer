# NANO HR Follow · 自有心率板单连接接收

独立于 [S5 自动扫描](../scan/README.md) 的接收版。只跟踪 src/hr_link.c 中的实验板（随机 AdvA `fb:95:41:d4:32:26`），不发送包、不主动建连。必须先在主广播信道收到 CRC 正确且参数有效的传统 CONNECT_IND；不从半途流量猜测连接参数。普通 Auto Scan 和固定信道模式不启用跟踪。

## 使用

- 连接版 PL 和配套驱动都加载后，重新启动 Wireshark，选择 **PlutoSDR_BLE** → **PlutoSDR BLE HR Follow**。开始抓包后再从手机重连实验板、使能心率通知。Device 保持 All 或选实验板；它是 PC 过滤器，不控制硬件连接目标。单射频分时扫描会错过在别的信道发出的建连请求。若看不到请求，先检查广播是否在列表中，再重新建连。
- 显示过滤：`btle.advertising_header.pdu_type == 5`、`btle.data_header.llid`、`btle.control_opcode`、`btl2cap.cid == 0x0004`、`btatt.opcode == 0x1b`。包详情中查看 `pluto_ble.event` 和 `pluto_ble.direction`。方向是按事件锚点和交替顺序推定，丢包可能导致误判。
- 同一次捕获保留请求和数据。不要先用显示过滤器导出只有 ATT 的子集来做链路验证。达到 supervision timeout、收到终止或加密启动、切到不支持的 PHY 时回到广播。支持双方共同切换 LE 1M / 2M，不支持非对称 PHY、Coded、扩展建连、已加密数据和多连接。

## 复现步骤

在仓库根目录使用当前 Python 环境和 [NANO 构建依赖](../../docs/NANO.md)。设置 BTLE_HDL_ROOT 为已封装的 ADI v0.39 HDL 临时副本。不能混装 CLG225 或 S5 模块；唯一加载目标是 build/nano-link-v2。旧的 build/nano-link 是分片尾包修正前的开发产物，禁止加载。

~~~powershell
.\fpga\link\test.ps1
.\.venv\Scripts\python.exe -B fpga/link/build_link.py --implement
.\fpga\link\test_receiver.ps1
.\.venv\Scripts\python.exe -B scripts/check_link.py
.\fpga\link\test_receiver.ps1 -EdgeCases
.\.venv\Scripts\python.exe -B scripts/check_link.py --edge
wsl.exe -d Ubuntu --exec bash scripts/build_nano_ram_driver.sh --link
.\.venv\Scripts\python.exe -B scripts/nano_spi_iq.py --link --audit
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
~~~

首次加载前关闭现有捕获，断电重连回隔离系统，确认端口号。仅在离线审核通过后执行 RAM 加载，以下 COM9 为示例。板端处于活动状态时不热切换 PL。回退：断电恢复隔离系统，再按 S5 操作。

~~~powershell
.\.venv\Scripts\python.exe -B scripts/nano_spi_iq.py --link --load --port COM9
.\.venv\Scripts\python.exe -B -m host.spi_iq
.\.venv\Scripts\python.exe -B -m host.extcap --extcap-interfaces
# 二选一：自动判定空口抓包，或自行保存原始 PCAPNG
.\.venv\Scripts\python.exe -B scripts/check_hr_follow.py --seconds 60
.\.venv\Scripts\python.exe -B -m host.capture --live --channel follow --duration-s 60 --quiet -o "build/hr-$(Get-Date -Format yyyyMMdd-HHmmss).pcapng"
~~~

## 数据路径与实现边界

1. [板端校准](calibrate.inc)：开始时 PS 保存 RX 档 0–4，逐一校准 CH0–36，通过 AXI 0x230 写入 37 × 16 字节。0x234 的高 24 位识别 LNK，低位仅在整表写齐后允许置位。退出时恢复。频率索引 0/12/39 为主广播；数据信道 0–10 对应索引 1–11，11–36 对应 13–38。
2. [跟踪器](rtl/link_tracker.v)：16 MHz AA 时钟，首窗起点按前后 AA 相对时间换算，首个有效包重定锚。比下个事件锚点提前 500 µs 申请切换。用 [CSA](rtl/link_csa.v) 计算选择与重映射；按 instant 应用信道图、连接参数和 PHY 更新。机制参考 [Bluetooth Core Vol 6 Part B](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core_v6.3/out/en/low-energy-controller/link-layer-specification.html) 与现有 [nRF 实验链路](https://github.com/twiceand/zephyr/blob/3bdb8b2446aba1a93f10dc47906e0c86aabe5e9e/samples/bluetooth/sniffer/src/hr_link.c)。
3. [调谐](rtl/link_tuner.v)：保留主广播档 0–2，每跳向非活动档 3/4 交替写入校准值，修正同 ALC 冲突，检查档号和 PLL 锁定，稳定后重新允许 IQ。PS 不逐跳发命令。500 µs 是设计提前量，不是板测延迟。
4. [接收核适配](build_link.py)：分离暂存 RTL，切换 AA、CRCInit、信道 0 去白化及采样相位步进。保留 64 字节槽。数据 flags[7] 表示 LL、[6] 表示 2M、[5:4] 方向 0/1/2 未知/中心/外设、[3] 后续分片、[1:0] CRC 标记。phase[5:3] 为分片编号；epoch 高 16 位为轮次低字，低 16 位为事件号。第一个分片序号记为整包 Seq。每槽最多 42 字节，一帧最多 7 槽；只在最后一个握手后重新启动接收。
5. [主机重组](../../host/link.py)先检查连续性、分片元数据、连接上下文并独立复核 CRC，使用原始 AA、方向、PHY 和硬件时间封装 LINKTYPE 256。Wireshark 原生解析 LL、L2CAP、ATT。硬件槽分片不同于 L2CAP 分片，后者由 Wireshark 重组。工具栏筛选不改变跟踪上下文。

## 构建标识与时序

2026-12-31，修复版 bitstream SHA-256 为 `b2d30acdd26c49cf0c8192a32623125406d71cb403adb5b69809f9a1a7f00d8f`。配套 ARM 模块 SHA-256 为 `7eff669f0b1fb83e69665402ac67bdeb7bb9b5cdaab4cc0df4163eb3ab249dc1`。内部布线后 WNS +1.276 ns、WHS +0.009 ns，使用 10,221 LUT（58.07%）、16,775 FF（47.66%）、5.5 BRAM、49 DSP。审核核对 108 个 PS 和 35 个 PL 引脚；66 个原有 DMA Critical 端点全部匹配，无新增，路径最小余量 +6.941 ns。校验清单（`build/nano-link-v2/verified.json`）。板级射频建立保持、真实锁定稳定时间、丢帧率仍需实测。

计划信道随 toggle 送到 AXI 域，先等待关门和计算完成，再等待 15 个 AXI 周期，最后执行档加载与锁定检测。多位计划总线有 CDC-6 提示，不能将各位同步器当作独立有效信号。原有阶跃字、广播档和 RSSI 邮箱也按时序握手使用。额外假设是配置与计划值在调谐期间保持稳定；失锁、异常停止需单独做板测。

## 验证证据

- [NANO 空口实测](../../docs/NANO.md)：已安装的 HR Follow 接口在 62 秒内捕获 3 个目标 CONNECT_IND，全部跟到 LL、L2CAP 和 ATT（共 16 帧通知）。实测文件（`build/hr-link-1798654847388006800.pcapng`） 从第 180 帧查看，显示过滤器 `btle.advertising_header.pdu_type == 5 || btle.control_opcode || btatt`。如果只用 `btle.advertising_address` 过滤，数据信道帧没有该字段，会被隐藏。

- XSim：1,596 组选频输入；窗口、计数回绕、map、连接参数、PHY 更新、加密回退以及动态档加载。另用 nRF 实验室历史数据对照参考算法：同一 AA 的 9,083 条记录、1,513 个事件覆盖 37 个信道，选频不符为 0；按该连接的 CRCInit 对 9,083 条记录逐帧复算 CRC，转换 nRF RXCRC 位序后全部一致。此为对照，不是 SDR 实测。
- 主场景仿真 PCAPNG（`build/sim-link-20261231-014308-923114.pcapng`）：真实 RTL、XPM FIFO、AXI 数据槽，射频与 USB 用模型替代。CH38 建连 → CH15 事件 0 → CH26 事件 1 → CH36 事件 2，切换 2M 并终止回扫。12 槽重组为 6 帧，TShark 识别 3 个 LL Control、2 个 CID 4 上的 ATT 通知，0 个畸形帧。
- 边界仿真（`build/sim-edge-20261231-014832-349619.pcapng`）：CSA1 稀疏图、重复 CH0、空 PDU、1M 和 2M 长包；18 槽重组为 6 帧。255 字节载荷用于验证槽容量边界，不代表对端已协商该数据长度。硬件验证必须以带真实广播和数据的 LIVE_HR_FOLLOW_PASS 为准，FILE_LAYERS_PASS 不算。
