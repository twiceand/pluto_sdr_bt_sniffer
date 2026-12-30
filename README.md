# PlutoSDR · BTLE 广播接收移植

[NANO SPI 与 ADC IQ 联调](fpga/spi_iq/README.md) · [FPGA 跳频 Roadmap](FPGA_SCAN_ROADMAP.md) · [FPGA 自主跳频扫描 CH37/38/39](FPGA_SCAN.md) · [扫描版 RTL、寄存器与测试](fpga/scan/README.md)（独立构建）。

> **PlutoSDR NANO 用户请先看 [NANO 实机记录](NANO.md)。** NANO 使用 XC7Z010-CLG400。下方标准 Pluto 方案及 `build/pluto-iio/pluto.frm` 使用 CLG225，引脚分配不同，禁止给 NANO 加载。连接时显示的 Rev.B 来自固件，无法据此选择 FPGA 镜像。

## Wireshark：固定信道与自动扫描

执行一次 `.\install_extcap.ps1` 后刷新 Wireshark 接口列表。已有本工程的启动脚本时不用重新安装。

- **PlutoSDR BLE Sniffer** 保留固定信道，默认 CH37。
- **PlutoSDR BLE Auto Scan** 仅在本机发现带 `scan_stream_v2` 属性的 NANO 时出现。双击默认按 37 → 38 → 39 分时扫描，每个信道驻留 10 ms。齿轮可选三信道或任意两信道，驻留时间 1–1000 ms。两接口共用射频，不要同时启动。

使用[扫描版构建与加载流程](fpga/scan/README.md)。原始 B3、R3、只带 `scan_test` 的计数驱动和第一版 `scan_stream` 均不会开放自动扫描。不要用 USBPcap 代替此接口。输出包含经主机复核 CRC 的广播和扫描响应，不保存 SCAN_REQ 和 CONNECT_IND。Wireshark 的 btle_rf.channel 0、12、39 分别对应 CH37、38、39。

~~~powershell
# 三信道限时采集；低三位依次控制 37、38、39，掩码 5 仅启用 37、39。
.\.venv\Scripts\python.exe -B -m host.capture --live --channel auto --scan-mask 7 --dwell-ms 10 --duration-s 10 --quiet -o "build/scan-$(Get-Date -Format yyyyMMdd-HHmmss).pcap"
# 在没有其它捕获任务时，用本机 TShark 验证默认扫描、掩码 5 和切回固定信道。
.\.venv\Scripts\python.exe -B scripts/check_scan_stream.py
~~~

## 在这台 NANO 上接收

已通过 RAM 临时加载和实机接收测试。保持供电时，在本目录运行以下命令。若断电重启，先按 [NANO 说明](NANO.md) 重新临时加载。不要向设备存储盘写镜像。

```powershell
. .\activate.ps1
python doctor.py --ble
python -B scripts/check_live.py --seconds 5
```

第三条按 37、38、39 顺序各接收约 5 秒，使用 TShark 和 Mergecap 复核并合并到 `build\nano-air-时间\nano-ble.pcap`。三段时间不重叠。单信道长时间接收请看 [NANO 说明](NANO.md)。此版本的 `doctor.py --rx` 原始 IQ DMA 会超时，BLE 接收走独立的 FPGA 队列。

## 标准 ADALM-PLUTO

本目录针对 ADALM-PLUTO Rev.B / Z7010、plutosdr-fw v0.39 和 BLE LE 1M。FPGA 从 AD936x 的 RX 数据通路提取广播包，经 AXI-Lite 寄存器队列交给 Linux。Windows 通过 USB IIO 接收记录，独立检查长度与 CRC，然后输出 Wireshark PCAP。只有接收功能接入了此移植。

**标准 CLG225 方案只做了离线验证。** 早期定制镜像曾出现启动失败。见 [板级构建说明](BTLE/fpga/pluto/README.md) 和 [恢复记录](BTLE/fpga/pluto/restore_runbook.md)。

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

`verify.ps1` 运行 Python 测试、Vivado 2026.1 XSim、TShark、RTL 来源和 IIO 固件内容校验。可用 `-SkipRtl` 复查已生成的仿真记录。每次结果写入新的 `build/check-*`。更多证据见 [移植记录](PORT.md)。

## 板端与上位机

1. USB IIO 候选为 [build/pluto-iio/pluto.frm](build/pluto-iio/pluto.frm)，[内容清单](build/pluto-iio/verification.json)。构建使用独立的 WSL 临时内核目录，不修改原固件树，不生成 boot.frm。Linux 内建 [ble-adv-rx 驱动](BTLE/firmware/pluto/iio/README.md)。驱动与旧的 UIO 服务独占同一片 AXI 寄存器，不能共同绑定。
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
