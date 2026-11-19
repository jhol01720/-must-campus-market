# B：TCP 服务器、登录与交易业务

已实现网络层、模拟账号、会话及第二阶段全部 8 个业务接口。公共协议以 `include/protocol.h`、`docs/protocol.md` 和 `docs/stage2-protocol.md` 为准。商品、报价和交易使用进程共享存储，每次实际写操作保存 MCMS v1 完整快照，可跨重启恢复；正式 UDP 发送遵守 MCU3 v1。A 的第二阶段交互客户端已接入并通过真实联调，见 [阶段验收](../../docs/results/stage2-checks.md)。

当前 `src/common/protocol.c` 已提供并验证全部 9 个公共编解码/校验函数，正式服务器链接该实现。共享帧解析、`net_io.h` 和真实 C 客户端已完成并通过本地联调。独立测试使用 `tests/codec_stub.c`，它只实现服务器用到的六个函数，不是 A 的交付，也不能作为公共库使用。正式构建不会自动采用替身。

## 构建与运行

以下命令在仓库根目录运行，需要 POSIX 平台、C11 编译器、Make；测试另外需要 Python 3：

```sh
make server-objects     # 严格编译 B 的全部生产源码，不依赖 A 的链接实现
make test-b             # 会话、IO 故障注入、真实 TCP + 测试替身、现有协议检查
make test-stage2-server  # 正式服务器的业务单元、故障 IO、独立线协议及 C API 驱动
make test-stage2-server-sanitize # 同范围 ASan/UBSan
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
| `server.c` | 参数、IPv4 listener、非阻塞 accept、select 读写集合、共享业务存储生命周期与退出清理 |
| `connection.c/.h` | 每连接接收状态、发送环形队列、完整帧分派、错误关闭、请求缓存 |
| `session.c/.h` | 模拟账号、在线表、单进程 session_id 分配与回收 |
| `market_store.c/.h` | 商品、报价、交易及分页；权限与状态校验；编码完整响应后一次提交业务变更 |
| `tests/` | B 的独立验收辅助；A 的公共实现和测试目录未被替换 |

监听 `0.0.0.0`，端口范围 1–65535。最多 128 条连接，并拒绝 fd >= FD_SETSIZE；满额的新连接直接关闭。每连接接收空间固定为 4112 字节，分两阶段只读当前头/负载剩余字节，因此内核中的粘连帧会按序取出，半帧保留到下一次可读事件。

每连接发送队列固定为 64 KiB。剩余空间不足一条最大协议帧（4112 字节）时，暂停该连接的读取，发送释放空间后恢复；临时响应和 32 条缓存各自支持完整帧，商品最大页为 3384 字节。仅有待发送字节的连接进入写集合。每轮每连接最多 64 次读和 64 次写系统调用，accept 最多 32 次，避免一个活跃连接占满循环。

关闭型错误停止读取，排队发送后关闭，从进入关闭状态开始用单调时钟计时，最多等 2000 ms。坏 magic、零编号、RST 和不可恢复 IO 错误直接清理。EOF 若出现在完整帧边界，立即释放会话，并最多用 2000 ms 发完已排队响应再关闭，支持客户端 `shutdown(SHUT_WR)`；EOF 若截断了头或负载，则丢弃残帧和待发送响应并直接清理。进程忽略 SIGPIPE，SIGINT/SIGTERM 清理全部连接。accept 资源错误退避一秒，保留现有连接。

## 模拟账号和去重

| student_id | password | user_id |
|---|---|---:|
| demo_seller | demo123 | 1 |
| demo_buyer1 | demo123 | 2 |
| demo_buyer2 | demo123 | 3 |

seller 与黄金样例一致；两个 buyer 是固定测试账号，当前不读取账号文件。首次成功 session_id=1001，之后递增至 UINT32_MAX；耗尽返回 9999，不回绕或复用。断开只清除在线绑定和请求缓存，不清除商品、报价或交易；没有磁盘持久化。

每连接精确保存最近 32 条新请求的完整原始字节及完整响应，先检查缓存，再检查方向、类型、负载和身份。重复成功/失败均返回原响应；同编号不同字节返回 1006 后关闭；已淘汰或低于最高值的编号返回 1007。重放和过期请求不更新淘汰顺序。缓存只在内存中，断线释放，不输出密码、请求负载或原始缓存日志。

## 业务存储与提交

`server.c` 在堆上创建一个清零的 `market_store`，供所有连接共享，在关闭全部连接后释放。商品、报价和交易分别最多 1024/8192/1024 条；记录只追加，终态也占用容量。三类 ID 独立单调增长，满额或编号到 UINT32_MAX 后的新建请求返回 2006；已成功接受/拒绝/确认的重复业务操作仍返回当前记录。

`market_dispatch` 先解码再判断登录身份，按 S2 v1 顺序检查存在性、权限、状态与容量；它在局部变量准备记录和完整成功帧，确认编码及容量检查通过后才修改存储。接受报价同时预留商品、新增唯一交易、绑定选中报价并使其他待处理报价失效；双方确认后商品和交易一起完成。提交段没有分配、IO 或其他可失败步骤。编码失败不改变存储、输出缓冲或编号进度；提交后发送失败仍保留业务，重登后通过查询找回结果。

## 验证范围与限制

第二阶段正式服务器结果见 [B 服务器检查](../../docs/results/stage2-server-checks.md)：业务容量和原子性单元、故障 IO、14 项独立 TCP 测试以及 C API 驱动均通过，含 ASan/UBSan。第一阶段与开工包回归也通过。C API 驱动在一个进程中连接三个身份，不等同于 A 的三个交互客户端联调；后者已由 `make test-stage2-integration` 单独完成，证据见阶段验收。

当前结果见 [本地检查与修复记录](../../tests/results/server-login-review-2026-11-10.md)，初次验收保留在 [初验记录](../../tests/results/server-login-2026-11-10.md)。参考章节及固定源码版本见 [参考记录](../../docs/references.md)。

已在 macOS arm64 验证真实公共编解码链接的服务器，含 ASan/UBSan；见 [第一批验收](../../docs/results/protocol-codec-checks.md)。真实 C 客户端已在本机及 Ubuntu 22.04 / GCC 11.4 x86_64 容器验证，普通和 ASan/UBSan 回归通过，见 [Linux 检查](../../docs/results/linux-io-checks.md)。原生 x86_64 设备、IPv6、跨机器局域网尚未验证。没有普通连接空闲超时、认证限速或心跳；持续闲置连接会占用名额，已登录但网络黑洞的连接需等待 TCP 报错或进程退出才清理。模拟密码通过明文 TCP 传输，只面向课程 Demo。2 秒关闭期限适用于协议要求关闭的错误及完整帧边界 EOF 后的剩余响应，不是所有慢连接的超时。

## 第三阶段 B 实现

运行参数、恢复步骤及普通/sanitizer 命令见 [根目录运行说明](../../README.md#第三阶段-b-端运行与恢复)，实测范围见 [B 端记录](../../docs/results/stage3-b-checks.md)。

- `snapshot.c/h`：48 字节头、S2 记录编解码、全文件 CRC、容量和排序、账号与完整业务关系校验；候选加载成功才发布。新文件 0600、缺失父目录 0700，仅 ENOENT 初始化空库。
- `market_store.c`：纯业务变更与事件编号分配；无变化的拒绝/接受/确认重试不变更状态。达到编号上限返回 2006。
- `market_runtime.c/h`：对纯业务层提供候选副本，预编码响应和事件，调用快照保存后一次提交；运行配置和 UDP socket 不序列化。所有分配在 rename 前完成。`market_dispatch` 仅用于候选或内存单元，正式连接调用 `market_execute`。
- `connection.c`：保持分发前的最大响应空间检查和固定请求缓存；成功提交后仅拷贝、排队和通知，无新增响应分配。保存失败文本固定为 `snapshot save failed`。
- `server.c`：参数检查、先恢复再监听、创建非阻塞 UDP socket、进程退出清理；会话与连接每次新建。

测试宏 `MCM_TEST_PERSISTENCE` 才提供一次性 open/write/flush/close/rename 故障和 UDP 发送失败。测试二进制可通过 `MCM_TEST_SNAPSHOT_FAULT` / `MCM_TEST_UDP_FAIL` 触发，生产构建不读取这些变量。单元测试另可调用测试专用重置函数；不是公共接口。快照保存包含常规文件 I/O，UDP 发送为一次非阻塞调用，无发送队列或自动补发。第一版不执行 fsync，不保证机器断电耐久性。


A 的监听器现已接入，正式服务器与三个 C CLI 的第三阶段本机联调由 `make test-stage3-integration` / `make test-stage3-integration-sanitize` 运行。完整入口为 `make test-stage3 test-stage3-sanitize`，接入修复和平台证据见 [第三阶段检查](../../docs/results/stage3-checks.md)。原 B 独立记录保留为 11 月 18 日状态。
