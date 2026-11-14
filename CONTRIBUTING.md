# 两人协作流程

B 负责服务器和业务，A 负责协议、客户端及自动化验证。两人使用各自的 GitHub 账号，在同一个仓库中通过分支提交小功能。

## 第一次获取项目

GitHub Desktop 下载地址：[https://desktop.github.com/](https://desktop.github.com/)

登录自己的账号后，选择 **File → Clone Repository → URL**，填写下面的地址并选择本地保存位置：

仓库地址：[https://github.com/jhol01720/-must-campus-market](https://github.com/jhol01720/-must-campus-market)

熟悉命令行的成员也可以执行：

```sh
git clone https://github.com/jhol01720/-must-campus-market.git must-campus-market
cd must-campus-market
```

这是私有仓库，需要有访问权限并完成 GitHub 身份认证。后续编辑都在克隆出的项目文件夹里进行。

## 每个小功能的流程

1. 开始新任务前，先提交或妥善保存已有修改。切换到 `main`，点击 **Fetch origin**，有更新时再点击 **Pull origin**。
2. 通过 **Current Branch → New Branch** 从最新 `main` 创建本次任务分支，例如 `feat/protocol`、`feat/server-login` 或 `feat/client-login`。
3. 修改自己负责的文件，运行与本次改动有关的检查。查看差异，写清提交说明，然后 **Commit**。
4. 第一次上传新分支点击 **Publish branch**，后续提交点击 **Push origin**。Commit 只保存在本地，上传后对方才能获取。
5. 通过 **Preview Pull Request → Create Pull Request** 创建合并请求，目标分支选 `main`。说明修改内容、验证方式和未完成部分。
6. 另一人检查接口与改动，并运行相关验证。确认后合并；再开始新任务时，两人都从更新后的 `main` 建分支。

`main` 保存已检查的集成版本。第一笔提交只初始化资料和目录；从功能开发开始按上述流程协作。这是两人的操作约定，当前没有配置 GitHub 强制分支保护。

分支一次只处理一个可交接的小任务。不要等整个客户端或服务器全部写完才合并。接口变化先合并协议和声明，再更新实现；遇到冲突由文件主维护人处理，另一人核对结果。

## 文件归属

| 主维护人 | 文件或目录 | 交接要求 |
|---|---|---|
| A | `include/protocol.h`、`include/net_io.h`、`src/common/`、`docs/protocol.md` | 声明、字段布局、黄金字节样例和协议测试 |
| A | `src/client/`、`scripts/`、`tests/` | 客户端、UDP 监听、测试与 Demo；B 配合修复 |
| B | `include/market.h`、`src/server/`、`Makefile` | 业务模型、服务器、构建与存储说明 |
| A 准备，B 校验 | `data/seed/` | 可重复加载的模拟账号和初始数据 |
| A 汇总，B 补充 | `README.md`、演示说明和测试记录 | 只填写实际验证过的命令和结果 |

第一阶段的公共编解码、帧解析、公共 IO、服务器、最小 C 客户端和测试已完成。本表用于后续模块维护，第一阶段成员贡献汇总见 [第一阶段交接](docs/stage1-handoff.md)。共享头文件和 README 同一时间由一人修改，修改前先告诉对方。

## 每天如何配合

开工前用约 10 分钟确认当天交付、依赖接口和阻塞。每完成一条业务就用真实客户端与服务器验证一次，双方按 `request_id` 对照请求和日志。

收工前留 20 至 30 分钟同步代码、执行当天链路并记录结果。卡住 30 至 45 分钟指开发调试时间，此时带最小复现一起排查。

每次交接至少提供：接口或消息格式、成功样例、失败样例、验证命令及实际结果。对未运行的检查明确写“未运行”，不要把参考项目的测试结果当成本项目结果。

## 提交和记录示例

提交说明：`feat(server): 拒绝重复登录并清理断开会话`。

在合并请求中写清：验证了三个客户端连接、重复账号被拒；尚未验证慢连接。若只是文档改动，说明文档检查即可。

真实测试记录放到 `tests/results/`；本地临时日志放到 `logs/` 或 `tests/results/local/`。记录内容包括任务编号、提交版本、执行命令、预期结果、实际结果、日志位置和复测结果。
