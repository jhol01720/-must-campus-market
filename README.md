# MUST Campus Market

网络编程课程项目：使用 C11 和 POSIX Socket 实现校园二手交易命令行 Demo。

**当前状态（2026-11-14）：第一阶段“连接与登录”已完成本地技术验收。公共编解码、帧解析、超时 IO、select 服务器和真实 C 登录客户端均可运行；功能及 ASan/UBSan 检查通过。** 商品、报价、交易、持久化和 UDP 属于后续阶段。运行步骤和实际贡献见 [第一阶段交接](docs/stage1-handoff.md)，测试证据见 [阶段验收](docs/results/stage1-checks.md)。

仓库地址：[https://github.com/jhol01720/-must-campus-market](https://github.com/jhol01720/-must-campus-market)

## 现在开始做什么

1. 两人先阅读 [协作流程](CONTRIBUTING.md) 和 [任务清单](docs/tasks.md)。
2. 执行 `make test-stage1` 验证第一阶段，执行 `make test-sanitize` 检查内存和未定义行为。
3. 核对 [需求说明初稿](docs/requirements.md)，确认第二阶段的字段和业务规则，再实现发布商品、商品列表，随后增加报价与交易。

## Demo 目标

卖家和两个买家登录，卖家发布商品，两位买家报价；卖家查看报价、拒绝一个并接受另一个，商品进入预留状态。被接受的买家断线后重新登录，查询到原交易；买卖双方分别确认后完成交易。UDP 监听器展示商品发布、预留和成交动态，服务器重启后仍可查询业务记录。

本轮范围为命令行演示，不包含 GUI、图片、聊天、自动重连或真实支付。

## 分工

| 成员 | 主要职责 | 预计工作量 |
|---|---|---:|
| B | select 服务器、账号会话、商品与交易、状态存储、UDP 发送、Makefile | 55% |
| A| 协议与公共 IO、交互客户端、UDP 监听器、自动化测试、演示脚本 | 45% |

比例是计划投入；实际贡献以完成的模块、联调和测试记录为准。文件归属见 [协作流程](CONTRIBUTING.md)。

## 目录

```text
must-campus-market/
├── include/            # protocol.h、frame.h、net_io.h、market.h（会话模型）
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
    ├── protocol.md     # 登录协议与接口评审记录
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
- 协议沿用 `MCM1`、版本 1、16 字节头、最多 4096 字节负载。字段偏移、消息编号和负载布局见协议草案，尚未冻结。
- 金额使用整数澳门币分；商品、报价、交易和确认位放入同一份版本化快照。

## 构建和运行

需要 POSIX 平台、C11 编译器、Make 和 Python 3。在仓库根目录执行：

```sh
make                        # 构建服务器和 C 客户端
./bin/mcm-server             # 在一个终端运行；默认 TCP 24020
# 另开终端：
./bin/mcm-client 127.0.0.1 24020
# 输入 login，按提示输入账号密码；status 查看会话，quit 退出
make test-stage1             # 第一阶段完整回归（等同 make test）
make test-sanitize           # 编解码、帧、IO、服务器及 C 客户端内存检查
```

单独运行 `make test-protocol`、`make test-frame`、`make test-net-io`、`make test-client`、`make integration` 或 `make check-contract` 可定位问题。`make test-b` 保留 B 的测试替身回归入口；正式服务器始终链接 `src/common/protocol.c`。内存检查使用单独的二进制，不覆盖正式服务器。

黄金字节唯一来源为 `tests/fixtures/login/vectors.json`，保留既有 schema_version、vectors 数组和 cases。修改样例并同步协议文档后，用 `python3 scripts/gen_vectors.py > tests/fixtures/login/vectors.h` 更新 C 数组；`make check-contract` 会拒绝过期数组。`--json` 仅输出原 schema，不改文件。

当前验证平台为 macOS arm64。本地测试实际启动三个 C 客户端，Python 负责操作输入、代理分片和断言；另保留独立 Python 协议测试。Linux、跨机器局域网仍待验证。

## 项目文档

- [需求说明初稿](docs/requirements.md)：做什么、业务约束及验收标准
- [任务与进度](docs/tasks.md)：阶段计划及完成状态
- [协议说明](docs/protocol.md)：线上字段、消息与错误码
- [第一阶段贡献记录](docs/stage1-handoff.md#第一阶段贡献记录)
- [Demo 分工与协作表](docs/plans/demo-work-plan.docx)
- [GitHub 参考与使用指南](docs/plans/github-reference-guide.docx)
- [原始项目任务计划书](docs/plans/original-project-plan.docx)

Word 文档保留原样。文档中的日期是原计划，不代表已完成；当前任务状态维护在 [任务清单](docs/tasks.md)。后续协议变更需要先由两人确认，再同步更新协议说明、头文件和两端实现。

## 参考资料

参考项目的用途和完整网址见 [参考资料](docs/references.md)。当前实现及验证范围见上述验收记录；商品交易、持久化和 UDP 尚未实现。
