# B 增强版验收记录 · 2026-11-21

2026-11-22 后续状态见[第四阶段接入验收](../handoffs/stage4-a-delivery.md)。以下记录保留 11 月 21 日当时的范围和结果。

本轮已接通独立网页、真实本地图片识别与发布、心愿提醒及轻量动效。报价、接受/拒绝、双方确认与持久化仍以 C 服务为准。所有开发在 must-campus-market-enhanced，未提交、推送或部署外部网站。A 的第四阶段整体交付仍待接入。

## 基线隔离

- 改动前备份：../backups/mcm-before-web-20261121-192706/source，包含原 .git 和未提交工作；仅排除系统缓存文件。
- 原仓库 580 个文件哈希复核，变化 0；原 HEAD 为 b15139178d6f16d914491e681da07b5a70ad6909。
- tests/test_stage4_concurrency.py、docs/handoffs/stage4-a-delivery.md、docs/stage4-interfaces.md 与原仓库逐字节一致。
- 证据：[隔离检查](../../tests/results/enhanced-isolation.json)。原工作树已有 B 的第四阶段修改，本副本保留了它们；不能把全部 git diff 都归为本次增强。

## 实际运行结果

| 检查 | 结果 | 记录 |
|---|---|---|
| macOS 原 B 回归 `make test-stage4-b` | 通过，含两次真实三客户端 Demo | [日志](../../tests/results/enhanced-regression-macos.log) |
| macOS 原 B ASan/UBSan | 通过，含两次真实三客户端 Demo | [日志](../../tests/results/enhanced-sanitize-macos.log) |
| Ubuntu 22.04 原 B 普通与 ASan/UBSan | 通过；Docker linux/amd64、普通用户执行 | [日志](../../tests/results/enhanced-regression-ubuntu.log) |
| 新增真实 C + ASGI 集成 | 10 项通过 | [普通](../../tests/results/enhanced-api.log)、[ASan/UBSan C 服务](../../tests/results/enhanced-api-sanitize.log) |
| 前端关键草稿/金额逻辑 | 4 项通过 | [Vitest](../../tests/results/enhanced-web-test.log) |
| TypeScript 检查与生产构建 | 通过 | [构建](../../tests/results/enhanced-web-build.log) |
| Python 未定义/未使用等静态检查 | 通过 | [Ruff](../../tests/results/enhanced-python-check.log) |
| 启动、回环绑定与停止保留数据 | 连续两次通过，自动启动并停止三个本地服务 | [生命周期](../../tests/results/enhanced-runner-lifecycle.log) |
| 免费本地 Qwen 真实推理 | 3/3 合成样例返回合法草稿 | [模型结果](../../tests/results/enhanced-local-vision.json) |

新增集成涵盖图片归属和封面顺序、同操作编号并发去重、完整交易、v1 迁移与备份、重启恢复、落盘失败回滚、离线提醒、关闭/停用、分页、失效连接、非法图片/字段、24 小时临时图片清理及本地模型限制。单元/接口测试里的视觉替身明确标为测试用途；真实模型证据单独记录。

Ubuntu 容器准备的两次失败也保留：首次缺少合同测试读取的 docs，第二次 root 权限使既有 chmod 拒绝测试无法成立。补齐文档、改用普通用户后通过，没有改动这些既有测试以绕过失败。对应 enhanced-ubuntu-harness-attempt1.log / attempt2.log。

重启检查发现端口预检把 TIME_WAIT 误认为仍有服务占用，已使其使用与 C/uvicorn 相同的 SO_REUSEADDR 语义；仍拒绝占用中的端口，不停止其他进程。修复前日志保存在 tests/results/history，随后连续两次启动/停止通过。最终 69 个源码、配置及样例文件摘要见 [源码清单](../../tests/results/enhanced-source-sha256.json)。

## 浏览器实际验收

在真实本机网页操作完成：买家保存“台灯、最高 MOP 50”后退出；卖家上传台灯，Qwen 自动回填；手改标题后重新识别仍保留；MOP 40 发布成功；买家重登收到提醒；关闭单条仍保留订阅，独立停用生效；报价 38，卖家接受、双方确认到“已完成”。同时保留此前识别失败时手动发布的教材，证明失败不阻断发布。

检查 1280×900 桌面和 390×844 手机布局；手机页面宽度为 390，没有横向溢出，两张商品图片成功加载。最后浏览器控制台没有错误或警告。验收中修复了主动退出后误显示会话错误，以及顶部提示遮挡导航操作的问题。

- [本地 Qwen 发布页](screenshots/publish-local-qwen.jpg)
- [持久心愿提醒](screenshots/wish-notification.jpg)
- [双方确认完成](screenshots/completed-trade.jpg)
- [桌面集市](screenshots/market-desktop.jpg) / [手机集市](screenshots/market-mobile.jpg)

## 免费约束与模型范围

当前唯一模型路径为 Ollama 0.40.17 + qwen3-vl:2b-instruct，官方模型约 1.9 GB，使用本地 GPU/内存。实际模型摘要见 [安装记录](../../tests/results/local-model-install.json)。OpenAI SDK、云端配置及回退已移除；启动器不向子进程传递云端密钥，设置 OLLAMA_NO_CLOUD=1；SDK 只允许回环地址、本地模型、拒绝代理及重定向，不读取 Ollama 云密钥进行鉴权。

三张样例为合成物品插画，证明真实推理链路，不代表实拍准确率。此次书本首次 29.24 秒，台灯 4.86 秒，杯子 4.40 秒。文字需发布者核对，价格始终手填。模型未安装、超时或输出不合格均可直接手填。默认思考模型排查失败后改用官方 Instruct，未加入手写识图规则伪装模型结果。

## 尚未宣称完成的工作

- A 的四组第四阶段并发测试及其正式整体验收；按原合同接收后由 B 处理增强兼容，不要求 A 调整交付。
- 真实照片样本评测、跨机器网络展示与长期负载验证。
- WebSocket 端点虽已提供，当前前端使用 12 秒定期查询；未宣称 WebSocket 实时推送已经接入。
- 原 C 二进制不能读增强 v2 快照；两份仓库与数据必须继续隔离，迁移前保存快照和图片目录。

本次测试服务结束后停止，已发布的演示数据和本地模型保留。启动和演示步骤见 [README](README.md) 与 [五分钟流程](demo-runbook.md)。
