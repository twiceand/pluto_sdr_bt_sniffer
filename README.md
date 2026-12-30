# PlutoSDR NANO · BLE Sniffer

在 Zynq FPGA 上接收 BLE，使用 USB IIO 将数据包送入 Wireshark。支持固定信道、三广播信道分时扫描，以及指定 Zephyr 心率板的单条未加密连接跟踪（LE 1M / 2M）。无需硬件即可回放仿真样例。

## 从哪里开始

```powershell
git clone https://github.com/twiceand/pluto_sdr_bt_sniffer.git
Set-Location pluto_sdr_bt_sniffer
.\setup.ps1
```

本项目从 Zephyr 的 `samples/bluetooth/sniffer/pluto_sdr` 子目录独立维护。迁移保留了 58 次提交的文件树、作者、时间和提交说明；路径与父提交变化导致 Git 哈希不同，见[提交对照表](docs/commit-map.tsv)。主机测试不需要完整的 Zephyr 仓库。

以下命令和文档中的本地路径均以 `pluto_sdr_bt_sniffer` 为工作目录。Windows 主机使用 Python 3.12 x64；协议分析需要 TShark，图形界面使用 Wireshark。

| 目标 | 入口 |
|---|---|
| 离线查看 | 用 Wireshark 打开 [AXI 接收示例](examples/iio.pcap)；[更多样例](examples/)来自仿真，不是实机流量。 |
| 安装主机环境 | 运行 [setup.ps1](setup.ps1)，再运行 [install_extcap.ps1](install_extcap.ps1)。进入 [PlutoSDR_BLE 配置](wireshark/PlutoSDR_BLE/)查看。 |
| 构建硬件 | 先按[源码恢复说明](docs/PORT.md)从 [BTLE 增量包](deps/btle-pluto.bundle)恢复依赖，再按板型选择下方工程。 |
| 实时连接跟踪 | 按 [HR Follow](fpga/link/README.md) 加载匹配的 FPGA 和驱动，启动抓包后再连接心率板。普通 Auto Scan 只接收广播信道。 |
| 开发与验证 | [主机接收与协议统计](host/) · [构建与验收脚本](scripts/) · [回归测试](tests/) · [Wireshark 插件](wireshark/) |

主机回归：完成环境安装后运行 `.\.venv\Scripts\python.exe -B -m unittest discover -s tests`，无需板卡或 BTLE 源码。要验证 Wireshark 插件，需安装 TShark。

本目录不包含实机抓包、构建目录、Python 虚拟环境、恢复后的 BTLE 工作树或可直接烧录的固件。文档中的本机实测路径用于定位实验记录，不能当作下载链接。

[BLE Core 5.4 规范对照：协议层、版本、Profile、实测证据与缺口](docs/BLE_SPEC_COMPARISON.md)

[NANO SPI 与 ADC IQ 联调](fpga/spi_iq/README.md) · [FPGA 跳频 Roadmap](docs/FPGA_SCAN_ROADMAP.md) · [FPGA 自主跳频扫描 CH37/38/39](docs/FPGA_SCAN.md) · [扫描版 RTL、寄存器与测试](fpga/scan/README.md)（独立构建）。

> **PlutoSDR NANO 用户请先看 [NANO 实机记录](docs/NANO.md)。** NANO 使用 XC7Z010-CLG400。下方标准 Pluto 方案及 `build/pluto-iio/pluto.frm` 使用 CLG225，引脚分配不同，禁止给 NANO 加载。连接时显示的 Rev.B 来自固件，无法据此选择 FPGA 镜像。

## Wireshark：固定信道、自动扫描与心率板连接跟踪

执行一次 `.\install_extcap.ps1`，重启 Wireshark 并选择配置描述文件 **PlutoSDR_BLE**。安装器同时部署 Extcap、[独立配置](wireshark/PlutoSDR_BLE) 和 [Lua 字段解析器](wireshark/pluto_ble.lua)。仅有旧启动脚本时也需更新一次，原有 nRF 和默认 Profile 不会被替换。

