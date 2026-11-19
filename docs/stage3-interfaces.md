# 第三阶段接口约定

包版本 S3-B1-20261118，接口 MCU3 v1。Q-05、Q-06 在此固定；B 维护公共依赖及后续兼容适配。TCP MCM1 v1 与第二阶段字段、错误码、命令保持原样。本包只实现 UDP 公共模块、模拟工具和监听器骨架；本节快照及正式服务器参数为 B 后续实现合同，不代表现有服务器支持。

> 2026-11-18 实现状态补充：以下开工包合同及其中“本包未实现”描述保留为发包时记录，线格式、公共接口和 A 的任务均未改变。当前工作区 B 已实现 MCMS v1、正式服务器新增参数、保存回滚与发送；运行方法见根 README，验证见 [B 端记录](results/stage3-b-checks.md)。A 的监听器仍待交付，不能将 B 的测试 socket 结果视为 A 验收。

> 2026-11-20 接入状态补充：A 监听器已收到并由 B 完成本机接入与必要错误处理加固，以下线协议、参数和正常输出合同均未改变。文中的“骨架现状”“本包未实现”均为历史开工包状态，当前实现和证据见 [第三阶段检查](results/stage3-checks.md)。

## Q-05 UDP 线格式

IPv4 UDP，一个数据报恰为 100 字节。不得发送 C 结构体内存。所有多字节整数为无符号大端。无需登录，无应答、重传、订阅或认证；CRC 只检查数据完整性，不证明来源。UDP 仅作提示，TCP 查询才是业务状态依据。

| 偏移 | 字节数 | 字段 | 规则 |
|---|---:|---|---|
| 0 | 4 | magic | ASCII MCU3，4d 43 55 33 |
| 4 | 1 | version | 1 |
| 5 | 1 | type | 1 NEW_ITEM，2 RESERVED，3 COMPLETED |
| 6 | 2 | total_length | 100，包括头、标题和 CRC |
| 8 | 4 | event_id | 非零，服务器每次新事件递增，持久化；不回绕 |
| 12 | 4 | item_id | 非零商品 ID |
| 16 | 4 | trade_id | NEW_ITEM 为 0；另两类非零 |
| 20 | 4 | seller_id | 非零卖家 ID |
| 24 | 4 | buyer_id | NEW_ITEM 为 0；另两类非零且不等于卖家 |
| 28 | 4 | price_cents | 1..9999999 澳门币分；发布为标价，预留/完成为成交价 |
| 32 | 64 | title | 1..63 字节有效 UTF-8，NUL 终止，剩余补零 |
| 96 | 4 | crc32 | 前 96 字节的 IEEE CRC32，大端存储 |

标题继承 S2 校验：拒绝非最短 UTF-8、代理码点、超过 U+10FFFF、C0/C1 控制字符、DEL；必含非 U+0020/U+3000 字符。三类均携带标题和上表全部字段，没有时间戳、描述、密码、学生号。ID 上限 UINT32_MAX；事件编号用于识别，不要求监听器去重、排序或重建状态。一个服务器数据目录中的事件编号跨重启连续；更换数据目录后可能重新开始。

CRC32 多项式反射值 0xedb88320，初值和最终异或均 0xffffffff；与 Python zlib.crc32 一致。黄金检查：ASCII 123456789 → cbf43926。接收长度不是 100（包括空包、过长、截断）必须整包拒绝。优先级：参数/重叠 → 实际长度 → magic → version → type → 声明长度 → CRC → 字段。不得用 strlen 计算数据报长度。

## 公共 C 接口

文件：`include/udp_event.h`、`src/common/udp_event.c`；复用 `include/market.h`、`include/protocol.h` 和 `src/common/market_protocol.c` 的标题校验。独立构建不依赖正式服务器。宿主结构体为 `mcm_udp_event`，字段与上表一致（不包含 magic/version/length/crc）；填充前清零，title 必须补零。

```c
mcm_udp_result mcm_udp_decode(const uint8_t *wire, size_t length,
                              mcm_udp_event *event);
mcm_udp_result mcm_udp_encode(const mcm_udp_event *event,
                              uint8_t *wire, size_t capacity);
const char *mcm_udp_type_name(uint8_t type);
const char *mcm_udp_result_name(mcm_udp_result result);
uint32_t mcm_udp_crc32(const uint8_t *bytes, size_t length);
int mcm_udp_parse_port(const char *text, uint16_t *port);
```

