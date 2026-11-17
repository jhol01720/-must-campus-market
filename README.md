# MUST Campus Market

网络编程课程项目：使用 C11 和 POSIX Socket 实现校园二手交易命令行 Demo。

**当前状态（2026-11-17）：第一、二阶段已完成 macOS 本地及 Ubuntu 22.04 容器回归验收。A 的 8 个交互命令已接入，正式 C 服务器和三个真实 C 客户端完成交易流程，普通及 ASan/UBSan 检查通过。** 服务器支持商品发布与分页、报价与处理、交易查询和双方确认，业务数据保存在内存。持久化和 UDP 属于第三阶段。阶段验收及方案核对见 [第二阶段检查](docs/results/stage2-checks.md)，操作步骤及贡献见 [第二阶段交接](docs/stage2-handoff.md)。第三阶段本次未开展。

仓库地址：[https://github.com/jhol01720/-must-campus-market](https://github.com/jhol01720/-must-campus-market)

## 现在开始做什么

1. 两人先阅读 [协作流程](CONTRIBUTING.md) 和 [任务清单](docs/tasks.md)。
2. 执行 `make test-stage2` 和 `make test-stage2-sanitize` 验证第一、二阶段及内存和未定义行为。
3. 按 [第二阶段交接](docs/stage2-handoff.md) 操作正式服务器及三个客户端。A 的一次交付已接入，公共接口保持 S2 v1；开工包和两份 Word 保留为交接时的快照。

## Demo 目标

卖家和两个买家登录，卖家发布商品，两位买家报价；卖家查看报价、拒绝一个并接受另一个，商品进入预留状态。被接受的买家断线后重新登录，查询到原交易；买卖双方分别确认后完成交易。UDP 监听器展示商品发布、预留和成交动态，服务器重启后仍可查询业务记录。

本轮范围为命令行演示，不包含 GUI、图片、聊天、自动重连或真实支付。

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
- 金额使用整数澳门币分；第二阶段业务仅存内存，断线保留、重启清空。第三阶段将商品、报价、交易和确认位放入同一份版本化快照。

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

参考项目的用途和完整网址见 [参考资料](docs/references.md)。当前实现及验证范围见验收记录；第二阶段公共依赖、正式服务器、交互客户端及本地阶段联调已完成，持久化和 UDP 属于第三阶段，本次未开展。

## 第三阶段开工包

S3-B1-20261118 的入口见 [开工说明](docs/stage3-starter.md)，UDP 和快照约定见 [接口合同](docs/stage3-interfaces.md)。`make udp-listener` 构建 A 的骨架；`make test-stage3-deps` 自检 B 的依赖，`make test-stage3-listener` 是待 A 实现后运行的完整功能检查（当前骨架必须失败）。
