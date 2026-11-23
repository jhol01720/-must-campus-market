# 两人协作流程

当前第四阶段采用 [一次交付分工](docs/stage4-work-plan.md)：A 维护交易并发测试脚本 `tests/test_stage4_concurrency.py`、交付说明与原始日志；B 先发齐 `S4-B1-20261120` 开工依赖，负责公共工具、账号配置、异常回归、真实双次 Demo、接入和收尾。操作见 [A 开工指南](docs/stage4-starter.md)。A 不需要中途联调或修改其他模块。

以下第三阶段及第二阶段流程保留作为历史协作记录，其中的“当前”指各阶段当时安排。

当前第三阶段采用 [一次交付分工](docs/stage3-work-plan.md)：A 只维护独立 UDP 监听器 `src/client/udp_listener.c` 和交付说明 `docs/handoffs/stage3-a-delivery.md`；B 先提供开工包，随后负责保存恢复、UDP 公共接口与发送、测试、接入及收尾。开工包 S3-B1-20261118 已提供公共 UDP 依赖、骨架、模拟工具和检查入口；B 的服务器保存恢复、回滚、发送及独立测试已实现；A 监听器现已一次交付，由 B 完成接入修复和本机验收，见 [第三阶段检查](docs/results/stage3-checks.md)。两人使用各自的 GitHub 账号在同一仓库工作，A 完成后一次正式交付，B 接入和收尾。

以下第二阶段流程保留作为已完成阶段的协作记录；第三阶段的文件边界与实施顺序以 [当前安排](docs/stage3-work-plan.md) 为准。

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

## 第二阶段一次交付流程

1. B 先准备固定接口、可运行依赖和测试工具，检查通过后提供开工包，并注明分支、提交号或快照版本。
2. A 先妥善保存已有修改，从 B 指定的开工快照开始。ZIP 不含 `.git`，可以直接开发并交文件；已有完整 Git 仓库时才从指定开工版本新建分支。不要切回第一阶段或缺少依赖的版本。
3. A 只修改下表中的两个文件，按指南完成交互层并运行 B 提供的检查；可分多次本地提交，交付说明记录实际结果和遗留问题。
4. A 完成后一次正式交付：上传完整分支并提供提交号，或按 B 的接收方式提供两个文件和所用开工版本。GitHub Desktop 第一次上传分支用 **Publish branch**，后续用 **Push origin**；Commit 只保存在本地。
5. B 检查差异、接入交互层，处理公共接口及后续问题，完成真实客户端联调和完整回归，再将验收通过的版本合入集成分支。若使用 Pull Request，目标分支以 B 指定的接入分支为准。

`main` 用于保存已检查的集成版本；当前没有配置 GitHub 强制分支保护。第二阶段不要求 A 按小功能反复交付或参与接入后的修订。

## 第二阶段文件归属

| 主维护人 | 文件或目录 | 交付要求 |
|---|---|---|
| A | `src/client/client.c` | 输入、命令、调用 B 的接口、分页与结果展示 |
| A | `docs/handoffs/stage2-a-delivery.md` | 版本、用法、运行结果和遗留问题 |
| B | `include/`、`src/common/`、`src/client/market_api.c` | 全部公共声明、业务 codec、统一客户端收发入口 |
| B | `src/server/`、`tests/`、`scripts/`、`Makefile`、其余文档 | 服务器、模拟服务、测试框架、构建、接口说明、集成与验收 |

第一阶段贡献见 [第一阶段交接](docs/stage1-handoff.md)，本次只调整第二阶段后续责任。B 先一次发齐可运行开工包，A 只交付上述两个文件；后续修订和回归由 B 负责。具体见 [分工表](docs/handoffs/第二阶段分工表_一次交付版.docx) 和 [A 执行指南](docs/handoffs/A同学第二阶段执行指南.docx)。

## 开发与交付记录

A 独立完成交互层并运行 B 提供的检查，将实际结果和遗留问题写入交付说明，不另设逐命令或逐批联调。B 维护公共 API、测试服务和自动化入口，接入后完成真实客户端与服务器验证。

区分实际通过、失败和未运行项。模拟测试不等于真实业务联调。公共接口或测试框架问题由 B 处理，不增加 A 的文件维护范围。

## 提交和记录示例

提交说明：`feat(server): 拒绝重复登录并清理断开会话`。

在合并请求中写清：验证了三个客户端连接、重复账号被拒；尚未验证慢连接。若只是文档改动，说明文档检查即可。

真实测试记录放到 `tests/results/`；本地临时日志放到 `logs/` 或 `tests/results/local/`。记录内容包括任务编号、提交版本、执行命令、预期结果、实际结果、日志位置和复测结果。

第二阶段实际贡献与运行步骤见 [阶段交接](docs/stage2-handoff.md)，验收和原计划差异见 [检查记录](docs/results/stage2-checks.md)。
