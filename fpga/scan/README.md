# PlutoSDR NANO｜三广播信道扫描底层

目标：CLG400 上的单射频分时接收。PS 启动并校准 AD9363，装入三个 RX Fast Lock 档，最后召回档 2；PS 驱动锁住 SPI0，PL 负责每一跳。不是三信道同时接收，不启用 TX。扫描是独立构建，不覆盖 [R3](../spi_iq/README.md)。

## 九个功能点

| 逻辑 | 行为和边界 |
|---|---|
| [PLL 锁定检测](rtl/rx_lock.v) | 在档号读回匹配后等待 500 个 100 MHz 周期，连续 3 次 RX 0x247 bit1 有效；0xff 无效。检测超时 100 µs，不等于整跳耗时上限。 |
| [SPI 仲裁与主机](rtl/scan_spi.v) | Mode 1、10 MHz、24 位。PS 通过内核总线锁交接，PL 跨命令保留所有权。释放必须等 CS 高、PS 空闲。冲突会置错，不能把空闲检测当软件总线锁。 |
| [Profile 管理](rtl/rx_profiles.v) | 0/1/2 对应 CH37/38/39。保留原始和当前 ALC 字；按 ADI 驱动策略对相同高 7 位执行加 2 或恢复原值。失败后重新装入，不能继续依赖旧影子值。 |
| [Fast Lock](rtl/rx_fastlock.v) | 必要时写 0x25C、0x25D、0x25F=3、0x25F=0，再写 0x25A，核对档号、锁定、延迟 15 µs 后复查。锁定位不能证明实际接收灵敏度。 |
| [扫描调度](rtl/scan_scheduler.v) | 默认每档有效驻留 10 ms，按掩码轮转。STOP 先结束当前调谐或关闭接收，再释放 SPI。触发、开门和关门各有 2 ms 看门狗。 |
| [IQ 门控](rtl/iq_gate.v) | 等待忙帧、完成帧和重装结束，关闭 ADC 写使能，跨域确认后清采样 FIFO，等待恢复完成。不会清包队列或全局时间戳。原始 DMA 分支不受此门控。 |
| [信道提交](rtl/scan_channel.v) | 调谐确认后再跨域提交信道和 epoch，接收器在 AA 命中时锁存二者。每次打开 epoch 递增，跨会话不假定起始为零。 |
| [数字 RSSI](rtl/rx_rssi.v) | 每 32 个有效 IQ 计算平均 I²+Q²，近似对数，以复数 RMS 2048 码值为 0 dBFS，零功率为 -128。最新窗口带信道标签，不是逐包天线 dBm。 |
| [CFO 补偿](rtl/rx_cfo.v) | 按信道预设有符号频偏，24 位相位累加、Q14 正交旋转、饱和输出。正输入频偏写正数。未自动估计每个广播设备的 CFO。 |

[集成模块](rtl/scan_engine.v)在扫描模式串入 CFO，固定模式旁路。扫描路径多两个基带时钟的流水延迟；跨模式比较绝对到达时间时要考虑这一差异。RSSI 通过握手邮箱发布最新窗口，不保证每个窗口均被软件采样。

## 2026-12-30 工程验证

首次整机保留发射 DDS 时，Vivado 报 Place 30-487，缺 109 个切片。仅在扫描构建设 DAC_DDS_DISABLE=1，确认 ADC 路径、DAC DMA、内存映射与引脚保留。重新布局布线通过：8,997/17,600 LUT，16,255/35,200 FF，5/60 BRAM，38/80 DSP，WNS +1.445 ns、WHS +0.021 ns。资源下降来自移除 TX DDS，不能据此推算扫描核本身的面积。

本机镜像 SHA-256：b916533ca61d6d3189f479f58b78c37aa3f8a649dee3879134c26770ba84431c。板级映射核对 108 个 PS 和 35 个 PL 引脚。保留的 66 条 Critical CDC 均为原有 ADI DMA 端点，检查约束后最小余量为 +7.581 ns。没有新增 Critical 端点，不表示外部 SPI 与射频 I/O 已完成板级时序签核。

扫描逻辑有两条 CDC-6 多位同步提示：目标档与 NCO 步长。调度器从 TUNE 到 CLOSE 保持目标档；频偏步长在触发调谐时锁存，至下一跳前不变。两者均在档号读回、锁定确认、稳定等待之后才由开门握手使用，不以各位同步器独立输出作为有效脉冲。需要在板上继续验证跨窗口标记及 SPI 外部时序。

仿真覆盖 10 个模块及集成测试台（含 10,000 次加速调度），实际 XPM FIFO 和接收器固定模式 6/6，扫描模式 4/4。扫描的 CH38、CH39 人工注入 +175 kHz、−200 kHz，并用相应步长补偿；300 µs 驻留短于 350 µs 测试向量。不是 10,000 次射频实测，也不是整跳 P99 测量。

## AXI-Lite 接口