- **PlutoSDR BLE Sniffer** 保留固定信道，默认 CH37。
- **PlutoSDR BLE Auto Scan (advertising only)** 仅在本机发现带 `scan_stream_v2` 属性的 NANO 时出现。双击默认按 37 → 38 → 39 分时扫描，每个信道驻留 10 ms。齿轮可选三信道或任意两信道，驻留时间 1–1000 ms。即使看到 CONNECT_IND 也不跟入连接。
- **PlutoSDR BLE HR Follow** 需要[连接版 PL 和驱动](fpga/link/README.md)。先启动抓包，再用手机重连实验心率板。收到该板有效的 CONNECT_IND 后，FPGA 自动跟踪 CH0–36。可用 `btle.advertising_header.pdu_type == 5 || btle.data_header.llid` 显示建连与数据；仅按 AdvA 做显示过滤会隐藏数据包。三个接口共用射频，不要同时启动。

使用[扫描版构建与加载流程](fpga/scan/README.md)。原始 B3、R3、只带 `scan_test` 的计数驱动和第一版 `scan_stream` 均不会开放自动扫描。不要用 USBPcap 代替此接口。输出包含 CRC 复核通过的广播、扫描响应和 CONNECT_IND，仍过滤 SCAN_REQ。Wireshark 的 btle_rf.channel 0、12、39 分别对应 CH37、38、39。

~~~powershell
# 三信道限时采集；低三位依次控制 37、38、39，掩码 5 仅启用 37、39。
.\.venv\Scripts\python.exe -B -m host.capture --live --channel auto --scan-mask 7 --dwell-ms 10 --duration-s 10 --quiet -o "build/scan-$(Get-Date -Format yyyyMMdd-HHmmss).pcap"
# 在没有其它捕获任务时，用本机 TShark 验证默认扫描、掩码 5 和切回固定信道。
.\.venv\Scripts\python.exe -B scripts/check_scan_stream.py
~~~

### 广播过滤与包列表

在接口工具栏 **Device** 下拉框中按广播地址和 public/random 类型选择目标；默认 **All advertising devices**，点 **Clear** 清空列表并重新发现。选择只影响此后写入抓包文件的记录，不会删掉历史包。SCAN_RSP 可补充下拉列表中的名称；Device Name 列仅显示当前帧自己携带的名称。CONNECT_IND 按 AdvA 而不是 InitA 匹配。地址变化后需重新选择，不做 IRK 身份关联。

实时输出使用 PCAPNG，保留标准 BLE RF 头和原始 LL 字节。命令行用 `-o example.pcapng` 保存扩展信息，经典 .pcap 不含逐包注释。点击包详情中的 PlutoSDR BLE Receiver 可看 16 MHz AA 时间戳、选相、频道轮次和采样时的累计丢弃数等。常用过滤器：`pluto_ble.channel == 38`、`pluto_ble.drops > 0`、`pluto_ble.gap_us < 151`。

- 列表按 nRF 风格显示 Source、SN、NESN、MD 和 Event。Source 是角色，数据方向由 FPGA 估计，漏帧时可能错误。AdvA / Peer 在连接后使用 Wireshark 关联的外设地址。SN 和 NESN 是空口的一位序号；Event 是连接事件号。FPGA 队列序号和信道配置轮次仍在接收器详情中，过滤字段为 `pluto_ble.seq`、`pluto_ble.epoch`。
- Gap 是上一个已输出包结束至本包开始的估算时间（µs），不是相邻包起点之差。例如 LE 1M、17 字节广播载荷占空 216 µs，若起点相差 365.625 µs，则 Gap 为 149.625 µs。
- 未提供逐包天线功率，不把 dBFS 标为 dBm。旧数据没有的 FPGA 字段保持空白。

## 连接跟踪版：PlutoSDR BLE HR Follow

更新后退出 Wireshark，运行 `.\install_extcap.ps1`，再使用 **PlutoSDR_BLE** 打开原始 PCAPNG。**No Empty** 仅隐藏空 LL 包，不删除包。**GATT**、**HR** 和 **Battery** 分别筛选已映射属性、心率和电量。也可使用 `pluto_ble.uuid == 0x2a04`、`pluto_ble.bpm`、`pluto_ble.battery`、`pluto_ble.rr`。

