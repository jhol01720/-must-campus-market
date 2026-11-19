# 第三阶段 A 一次正式交付说明

- 交付编号：S3-B1-20261118（2026-11-18）
- 交付人：成员 A
- 交付范围：独立完成 `src/client/udp_listener.c`，显示 NEW_ITEM / RESERVED / COMPLETED 三类动态，并填写本说明。A 只维护上述两个文件，完成后正式交付一次。
- 边界声明：B 已提供公共 UDP 依赖、模拟发送器、测试和可编译骨架，后续负责服务器保存恢复、事件发送、接入与收尾。**当前开工包不代表监听器或第三阶段整体已经验收。** A 不修改公共依赖、服务器、TCP 客户端或测试框架，不增加交付文件数。

## 1 版本与基线

| 项 | 内容 |
| --- | --- |
| 开工包版本 | S3-B1-20261118，见 `PACKAGE_VERSION.txt` |
| 包基线提交 | `5bd231307035f9cf45d43d790ecf8b1d83ce3721` |
| 精确内容 | `PACKAGE_MANIFEST.json`（SHA-256 清单）；包为该基线上的工作目录快照 |
| 骨架状态 | 骨架只提供 `--help`，其他启动输出 `UNIMPLEMENTED` 并返回 2，**未记为监听功能通过** |
| 最终版本标识 | 本地工作目录快照，基于上述基线，仅改动第 3 节两文件；本次未提交、未推送（分工表明确「本次不要求提交或推送」）。若改用分支交付，补录分支名与提交号：`____________`（可选） |
| 校验时机 | `python3 scripts/verify_stage3_package.py` 在完整解压后、**构建生成额外文件之前**执行 |

## 2 环境

- 运行要求：C11 + POSIX、Make、Python3 标准库；Windows 使用 WSL 并记录实际系统；无需 pip 或正式服务器。
- 本机实测输出（A 执行下列命令后据实补录，不得抄预期值）：

| 命令 | 实际输出 |
| --- | --- |
| `uname -srm` | 【执行后补录】 |
| `cc --version` | 【执行后补录】 |
| `make --version` | 【执行后补录】 |
| `python3 --version` | 【执行后补录】 |

## 3 交付文件（仅两文件，保留项目相对路径）

| 文件 | 职责 |
| --- | --- |
| `src/client/udp_listener.c` | 完成 TODO A1–A5：参数、绑定、接收、公共解码调用、展示、异常和退出 |
| `docs/handoffs/stage3-a-delivery.md` | 记录版本、平台、命令、真实测试结果和遗留问题（本文件） |

## 4 实际实现（A1–A5）

**A1 参数**：默认 `--bind 0.0.0.0 --port 24021`（`MCM_UDP_EVENT_PORT`）；`--bind` / `--port` 各最多一次、顺序不限。`--bind` 用 `inet_pton(AF_INET, ...)` 校验 IPv4；`--port` 用公共 `mcm_udp_parse_port(text, uint16_t*)`（严格十进制 1..65535，失败输出不变）。`--help` 仅作为唯一参数时打印 usage 并返回 0；重复、未知、缺值、空值、符号开头、非法地址、超范围端口一律以 `ERROR arguments:` 开头写 stderr 并返回 2。

**A2 初始化**：`sigaction` 注册 SIGINT / SIGTERM，处理函数仅置 `volatile sig_atomic_t` 标志，且不设 `SA_RESTART`，保证信号能打断阻塞等待。`socket(AF_INET, SOCK_DGRAM, 0)` 后 `bind`，**不设置** `SO_REUSEADDR` / `SO_REUSEPORT`。绑定成功后向 stdout 打印并 `fflush` `READY bind=<ip> port=<port>`；socket / bind 失败输出 `ERROR bind: <strerror>` 并返回 1。

