# MUST Campus Market

网络编程课程项目：使用 C11 和 POSIX Socket 实现校园二手交易命令行 Demo。

**当前状态：登录协议、公共头文件和成功失败样例已形成 v1 候选版，A 已反馈无异议，并提供样例检查脚本。编解码实现、服务端、客户端和构建入口尚未实现，目前不能运行交易 Demo。**

仓库地址：[https://github.com/jhol01720/-must-campus-market](https://github.com/jhol01720/-must-campus-market)

## 现在开始做什么

1. 两人先阅读 [协作流程](CONTRIBUTING.md) 和 [任务清单](docs/tasks.md)。
2. B 最后核对 [登录协议](docs/protocol.md)、[公共头文件](include/protocol.h) 和 [成功失败样例](docs/login-examples.md) 的合并请求，合并后两人同步 `main`。
3. A 从 `feat/protocol` 开始实现公共编解码、帧解析和 `net_io.h`；B 从 `feat/server-login` 开始建立 Makefile、select 服务器和账号会话模块。公共函数优先交接，再由 A 接入最小客户端、B 接入服务器；第一次联调只验证登录。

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
├── include/            # protocol.h 候选版；net_io.h、market.h 待实现
├── src/
│   ├── common/         # A：协议编解码、帧解析和公共 IO
│   ├── server/         # B：网络、会话、业务、存储、事件
│   └── client/         # A：交互客户端和独立 UDP 监听器
├── tests/              # A 主导，B 配合：单元与集成测试
│   ├── fixtures/       # 登录协议黄金字节样例
│   └── results/        # 真实测试记录
├── scripts/            # A：Demo 编排
├── data/
│   └── seed/           # A 准备、B 校验：模拟账号和初始数据
└── docs/
    ├── plans/          # 三份原始 Word 项目文档
    ├── protocol.md     # 登录协议与接口评审记录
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

当前没有 Makefile、客户端或服务器程序。在仓库根目录可检查登录草案的黄金字节、头文件常量和文档样例：

```sh
python3 scripts/check_login_contract.py
```

脚本需要 Python 3 和支持 C11 的 `cc`，临时编译产物自动清理。它检查资料一致性，不代表登录或网络联调已经通过。两端实现后，再补充实际验证过的构建、启动和演示命令。

macOS 可用于本地开发；Linux 和局域网广播需要实际测试后记录结果。

## 项目文档

- [Demo 分工与协作表](docs/plans/demo-work-plan.docx)
- [GitHub 参考与使用指南](docs/plans/github-reference-guide.docx)
- [原始项目任务计划书](docs/plans/original-project-plan.docx)

Word 文档保留原样。文档中的日期是原计划，不代表已完成；当前任务状态维护在 [任务清单](docs/tasks.md)。后续协议变更需要先由两人确认，再同步更新协议说明、头文件和两端实现。

## 参考资料

参考项目的用途和完整网址见 [参考资料](docs/references.md)。当前仅整理学习资料，尚未引入这些项目的源代码，也未运行本项目的业务测试。
