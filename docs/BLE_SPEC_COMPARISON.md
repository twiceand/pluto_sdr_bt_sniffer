# PlutoSDR NANO Sniffer 与 Bluetooth LE 规范对照

2026-12-31 · 独立仓库基线 `756654dfe20d`（原 Zephyr 提交 `5216654ba33`） · Wireshark/TShark 4.2.0 · HR Follow 连接版

**已验证：** 单射频分时扫描传统广播，收到指定 Zephyr 心率板的有效 CONNECT_IND 后，跟踪一条未加密连接，解析 LE 1M/2M、LL、L2CAP、ATT 和部分 GATT 属性。**未验证：** 完整 Bluetooth 5.4 功能、所有外设或整套 Profile 一致性。被动接收器不是协议端点，本表不是 SIG 认证结论。

以 [Core 5.4 正文](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-54/out/en/index-en.html) 为基准。**实测**指在本机 SDR 空口文件中观察到；**仿真**指测试向量或 RTL 验证；**仅解析**指具备解析路径，不能据此推断能跟踪该过程；**未验证**不代表不支持。以下统计来自同一份文件，不合并 nRF 或仿真样本。

## 1. 实测证据

见 [NANO 验收记录](NANO.md)、[连接版构建与测试](../fpga/link/README.md)。本地文件 `build/hr-link-1798654847388006800.pcapng` 未入库。62 秒内手机成功重连 7 次，SDR 收到 3 次目标请求，3 次都跟到 ATT。未捕获的 4 次不能计入跟踪成功数。

| 观察项 | 结果 | 核查方法 |
|---|---|---|
| 两端版本 | 第 192、194 帧均为 0x0D，即 5.4；公司 ID 分别为 0x0075、0x05F1 | `btle.control_opcode == 0x0c` |
| 广播 → 数据 | 第 180 帧 CH38，181 帧 CH19 事件 0，189 帧 CH27 事件 1，191 帧 CH7 事件 2 | `frame.number in {180,181,189,191}` |
| 数据物理信道 | 749 帧，覆盖 CH0–36；1M 63 帧、2M 686 帧；其中 LL Control 31 帧 | `btle.data_header.llid`、`pluto_ble.phy` |
| 上层 | 34 帧 CID 0x0004 的 ATT，含 16 帧通知；没有 SMP 样本 | `btl2cap.cid == 0x0004`、`btatt.opcode == 0x1b` |
| 属性值 | 电量和心率通知各 8 帧。第 213 帧 12%，第 272 帧 149 bpm | `pluto_ble.battery`、`pluto_ble.bpm` |

帧数不等于去重后的业务消息数。队列丢弃、IQ 溢出为零也不能证明空口无漏包。版本号按 [SIG Assigned Numbers](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Assigned_Numbers/out/en/Assigned_Numbers.pdf) 解读，表示对端声明，不是 Sniffer 的认证版本。

## 2. 物理层、广播与链路层

依据 Core Vol 6 [Part A：PHY](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-54/out/en/low-energy-controller/physical-layer-specification.html)、[Part B：LL](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-54/out/en/low-energy-controller/link-layer-specification.html) §§2.3、2.4、4.5、5。实现见 [接收核适配](../fpga/link/build_link.py)、[连接跟踪器](../fpga/link/rtl/link_tracker.v)、[选频器](../fpga/link/rtl/link_csa.v) 和 [主机重组](../host/link.py)。

| 功能 | 当前边界 |
|---|---|
| PHY、射频 | 实测 1M、2M，三广播与 37 个数据信道分时接收，非 40 路同时接收。已有频偏处理与 dBFS 统计，无逐包校准 dBm；不支持 LE Coded、CTE 测向、Channel Sounding。 |
| 传统广播 | 支持 ADV_IND、ADV_DIRECT_IND、ADV_NONCONN_IND、ADV_SCAN_IND、SCAN_RSP、CONNECT_IND 的接收格式。SCAN_REQ 在主机过滤；并非每种 PDU 均有实测样本。 |
| 扩展与周期广播 | 不跟踪 ADV_EXT_IND、AUX_ADV_IND、AUX_CHAIN_IND、AUX_CONNECT_REQ/RSP、AUX_SYNC_IND 或 PAwR。 |
| 建连 | 实测动态 AA、CRCInit、去白化、信道图、Hop、首窗、事件号及锚点同步。仅随机地址 `fb:95:41:d4:32:26`；Device 下拉框是主机过滤器，不改变 FPGA 目标。不能中途接入。 |
| 选频与时序 | CSA #2 实测，CSA #1 仿真。算法选择有已知边界，见第 5 节。已实现超时回扫，不等于完整监督超时及 SCA 窗口扩展模型。 |
| LL 数据 | 可见 SN、NESN、MD、LLID 和 Event。Source 依据锚点与包交替关系估算，漏帧可能导致方向、重传判断错误。 |
| 加密、并发、等时 | 启动加密时回扫；不持续跟踪密文、多连接、CIS、BIS 或 ISOAL。 |

