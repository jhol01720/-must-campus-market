# 参考资料与使用记录

这些资料供学习网络编程和模块组织。仓库初始化时尚未引入第三方源代码，也没有本项目业务测试结果。详细阅读方法见 [GitHub 参考与使用指南](plans/github-reference-guide.docx)。

## 网络基础和服务器事件循环

Beej 网络编程教程源码仓库：[https://github.com/beejjorgensen/bgnet](https://github.com/beejjorgensen/bgnet)

select、多客户端、短发送与数据封装教程：[https://beej.us/guide/bgnet/html/split/slightly-advanced-techniques.html](https://beej.us/guide/bgnet/html/split/slightly-advanced-techniques.html)

TCP 客户端服务器与 UDP 数据报示例：[https://beej.us/guide/bgnet/html/split/client-server-background.html](https://beej.us/guide/bgnet/html/split/client-server-background.html)

A 参考编解码、收发和 UDP 示例；B 参考 select 连接循环，并自行实现非阻塞连接缓冲和发送队列。

## C 交易业务组织

C 交易系统项目与业务需求说明：[https://github.com/Chugh3012/trading-system](https://github.com/Chugh3012/trading-system)

C 交易服务器源码与请求处理：[https://github.com/Chugh3012/trading-system/blob/master/server.c](https://github.com/Chugh3012/trading-system/blob/master/server.c)

B 学习请求处理和查询的组织方式。我们的业务是卖家接受报价、预留商品和双方确认，需要按自己的规则实现和验证。

## C 客户端和协议组织

C 多客户端聊天项目与构建说明：[https://github.com/BaseMax/c-tcp-chat](https://github.com/BaseMax/c-tcp-chat)

协议头文件与字段定义：[https://github.com/BaseMax/c-tcp-chat/blob/main/protocol.h](https://github.com/BaseMax/c-tcp-chat/blob/main/protocol.h)

消息方向、字段与响应说明：[https://github.com/BaseMax/c-tcp-chat/blob/main/PROTOCOL.md](https://github.com/BaseMax/c-tcp-chat/blob/main/PROTOCOL.md)

客户端源码与收发处理：[https://github.com/BaseMax/c-tcp-chat/blob/main/client.c](https://github.com/BaseMax/c-tcp-chat/blob/main/client.c)

构建、启动与日志检查的 Demo 脚本：[https://github.com/BaseMax/c-tcp-chat/blob/main/demo.sh](https://github.com/BaseMax/c-tcp-chat/blob/main/demo.sh)

A 学习文件组织、客户端交互和演示步骤。本项目需要自行实现完整帧收发、短写处理、超时及受控子进程清理，不能把参考项目直接当作实现。

## TCP 业务与 UDP 动态的职责划分

双通道交易系统架构参考：[https://github.com/ali-soomro/Trading-Simulator](https://github.com/ali-soomro/Trading-Simulator)

两人共同参考交易通道和动态监听器的职责。本项目保持 C11 命令行方案。

## 实际使用时记录

采用某项参考后，填写下列字段；复制或改写代码前核对适用许可，并保留要求的声明。

| 字段 | 内容 |
|---|---|
| 来源 | 作者、仓库、完整网址和源文件 |
| 版本 | 实际使用的 commit SHA 或 release、访问日期 |
| 用途 | 设计参考、直接复用或改写代码 |
| 对应实现 | 本项目的文件和函数 |
| 修改内容 | 针对协议、并发、错误处理和业务规则的修改 |
| 许可 | 已核实的条款及声明存放位置 |
| 验证 | 实际测试命令、项目提交版本、结果和日志位置 |

许可证信息以实际采用版本为准；当前不将资料列表视为已采用代码的声明。

## 2026 年 11 月 10 日登录协议的实际参考记录

本次实际核读 Beej 第 7.4、7.5、7.6 节，以及 BaseMax/c-tcp-chat 的 protocol.h、PROTOCOL.md 和 client.c。下面记录它们对应到本项目的具体改动。没有复制第三方源代码，没有运行参考项目，也没有把参考项目测试结果当成本项目结果。

### Beej 网络编码与消息边界

参考章节完整网址：[https://beej.us/guide/bgnet/html/split/slightly-advanced-techniques.html](https://beej.us/guide/bgnet/html/split/slightly-advanced-techniques.html)

版本：2026-11-10 读取在线指南第 7 章，未固定网站源码 SHA。用途：设计参考。

第 7.4 节讨论短发送，第 7.5 节讨论可移植二进制序列化，第 7.6 节讨论长度头、补零字段、残帧与多帧处理。落实到本项目：protocol.md 明确先收头再收负载、保留残片；protocol.h 提供固定偏移和长度；样例同时给字段解释和完整十六进制。非阻塞发送队列与 4096 字节上限来自本项目架构约定；教程的同步发送示例不直接放入 select 事件循环。

### c-tcp-chat 的公共协议组织与代码核对

版本：`573fbdfdf94e557680134f0f922af8f4cf8adee5`，2026-11-10 通过 GitHub API 读取以下文件。用途：设计参考、源码核对。

固定版本的协议头定义：[https://github.com/BaseMax/c-tcp-chat/blob/573fbdfdf94e557680134f0f922af8f4cf8adee5/protocol.h](https://github.com/BaseMax/c-tcp-chat/blob/573fbdfdf94e557680134f0f922af8f4cf8adee5/protocol.h)

固定版本的消息与方向说明：[https://github.com/BaseMax/c-tcp-chat/blob/573fbdfdf94e557680134f0f922af8f4cf8adee5/PROTOCOL.md](https://github.com/BaseMax/c-tcp-chat/blob/573fbdfdf94e557680134f0f922af8f4cf8adee5/PROTOCOL.md)

固定版本的客户端收发代码：[https://github.com/BaseMax/c-tcp-chat/blob/573fbdfdf94e557680134f0f922af8f4cf8adee5/client.c](https://github.com/BaseMax/c-tcp-chat/blob/573fbdfdf94e557680134f0f922af8f4cf8adee5/client.c)

参考其把公共常量放入头文件、按方向写消息说明的组织方式。核对发现：头文件字段相加为 548 字节，而 PROTOCOL.md 写 547；send_message_to_server 只调用一次 send 并检查负值；recv_message_from_server 在一次 recv 返回正数后报告成功。

因此，本项目明确区分主机结构与线上字节，固定偏移并使用黄金字节交叉检查，要求完整帧收发及短写处理。该项目按用户名注册，没有密码认证；本项目的账号密码验证、1004–1007 错误码和请求缓存规则是自己的约定，不归因于该参考。

### 项目自身依据与验证范围

16 字节头、请求编号位于偏移 8、负载长度位于偏移 12、student_id[16]、password[32] 和响应 flags 沿用 [原任务计划书](plans/original-project-plan.docx)。具体认证状态与样例见 [登录协议](protocol.md) 和 [样例说明](login-examples.md)。

trading-system 和 Trading-Simulator 继续作为业务组织、TCP 与 UDP 职责的后续参考，本次不把它们作为密码登录实现依据。尚未复制或改写代码；后续采用代码时再核实相应版本的许可并保留声明。

本次验证入口为 `python3 scripts/check_login_contract.py`，检查头文件 C11 语法、常量、文档与黄金字节的一致性；实际执行结果见 [本次检查记录](results/login-contract-review.md)。真实编解码和网络联调仍待实现。

## 2026-11-10：B 最小服务器的实际参考

本轮重新实际阅读下列内容，独立编写实现，没有复制或改写第三方源码，没有运行参考项目。用途为设计参考；没有引入需要分发的第三方代码或许可声明。没有将参考仓库的可访问性视为代码复用许可。

### Beej：select、短发送、消息封装

来源：Brian “Beej Jorgensen” Hall，[在线第 7 章](https://beej.us/guide/bgnet/html/split/slightly-advanced-techniques.html)，访问日期 2026-11-10，在线版未固定源码 SHA。

| 实际阅读位置 | 读到的具体方法 | B 的对应实现 |
|---|---|---|
| 7.3 `select()`，`handle_client_data` 和 main 循环 | select 修改 fd 集合；使用最大 fd + 1；EOF 关闭；就绪后仍可能无法读取 | `server.c:run_server` 每轮重建读写集合；`nonblocking` 设置 O_NONBLOCK；`connection_read` 处理 EOF/EAGAIN |
| 7.4 `Handling Partial send()s`，`sendall` 示例 | send 的正返回值可能小于请求长度，需要保留发送偏移 | `connection_write` 使用环形队列 head/used，短写继续、EAGAIN 返回事件循环；不在 select 回调内等待发完 |
| 7.6 `Son of Data Encapsulation`，长度头和两种接收策略 | 可先收长度/头，再按剩余长度收负载；另一策略要保存跨帧残片 | `connection_read` 采用第一种策略：16 字节头、检查 4096 上限、累计当前负载；循环提取粘连帧，保留半帧 |

64 KiB 队列、128 连接上限、每轮 IO 预算和 2 秒错误关闭由本项目需求确定，不归因于教程。

### trading-system：认证、连接身份和请求分派

来源：Chugh3012，[固定版本 server.c](https://github.com/Chugh3012/trading-system/blob/1a5fbed03bdd15dc431325e57ac548a055bccc21/server.c)。2026-11-10 用 `git ls-remote` 核对 master 为 `1a5fbed03bdd15dc431325e57ac548a055bccc21`，并读取该版本原始文件。文件 SHA-256：`5fc34728f7902e8356fc087fb63768e17aa2fc7fc040db6fc10dc963e584f989`。

实际核读 `verifyLogin`、`trader_id_sd`、main 的 accept/断线清理及 `switch(buffer[0])`。该源码以连接关联交易者 ID，再分派给 `handle_buy_request`、`handle_sell_request`、`view_order_status` 和 `view_trade_status`。对应本项目 `connection.c:dispatch` 只负责协议顺序/去重/分派，`session.c:session_login` 单独维护认证与在线状态，`connection_destroy` 统一清理身份。

该版本在 accept 路径同步调用 `verifyLogin`，内部直接 read/write，按文本首字符分派；不能直接用于本项目的非阻塞二进制分帧。B 用完整帧校验后才认证，先验证密码再查在线表。商品撮合、文本指令及文件存储没有引入本轮。

验证命令为 `make test-b` 及 ASan/UBSan 构建；基线版本、结果和限制见 [B 测试记录](../tests/results/server-login-2026-11-10.md)。公共编解码替身的结果不能作为 A 真实实现或真实客户端联调的证明。
