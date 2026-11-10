# B1/B2：服务器与登录独立验收

本文件保留初验结果，源码摘要对应初验时的版本。后续本地检查修复了完整请求后半关闭丢响应及测试启动失败清理问题，当前结果见 [本地检查记录](server-login-review-2026-11-10.md)。

日期：2026-11-10，Asia/Macau。分支：`feat/server-login`。从实际 `git fetch origin` 后的最新 `main` 创建，基线为 `79c9b897b2e5534abb09ef4eadd626691e4064ca`。开工时工作区干净，没有需要搬移或覆盖的既有修改。本轮改动尚未提交或上传，生产与测试源码版本由 [SHA-256 清单](server-login-source-sha256.txt) 标识。

**结论：B 的严格编译、会话模块、IO 故障注入和真实 TCP 独立测试通过；A 的公共编解码和真实 C 客户端尚未交付，完整联调未运行。** 测试服务器链接的是 `src/server/tests/codec_stub.c`，程序启动时打印 TEST ONLY；生产 Makefile 不会自动链接它。A 的头文件、协议文档、黄金样例、客户端及公共实现目录均未修改。

环境：macOS Darwin arm64，Apple clang 15.0.0，Python 3.14.0。所有 C 编译包含 `-std=c11 -Wall -Wextra -Werror -pedantic`。

## 执行命令与结果

仓库根目录执行：

```sh
make server-objects
make test-session test-io test-network
make server

make clean
make test-b CFLAGS='-O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer'

make clean
make test-b
git diff --check
```

`make server` 如预期返回非零，并输出：

```text
Missing A dependency: src/common/ codec implementation. Use make server-objects or make test-b; no production server built.
```

第一次 TCP 测试因执行沙箱禁止 bind 而全部报 `PermissionError: Operation not permitted`，未得到网络功能结果。随后在获准本机网络的执行环境中重跑，20 项全部通过。故障源是运行权限，无须修改服务器绕过限制。

最终普通构建输出摘要：

```text
PASS session: credentials, duplicate, cleanup, stale cleanup, UINT32_MAX exhaustion
PASS IO: short writes, ring wrap, send/recv EINTR/EAGAIN/EWOULDBLOCK, backpressure, 2000ms drain, EPIPE
slow-reader: sent=671744 bytes, send-would-block=197, other-login=0.69ms
Ran 20 tests in 1.466s
OK
PASS: 7 golden byte vectors, document hex, and 4 scenario mappings
PASS: C11 standalone header, include guard, 49 constants, and 3 array sizes
```

ASan/UBSan 构建也通过同样的会话、IO 和 20 项 TCP 测试，20 项耗时 2.540 秒，未出现 sanitizer 报告。慢读场景另一个连接登录耗时 0.95 ms。这些时间是单次本机观测值，不是性能保证。

另实际无参数启动 `./build/tests/server-stub`，连接 `127.0.0.1:24020` 发送黄金登录请求，收到与 `login_success` 完全相同的 24 字节；此时再启动一个无参数服务器，因端口占用返回非零。测试后均终止自己创建的进程。自定义端口由自动化测试在多个临时端口实际运行验证。

本地原始日志（由 `.gitignore` 排除）：[普通构建](local/server-login-normal.log)、[ASan/UBSan](local/server-login-sanitizers.log)、[默认端口启动](local/server-login-default-port.log)。本记录及源码摘要可随本地改动交接，日志未上传。

## 具体覆盖

| 项目 | 预期及实际结果 |
|---|---|
| 黄金样例 | 成功、错误密码、重复登录、非法补零响应逐字节匹配现有样例 |
| 认证顺序 | 未知账号/错误密码均 1004；已在线账号密码错误仍 1004；凭证正确才 1003 |
| 三账号 | seller/buyer1/buyer2 同时登录，稳定 user_id 1/2/3，会话编号分别分配 |
| 已登录连接 | 新 LOGIN 返回 1005 保持身份；非法负载仍先返回 1001 |
| 重放 | 成功重放保持 session_id；失败重放保持原错误，即使旧连接已退出 |
| 冲突与淘汰 | 同编号不同内容 1006 后关闭并清理身份；32 条 FIFO 淘汰后 1007；命中/过期不改淘汰顺序 |
| 编号边界 | 首个 request_id 可为 UINT32_MAX；不回绕；session_id 在 UINT32_MAX 后返回 9999、无身份副作用 |
| 断线 | 正常 EOF 和 SO_LINGER RST 后，新连接等待清理并使用新编号成功重登 |
| 分片 | 64 字节 LOGIN 的全部 63 个切分点和逐字节发送均通过 |
| 粘连 | 一次发送失败/成功/已登录三帧及下一帧残片，按顺序响应；5000 条连续请求响应完整有序 |
| 头/负载错误 | flags 1/2/3/4/高位/全 1、未知类型、客户端发送 ERROR_RESPONSE、错误长度与 ASCII、无终止零和非法填充均按约定处理 |
| 关闭优先级 | 坏 magic/零编号无响应关闭；版本错误优先于超长；超长头不等负载即报 9001 后关闭 |
| 截断帧 | EOF 位于 1/15/16/17/63 字节时不建立会话；后续合法登录成功 |
| 慢发送 | 连接停在首字节时另一个连接仍可登录，之后补齐原请求也成功 |
| 慢读取 | 小接收窗口连接持续发送而不读，发送端实际出现 would-block；其他连接登录 < 1 秒；恢复读取取得前 1000 条完整响应 |
| 多连接 | 20 连接竞争同账号：恰好 1 成功、19 返回 1003；128 连接容量满后拒绝新连接，已有连接仍可重放 |
| IO 故障注入 | 确定性 send/recv EINTR、EAGAIN、EWOULDBLOCK、3 字节短写、队列环绕、EPIPE，无数据丢失/重复 |
| 关闭期限 | 模块级注入单调时间验证 1999 ms 保留、2000 ms 关闭；网络测试另验证关闭型响应之后 EOF |
| 构建及退出 | clean 后严格重编译；非法端口拒绝；每个测试子进程均经 SIGTERM 清理退出；未输出密码 |

EAGAIN 与 EWOULDBLOCK 在本机数值可能相同，代码显式处理二者；故障注入验证对应分支。没有声称在 TCP 网络上自然触发了每一种系统调用错误。

## 交接与限制

操作入口和六个缺失函数见 [B 模块说明](../../src/server/README.md)。接到 A 的真实源码后执行 `make clean && make integration`，再与 A 的真实 C 客户端验证。当前生产对象成功编译，生产链接因缺失 A 依赖未完成；不能报告完整两端联调通过。

未运行 Linux、跨机器局域网、IPv6、内存分配失败或 fd >= FD_SETSIZE 的系统级注入；这些路径经过代码检查。2 秒超时的网络层排队饱和实测尚未做，已做模块级时钟边界检查。没有检测泄漏的独立工具运行，ASan/UBSan 无报告不等于完成泄漏专项验证。

普通空闲/网络黑洞连接无应用层超时，最多占用 128 个名额；模拟账号和明文密码仅用于课程 Demo。没有扩展任何商品、报价、持久化或 UDP 业务。A 维护的仓库 README 本轮未改写，当前 B 的可运行命令以模块说明为准。
