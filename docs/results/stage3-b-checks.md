# 第三阶段 B：保存恢复、回滚与正式发送独立检查

日期：2026-11-18。实际起点为 `feat/server-login` / `e8d68b8ebf9a30e9da0e4a06a05431c1f310e6bf`，开始时工作区干净，无适用 AGENTS.md。本次修改未提交、未推送。Q-05 MCU3 v1、Q-06 MCMS v1 及 A 的两个交付文件保持兼容；本记录不代表第三阶段整体验收。

## 实现与提交边界

- 新增 `src/server/snapshot.c/h`，实现 48 字节头和 S2 的 336/24/28 字节记录、大端整数、完整文件 CRC32、精确 EOF、容量/排序/最后编号、预置账号及完整引用/状态/确认关系检查。记录不直接序列化 C 内存。
- 加载先读取和验证头及容量，再分配受限的线缓冲，CRC 通过后解析候选 store；全部关系成功后发布。仅 ENOENT 初始化空业务。坏格式、权限拒绝、目录/FIFO 等非法读取对象明确报错退出，不覆盖文件，不恢复 `.tmp.*`。
- 默认 `data/runtime/market.snapshot`，支持 `--snapshot`；相对路径按启动目录解析。创建父目录 0700，文件强制 0600。每次实际变更完整写入同目录 mkstemp 临时文件，检查 fwrite、fflush、fclose、rename，失败关闭并删除自身临时文件。
- 新增 `market_runtime.c/h` 包装纯业务层。发布、报价、拒绝、接受、单方确认和最终确认均先处理候选状态。响应和事件编码在保存前完成；rename 后只做不失败的内存提交/拷贝，再将响应排队、写固定缓存并发送通知。`connection_can_read` 继续保证分发前至少有一份最大响应空间。无变化重试按业务字段识别，不依赖 C 结构填充字节。
- 保存失败返回 `9999 INTERNAL_ERROR`、文本 `snapshot save failed`；整个 store、旧快照、关联、确认位和四类最后编号不变。错误仍遵循原请求缓存：相同编号重放返回缓存错误，新编号才重新尝试。提交后的 TCP 断开或 UDP 失败不回滚。
- 首次发布、首次预留、首次完成各增加一个持久化 event_id；报价、拒绝、单方确认和重复业务操作不增加。关闭 UDP 或发送失败仍保存正确的事件编号。只追加对象，编号不回绕；加载后的对象最大编号继续约束新分配。
- UDP 复用 `mcm_udp_encode`，使用非阻塞 socket，单次 sendto，无重传。失败日志带事件编号、类型、目标及系统错误；不改变 TCP 成功响应，不记录密码。实现全部合同启动参数及互斥检查。

快照只保证正常保存与进程重启恢复；未实现 fsync，不承诺机器断电耐久性。不保存会话、连接或请求缓存；会话编号可以在新进程重新分配，不能作为跨连接凭据。仅一个服务器独占一个数据目录，不支持多进程写入。

## 平台与命令

| 环境 | 实际配置 | 范围 |
|---|---|---|
| macOS | Darwin 23.6.0 arm64，Apple clang 15.0.0，Python 3.14.0，普通用户 | 本机回环 TCP/UDP；普通和 ASan/UBSan |
| Linux 容器 | Docker Desktop，Ubuntu 22.04.5 LTS，linux/amd64，内核 6.12.76-linuxkit，GCC 11.4.0，Python 3.10.12，UID/GID 65534 | 独立 `/work` 干净源码，不含 macOS 产物；容器内回环；普通和 ASan/UBSan |

Linux 容器运行在 arm64 Mac 上，是 amd64 兼容环境，不是原生 x86_64 设备。权限测试使用非 root 用户，实际执行 chmod 000/0500，未跳过权限断言。未设置关闭 sanitizer/LeakSanitizer 的选项；Python 本身不受 C sanitizer 插桩。

两平台完整命令：

```sh
make clean all test-stage3-b test-stage3-b-sanitize \
  test-stage3-deps test-stage3-deps-sanitize \
  test-stage2 test-stage2-sanitize test-b
```

macOS 全量退出 0；之后补充断线、响应容量、事件编号耗尽测试及参数缺值修复，对受影响目标复测：

```sh
make test-stage3-b test-stage3-b-sanitize \
  test-stage2-server test-stage2-server-sanitize test-io-fortify
```