### LL Control：解析与执行分开看

| Opcode | 过程 | 证据和动作 |
|---|---|---|
| 0x00 / 0x01 | Connection Update / Channel Map | RTL 按 Instant 更新，仿真覆盖；该空口文件未出现。 |
| 0x02 | Terminate | 实测 3 帧；结束跟踪并回扫。 |
| 0x03–06 | ENC / START_ENC | 识别后退出，不代表支持加密会话。 |
| 0x08 / 0x09 / 0x0E | Feature exchange | 实测 3 / 6 / 2 帧；对端宣告的功能不是 Sniffer 的能力。 |
| 0x0C | Version indication | 实测 5 帧；不能假定每次都收齐双方版本。 |
| 0x14 / 0x15 | Length request / response | 实测 4 / 3 帧；未实测 251 字节有效载荷。 |
| 0x16 / 0x17 / 0x18 | PHY request / response / update | 实测 2 / 0 / 3 帧；支持对称 1M ↔ 2M，收发方向采用不同 PHY 或切到 Coded 时退出。 |
| 其余控制过程 | Reject、Ping、连接参数请求、CTE、功率控制、Subrate 等 | 依赖 Wireshark 版本和输入，未逐项验证。解析字段不代表 FPGA 会执行后续时序变化。 |

## 3. Host 协议与 Profile

依据 Core Vol 3 Part A（L2CAP）、C（GAP）、[F（ATT）](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-54/out/en/host/attribute-protocol--att-.html)、[G（GATT）](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-54/out/en/host/generic-attribute-profile--gatt-.html)、H（SMP）。[PCAPNG 封装](../ble_pcap.py)保留原始 LL 字节，Wireshark 负责上层解析，[Lua 插件](../wireshark/pluto_ble.lua)补充实验板属性。HCI 是主机与控制器间的接口，不是空口 PDU。

| 协议 | 支持证据 |
|---|---|
| GAP | 广播、扫描响应、设备名、地址、16 位服务 UUID 实测。 |
| L2CAP | 实测 ATT 固定 CID；跨 LL 分片交给 Wireshark，未单独验收重组、LE CoC 或 EATT。FPGA 的 64 字节槽重组与 L2CAP 分片是两件事。 |
| ATT | 实测 Read By Type 请求/响应 7/5 帧，Read Blob 请求/响应 3/3 帧，Notification 16 帧。普通 Read 有构造帧回归；Write、Indication 等不列为本轮空口实测。 |
| SMP | 有 Wireshark 解析入口和统计字段，本轮 0 帧，不能据此验证配对过程。 |

