# B 本地检查与修复

日期：2026-11-10，Asia/Macau。分支仍为 `feat/server-login`，基线 `79c9b897b2e5534abb09ef4eadd626691e4064ca`。本次只检查本地改动，没有 fetch、merge、commit 或 push，没有接入 A 的代码。修复后源码摘要见 [当前 SHA-256 清单](server-login-review-source-sha256.txt)。

检查范围：Makefile、事件循环、连接缓冲和发送队列、会话生命周期、32 条请求缓存、公共 API 调用契约及独立测试。确认没有更改公共头文件、协议文档、黄金样例、公共实现或客户端。未发现需要修改协议的差异。

## 发现并修复

### 完整请求后半关闭导致响应丢失

复现：连接本地测试服务器，发送完整黄金 LOGIN 请求，再调用 `shutdown(SHUT_WR)`，继续读取响应。修复前 `recv` 直接返回 EOF，收到 **0 字节**，原本排队的 24 字节成功响应被释放连接时丢弃。问题位于 `connection_read` 将所有 EOF 都当作立即关闭处理。

修复：仅当 EOF 出现在完整帧边界且仍有响应时，先释放在线会话，然后进入最多 2000 ms 的非阻塞发送收尾。队列发完或超时后关闭。不再读取请求，未收完整的帧仍直接丢弃并清理，不执行残帧。

回归：完整登录后半关闭得到精确黄金响应和 EOF；错误密码/成功/重放/已登录四帧后半关闭，四条响应完整有序；下一连接可重新登录。IO 注入验证即使发送端 EAGAIN，会话也已释放，并在 2000 ms 边界结束。

### 测试启动失败时未完整回收资源

复现：模拟服务器启动超时且忽略 SIGTERM，原 `Server.__enter__` 的 `wait(timeout=3)` 抛异常，未调用 kill，临时日志也未关闭。启动早退时同样遗漏日志关闭；context manager 在 `__enter__` 抛异常时不会自动执行 `__exit__`。

修复：统一子进程停止与回收逻辑，SIGTERM 超时后 kill 并有界 wait；启动阶段任何异常都清理子进程和日志后再抛出原异常。正常测试退出也复用这一逻辑。

回归：分别模拟启动超时不退出、启动早退、可执行文件缺失；检查终止/回收和日志关闭。只使用 mock 子进程验证故障分支，不实际创建失控进程。

## 验证

环境沿用初验：macOS arm64、Apple clang 15.0.0、Python 3.14.0。修复后的普通构建运行 `make test-b`：

```text
PASS session: credentials, duplicate, cleanup, stale cleanup, UINT32_MAX exhaustion
PASS IO: short writes, ring wrap, send/recv EINTR/EAGAIN/EWOULDBLOCK, backpressure, 2000ms drain, EPIPE, half-close cleanup
Ran 25 tests in 1.263s
OK
```

25 项为 **22 项真实 TCP 测试 + 3 项测试框架故障回归**，不是 25 项客户端联调。新增的 2 项 TCP 测试覆盖半关闭，其余 20 项全部保持通过。慢读场景其他连接登录耗时 0.96 ms，为单次本机观测。

运行 Clang 静态分析，无告警：

```sh
clang --analyze -std=c11 -Wall -Wextra -Werror -pedantic \
  -D_POSIX_C_SOURCE=200809L -Iinclude -Isrc/server \
  -Xanalyzer -analyzer-output=text \
  src/server/server.c src/server/connection.c src/server/session.c
```

ASan/UBSan 命令及结果：

```sh
make clean
make test-b CFLAGS='-O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer'
```

会话、IO 注入和全部 25 项 Python 测试通过，Python 测试耗时 2.608 秒，无 ASan/UBSan 报告；现有协议黄金样例检查也通过。检查结束后已 clean 并恢复普通严格构建的服务器对象和测试服务器。原始日志在 [普通回归](local/server-login-review.log) 和 [内存检查](local/server-login-review-sanitizers.log)，均仅保存在本地。

## 当前边界

A 的公共编解码和真实 C 客户端仍待交付；所有网络回归使用显式测试替身。正式链接与 A 的两端联调均未运行。Linux、跨机器局域网、空闲连接超时等限制仍见 [模块说明](../../src/server/README.md)。已检查范围内，除本次已修复的两处问题，未发现其他需要立即修改的问题；这不替代后续真实公共函数联调。
