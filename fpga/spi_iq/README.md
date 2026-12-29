# NANO：先通 SPI，再读 ADC IQ

此分支只验证 PL 控制和 RX 原始采样，不执行跳频。适用于已核验的 CLG400 板和隔离内核；测试产物在 build/nano-spi-iq-r3，与原 [B3](../../NANO.md) 分开。早期 nano-spi-iq 和 nano-spi-iq-r2 测试目录均不是加载源。不要写入 Flash。不要给正在运行的 B3 热换 PL。

## 首次上板

在 pluto_sdr 根目录使用 PowerShell。关闭抓包、串口及其他 IIO 客户端。若运行 B3，先断电重连 NANO，等隔离系统启动且串口停在登录提示。运行下列命令，在本机终端输入设备密码，不要发到聊天、放入脚本或命令行：

~~~powershell
.\fpga\spi_iq\run.ps1
~~~

脚本核对构建清单、封装、内核、空闲状态，临时加载 PL 与匹配的 RAM 模块并测试。如果已经加载本版本，只需执行：

~~~powershell
.\.venv\Scripts\python.exe -B -m host.spi_iq
~~~

成功标志为 SPI_IQ_PASS。目录 build/iq-时间戳 保存 bist.npy、adc.npy、results.json。每组为 16,384 对小端有符号 16 位 I/Q（两列 I、Q），8 MSPS 下约 2.048 ms。若有数据但频谱检查失败，保留数组供排查。没有 PASS 不代表已读到有效 ADC 数据。断电恢复隔离镜像，再按原 B3 步骤可恢复 BLE 抓包。

## 测试边界

- PS 驱动负责 AD9363 上电校准、采样率 8 MSPS、带宽 2 MHz、RX LO 2402 MHz、AGC。TX LO 保持关闭。不是 PL 从复位起完整初始化射频芯片。
- Linux 在 SPI 总线锁内先用 PS 读 ID，排空之前的事务，再通过 0x43C00200 触发 PL。SPI 主机以 100 MHz 分频产生 10 MHz、Mode 1、24 位事务，CS 拉高后交还 PS。寄存器返回签名 0x53、8 位事务号、错误位 9、忙位 8、结果低字节。只用于此测试镜像，旧 B3 没有该寄存器。
- PL 读取 ID 0x037、锁定 0x247、BIST 配置 0x3F4 和掩码 0x3F6。只允许写 RX 测试音 83 F4 1B 或关闭 83 F4 00。读回须与 PS 一致。先验证内部数字测试音峰值在 ±Fs/32（250 kHz），再关闭注入、验证 0x3F4 为零并重新打开 DMA，检查 I、Q 均变化且测试音消失。测试音验证数字链路，不能证明射频灵敏度。若注入中断且无法确认恢复，断电重连。
- ADC → cpack → AXI DMAC → DDR → IIO → USB。移除 TDD 后旧 ADC DMA 的同步启动输入恒低；本实验版单独将 ADC sync 接高。DAC sync 与 TX 数据使能仍为低。每次打开缓冲丢弃第一块，使用第二块。
- 旧平台 RX/TX 外部时序及 SPI 板级建立保持仍需实测。PS 片选和时钟分别双触发器同步后判断空闲；串行时钟是间歇 SPI 引脚输出，不在 PL 内驱动寄存器时钟。内部时序通过不等于板级签核。

## 重新构建

先按 [NANO 构建说明](../../BTLE/fpga/pluto/nano/README.md) 准备 ADI HDL，令 BTLE_HDL_ROOT 指向封装好的 v0.39 副本。以下在工程根目录执行，保留短路径 Vivado 临时目录直到审核结束。

~~~powershell
.\.venv\Scripts\python.exe -B fpga/spi_iq/build_probe.py --implement
.\fpga\spi_iq\test.ps1
wsl.exe -d Ubuntu --exec bash fpga/spi_iq/build_driver.sh
.\.venv\Scripts\python.exe -B scripts/nano_spi_iq.py --audit
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
~~~

[PL 模块](rx_probe_spi.v) · [集成脚本](build_probe.py) · [总线互斥与命令白名单](rx_probe.inc) · [上位机验收](../../host/spi_iq.py)