**Profile 与 Service 不等价。** [Heart Rate Profile](https://www.bluetooth.com/specifications/specs/heart-rate-profile-1-0/) 描述角色和过程；[Heart Rate Service](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/HRS_v1.0/out/en/index-en.html) 定义属性。下表是本地实验固件的 5 个服务、16 个属性映射，不是 5 套 Profile 通过认证。

| Service | UUID | 已映射句柄（十六进制）及能力 |
|---|---|---|
| Generic Attribute | 1801 | 0003、0004、0006、0008：Service Changed、CCCD、客户端特性、Database Hash。映射不等于自动维护缓存。 |
| Generic Access | 1800 | 000B、000D、000F：设备名、外观、首选连接参数。000F 的读响应换算有构造帧验证。 |
| Battery | 180F | 0012、0013、0014：电量、CCCD、表示格式。电量通知实测。 |
| Device Information | 180A | 0017、0019：型号、厂商字符串；未验证完整 DIS。 |
| Heart Rate | 180D | 001C、001D、001F、0021：心率、CCCD、佩戴位置、控制点。心率通知实测；16 位心率、能量、RR 间期有构造帧验证。 |

没有完整服务发现时，原生 ATT 树仍可能显示 Unknown。插件仅对目标实验板补充名称和值；换固件后要重新核对句柄。HID、血压、温度、骑行、健身器械、厂商 128 位 UUID 等未做专项验证，不承诺业务语义解析。未实现 Mesh 或 LE Audio 专项跟踪。

## 4. 按 Core 版本看能力

| 版本 | 已覆盖与缺口（按功能归类，非逐版本互操作测试） |
|---|---|
| 4.0 / 4.1 | 传统广播、单条未加密 ACL、基础 ATT/GATT；未完整验证连接参数协商、LE CoC。 |
| 4.2 | 观察到 DLE 协商；长包空口验收、LE Secure Connections 全流程未完成。 |
| 5.0 | 实测 2M 和 CSA #2；无 Coded、扩展广播和周期广播跟踪。 |
| 5.1 | 有局部属性映射，无完整缓存一致性管理或测向。 |
| 5.2 | EATT 未验证，无 ISO 跟踪；未专项验证 LE Power Control。 |
| 5.3 | 未实现 Connection Subrating 调度。 |
| 5.4 | 实测两个声明 5.4 的端点使用常规连接；无 PAwR、加密广播数据专项支持。 |
| 6.0 及以后 | 未做版本覆盖评估，未实现 Channel Sounding。 |

## 5. 与规范的关键差距及验收条件

1. **P0 · CSA 选择。** Vol 6 Part B §4.5 规定传统建连时，ADV_IND / ADV_DIRECT_IND 和 CONNECT_IND 的 ChSel 必须同时为 1 才选 CSA #2；算法见 §4.5.8。当前跟踪器只取请求的 `pdu[5]`。本次目标 ADV_IND 196 帧、CONNECT_IND 3 帧的 ChSel 均为 1，不能覆盖反例。回归应覆盖下表，并测试前序广播缺失、不同地址、不同信道及过期关联。

   | 广播 ChSel | 请求 ChSel | 规范 | 当前 |
   |---|---|---|---|
   | 0 | 0 | #1 | #1 |
   | 0 | 1 | #1 | **#2，选错** |
   | 1 | 0 | #1 | #1 |
   | 1 | 1 | #2 | #2 |

2. **P0 · 方向与锚点。** 对照 §4.5.1、§4.5.6，在首包丢失、连续丢帧、重传和时钟漂移下验证；用参考抓包比对方向、事件号和信道。证据不足时标为未知，不能仅靠包交替推断。
3. **P1 · DLE。** §2.4 的 LL Length 包含可能存在的 4 字节 MIC，有效载荷上限为 251 字节。当前空口最大 Length 是 27（1M 27，2M 9）；255 字节仿真只检查槽容量。应在协商后实抓 251 字节明文，核对 CRC、分片重组和原始字节。
4. **P1 · 动态 GATT。** 按 Vol 3 Part G 的服务发现与缓存规则建立每台设备的 Handle → UUID 表。验证 Service Changed、Database Hash 变化、同句柄不同设备及缺失请求，不跨设备沿用固定表。
5. **P1 · LL 参数更新。** 在实机触发 0x00、0x01，核对 Instant 前后信道、间隔、锚点和计数回绕。扩展广播、Coded PHY、周期广播及 Subrating 另设验证场景。

## 6. 复核命令

在本目录运行。统计不需要连接板卡；自定义字段依赖已安装的 Pluto 插件。若使用其他文件，应按该文件重新统计，不能沿用上面的帧号。

~~~powershell
$f = 'build/hr-link-1798654847388006800.pcapng'
$t = 'C:/Program Files/Wireshark/tshark.exe'
.\.venv\Scripts\python.exe -B -m host.protocols $f
.\.venv\Scripts\python.exe -B scripts/check_hr_follow.py --read $f
& $t -n -r $f -Y 'btle.control_opcode == 0x0c' -T fields -e frame.number -e btle.control.version_number -e btle.control.company_id
& $t -n -r $f -Y 'btle.data_header.llid' -T fields -e btle.length | Measure-Object -Maximum
& $t -n -r $f -Y 'pluto_ble.bpm || pluto_ble.battery' -T fields -e pluto_ble.uuid | Group-Object
& $t -n -r $f -Y 'btle.advertising_address == fb:95:41:d4:32:26 && btle.advertising_header.pdu_type in {0,5}' -T fields -e btle.advertising_header.pdu_type -e btle.advertising_header.ch_sel | Group-Object
~~~

离线结果 FILE_LAYERS_PASS 不替代实机 LIVE_HR_FOLLOW_PASS。复测流程见[连接版说明](../fpga/link/README.md)，属性解析用例见 [test_gatt.py](../tests/test_gatt.py)。