返回值：OK=0，ARGUMENT=-1，LENGTH=-2，MAGIC=-3，VERSION=-4，TYPE=-5，CHECKSUM=-6，FIELDS=-7（C 名称均有 MCM_UDP_ 前缀）。解码失败时 event 完全不变；编码失败时 wire 不变；无动态分配。输入输出须为不重叠且非 NULL 的有效对象。编码容量至少 100，成功只写 100 字节；解码长度必须恰好 100。CRC 函数只在 length=0 时允许 NULL。类型/结果名称未知时返回 UNKNOWN。端口解析接受纯 ASCII 十进制 1..65535（可带前导零），成功返回 0，失败 -1 且输出不变。

## 监听器启动和输出

```sh
make udp-listener
./bin/mcm-udp-listener --help
./bin/mcm-udp-listener --bind 127.0.0.1 --port 24021
```

A 完成后的参数合同：默认 `--bind 0.0.0.0 --port 24021`；只允许这两个可选参数各一次，顺序不限。`--help` 必须独立使用；拒绝未知/多余/重复参数、缺值、非数字 IPv4 和无效端口。绑定地址是本机地址，不是发送目标。无环境变量覆盖。成功 help 返回 0，参数错误 2，系统调用错误 1，SIGINT/SIGTERM 正常退出 0。

成功 bind 后 stdout 输出并刷新 `READY bind=127.0.0.1 port=24021`。信号退出输出 `STOP` 并关闭套接字。参数错误 stderr 为 `ERROR arguments: <原因>`；系统调用失败 `ERROR <操作>: <原因>`，bind 操作名固定为 bind。坏包 stderr 输出 `DROP reason=LENGTH` 等公共结果名，继续接收。recvmsg 的 MSG_TRUNC 或实际长度非 100 统一 LENGTH；缓冲区采用 `MCM_UDP_RECV_CAPACITY=101`，防止有效前缀带多余字节被接受。不设 SO_REUSEADDR/SO_REUSEPORT，保证占用提示可测。采用有限 poll 等待配合只置标志的信号处理，避免空闲退出竞态。

正常事件 stdout 固定字段顺序，单行 UTF-8，及时 fflush；使用整数分转两位小数，不用浮点。例：

```text
EVENT NEW_ITEM event=1 item=1 trade=0 seller=1001 buyer=0 price=88.00 title=二手显示器
EVENT RESERVED event=2 item=1 trade=1 seller=1001 buyer=1002 price=80.00 title=二手显示器
EVENT COMPLETED event=3 item=1 trade=1 seller=1001 buyer=1002 price=80.00 title=二手显示器
```

全部有效重复和乱序事件按接收顺序显示，不丢弃旧编号，不推断状态。标题不加引号。监听器不发送 TCP 或业务请求。骨架现状：仅 help 已提供，其他调用 stderr 输出 UNIMPLEMENTED 并返回 2；A 在 TODO A1..A5 完成上述合同。

## 单播和广播

A 本机开发在两个终端使用相同端口。发送器默认目标 127.0.0.1:24021，`--scenario normal` 为三类事件；`all` 为 25 组，完整列表见 `--help`。发送端 `SENT` 只代表 sendto 成功，不能作为送达证据。

```sh
python3 scripts/stage3_udp_sender.py --host 127.0.0.1 --port 24021 --scenario all
```

广播：接收端绑定 `0.0.0.0`，发送端显式启用 SO_BROADCAST。先从实际网络配置取得子网广播地址，替换下例的 BROADCAST_IP；不要盲用示例网段。可用 `255.255.255.255` 尝试有限广播，但受路由、容器/NAT、AP 隔离和系统防火墙限制；跨机器须在另一台机器记录监听输出。

```sh
./bin/mcm-udp-listener --bind 0.0.0.0 --port 24021
python3 scripts/stage3_udp_sender.py --host BROADCAST_IP --port 24021 --broadcast --scenario normal
```

`--broadcast` 只打开 socket 权限，不自动选择网卡/修改目的地址。广播和跨机器结果分开记录。本包测试仅在回环进行，没有广播或跨机器通过结论。

