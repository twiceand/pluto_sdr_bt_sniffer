# 将 BTLE 接入当前 PlutoSDR 工程

> 本文记录标准 CLG225 版移植。当前实机为 CLG400 封装的 PlutoSDR NANO，见 [NANO 实机记录](NANO.md)。不要将这里的 CLG225 固件或旧 ZIP 中的 bitstream 加载到 NANO。

本次移植只接入 BLE LE 1M 主广播信道的接收链路。Windows 端入口为 [host/capture.py](../host/capture.py)，候选固件入口为 [scripts/build_iio.sh](../scripts/build_iio.sh)。[README](../README.md) 包含安装和运行命令。

## 来源和分工

- [JiaoXianjun/BTLE](https://github.com/JiaoXianjun/BTLE/tree/85401861e8f4b04b90cbaa0394c0f9d45ed02f18) 的基准提交为 `85401861e8f4b04b90cbaa0394c0f9d45ed02f18`。从同一基线迁入原有 Pluto RTL、板级设计、UIO 程序、CLI 和回归数据。当前 `BTLE` 是独立 Git 工作树，移植提交为 `81465f6180347b00ad2611cea593947a5c610c03`。外层 Zephyr 仓库保存了对应的[增量 Git 包](../deps/btle-pluto.bundle)。
- 接收 RTL（`BTLE/verilog/pluto/btle_rx_pluto_top.v`） 处理成对 IQ、跨时钟传输、GFSK 解调、广播访问地址检测、去白化、CRC 和排队。设计以 8 MSPS 接收，16 MHz 基带，采样相位掩码 `0x11`。AXI-Lite 窗口从 `0x43c00000` 开始，长 4096 字节。32 个队列槽各占 64 字节。
- Linux IIO 驱动（`BTLE/firmware/pluto/iio/README.md`） 通过寄存器启动接收、读取队首并按序号弹出，经 `ble-adv-rx` 和系统 iiod 上传原始记录。空闲时每约 100 ms 上传一条零长度心跳。该版本没有在开机时访问这一组 AXI 寄存器。原 UIO 版本留作对照，两种驱动不能同时占用相同地址。
- [Windows 适配层](../host/pluto.py) 配置接收频点并读取 USB IIO。每条记录的时间是检测到广播访问地址时的硬件计数。上位机转换为 10 ns 单位，舍入误差最大 5 ns。实时模式用首个有效包的主机接收时间估计起点，未与 UTC 同步。主机独立复核 PDU 长度和 CRC 后生成纳秒 PCAP。

## 从 Zephyr 提交恢复 BTLE 源码

仅在新检出的 `pluto_sdr` 目录中还没有 `BTLE` 时执行。需要完整的上游基线历史，移植提交从本地增量包导入。用 `git -C BTLE rev-parse HEAD` 核对上面的移植提交。

```powershell
git clone --no-checkout https://github.com/JiaoXianjun/BTLE.git BTLE
git -C BTLE bundle verify ../deps/btle-pluto.bundle
git -C BTLE fetch ../deps/btle-pluto.bundle HEAD
git -C BTLE switch -c pluto-rx FETCH_HEAD
```

Git 保存了源码和抓包样例。完整的 `verify.ps1` 和 `-SkipRtl` 还会检查本机生成的 FPGA 审核文件及固件，这些文件不随 Git 提交。只需验证回放时可直接执行 README 中的 `host.capture --ndjson` 命令。

本机备份 `build/BTLE-Pluto-port.zip` 包含本次移植的源文件、依赖的 BTLE 接收代码、XSim 样例、板级审核依据和 USB IIO 候选。解压到空目录后进入 `pluto_sdr`，按 README 建立 Python 环境。备份不含 Git 历史、第三方 HDL 子模块、旧版固件、WSL 编译树、Vivado 或 Python 环境。

## 复查离线结果

在本目录执行 `.\verify.ps1`。需要已运行 `.\setup.ps1`，并安装 Vivado 2026.1 和 TShark。可通过 `-VivadoRoot` 和 `-Tshark` 传入路径。`.\verify.ps1 -SkipRtl` 读取 examples 中的记录，跳过重新仿真。输出写入新的 `build/check-*` 目录。两种检查都不访问实机。

| 检查 | 结果及边界 |
|---|---|
| 单接收核（`BTLE/verilog/pluto/tb/run_capture_xsim.ps1`） | 覆盖相位掩码 0xff 和 0x11，含坏 CRC、非法长度、中止和恢复。按顺序导出三个信道的 [3 帧样例](../examples/capture.pcap)。 |
| 三路并行（`BTLE/verilog/pluto/tb/btle_rx_parallel_tb.sv`） | 三个真实 RX 核同时输入各 2800 个合成 IQ 样本。三个 PDU 逐字节匹配 Python 参考值，检测时刻都为第 729 个基带时钟计数。[3 帧样例](../examples/parallel.pcap) 只说明该向量下没有漏包。 |
| 板级 RX 顶层（`BTLE/verilog/pluto/tb/tb_iio_rx.sv`） | XSim 使用 15 个板级 RTL 文件和 XPM FIFO 模型，模拟驱动的 AXI 事务。每个信道连续送入两包，再停机切换。确认 6 包入队并弹出，队列丢包、IQ 溢出和错误计数都为 0。[原始寄存器读数](../examples/slots.txt) 经 [上位机检查](../scripts/check_slots.py) 导出 [6 帧样例](../examples/iio.pcap)。测试没有在仿真器中运行 ARM 内核或 USB。 |
| 主机和固件 | 23 个主机测试。TShark 检查信道、帧数和 CRC。另行运行过原 CLI 的 36 个 Pluto 测试和旧 UIO 协议的 98 项检查。 |
| 设计及固件 | 新路径下 Vivado 板级设计验证通过。15 个 RTL 源文件与旧实现暂存内容匹配，复用原有布线结果及压缩 bitstream，未重新布局布线。固件内容检查覆盖 11 种 FIT 配置、三个设备树、内核、FPGA、rootfs 和 FRM 尾部。 |

板级检查仍有 34 条 ADI 接口元数据告警。XPM 仿真在首次时钟沿报告复位输入未知，复位释放后的数据检查通过。复用的实现记录中 WNS 为 0.030 ns，WHS 为 0.050 ns，LUT 占用 71.43%，DSP 占用 50%。原平台的 67 条 CDC Critical 仍在，已有差异审核（`BTLE/doc/pluto_scan/04_platform_cdc_and_candidate.md`）。这些结果只用于实验候选。

## 构建 USB IIO 版固件

本机 WSL Ubuntu 使用已经配置、编译好的 `/root/src/plutosdr-fw-v0.39`。可用环境变量 `PLUTOSDR_FW_DIR` 指向等价的工作树。脚本会校验 Linux 提交 `f3da30df60047dc5a0b8fa8c640be774e0f784d9` 和 ADI HDL 提交 `065c8f186ef87ff049d279ed5859ee8d97d91808`。需要 ARM 交叉编译器、rsync、dtc、已构建的 mkimage、Buildroot 的原始 rootfs 以及已审核的板级产物。重建 FPGA 请参阅板级说明（`BTLE/fpga/pluto/README.md`）。新 bitstream 需要重新审核和更新校验依据。

```powershell
wsl.exe -d Ubuntu --exec bash scripts/build_iio.sh
.\.venv\Scripts\python.exe -B scripts/check_iio.py build/pluto-iio
Get-FileHash -Algorithm SHA256 build/pluto-iio/pluto.frm
```

构建在 WSL 临时目录中进行，成功后更新本工程的 `build/pluto-iio`。脚本不写设备，也不生成引导程序。当前 pluto.frm（`build/pluto-iio/pluto.frm`） 为 12,136,828 字节，SHA-256 为 `a0ba0e0ba89615a4a995a5577b160bdb27ce4c4fee5b237d53a8d4f158f09e0f`。详见本次清单（`build/pluto-iio/verification.json`）。重建时间等元数据可能改变哈希。历史目录 `BTLE/fpga/pluto/out/candidates/20261220_cdc` 是旧 UIO 方案。

## 原 CLG225 工程的验证边界

最初连接的设备报告 Rev.B、Z7010、v0.39-dirty，USB IIO 只出现 `adm1177-iio` 和 `xadc`。后来确认这台设备为 CLG400 NANO，临时加载匹配的 PL 及模块后已完成空口接收，见 [NANO 记录](NANO.md)。以下步骤仍适用于另行验证标准 CLG225 板。

1. 先保留 COM19 启动记录，核查硬件版本、实际加载的 FPGA、设备树和 AD936x 探测。早期自定义镜像有启动失败记录，先核对恢复路径（`BTLE/fpga/pluto/restore_runbook.md`）。
2. 用 `python doctor.py --ble` 只检查枚举和 64 字节扫描格式。驱动注册本身不能证明 FPGA 匹配，也不能保证 AXI 响应。未核实镜像与时钟前不要启动缓冲区。
3. 核实后可按 [README](../README.md) 固定监听 37、38 或 39，以已知广播源逐信道检查帧、CRC、序号和丢包计数。单板版只有一路 RX，没有三路同时接收能力。实机三路同步仍需另外选型射频前端和完成硬件验证。