**A3 接收**：`poll` 超时 200 ms，空闲时反复检查停止标志，避免信号到达后无限等待。`recvmsg` 写入 `uint8_t bytes[MCM_UDP_RECV_CAPACITY]`（=101），该多出的 1 字节用于探测「100 字节合法前缀 + 多余字节」。`MSG_TRUNC` 或实际长度 ≠ `MCM_UDP_EVENT_SIZE`（100，含零字节 UDP，视作坏包而非断线）→ stderr `DROP reason=LENGTH` 后继续；`EINTR` 检查停止标志，`EAGAIN`/`EWOULDBLOCK` 回到等待，其他系统错误 `ERROR recv: <原因>` 并清理退出。

**A4 展示**：`mcm_udp_event event = {0};` + `mcm_udp_decode(bytes, n, &event)`，不按偏移手工解析线协议，不自行设计协议。失败 → `DROP reason=<mcm_udp_result_name(r)>` 后接下一包；成功按固定字段顺序输出**完整单行**并 `fflush(stdout)`：

```
EVENT <NEW_ITEM|RESERVED|COMPLETED> event=<u32> item=<u32> trade=<u32> seller=<u32> buyer=<u32> price=<整数元>.<两位分> title=<...>
```

金额用 `price_cents / 100` 与 `% 100` 的整数除法/取余格式化，`PRIu32` 输出；标题直接取公共结构体 `title`。重复、乱序包按到达顺序照常显示，不去重、不排序、不发 TCP 写请求、不改变任何业务状态。UDP 不认证发送者、不保证送达。

**A5 退出**：SIGINT / SIGTERM 后 `close(fd)`、打印 `STOP`、返回 0；轮询 / 接收致命错误返回 1；所有错误路径均关闭 socket。未启用端口复用，退出后可用同一端口立即重启。

## 5 构建、自检与手动对拍命令

```sh
python3 scripts/verify_stage3_package.py        # 预期 PASS S3-B1-20261118 + 文件数
cc --version && make --version && python3 --version && uname -srm
make all udp-listener
make test-stage3-deps                          # 预期 PASS UDP codec / PASS UDP tools
make test-stage3-deps-sanitize
./bin/mcm-udp-listener --help
./bin/mcm-udp-listener --bind 127.0.0.1 --port 24021
# 另一终端（默认 127.0.0.1:24021）
python3 scripts/stage3_udp_sender.py --scenario all
```

`--scenario all` 覆盖中文、63 字节标题、金额/编号上限、非法版本、未知类型、空包、超长、截断、CRC/字段错误、重复和乱序；`SENT` 不是收到确认，须逐条核对监听器输出。接口以 `docs/stage3-interfaces.md` 为准，操作入口为 `START HERE.txt`。

## 6 执行记录（须由 A 本人据实补录）

> 分工表要求「A 将命令、退出码、环境、关键输出、失败和未运行原因全部写入交付说明」，指南要求「依赖自检和 A 功能检查分别填写，**不将预期输出抄作实测结果**」。下表「预期」列仅作对照，不是实测；退出码与关键输出须按本地真实执行结果填写，未运行项写明原因。日志摘要写入本表，本地保留完整日志。

| # | 命令 | 预期（仅对照） | 退出码 | 关键输出 / 失败与未运行原因 |
| --- | --- | --- | --- | --- |
| 1 | `python3 scripts/verify_stage3_package.py` | `PASS S3-B1-20261118` + 文件数 | 【据实补录】 | 【据实补录】 |
| 2 | `make all udp-listener` | 构建成功 | 【据实补录】 | 【据实补录】 |
| 3 | `make test-stage3-deps` | `PASS UDP codec` / `PASS UDP tools` | 【据实补录】 | 【据实补录】 |
| 4 | `make test-stage3-deps-sanitize` | 同上，无 sanitizer 报错 | 【据实补录】 | 【据实补录】 |
| 5 | 手动 `--scenario all` 对拍 | 合法包逐条 EVENT，坏包逐条 DROP | 【据实补录】 | 【据实补录】 |
| 6 | `make test-stage3-listener` | `PASS A listener` | 【据实补录】 | 【据实补录】 |
| 7 | `make test-stage3-listener-sanitize` | `PASS A listener`，无 ASan/UBSan 报错 | 【据实补录】 | 【据实补录】 |
| 8 | `make test-stage2` | 第一、二阶段回归通过 | 【据实补录】 | 【据实补录】 |
| 9 | `make test-stage2-sanitize` | 回归 + sanitizer 无报错 | 【据实补录】 | 【据实补录】 |
| 10 | `python3 scripts/package_stage3_a.py ../stage3-A-delivery.zip` | 生成仅含两文件的 ZIP | 【据实补录】 | 【据实补录】 |