B 后续正式服务器保留当前 TCP 启动方式，增加 `--snapshot PATH`（默认 data/runtime/market.snapshot）、`--udp-host IPv4`（默认 127.0.0.1）、`--udp-port 1..65535`（默认 24021）、`--udp-broadcast`、`--no-udp`。无环境变量替代；重复/缺值/非法参数启动失败；no-udp 与显式 UDP 参数互斥。当前正式服务器尚不支持这些新增参数。只在首次发布、首次接受报价形成预留、首次双确认完成且快照成功后各发送一次；重复请求/业务重试、单方确认、失败操作不发事件。发送失败仅记日志，不回滚已提交业务，也不补发 TCP 写请求。

## Q-06 完整快照合同

格式 MCMS v1 是二进制完整快照；无宿主结构体布局、无 JSON、无会话与请求缓存。相对路径相对于服务器启动工作目录。默认 `data/runtime/market.snapshot`；父目录不存在时创建（0700），文件权限 0600。不读取 .tmp 文件或自动回退旧格式。仅单个服务器进程独占一个数据目录，不支持多进程同时写。

全部整数大端，48 字节头后连续为 item、offer、trade 记录，分别使用现有 S2 `mcm_encode_item/offer/trade` 布局和校验，固定长度 336/24/28 字节；每类按 ID 严格递增。

| 偏移 | 长度 | 内容 |
|---|---:|---|
| 0 | 4 | ASCII MCMS |
| 4 | 2 | version=1 |
| 6 | 2 | header_length=48 |
| 8 | 4 | total_length=48+336*I+24*O+28*T |
| 12 / 16 / 20 | 各 4 | item_count / offer_count / trade_count |
| 24 / 28 / 32 | 各 4 | last_item_id / last_offer_id / last_trade_id |
| 36 | 4 | last_event_id |
| 40 | 4 | 保留，必须为 0 |
| 44 | 4 | 全文件 CRC32，计算时本字段按 4 个零处理 |

容量上限 I=1024，O=8192，T=1024；先检查长度、容量及算术溢出，再分配/解析；必须精确 EOF，拒绝尾随数据和截断。最后 ID 等于该类最大 ID，空类为 0（当前模型只追加、不删除）；last_event_id 等于 I + RESERVED 商品数 + 2*COMPLETED 商品数。加载后按 last+1 分配，达到 UINT32_MAX 时拒绝需新编号的操作，返回现有 2006，不回绕。

先加载到候选 store，再一次性发布。除逐记录校验外，须验证所有用户来自预置账号、报价/交易引用存在、卖家匹配商品、买卖双方不同、交易与报价金额和双方匹配；ACCEPTED 报价与交易双向唯一关联。AVAILABLE 无交易和 ACCEPTED 报价；RESERVED/COMPLETED 商品恰有一条对应交易及 ACCEPTED 报价，其余报价只能 REJECTED/INVALIDATED。PENDING 只属 AVAILABLE，同商品同买家最多一条；REJECTED/INVALIDATED 不指向交易。交易状态与商品一致，COMPLETED 必须双方确认位均为 1，RESERVED 不得双确认；所有确认位只能 0/1。发现不一致即启动失败。

文件缺失（仅 ENOENT）初始化空业务，last IDs 和 event ID 都为 0。权限拒绝、读取错误、坏 magic/版本/CRC/长度、重复编号或关系不一致都明确报错并非零退出，不覆盖坏文件，不静默当空库。恢复业务后建立全新的在线会话和请求缓存，不提供跨重启请求去重。

写操作（包括报价、拒绝和单方确认）在候选状态上处理；完整编码到同目录唯一临时文件（mkstemp），检查写入、fflush、fclose、rename。所有失败发生在原子替换前，删除临时文件并保留原快照与原内存、所有计数及关联，返回现有 9999 INTERNAL_ERROR（文本 snapshot save failed），不发成功 UDP。rename 成功后仅执行不失败的内存提交，再排队业务成功响应、发送 UDP。排队空间须在业务执行前预留；提交后 TCP 断线也不撤销，客户端重登查询。第一版不承诺 fsync/机器断电耐久性，不要求删除旧临时文件才能启动。

B 后续测试专用构建提供一次性故障点 open/write/flush/close/rename，逐点注入并检查完整候选操作回滚；生产二进制不启用该测试开关。故障注入用例包括首次发布、接受报价和单双方确认、旧快照重新加载以及事件计数未增长。本包只固定此约定，尚无快照读写或这些故障测试的实现与通过结论。