手机复用缓存而未交换完整服务表时，原生 ATT 树可能保留 Unknown。对实验板 `fb:95:41:d4:32:26`，插件根据[本地固件配置](https://github.com/twiceand/zephyr/blob/3bdb8b2446aba1a93f10dc47906e0c86aabe5e9e/samples/bluetooth/peripheral_hr/prj.conf)、[GAP](https://github.com/twiceand/zephyr/blob/3bdb8b2446aba1a93f10dc47906e0c86aabe5e9e/subsys/bluetooth/host/gatt.c)、[电量](https://github.com/twiceand/zephyr/blob/3bdb8b2446aba1a93f10dc47906e0c86aabe5e9e/subsys/bluetooth/services/bas/bas.c)、[设备信息](https://github.com/twiceand/zephyr/blob/3bdb8b2446aba1a93f10dc47906e0c86aabe5e9e/subsys/bluetooth/services/dis.c)和[心率](https://github.com/twiceand/zephyr/blob/3bdb8b2446aba1a93f10dc47906e0c86aabe5e9e/subsys/bluetooth/services/hrs.c)布局补充 Info 和独立的 Bluetooth GATT (Zephyr HR profile) 树。连接后的设备名也来自该配置。此表是指定固件的推断，不是空口发现结果；更换固件后须核对句柄。遇到其他外设、当前帧 UUID 冲突或没有关联句柄的响应时，不套用该表。原始 LL 字节和原生 ATT 树不变。

[独立连接版工程与验收](fpga/link/README.md)为自有 Zephyr 心率板增加未加密的单连接跟踪。只有配套镜像和驱动提供 hr_follow 时此接口才出现，不会把旧 Auto Scan 冒充连接模式。先启动 HR Follow，再从手机发起连接。可过滤 `btle.control_opcode`、`btl2cap`、`btatt`、`pluto_ble.event == 0`。收到加密启动、连接终止或超时会回到广播；不支持中途接入已建链的会话。

## CONNECT_IND 与连接后协议

固定信道、自动扫描和记录回放共用 [capture.py](host/capture.py)。主广播信道上的 CONNECT_IND（PDU 类型 5，载荷 34 字节）通过长度和 CRC 检查后原样写入 PCAP。请求本身仍使用广播 AA 0x8E89BED6，LLData 中的 AA 和 CRCInit 属于后续连接。看到请求不代表连接已建立。升级主机脚本后重新开始捕获即可，无需重刷板卡；旧文件中已过滤的帧无法恢复。

| 位置 | 负责内容 | 当前边界 |
|---|---|---|
| FPGA 接收核 | 同步、去白化、CRC、时间戳、接收完整 LL PDU | 已接收 CONNECT_IND。普通扫描固定广播 AA/CRCInit；HR Follow 在接管后切换至连接 AA/CRCInit |
| 板端连接跟踪 | 在有效请求后锁存 AA、CRCInit、窗口、间隔、信道图、Hop 和 ChSel；按连接事件定时切频，跟进 LL 更新的生效时刻 | 独立连接版由 PL 调度，ARM 预校准并交接。首个事件不等 USB 往返 |
| ARM / IIO 与 PC 封装 | 上传原始 PDU、逻辑信道、AA、PHY、方向（可确定时）、事件号和时间戳 | HR Follow 用 1–7 个 64 字节槽传递完整 PDU，按会话复核 CRC 和恢复 AA；方向为推断 |
| Wireshark / TShark | LL 控制解码、L2CAP 分片重组、ATT 和 SMP 解析；根据服务发现信息解释 GATT | 只解析实际捕获且可解码的帧，不从建连请求推造连接数据 |

Wireshark 显示过滤器：`btle.advertising_header.pdu_type == 5`（请求）、`btle.data_header.llid`（数据物理信道）、`btle.control_opcode`（LL 控制）、`btl2cap`、`btatt`、`btatt.opcode == 0x1b`（通知）、`btsmp`。ATT 是 L2CAP 上的协议，不是 LL 控制包；GATT 是基于 ATT 的服务模型。

使用已安装的 TShark 查看已有 PCAP/PCAPNG 的协议统计（不输出 ATT 值）：

~~~powershell
.\.venv\Scripts\python.exe -B -m host.protocols .\capture.pcapng
~~~

接收链回归：按[扫描工程说明](fpga/scan/README.md)运行 test_receiver.ps1 后，再运行 `.\.venv\Scripts\python.exe -B scripts/check_connect.py`。用 CH38 合成 IQ 通过真实接收 RTL 和 XPM FIFO，核对四个 AXI 槽中第二帧的 CONNECT_IND、连接 AA、CRCInit、间隔、信道图与 Hop。既有 nRF 心率板记录的上层解析是另一项验证，不是 Pluto 已经跟踪连接的证明。

## 在这台 NANO 上接收

已通过 RAM 临时加载和实机接收测试。保持供电时，在本目录运行以下命令。若断电重启，先按 [NANO 说明](docs/NANO.md) 重新临时加载。不要向设备存储盘写镜像。

```powershell
. .\activate.ps1
python doctor.py --ble
python -B scripts/check_live.py --seconds 5
```

第三条按 37、38、39 顺序各接收约 5 秒，使用 TShark 和 Mergecap 复核并合并到 `build\nano-air-时间\nano-ble.pcap`。三段时间不重叠。单信道长时间接收请看 [NANO 说明](docs/NANO.md)。此版本的 `doctor.py --rx` 原始 IQ DMA 会超时，BLE 接收走独立的 FPGA 队列。

## 标准 ADALM-PLUTO

本目录针对 ADALM-PLUTO Rev.B / Z7010、plutosdr-fw v0.39 和 BLE LE 1M。FPGA 从 AD936x 的 RX 数据通路提取广播包，经 AXI-Lite 寄存器队列交给 Linux。Windows 通过 USB IIO 接收记录，独立检查长度与 CRC，然后输出 Wireshark PCAP。只有接收功能接入了此移植。

**标准 CLG225 方案只做了离线验证。** 早期定制镜像曾出现启动失败。见 板级构建说明（`BTLE/fpga/pluto/README.md`） 和 恢复记录（`BTLE/fpga/pluto/restore_runbook.md`）。

## 先看接收结果

- [串行回放](examples/capture.pcap) 由一个真实接收 RTL 依次解码三条合成 IQ 产生。
- [并行回放](examples/parallel.pcap) 用三份 RX RTL 同时处理三组同步 IQ。三帧在同一计数值 729 被检测到。当前单板镜像只有一路 RF，固定监听一个主广播信道。并行仿真没有扩大物理带宽。
- [AXI 队列回放](examples/iio.pcap) 来自板级 RX 顶层仿真，每个信道两帧。上位机按 IIO 原生格式解析队列读数。此测试没有连接 USB 硬件。

Wireshark 的 `btle_rf.channel` 显示物理频率索引 0、12、39，分别对应 CH37、CH38、CH39。样例没有虚构 RSSI。时间戳为 AA 检测事件，对离线数据从零计时。

在 PowerShell 中进入本目录，重放无须连接 Pluto。输出文件须为新路径。

```powershell
. .\activate.ps1
python -m host.capture --ndjson examples/parallel.ndjson -o replay.pcap
.\verify.ps1
```

`verify.ps1` 运行 Python 测试、Vivado 2026.1 XSim、TShark、RTL 来源和 IIO 固件内容校验。可用 `-SkipRtl` 复查已生成的仿真记录。每次结果写入新的 `build/check-*`。更多证据见 [移植记录](docs/PORT.md)。

## 板端与上位机

1. USB IIO 候选为 `build/pluto-iio/pluto.frm`，内容清单（`build/pluto-iio/verification.json`）。构建使用独立的 WSL 临时内核目录，不修改原固件树，不生成 boot.frm。Linux 内建 ble-adv-rx 驱动（`BTLE/firmware/pluto/iio/README.md`）。驱动与旧的 UIO 服务独占同一片 AXI 寄存器，不能共同绑定。
2. 在板卡已独立确认加载对应 bitstream、时钟工作且 ADC 初始化正常后运行以下命令。第一行仅检查节点和记录宽度。第二行会配置接收，启动缓冲区时 FPGA 发生寄存器访问。若 bitstream 错误或时钟缺失，访问 AXI 可能挂起。不要根据设备名称单独判断兼容。

```powershell
python doctor.py --ble
python -m host.capture --live --channel 37 -o ch37.pcap
```

用 `--channel 38` 或 `--channel 39` 选择其他信道。自动发现多台设备时用 `--uri` 选择。固定 8 MSPS、2 MHz RX 带宽、fast_attack，关闭发射本振。Ctrl+C 结束，释放缓冲区并尝试恢复接收参数，TX 保持关闭。100 ms 空闲心跳不会写入 PCAP。用 `--quiet` 仅输出摘要。

3. 旧 UIO 镜像上的 `pluto_btle_rx` 输出 NDJSON，可从文件或 `--ndjson -` 读入。UIO 工具的多信道扫描为轮询。不要在 USB IIO 镜像上再运行 UIO 工具。两种路径的 64 字节格式不同，`--replay` 只接收归一化后的主机记录。

## 进入环境

在本目录的 PowerShell 中运行。已有环境只需后两行。

```powershell
.\setup.ps1
. .\activate.ps1
python doctor.py
```

首次安装需要 Python 3.12 x64、系统自带的 tar.exe 和网络。也可以用 `.\setup.ps1 -Python 'C:\Program Files\Python312\python.exe'` 指定解释器。安装脚本建立隔离的 `.venv`，校验 [libiio 0.26 的 Windows 发行包](https://github.com/analogdevicesinc/libiio/releases/tag/v0.26) 后解压 x64 工具，安装 requirements.txt，运行 pip check 和离线测试。脚本不安装系统驱动、不修改全局 PATH、不刷固件。[pyadi-iio 安装说明](https://analogdevicesinc.github.io/pyadi-iio/guides/quick.html)解释了 Python 绑定与原生库的关系。

每次打开新的 PowerShell 都应执行 `. .\activate.ps1`，以便 Python 和 iio_info 使用同一套 DLL。退出使用 `deactivate`。直接检查时也可以用 `.\.venv\Scripts\python.exe doctor.py`，脚本会自动查找该虚拟环境内的 DLL。

## 检查与调试

| 命令 | 作用 |
|---|---|
| `python doctor.py --offline` | 检查本机依赖、DLL 和基本数字滤波，无需接板 |
| `python -B -m unittest discover -s tests -v` | 检查 USB 选择、板端缺失节点、合成 IQ、白化、CRC 与 PCAP |
| `iio_info -s` | 列出当前 IIO URI，USB 重新枚举后编号可能变化 |
| `python doctor.py` | 自动选择唯一的 USB Pluto，列出型号、固件和 IIO 节点 |
| `python doctor.py --uri usb:1.47.5` | 用指定 URI 检查，实际值以扫描结果为准 |
| `python doctor.py --rx` | 用当前采样率和本振读取 16,384 个复采样点，检查数据是否恒定或异常，不发射 |
| `iio_info -u usb:1.47.5` | 查看对应板的完整 IIO 节点信息 |

退出码 0 表示所选检查通过，1 表示主机环境异常，2 表示设备选择或 IIO 连接异常，3 表示缺少 pyadi-iio 所需的板端节点，4 表示试采样失败。只有 `--rx` 返回 `RX OK` 才验证了样本读取，不能由此推断已经收到 BLE 广播。

## 本机首次检查

USB IIO 能连接到自报为 PlutoSDR Rev.B、固件 v0.39-dirty 的板卡。COM19 是串口控制台，IQ 经 IIO 传输。即使 RNDIS 网卡启动失败，也可直接使用 USB IIO。

当时仅有 `adm1177-iio` 和 `xadc` 两个监测节点，缺少射频控制 `ad9361-phy`、接收 `cf-ad9361-lpc` 和 `adi.Pluto` 初始化时访问的 `cf-ad9361-dds-core-lpc`。如复测仍为退出码 3，应先对照实际板型检查启动日志中的 AD936x 探测、FPGA 加载与设备树信息。不能仅凭节点缺失判定芯片损坏或决定刷哪个固件。
