# MUST Campus Market

本分支包含中期展示使用的增强版。网页支持本地账号注册、照片辅助发布、到货提醒、咨询议价和线下交接。买家确认完成后，卖家仍可在「我的发布」中看到标为「已售出」的商品。[启动说明](docs/enhanced/README.md)

[观看最新版中期演示（校园像素版，3 分 23 秒，纯网页录屏）](docs/enhanced/midterm-demo.mp4)

00:12 台灯上传和到货提醒 · 01:09 询问划痕、从 38 改价到 35 MOP · 02:24 双方核对成交记录 · 02:35 发布教材、取消交接和重新上架。

[观看上一版录屏（台灯上传分屏与已售记录）](docs/enhanced/midterm-demo-before-campus-pixel.mp4)

本项目以 C11 和 POSIX Socket 实现校园二手交易。第四阶段已接入 A 提供的四组场景底稿，由 B 对齐正式接口并实测。版本、执行人和各环境的实际结果见[接入验收记录](docs/handoffs/stage4-a-delivery.md)。

仓库地址：[https://github.com/jhol01720/-must-campus-market](https://github.com/jhol01720/-must-campus-market)

网页与 C 客户端共用账号。可以注册自己的本地账号，也可以用预设账号 `user1`、`user2`、`user3` 体验，演示密码均为 `test123`。视频里，`abc123` 先买台灯，再发布教材。

## 运行第四阶段

- `make demo-stage4` 连续运行两次真实 C 客户端演示。[演示步骤](docs/stage4-demo.md)
- `make test-stage4` 和 `make test-stage4-sanitize` 包含前三阶段回归、双次演示及 C01–C04，并发测试使用一个卖家和二十个买家。[并发断言合同](docs/stage4-interfaces.md)

## Demo 目标

卖家和两个买家登录，卖家发布商品，两位买家报价；卖家查看报价、拒绝一个并接受另一个，商品进入预留状态。被接受的买家断线后重新登录，查询到原交易；买卖双方分别确认后完成交易。UDP 监听器展示商品发布、预留和成交动态，服务器重启后仍可查询业务记录。

原 CLI 基线范围不包含 GUI、图片、聊天、自动重连或真实支付；本副本新增网页和图片，详见上方增强版入口。

## 原计划工作量

| 成员 | 主要职责 | 预计工作量 |
|---|---|---:|
| B | select 服务器、账号会话、商品与交易、状态存储、UDP 发送、Makefile | 55% |
| A| 协议与公共 IO、交互客户端、UDP 监听器、自动化测试、演示脚本 | 45% |

以上比例和职责保留原计划记录，不代表第二阶段当前安排。第二阶段已调整为：A 仅维护 `src/client/client.c` 和一份交付说明；B 负责公共接口、编解码、服务器、测试及接入收尾，并先提供可运行开工包。当前文件归属见 [协作流程](CONTRIBUTING.md)，实际贡献以完成的工作和验证记录为准。

## 目录

```text
must-campus-market/
├── include/            # 协议、帧、IO、业务模型、客户端调用 API
├── src/
│   ├── common/         # 协议编解码、帧解析和公共 IO
│   ├── server/         # 网络、会话、业务、存储、事件
│   └── client/         # 交互客户端和独立 UDP 监听器
├── tests/              # 单元与集成测试
│   ├── fixtures/       # 登录协议黄金字节样例
│   └── results/        # 真实测试记录
├── scripts/            # Demo 编排
├── data/
│   └── seed/           # 模拟账号和初始数据
└── docs/
    ├── plans/          # 三份原始 Word 项目文档
    ├── protocol.md     # 公共头与登录协议
    ├── stage2-protocol.md # 商品、报价和交易接口约定
    ├── stage2-examples.md # 业务设计字节与场景
    ├── requirements.md # 功能范围、业务规则与验收标准
    ├── tasks.md        # 分工与验收清单
    └── references.md   # 参考资料和使用记录
```

空目录中的 `.gitkeep` 用于保留目录，加入实现文件后可以删除。仓库地址中的名字是 `-must-campus-market`，本地文件夹名可以是 `must-campus-market`。

## 技术约定

- C11、POSIX Socket；目标编译选项为 `-Wall -Wextra -Werror -pedantic`。
- 服务器使用单线程 `select` 和非阻塞连接，每个连接有自己的接收缓冲与发送队列。
- TCP 处理业务，UDP 只展示动态；交易状态以 TCP 查询为准。
- TCP 默认端口 `24020`，UDP 默认端口 `24021`，实现时支持参数修改。
- 协议沿用 `MCM1`、版本 1、16 字节头、最多 4096 字节负载。登录线格式保持兼容，第二阶段按 S2 v1 约定实现；开工包 API 见调用指南。
- 金额使用整数澳门币分；商品、报价、交易、确认位和编号保存于同一份 MCMS v1 快照，断线保留并可跨进程重启恢复。

## 构建和运行

需要 POSIX 平台、C11 编译器、Make 和 Python 3。在仓库根目录执行：

```sh
make                        # 构建服务器和 C 客户端
./bin/mcm-server             # 在一个终端运行；默认 TCP 24020
# 另开终端：
./bin/mcm-client 127.0.0.1 24020
# 输入 login 登录；help 查看商品/报价/交易命令；quit 退出
make test-stage1             # 第一阶段完整回归（等同 make test）
make test-sanitize           # 编解码、帧、IO、服务器及 C 客户端内存检查
make test-stage2-server      # B 正式服务器：业务单元、故障 IO、TCP 和 C API 驱动
make test-stage2-server-sanitize # 同范围 ASan/UBSan 检查
make test-stage2-starter     # 开工包 codec/API/mock 兼容回归
make test-stage2             # 第一、二阶段完整普通回归及真实三客户端联调
make test-stage2-sanitize    # 对应 ASan/UBSan 完整检查
make test-io-fortify         # 显式 FORTIFY=2 的公共/服务器故障 I/O 回归
```

单独运行 `make test-protocol`、`make test-frame`、`make test-net-io`、`make test-client`、`make integration` 或 `make check-contract` 可定位问题。`make test-b` 保留 B 的测试替身回归入口；正式服务器始终链接 `src/common/protocol.c`。内存检查使用单独的二进制，不覆盖正式服务器。

黄金字节唯一来源为 `tests/fixtures/login/vectors.json`，保留既有 schema_version、vectors 数组和 cases。修改样例并同步协议文档后，用 `python3 scripts/gen_vectors.py > tests/fixtures/login/vectors.h` 更新 C 数组；`make check-contract` 会拒绝过期数组。`--json` 仅输出原 schema，不改文件。

当前验证平台为 macOS arm64，以及 Docker Desktop 上的 Ubuntu 22.04 / GCC 11.4 x86_64 容器（宿主为 arm64）。两端均通过第一、二阶段完整普通和 ASan/UBSan 回归，包括三个独立 C 交互客户端联调。Linux 故障注入问题已复现并修复，见 [Linux I/O 检查](docs/results/linux-io-checks.md)；原生 x86_64 设备及跨机器局域网仍待验证。

## 项目文档

- [需求说明](docs/requirements.md)：做什么、业务约束及验收标准
- [第二阶段字段与接口](docs/stage2-protocol.md)：字段、消息布局、分页、权限、状态及接入清单
- [第二阶段设计样例](docs/stage2-examples.md)：成功/失败场景和预期字节
- [第二阶段分工表 一次交付版](docs/handoffs/第二阶段分工表_一次交付版.docx)：A 负责两个文件，B 提供依赖并接入收尾
- [A 同学第二阶段执行指南](docs/handoffs/A同学第二阶段执行指南.docx)：8 步交互开发、运行检查与一次交付流程
- [第二阶段交接与贡献](docs/stage2-handoff.md)：真实客户端运行步骤和两人贡献
- [第二阶段验收与方案核对](docs/results/stage2-checks.md)：结果、差异和验证边界
- [任务与进度](docs/tasks.md)：阶段计划及完成状态
- [协议说明](docs/protocol.md)：线上字段、消息与错误码
- [第一阶段贡献记录](docs/stage1-handoff.md#第一阶段贡献记录)
- [Demo 分工与协作表](docs/plans/demo-work-plan.docx)
- [GitHub 参考与使用指南](docs/plans/github-reference-guide.docx)
- [原始项目任务计划书](docs/plans/original-project-plan.docx)

docs/plans 中的原始 Word 保留作历史计划，开工包只附本次分工表与执行指南。原计划日期不代表已完成；当前任务状态维护在 [任务清单](docs/tasks.md)。后续协议变更需要先由两人确认，再同步更新协议说明、头文件和两端实现。

## 参考资料

参考项目的用途和完整网址见 [参考资料](docs/references.md)。当前实现及验证范围见验收记录；第二阶段已完成，第三阶段 B 的独立实现与测试见下节，A 监听器接入和本机验收见 [第三阶段检查](docs/results/stage3-checks.md)。

## 第三阶段开工包

S3-B1-20261118 的入口见 [开工说明](docs/stage3-starter.md)，UDP 和快照约定见 [接口合同](docs/stage3-interfaces.md)。历史包保留当时的骨架；当前 `make udp-listener` 构建已接入的完整监听器。`make test-stage3-deps` 自检公共依赖，`make test-stage3-listener` 验收监听器；`make test-stage3` / `make test-stage3-sanitize` 包含本机完整接入检查。

## 第三阶段 B 端运行与恢复

B 的完整快照、失败回滚和正式 UDP 发送已实现；A 的监听器已接入并通过本机联调。B 的独立测试使用 Python UDP socket 捕获正式服务器数据报，见 [B 端测试记录](docs/results/stage3-b-checks.md)。

```sh
make all udp-listener
./bin/mcm-server --help
./bin/mcm-server 24020 --snapshot data/runtime/market.snapshot --udp-host 127.0.0.1 --udp-port 24021
# 另一终端使用现有客户端：
./bin/mcm-client 127.0.0.1 24020
# 不需要通知时：
./bin/mcm-server 24020 --snapshot data/runtime/market.snapshot --no-udp
```

上面两条服务器启动命令择一运行。旧的 `./bin/mcm-server [TCP端口]` 仍可用：默认 TCP 24020、快照 `data/runtime/market.snapshot`、UDP 目标 `127.0.0.1:24021`。相对快照路径相对于启动目录；首次业务保存创建缺失父目录（0700），快照文件为 0600。仅允许单个服务器独占同一数据目录。`--no-udp` 与显式 `--udp-host`、`--udp-port`、`--udp-broadcast` 互斥；参数重复、缺值或无效时启动失败。

每次实际业务变更自动保存，无需手动保存命令。使用 Ctrl-C 或 SIGTERM 停止后，在同一工作目录、使用同一 `--snapshot` 路径重新启动，即恢复商品、报价、交易、确认位及全部编号。客户端须重新连接、登录并查询；会话和请求缓存不恢复。仅 ENOENT 初始化空库；坏文件、权限错误和读取错误会报错退出，保留原文件。残留 `.tmp.*` 不用于恢复。若需新业务数据，选择新的快照路径；不要为排错删除损坏快照。

保存流程为候选状态 → 同目录唯一临时文件 → 写入/刷新/关闭 → 原子替换 → 内存提交 → TCP 成功响应排队 → UDP。保存失败返回 `9999 snapshot save failed`，旧状态和所有编号不变。通知采用一次非阻塞发送；发送失败记录事件编号、类型和目标，不回滚业务，不重试写请求。不承诺机器断电耐久性。

无需 A 监听器的单播验证及回归：

```sh
make test-stage3-b                 # C 快照/回滚 + 正式服务器重启/故障/UDP
make test-stage3-b-sanitize        # 同范围 ASan/UBSan，另含会话单元
make test-stage3-deps              # 原公共 UDP/模拟工具自检
make test-stage3-deps-sanitize
make test-stage2 test-stage2-sanitize test-b  # 第一、二阶段完整回归
```

`test-stage3-b` 的快照、TCP 端口、UDP 端口均隔离且等待有界。权限测试须以普通用户执行（root 会绕过 000/0500 权限）；容器也使用非 root 用户。故障注入仅在 `build/tests/server-persistence-fault*` 和测试程序中编译启用，正式 `bin/mcm-server` 没有测试开关。Python 测试本身不受 C sanitizer 插桩。

广播启动示例为 `./bin/mcm-server 24020 --udp-host BROADCAST_IP --udp-port 24021 --udp-broadcast`，须将 `BROADCAST_IP` 替换为实际网络的数字 IPv4 广播地址。此参数只开启 SO_BROADCAST，不自动选择网卡。当前仅验证本机回环单播和参数配置，未验证局域网广播送达或跨机器收发。监听器及正式服务器/三个 C CLI 联调可用 `make test-stage3`、`make test-stage3-sanitize` 复现；第四阶段另行安排。


## 已接入监听器的运行入口

先在另一终端运行 `./bin/mcm-udp-listener --bind 127.0.0.1 --port 24021`，再启动上面的服务器；三类事件会显示在监听器终端。完整启动步骤、断线重登和重启恢复见 [第三阶段交接](docs/stage3-handoff.md)。

```sh
make test-stage3 test-stage3-sanitize  # 公共依赖、监听器、回滚、真实三客户端联调
make test-stage3-integration          # 只运行正式服务器 + 三 CLI + A 监听器
make test-stage3-integration-sanitize
```

A 原说明未填写的实测栏保持原文，B 的验收、接入修复和平台证据单独保存于 [第三阶段检查](docs/results/stage3-checks.md)。

提交前的静态检查、重新回归和发布范围见 [第三阶段提交前检查](docs/results/stage3-prepush-checks.md)。本轮仅提交第三阶段，第四阶段暂不开展。