- 第 6、7 项为完整监听器检查（参数、占用、默认地址和端口、25 组报文、每个坏包后的好包、重复乱序、空闲信号退出及同端口重绑）；当前骨架应失败，不得改成跳过。
- 第 8、9 项回归已有功能，不能代替 UDP 验收。默认 24021 须空闲；日志出现 sanitizer 错误时不得宣称通过。
- 依赖自检（3、4）与 A 功能检查（6、7）分别填写，不互相替代。

## 7 广播与跨机器范围

- **结论：未运行，本交付不含这两类通过结论。** 原因：本次仅完成本地回环单播自检，未具备可用局域网广播条件与第二台机器核对条件；按指南，回环单播不能算广播或跨机器通过。
- 若后续具备条件，命令模板如下（`BROADCAST_IP` 必须替换为本机子网广播地址）：

```sh
./bin/mcm-udp-listener --bind 0.0.0.0 --port 24021
python3 scripts/stage3_udp_sender.py --host BROADCAST_IP --port 24021 --broadcast --scenario normal
```

  须记录发送与接收命令、两端平台与实收输出；跨机器必须在另一台机器核对接收。广播可能受路由、容器/NAT、AP 隔离及防火墙限制。

## 8 失败项与遗留问题

| 现象 | 复现命令 | 实际输出 | 处理 |
| --- | --- | --- | --- |
| 实现层面未发现遗留问题；运行时以第 6 节实测记录为准 | — | — | — |

- 若本地执行出现失败，按上表补录「现象 / 复现命令 / 实际输出」，由 B 处理；A 不擅自改协议、公共依赖、服务器或测试标准，不增加交付文件数。
- 接口或测试存在问题时，保留命令与错误写入本文件，交 B 在接入后处理兼容与收尾。

## 9 打包与一次交付

```sh
python3 scripts/package_stage3_a.py ../stage3-A-delivery.zip
```

只打包 `src/client/udp_listener.c` 与 `docs/handoffs/stage3-a-delivery.md`，保留项目相对路径；输出 ZIP 已存在时脚本拒绝覆盖，需另换输出名。A 完成全部本地工作后**正式交付一次**；也可提供只改这两文件的分支与提交号。本次不要求提交或推送。B 接入后负责真实服务器持久化 / 通知联调、平台适配及收尾，**不要求 A 再正式交付**。

## 10 阶段边界（供 B 接入，摘自分工表）

- Q-05 已固定为 MCU3v1：每包 100 字节、大端整数、UTF-8 标题和 CRC32，默认 UDP 24021；A 调用 `mcm_udp_decode`，不自行设计线协议。
- Q-06 已固定为 MCMS v1 快照合同（48 字节头、S2 记录、全文件 CRC、原子替换、失败返回 9999 等），本次**只固定合同、不实现服务器功能**；快照不恢复在线会话或请求缓存，不承诺跨重启请求去重和断电耐久性。
- B 后续完成真实服务器与三个 C 客户端、监听器的保存恢复和通知联调，覆盖损坏快照、失败回滚、编号恢复、重复操作与旧功能回归；局域网广播、跨机器结果单列。第四阶段的交易并发和最终演示不在本次范围。