两次定向复测均退出 0（最终结果以 arguments 日志为准）。Linux 全量退出 0；最后同步参数缺值修复后执行 `make test-stage3-b test-stage3-b-sanitize test-io-fortify`，退出 0。68 个最终源码文件摘要与宿主一致，见最终日志与摘要。

## 新增检查

| 检查 | 断言内容 | macOS 普通 / ASan+UBSan | Linux 普通 / ASan+UBSan |
|---|---|---|---|
| C 快照编解码 | 空库、中文 63 字节标题、255 字节描述、金额上下界、1024/8192/1024 满容量、编码往返字节一致 | 通过 / 通过 | 通过 / 通过 |
| C 拒绝坏状态/数据 | 所有截断长度、尾随字节、magic/version/header/CRC/reserved、越界计数、重复/零 ID、最后 ID、账号、引用、金额、状态、确认及事件计数；失败不修改输出 | 通过 / 通过 | 通过 / 通过 |
| C 原子性 | 5 个故障点 × 6 类业务写；整个 store（含全部计数）及响应/event 输出逐字节不变；旧快照重新加载；故障消费后正常提交；临时文件清理；响应容量不足先失败；坏文件加载不部分发布 | 30 组通过 / 30 组通过 | 30 组通过 / 30 组通过 |
| 正式 C 服务器 | 7 个 unittest 方法，含下述 30 组进程故障组合及参数子用例 | 7/7 / 7/7 | 7/7 / 7/7 |

7 个正式服务器方法覆盖：

1. 每个发布、报价、拒绝、接受、单方/双方确认阶段后停止并重启正式 C 进程，TCP 查询和独立快照线解析一致；确认状态/金额/关联保留，恢复后 item/offer/trade/event 编号继续增长；旧连接断开，新连接不登录得到 1002，账号可重新登录。
2. 提交后收到 UDP（此时快照已可验证）但客户端不读取 TCP 响应即 RST；重启仍可查询该商品。
3. open/write/flush/close/rename × 发布/报价/拒绝/接受/卖家确认/买家最终确认，共 30 组：TCP 固定 9999 文本，全部可见状态和旧文件字节不变、无 UDP、无残留临时文件；另一个只读验证进程重新加载旧快照，关闭该进程后原进程恢复提交；缓存失败重放保持原结果。
4. 正式生产二进制忽略故障环境变量；测试二进制 UDP 失败有可定位日志，成功 TCP 和持久化仍正确；`--no-udp` 正常保存 event_id；关闭接收 socket 后继续业务并重启查询。
5. 无变化接受/确认不访问保存故障点、不增加 event_id、不发事件；无写权限时这些重试仍返回当前结果。
6. 从有效快照恢复 item/offer/trade 的 UINT32_MAX，下一次需相应新编号的操作返回 2006，磁盘不变；C 业务单元另验证三类事件编号耗尽不会泄漏变更。
7. 参数未知/重复/缺值/互斥、缺失快照、损坏快照及保持坏文件、权限拒绝、真实写权限失败、目录/FIFO 读取错误、嵌套相对路径与权限、残留临时文件忽略、显式广播开关可配置。广播开关测试使用回环目标，不是广播送达测试。

UDP 捕获使用测试夹具中的 Python socket，无替代 A 监听器的独立程序。对实际数据报独立检查 MCU3 magic、版本、类型、恰好 100 字节、CRC、完整补零 UTF-8 标题、商品/交易/买卖双方、金额及事件编号，收到通知时同步核对快照已保存。等待有超时，进程/socket/目录通过 finally/ExitStack 清理。

## 既有功能与加固回归

macOS 与 Linux 容器全部普通及 ASan/UBSan 通过。

| 既有检查 | 结果计数/覆盖 |
|---|---|
| TCP 登录 codec | 198420/198420 |
| 帧与公共 I/O | 分片、粘连、短 I/O、EINTR/EAGAIN、绝对超时、EOF/截断、SIGPIPE |
| 服务器 I/O | 环形队列、背压前不执行、部分响应、缓存、EPIPE、半关闭清理 |
| 登录和会话 | 网络/夹具 25/25，真实 CLI 11/11，会话普通及 sanitizer 单元通过 |
| S2 codec / API / mock 缓存 | 223/223、61/61、6/6 |
| 业务 store | 容量、对象编号/事件编号耗尽、原子性，最终 1667786 个断言 |
| 正式业务与 C API | 14/14 |
| 三个真实 C CLI | 5/5，既有八命令交互检查通过 |
| 旧 test-b 入口 | 会话、服务器 I/O、测试替身网络、合同检查通过 |
| UDP 开工公共依赖 | codec 普通及 sanitizer、25 组 C/Python 独立向量、模拟发送器实际回环捕获；A 骨架构建保持可用 |
| FORTIFY=2 | 两平台显式 `make test-io-fortify` 通过；Linux 符号核验通过 |

