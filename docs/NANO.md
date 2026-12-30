# PlutoSDR NANO 实机记录

后续设计：[FPGA 自主跳频架构与验收方案](FPGA_SCAN.md)。本页按版本区分自主跳频实测和早期固定信道基线。

本项目当前连接的是 [PlutoSDR NANO](https://hamparts.shop/plutosdr-nano.html)，采用 XC7Z010-CLG400 和 AD9363。标准 ADALM-PLUTO 的 CLG225 固件与这块板引脚不同。操作范围限定为临时加载 PL 和接收测试，保留设备的 Flash、U-Boot 和启动环境。不要向 Pluto 的 USB 存储盘复制镜像。

## 2026-12-31 · HR Follow 实机验收

已加载[连接版 PL 与配套模块](../fpga/link/README.md)，仅 RAM。冷启动后曾读到 30.72 MSPS，超过接收核设计速率并出现 IQ 溢出。受管接口现在在空闲、TX LO 关闭、Fast Lock 未激活时，先设置并读回 8 MSPS、2 MHz 和 fast_attack，再允许驱动校准和启动。退出保留这些接收参数，驱动恢复原 RX LO 和档位。

通过已安装的 **PlutoSDR BLE HR Follow** 接口运行 [TShark 实测](../scripts/check_hr_follow.py) 62 秒，手机重连记录（`../tests/phone_nrf/results/20261231-022051-285883.jsonl`） 7 次成功，空口文件（`build/hr-link-1798654847388006800.pcapng`） 3,470 帧。单射频分时扫描收到其中 3 次目标 CONNECT_IND，3 次都捕获到 LL 和 ATT，各自覆盖 37 个数据信道，均有 1M 和 2M。没有收到请求的 4 次不计为已跟踪。

- 第 180 帧 CH38 建连，第 181 帧 CH19 事件 0，第 189 帧 CH27 事件 1，第 191 帧 CH7 事件 2。第 195 帧为 ATT 请求，213 帧为 CH6 上的 ATT 通知。
- 共 749 帧数据信道 LL（含 31 帧控制），34 帧 CID 0x0004 上的 ATT（含 16 帧通知），数据畸形帧 0。验收日志（`build/hr-proof-20261231-022043.txt`） 结果 LIVE_HR_FOLLOW_PASS。停止后 armed、Fast Lock、host_drops、queue_drops、iq_overflows、io_errors 和 fault 均为 0，TX LO 保持关闭；接收端另计 801 个坏 CRC，未写入文件。以上不是空口无丢包证明。

## 2026-12-30 · CONNECT_IND 与分层解析回归

- 模拟 IQ 回放结果（`build/sim-connect-20261230-202626-448916.pcap`）：固定回归 6/6、扫描 4/4。CH38 输入含 +175 kHz 频偏，经 CFO 补偿、解调、去白化、CRC 和包队列，主机复算通过。TShark 将第 2 帧解析为 CONNECT_IND，连接 AA 0xd7b9d423，CRCInit 0xda27d3，间隔 30 ms，信道图 ffffffff1f，Hop 11。没有向空口发送数据。
- 自有心率板 V13 历史抓包（`../tests/auto_wireshark/results/20261229-023019-807068/001/hr.pcapng`）：原生 TShark 解析出 1 个连接请求、10,873 帧数据信道 LL 包（含 42 帧控制包）、253 帧 ATT，其中 235 帧为通知。按帧计数，不代表去重后的业务消息。SMP 无样本。该文件来自 nRF，不是本次 SDR 空口实测。

## 2026-12-30 20:05 · S5 Wireshark 三信道实时包流

FPGA 保持 b916533c…，RAM 模块 78ab5a8a…；不改 Flash。使用已安装的 Extcap 和 [TShark 验收程序](../scripts/check_scan_stream.py)，两轮均按默认自动扫描（10 ms）→ 掩码 5（20 ms）→ 固定 CH37 顺序进行。下表为文件中的有效帧，链接仅在本机可用。Wireshark RF 频率索引 0/12/39 对应 BLE 逻辑信道 37/38/39。

| 轮次 | 接口配置 | CH37 | CH38 | CH39 | 合计 |
|---|---|---:|---:|---:|---:|
| 200430（`build/s5-20261230-200430/results.json`） | auto（`build/s5-20261230-200430/auto.pcapng`） | 50 | 95 | 103 | 248 |
| 200430（`build/s5-20261230-200430/results.json`） | mask5（`build/s5-20261230-200430/mask5.pcapng`） | 97 | 0 | 134 | 231 |
| 200430（`build/s5-20261230-200430/results.json`） | fixed（`build/s5-20261230-200430/fixed.pcapng`） | 213 | 0 | 0 | 213 |
| 200548（`build/s5-20261230-200548/results.json`） | auto（`build/s5-20261230-200548/auto.pcapng`） | 53 | 100 | 95 | 248 |
| 200548（`build/s5-20261230-200548/results.json`） | mask5（`build/s5-20261230-200548/mask5.pcapng`） | 96 | 0 | 142 | 238 |
| 200548（`build/s5-20261230-200548/results.json`） | fixed（`build/s5-20261230-200548/fixed.pcapng`） | 185 | 0 | 0 | 185 |

每次停止后，扫描掩码和 Fast Lock 清零、RX LO 恢复 2400 MHz、TX LO 仍关闭；IQ 溢出、队列丢弃、主机丢弃、I/O 错误、故障计数均为零。文件时间戳不倒退、帧有 CRC 字段且未标为畸形。验证的是在线解码与模式交接，不是空口零丢包：主机过滤请求帧，Windows 停止接收与板端关闭缓冲之间仍有在途数据，不能以文件帧数对齐最终 FPGA 好帧数。

第一版 Windows 强制停止时不能依靠 Python 清理，现由板端 IIO 线程准备并恢复射频档。修复 ARM 错误码符号判断和固定接收启动期的 IQ 门控后，增加会话起始标记以隔离旧 USB 数据；匹配标记后仍严格检查信道、epoch 和全局序号。无需手动切换频率。见[操作说明](../README.md)。

## 2026-12-30 08:48 · 修订驱动启停复测通过

同一 FPGA 镜像 b916533c…，驱动 6422516e…，通过 RAM 加载。串口 COM9。IQ 回归（`build/iq-20261230-084809-542650/results.json`）通过，内部测试音 +250 kHz，关断注入后 ADC RMS 6.474 码值。首轮（`build/pl-scan-1798591694949808900.json`） 90 个窗口，三信道好帧 19/35/29，共 83 个，记录 92 条，IQ 溢出为 0。

随后独立执行 112 轮启停（`build/scan-repeat-1798591730199510000.jsonl`），不含首轮。每轮 90 个开门窗口，共 10,080 个窗口。每轮均有三信道好帧，且满足通道好帧总数 = FPGA 好帧、记录数 = FPGA 好帧 + FPGA 坏帧。

| CH37 好帧 | CH38 好帧 | CH39 好帧 | 合计好帧 | CRC 错误帧 | 总记录 |
|---:|---:|---:|---:|---:|---:|
| 2254 | 2846 | 2957 | 8057 | 1874 | 9931 |

112 轮内序号缺口、信道与 epoch 相对变化不符、时间倒退、包队列丢弃、IQ 溢出和 fault 均为 0。复测前后 RX LO 均为 2400 MHz、TX LO 关闭，Fast Lock 与 BIST 均已退出。各轮独立准备和恢复，序号只在轮内检查；不是单次连续运行、ILA 测时或空口零漏包证明。此前异常未复现，不能由此反推当时事件的精确时刻。

日志 SHA-256：`e2b7f13925dd5198a3d3c68e3b3921dd9cecffa13da8f3b2ca8d90bb36574a85`。复跑命令见[扫描版说明](../fpga/scan/README.md)。

## 2026-12-30 · FPGA 自主跳频首次上板

[扫描版](../fpga/scan/README.md)通过 RAM 加载，镜像 b916533c…，首测驱动 1af448e8…。ARM 准备三档并锁住 SPI，PL 自主按 CH37 → CH38 → CH39 循环。每轮以 90 个开门窗口为停止条件，最后一个窗口未必走满 10 ms。验收驱动只导出统计，不是 Wireshark 多信道流。

- IQ 回归（`build/iq-20261230-013806-792772/results.json`）：8 MSPS，每组 16,384 对 IQ；测试音 +250 kHz，关闭注入后 ADC RMS 14.025 码值。PL 与 PS 读回芯片 ID 0x0A 一致，RX 测试音寄存器 0 → 0x1B → 0。
- 首轮（`build/pl-scan-1798565892191116400.json`）：90 个窗口，76 条记录，CH37/38/39 分别 18/23/21 个 CRC 正确帧，共 62 个。末次数字 RSSI 为 CH39 −45 dBFS，三个频偏校正值均为 0。不是天线 dBm、自动估频或受控空口收包率。
- 随后五轮（`build/scan-repeat-1798565936049003900.jsonl`）：每轮 90 个窗口。含首轮共 540 个窗口、498 条记录、397 个好帧。序号缺口、信道与 epoch 相对变化不符、时间倒退、队列丢弃、IQ 溢出和故障计数均为 0。
- 第六次复测告警后停止，未写入上述成功行。现场回读 90 个窗口、76 条记录，CH37/38/39 好帧 17/26/20，FPGA 好帧 63、坏帧 13，IQ 溢出 1，fault 0，其余连续性检查正常。RX LO 恢复至 2400 MHz，TX LO 关闭，Fast Lock 和 BIST 均已退出。不能由此宣称空口零丢包。
- 原统计在关闭 ADC 门控前清零、释放后快照。XSim 在空闲期连续送入 1,400 组 IQ，复现了溢出计数为 1 而复位后故障位为 0；没有硬件事件时间戳证明该轮溢出的确切时刻。修订驱动 6422516e… 只在门控关闭时清零和快照，同一仿真固定模式 6/6、扫描 4/4 通过。FPGA 镜像不变；新版驱动复测见上节。

## 2026-12-30 · R3 自建 SPI 与原始 IQ 已上板通过

本机隔离内核临时加载 CLG400 R3 和配套模块，未写 Flash。[操作与复测](../fpga/spi_iq/README.md)；本机镜像校验见 verified.json（`build/nano-spi-iq-r3/verified.json`）。旧 B3 的 ADC DMA 超时仅适用于旧镜像，R3 将 RX DMA sync 接高，TX 路径保持关闭。

- PS 负责上电初始化、校准、CH37 调谐、8 MSPS 和 2 MHz 带宽。PL 通过 10 MHz Mode 1 SPI 读 ID 0x037 = 0x0A，与 PS 一致；PL 控制 RX 测试音 0x3F4 从 0x00 → 0x1B → 0x00，PS/PL 均读回一致。每次事务后交还总线。未测试 PL 独立完成上电初始化或 LO 跳频。
- 首测（`build/iq-20261230-002323-106848/results.json`）与复测（`build/iq-20261230-002412-155845/results.json`）均为 SPI_IQ_PASS。每轮先取 16,384 组内部测试音，再关掉注入、重开 DMA 取 16,384 组 ADC IQ。测试音峰值均为 +250 kHz。首测复算 ±250 kHz 两个 FFT 频点合计占去直流后能量从 99.999976% 降到 0.070377%；两次 ADC 复数 RMS 分别为 90.21、79.36（采样码值，不是 dBm）。这证明已读到变化的非测试音样本，不能据此判定灵敏度或空口漏包率。
- 布线后 12,624 LUT、21,539 FF，相对 B3 整机净增 89 LUT、60 FF。WNS +1.182 ns、WHS +0.011 ns。R3 的 66 条 Critical CDC 均为原有 DMA 端点，原等待同步端点被优化掉；没有新增 Critical 端点。不同于整机净增，探针层级统计（`build/nano-spi-iq-r3/platform_cdc/spi_resources.txt`）为 110 LUT、62 FF。

## 2026-12-29 · B3 接收结果

2026-12-29 在这台 NANO 上用 FPGA Manager 临时加载 CLG400 的 PL，再给原有 Linux 加载匹配模块。AD936x 探测和初始化成功，USB IIO 出现 `ad9361-phy` 与 `ble-adv-rx`。已关闭 TX 本振。旧系统仍报告 Rev.B，断电重启将回到原来的隔离镜像。

最终 10 秒分信道抓包（`build/nano-air-20261229-130151/nano-ble.pcap`） 用 8 MSPS、2 MHz 接收带宽、fast_attack。FPGA 做解调、去白化和 CRC，Linux 上传 64 字节记录。主机复算 CRC、过滤请求后生成纳秒 PCAP，已用 TShark 核对信道与帧数。空口记录仅保存在本机，详见 计数（`build/nano-air-20261229-130151/results.json`）。

| 顺序 | 主信道 | 频点 | FPGA CRC 正确 | 主机过滤的请求 | PCAP 广播及扫描响应 | CRC 错误 | 有效帧计数差 |
|---|---|---|---:|---:|---:|---:|---:|
| 1 | 37 | 2402 MHz | 683 | 0 | 683 | 65 | 0 |
| 2 | 38 | 2426 MHz | 714 | 29 | 685 | 70 | 0 |
| 3 | 39 | 2480 MHz | 715 | 27 | 688 | 17 | 0 |
| 合计 | | | 2112 | 56 | 2056 | 152 | 0 |

合并文件包含 1,680 个 ADV_IND、338 个 ADV_NONCONN_IND、38 个 SCAN_RSP。已核对合并前后的每个记录，复算 2,056 帧的 CRC 全部通过。文件 SHA-256 为 `f2606294ea39648da85e14996d7fe4d42b4888b302ec8a431991923e6d20c235`。

有效帧计数差等于 FPGA 的 `rx_good` 减去已写入 PCAP 的帧和主机过滤的请求。此次三个窗口内的序号缺口、乱序、队列和主机丢弃、IQ 溢出、格式错误与 I/O 错误均为 0。实机每次只收一个信道，不能据此承诺空口零丢包。

此前的 5 秒分信道测试（`build/nano-air-20261229-130015/results.json`） 记录了 1,038 帧及 33 个请求，FPGA 多计 3 帧，分别为 CH37 的 1 帧及 CH39 的 2 帧。驱动在缓冲区关闭时才停止接收，可能有尾帧没进入最后一个 USB 块。现有证据无法确定这 3 帧的去向。更早另有一次短测在启动时报告 IQ 溢出，已中止。已修复异常时 Python 缓冲区释放晚于恢复 RX 参数的问题。

Wireshark 的 `btle_rf.channel` 为物理频率索引 0、12、39。时间按每段第一个有效记录的主机接收时间和 FPGA 计数估算，未与外部时钟同步。该历史 PCAP 不包含 CRC 错误帧、SCAN_REQ 或 CONNECT_IND；后续版本已保留 CONNECT_IND。

## 初始故障

2026-12-29 在 Windows 上识别为 COM19 和 USB IIO。Linux 运行 `6.1.0-23073-gf3da30df6004-dirty`。设备树报告 Rev.B，`ad9361-phy` 缺失时 USB 名称中没有射频型号。板卡有 512 MiB 内存和 32 MiB QSPI。已核实从只读分区 `/dev/mtd3ro` 开始的 12,198,387 字节 FIT 与本机历史隔离镜像 `pluto_b1_iso.itb` 完全一致，SHA-256 为 `ca336fac2e8dfcd941d70fa139da9abecc3bf9f2846bad53ba1beac8016cdead`。其 FPGA 数据与标准 v0.39 发布包一致。该镜像仅用于隔离故障，虽有 UIO 设备树节点，也没有 BLE 接收核。

开始时仅有 `adm1177-iio` 和 `xadc`。COM19 记录表明 `spi0.0` 读取射频产品 ID 返回 `0xFF`，启动和一次重新探测结果相同。ADC 和 DDS 在等待这个 SPI 设备。不能由此认定芯片损坏。详见本机 `build/device-boot-readonly.log` 和 `build/device-spi-reprobe.log`。

| 信号 | 标准 CLG225 | NANO CLG400 |
|---|---|---|
| SPI 片选 | E12 | Y19 |
| SPI 时钟 | E11 | W20 |
| MOSI | E13 | V20 |
| MISO | F12 | Y18 |
| AD9363 RESETB | P9 | W19 |

NANO 引脚对照[公开实测记录](https://github.com/k-iseri/pluto-fw-isdbt/blob/main/docs/pinout-nano.md)与[独立端口映射](https://github.com/LGPlayzzzCoding/pluto-nano-timestamp)。PL 临时加载方案参考[接收恢复记录](https://github.com/k-iseri/pluto-fw-isdbt/blob/main/docs/sdr-revival.md)。当前设备的引导程序保留原有 PS 初始化，临时加载 PL 不会更新 PS 的 MIO 或 DDR 配置。

## 离线验证

```powershell
. .\activate.ps1
python -m host.capture --ndjson examples/parallel.ndjson -o build/replay-nano.pcap
```

上述命令只演示软件回放。实机接收核固定监听 37、38、39 中的一路。并行样例只适用于三路独立 IQ 的仿真。

## 本机如何复用

在工程目录打开 PowerShell。新解压的副本先用 Python 3.12 x64 运行 `.\setup.ps1` 安装环境，再执行 `. .\activate.ps1`。本机工程已安装环境。如果仍保持供电，跳过下方三行，从设备检查开始。若已断电，板卡重新启动到旧隔离镜像，仅在这台板和这个内核上执行下面的临时加载。串口脚本要求控制台停在登录界面，交互输入设备密码，密码不写入工程。

```powershell
python -B scripts/nano_verify.py
python -B scripts/nano_ram.py --port COM19
python -B scripts/nano_ram.py --port COM19 --load
```

第一条只读校验已构建的 CLG400 产物并在电脑上生成字节序转换后的 PL 文件。第二条在设备上只检查现有固件、驱动、时钟管理接口和空闲状态。第三条会改变当前运行状态，短暂中断外设。仅使用设备的 RAM 文件系统和 FPGA Manager，临时加载 PL 和内核模块。串口号随 Windows 枚举而变化。不要在已经运行接收核时重复加载。

设备检查和限时接收示例

```powershell
python doctor.py --ble
$file = "build\nano-ch37-$(Get-Date -Format yyyyMMdd-HHmmss).pcap"
python -m host.capture --live --channel 37 --duration-s 10 --quiet -o $file
if ($LASTEXITCODE -eq 0) { & "C:\Program Files\Wireshark\Wireshark.exe" $file }
```

可改为 `--channel 38` 或 `--channel 39`。限时接收会读完当前 USB 数据块再停止，去掉 `--duration-s` 后按 Ctrl+C 停止。设备未枚举出 `ad9361-phy` 和 `ble-adv-rx` 时，先检查板端日志，不能直接读写 AXI。

用下面的命令自动完成三段顺序接收。需要 Wireshark 附带的 TShark 和 Mergecap，文件写到新建的 `build\nano-air-日期-时间\`。没有正确广播、计数异常或 TShark 解析失败时命令会报错。出现 `good_delta` 表示 FPGA 与主机有效记录数不同，脚本会单列提示。

```powershell
python -B scripts/check_live.py --seconds 10
```

## B3 限制（原始 IQ 超时已在 R3 复测解决）

- `doctor.py --ble` 只检查包接口。实测 `doctor.py --rx` 读取原始 IQ 超时。生成的 `build/nano-hdl/b3/system.bd` 显示 ADC DMA 的 `SYNC_TRANSFER_START` 已启用，移除 TDD 后 `axi_ad9361_adc_dma/sync` 被固定为 0，DMA 会等待同步。BLE 核直接取 ADC 数据，独立走包队列。本次保留通过接收测试的 PL，未更改 DMA 连接或再次重配 FPGA。
- 内部布线时序通过，WNS 1.021 ns，WHS 0.011 ns。原平台 67 条 DMA 跨时钟告警已核对，仍有板级 RX/TX 外部 I/O 延迟约束缺失。短测只覆盖当前设备的接收功能，未完成信号源灵敏度、温漂或长期丢包验证。

## 重新构建

本机 `build/BTLE-Nano-RAM.zip` 是复跑包，只提供这次 RAM 试跑所需的加载工具、验证材料、主机代码及测试。实机 PCAP、启动镜像和构建所需的原始工程及工具链没有打包。解压到新的本机目录，在其中运行 `.\setup.ps1`。下面的完整重建步骤适用于原工程。

- FPGA 说明（`BTLE/fpga/pluto/nano/README.md`）涵盖 ADI v0.39 基线、NANO 板型、Vivado 构建与跨时钟域审核。审核时需要本机保留的 CLG225 基线，用于对照相同的接收 RTL 和 DMA 路径。
- `wsl.exe -d Ubuntu --exec bash scripts/build_nano_ram_driver.sh` 使用本机保存的原版隔离内核编译 32 位 ARM 模块，检查对应 zImage、内核版本与符号版本。
- `wsl.exe -d Ubuntu --exec bash scripts/build_nano.sh` 生成独立的 NANO Linux 候选（`BTLE/firmware/pluto/nano/README.md`）。通过离线审核后可用 `wsl.exe -d Ubuntu --exec bash scripts/package_nano.sh` 打包实验 FIT。该候选内核、设备树和 rootfs 均未由 RAM 加载脚本替换。

## Wireshark 实时抓包（Windows）

完成 setup.ps1 后，在本目录运行一次 `.\install_extcap.ps1`。它将启动脚本写入当前用户的 Wireshark extcap 目录，移动工程后需重装。刷新接口列表（F5）或重启 Wireshark，双击 **PlutoSDR BLE Sniffer**。默认 CH37，点击齿轮可选 CH38 或 CH39；每次只收一个信道。使用 Wireshark 停止按钮结束接收。

固定接口常驻列表，不代表设备已就绪。启动时自动选择 USB IIO 设备，需已加载 ble-adv-rx，不要同时运行其他接收程序。固定接口和 Auto Scan 只接收广播信道，看到 CONNECT_IND 也不会切入数据信道。要跟踪心率板，请按[连接版 RAM 加载步骤](../fpga/link/README.md)操作并选择 **PlutoSDR BLE HR Follow**，然后重连。卸载时仅移除 %APPDATA%\Wireshark\extcap\pluto_ble.bat。