基址 0x43C00000，偏移为字节，32 位整字访问。必须由匹配的内核驱动控制，不能在 Linux SPI 仍可能访问芯片时自行启动。

| 偏移 | 说明 |
|---|---|
| 0x200 | 兼容 R3 探针；扫描占用时禁止触发 |
| 0x204 W | 1 = ARM/停止 GO、保留授权；3 = GO，需门已关且 BLE RUN 已置位；0 = 撤销授权，仅在停稳且 BLE RUN 清零后 |
| 0x204 R | [31:24] 0x54，[19:16] fault，[13:12] 目标档，[11:10] 当前档，[9:7] loaded，[6] primed，[5] closed，[4] opened，[3] active，[2] own，[1] GO，[0] ARM |
| 0x208 | 100 MHz 驻留周期数，必须非零 |
| 0x20C W | [17:16] 档号，[15:8] 已写 ALC，[7:0] 原始 ALC；置 bit18 时仅标记当前已由 PS 召回的档 |
| 0x210 | 低 3 位信道掩码，bit0/1/2 = 37/38/39 |
| 0x214、218、21C | 三个信道的 NCO 步长：round(频偏 Hz × 2²⁴ / 8000000)，低 24 位补码 |
| 0x220、224 | 开门次数；当前三个 ALC 字，档 0 在低字节 |
| 0x228 | [14] 有测量，[13:8] 信道，[7:0] 有符号 dBFS |
| 0x22C W | 清除 Profile 有效位；配置写入在未授权、停机状态执行 |

fault：1 缺少 Profile 或配置非法；2 SPI 冲突；3 调谐或锁定失败；4 状态超时；5 非法状态。停止先写 1，等 active/own 清零；读计数、清 BLE RUN 后再写 0。由 PS 退出 Fast Lock、恢复原频率并核对保存的档。不要在板上有活动驱动时直接重配 PL。

## S5 连续输出

板端 scan_stream_v2 接口在 IIO 缓冲开启后由内核线程校准并召回 RX Profile，锁定 SPI0 后持续传输完整的 64 字节记录；只用单次 scan_test 读不到包流。固定模式在支持 fixed_stream_v2 时用单信道位和零驻留时间进入普通固定 RX，不周期性重新调谐。扫描模式非零驻留，使用全局序号与会话内单调时钟。驱动将新的 scan_stream_id 写入第一条零长度 S5RX 标记；主机匹配标记后才开始解码。退出时由板端恢复 LO 与档内容，避免 Windows 直接终止 Extcap 后残留 Fast Lock。抓包时不要并发打开同一块板或修改射频参数。

入口及测试命令见[主说明](../../README.md)，[实测记录](../../docs/NANO.md)。当前 FPGA 不需改动；断电后须使用包含新模块的扫描版 RAM 脚本重新加载。

## 构建与验证

在 pluto_sdr 根目录，沿用 [NANO 环境](../../docs/NANO.md) 的 BTLE_HDL_ROOT、Vivado 和隔离内核。每个命令均需通过再继续。仅在相同板型、匹配内核、无其他接收客户端时上板。

~~~powershell
.\.venv\Scripts\python.exe -B fpga/scan/build_scan.py --implement
.\fpga\scan\test.ps1
.\fpga\scan\test_receiver.ps1
wsl.exe -d Ubuntu --exec bash scripts/build_nano_ram_driver.sh --scan
.\.venv\Scripts\python.exe -B scripts/nano_spi_iq.py --scan --audit
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
~~~

新镜像和模块只在 build/nano-scan。原 R3 仍可运行 PS 参考测试：关闭 Wireshark 抓包后执行 `python -B -m host.fastlock`。参考测试会临时使用 RX 档 0–2，保存并恢复其内容；不证明扫描版 PL 已跳频。

只有加载验证通过、板卡断电重连回到隔离内核登录提示后才运行 [run.ps1](run.ps1)。该脚本在本机请求串口密码，加载到 RAM，先测原始 IQ 再运行 [90 窗口验收](../../host/scan_test.py)。驱动在内核线程上下文锁住 SPI 总线，采集计数而不保留报文内容。若已加载新版，仅执行 `python -B -m host.scan_test`。这是有限次验收，不是 Wireshark Auto Scan 接口；窗口数和真实切换耗时需分别测量。

### 反复启停与计数对账

已加载扫描镜像及修订驱动时，关闭其他 IIO 客户端，从 pluto_sdr 根目录运行：

~~~powershell
.\.venv\Scripts\python.exe -B -m host.scan_test --runs 112
~~~

每轮独立准备并恢复 RX，默认开门 90 次，112 轮共 10,080 次。逐轮写入 build/scan-repeat-*.jsonl，仅记录统计，不保存报文。核对各信道好帧之和等于 FPGA 好帧，记录数等于好帧加坏帧；溢出、连续性异常、对账差异或任一信道没有好帧都会停止测试并保留已写的记录。若某信道没有广播源，缺帧不一定意味着跳频失败。累计窗口数不等于单次连续运行时长，也不能代替 ILA 切频时延测量。