Linux `nm -u` 确认 `net-io-fault-fortify.o` 引用 test_recv/test_send/test_poll，`connection-fault-fortify.o` 引用 test_recv/test_send，均不引用 recv/send/poll 或其加固检查包装；单独以 FORTIFY=2 编译的生产 `net-io-production-fortify.o` 引用 __recv_chk/send/poll，没有测试替身。最终日志保留完整符号输出并有自动断言。生产服务器二进制不含快照/UDP 故障环境变量名或测试重置函数。

这些既有 CLI 回归不等同于“正式服务器 + A 监听器”的第三阶段整体演示。第一阶段已有的 20 连接登录测试按原回归保留，本次未开展 20 客户端交易并发。

## 本次发现与处理

- 持久化会让旧夹具共用项目默认数据文件。已改为每个服务器夹具独立临时工作目录，同时保留旧位置式 TCP 参数启动；既有回归通过。
- 重复确认原本仍写入相同字段；现显式返回已有交易，无变化判断只比较可变业务字段，避免依赖 C padding，故障保持待触发的用例已验证。
- `--snapshot --no-udp` / `--snapshot --help` 原可误把选项当路径。现识别为缺值错误，新增参数用例；如文件名以 `--` 起始可使用 `./--name` 路径。
- 初次测试编译在 macOS 隐藏 mkdtemp 声明；仅测试源启用 `_DARWIN_C_SOURCE`，不放宽警告或删除测试；macOS 及 Linux 严格编译已执行。
- 首次沙箱网络回归因 bind 返回 Operation not permitted 无法执行；改在允许本机回环的执行环境重跑后通过，不将受限运行计为通过。
- 历史解压目录已有根目录及 docs 下 `.DS_Store`，严格包校验退出 1。未删除或修改历史目录；原 ZIP SHA-256 仍匹配，向新的临时目录解压后 102 文件清单检查通过。此项不属于 B 服务器依赖失败。

## 证据

- [macOS 首轮 B 自测](../../tests/results/stage3-b-macos-initial-2026-11-18.log)
- [macOS 全量普通与 sanitizer](../../tests/results/stage3-b-macos-2026-11-18.log)
- [macOS 提交边界补充复测](../../tests/results/stage3-b-macos-final-2026-11-18.log)
- [macOS 最终参数修复复测](../../tests/results/stage3-b-macos-arguments-2026-11-18.log)
- [Linux 干净源码全量](../../tests/results/stage3-b-linux-2026-11-18.log)
- [Linux 最终修复、源码及 FORTIFY 符号检查](../../tests/results/stage3-b-linux-final-2026-11-18.log)
- [68 个最终源码文件摘要](../../tests/results/stage3-b-final-source-2026-11-18.json)
- [Linux 输入源码摘要](../../tests/results/stage3-b-source-2026-11-18.json)，本次独立记录，不是历史开工包清单
- [A 文件、历史 ZIP 与生产测试开关边界](../../tests/results/stage3-b-boundaries-2026-11-18.log)

## 尚未执行与交付边界

A 的 `src/client/udp_listener.c` 和 `docs/handoffs/stage3-a-delivery.md` 与起点逐字节一致。未实现其监听器；本次不重新运行必然拒绝骨架的完整监听器验收，历史预期失败仍见开工检查记录。需 A 正式交付后再运行监听器普通/sanitizer 验收、正式服务器与监听器及现有三个客户端真实接入联调，并更新实际贡献。

本次只证明 macOS 回环单播和 Linux 容器内回环单播。局域网广播送达、跨机器收发、原生 Linux/x86_64 设备、第四阶段 20 客户端交易并发、最终完整 Demo 和额外性能指标均未运行；缺少第二台参与设备/真实网络接收证据，且第四阶段不在授权范围。sendto 成功或启用 SO_BROADCAST 不替代送达证据。

B 本次可独立完成的范围已实现并验证，没有遗留的 B 范围内未完成项或未解决测试失败。本次临时 Linux 容器在验证后清理，完整日志和源码摘要保留。第三阶段整体保持未完成，后续真实接入等待 A 交付；未提交、未推送 GitHub。
