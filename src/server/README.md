# B：最小 TCP 服务器与登录

本阶段实现网络层、模拟账号和会话，不包含商品、报价、持久化或 UDP。公共协议仍以 `include/protocol.h` 和 `docs/protocol.md` 为准。

当前 `src/common/protocol.c` 已提供并验证全部 9 个公共编解码/校验函数，正式服务器链接该实现。共享帧解析、`net_io.h` 和真实 C 客户端已完成并通过本地联调。独立测试使用 `tests/codec_stub.c`，它只实现服务器用到的六个函数，不是 A 的交付，也不能作为公共库使用。正式构建不会自动采用替身。

## 构建与运行

以下命令在仓库根目录运行，需要 POSIX 平台、C11 编译器、Make；测试另外需要 Python 3：

```sh
make server-objects     # 严格编译 B 的全部生产源码，不依赖 A 的链接实现
make test-b             # 会话、IO 故障注入、真实 TCP + 测试替身、现有协议检查
make test-server
./build/tests/server-stub          # 测试版本，默认 TCP 24020
./build/tests/server-stub 24030    # 测试版本，自定义端口；Ctrl-C 停止
make clean
```

编译始终加入 `-std=c11 -Wall -Wextra -Werror -pedantic`。可通过 `CC=clang`、`CFLAGS=...`、`CPPFLAGS=...`、`LDFLAGS=...` 和 `LDLIBS=...` 自定义工具链。改变编译选项后先 `make clean`；Make 不跟踪选项字符串的变化。

内存检查命令：

```sh
make clean
make test-b CFLAGS='-O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer'
```

## 真实公共编解码接入

已接入的真实实现遵守以下约定：

- `mcm_decode_header`：读取原始字段；不能提前拒绝非法版本、长度、flags，否则服务器无法按优先级生成协议错误。
- `mcm_validate_header`：校验结构；服务器另外按协议区分关闭型错误和可恢复的 flags 错误。
- `mcm_encode_header`、`mcm_encode_login_success`、`mcm_encode_error_response`。
- `mcm_decode_login_request`：精确长度、ASCII 子集、零终止及全零尾部。

```sh
make clean
make server
./bin/mcm-server             # 正式服务器，默认 TCP 24020
./bin/mcm-server 24030       # 或选择其他端口
make integration            # 自动启动正式服务器，使用 Python 协议测试驱动
```

这些入口已使用真实公共编解码通过本地验证。Make 默认选择 `src/common/*.c`；如 A 的文件布局不同，用 `COMMON_SRC='src/common/protocol.c ...'` 明确列出源码。缺符号时链接失败，绝不切换为替身。

`make integration` 验证服务器协议；`make test-client` 实际驱动三个 C 客户端，覆盖登录、错误、慢速分片和断线场景。公共 `frame.h` / `net_io.h` 用于客户端，服务器保留原接收缓冲与非阻塞队列，避免客户端等待式收发阻塞服务器事件循环。第一阶段结果见 [验收记录](../../docs/results/stage1-checks.md)。

## 模块与资源规则

| 文件 | 责任 |
|---|---|
| `server.c` | 参数、IPv4 listener、非阻塞 accept、select 读写集合、退出清理 |
| `connection.c/.h` | 每连接接收状态、发送环形队列、完整帧分派、错误关闭、请求缓存 |
| `session.c/.h` | 模拟账号、在线表、单进程 session_id 分配与回收 |
| `tests/` | B 的独立验收辅助；A 的公共实现和测试目录未被替换 |

监听 `0.0.0.0`，端口范围 1–65535。最多 128 条连接，并拒绝 fd >= FD_SETSIZE；满额的新连接直接关闭。每连接接收空间固定为 4112 字节，分两阶段只读当前头/负载剩余字节，因此内核中的粘连帧会按序取出，半帧保留到下一次可读事件。

每连接发送队列固定为 64 KiB。剩余空间不足一条最大登录阶段响应时，暂停该连接的读取，发送释放空间后恢复。仅有待发送字节的连接进入写集合。每轮每连接最多 64 次读和 64 次写系统调用，accept 最多 32 次，避免一个活跃连接占满循环。

关闭型错误停止读取，排队发送后关闭，从进入关闭状态开始用单调时钟计时，最多等 2000 ms。坏 magic、零编号、RST 和不可恢复 IO 错误直接清理。EOF 若出现在完整帧边界，立即释放会话，并最多用 2000 ms 发完已排队响应再关闭，支持客户端 `shutdown(SHUT_WR)`；EOF 若截断了头或负载，则丢弃残帧和待发送响应并直接清理。进程忽略 SIGPIPE，SIGINT/SIGTERM 清理全部连接。accept 资源错误退避一秒，保留现有连接。

## 模拟账号和去重

| student_id | password | user_id |
|---|---|---:|
| demo_seller | demo123 | 1 |
| demo_buyer1 | demo123 | 2 |
| demo_buyer2 | demo123 | 3 |

seller 与黄金样例一致；两个 buyer 是 B 本阶段的固定测试账号，待 A 准备 seed 时核对，当前不读取账号文件。首次成功 session_id=1001，之后递增至 UINT32_MAX；耗尽返回 9999，不回绕或复用。断开只清除在线绑定；没有持久化状态。

每连接精确保存最近 32 条新请求的完整原始字节及完整响应，先检查缓存，再检查方向、类型、负载和身份。重复成功/失败均返回原响应；同编号不同字节返回 1006 后关闭；已淘汰或低于最高值的编号返回 1007。重放和过期请求不更新淘汰顺序。缓存只在内存中，断线释放，不输出密码、请求负载或原始缓存日志。

## 验证范围与限制

当前结果见 [本地检查与修复记录](../../tests/results/server-login-review-2026-11-10.md)，初次验收保留在 [初验记录](../../tests/results/server-login-2026-11-10.md)。参考章节及固定源码版本见 [参考记录](../../docs/references.md)。

已在 macOS arm64 验证真实公共编解码链接的服务器，含 ASan/UBSan；见 [第一批验收](../../docs/results/protocol-codec-checks.md)。真实 C 客户端已在本机验证；Linux、IPv6、跨机器局域网尚未验证。没有普通连接空闲超时、认证限速或心跳；持续闲置连接会占用名额，已登录但网络黑洞的连接需等待 TCP 报错或进程退出才清理。模拟密码通过明文 TCP 传输，只面向课程 Demo。2 秒关闭期限适用于协议要求关闭的错误及完整帧边界 EOF 后的剩余响应，不是所有慢连接的超时。
