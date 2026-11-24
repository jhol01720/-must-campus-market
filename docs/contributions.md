# 实际分工与开发来源

下表按交付内容和实际接入工作区分职责；模块归属不等于每一行代码都由该成员独立手写。

| 成员 | 实际工作 |
|---|---|
| 王议茉（A） | 提供公共登录协议的 9 个编解码与校验函数及相关单元测试、黄金样例和生成／检查工具；完成 C 客户端业务命令的输入、校验、调用和结果展示；提供独立 UDP 监听器；提供四组交易并发场景底稿及交付材料。 |
| 许皓珵（B） | 负责需求与交易规则设计、select 多连接服务端、账号会话、非阻塞收发、请求去重、业务状态和保存恢复；负责公共帧解析、收发及客户端 API 的集成；完成网页、网关和本地图片模型接入；将并发底稿适配真实服务器接口、补齐状态断言与清理，并完成集成验证和问题修复。 |

## 自主设计、AI 辅助与开源复用

许皓珵确定交易规则和交互需求，使用 AI 辅助编写 C 权限／状态处理及相关实现，并通过实际运行反复调整；真实服务器测试适配和断言包含本人编写工作。不能把 AI 辅助生成的实现全部归为独立手写。

2026-11-24 增加的 `test_twenty_buyers_current_agreement_and_replay` 由 Codex 编写并执行；它验证当前网页交易规则，不归为此前个人手写测试。此次文档整理和仓库复验也由 Codex 协助完成。

使用 React、FastAPI、Pydantic、Pillow、Radix Dialog、Lucide、Sonner、AutoAnimate、Lightbox、Ollama SDK 及 Qwen 模型。项目自行组合业务界面、HTTP—TCP 桥接、权限和状态规则；框架、组件与模型不属于自主研发。具体来源见 [参考与复用](references.md)。

## 可追溯记录

完整 Git 提交历史及作者信息保留。阶段原始交付、接入修复说明和原始运行日志已在本地归档；历史提交 `267914d586a6a48615da422dc29b486a477e3c64` 中仍可查阅原件：

- [公共协议与登录贡献](https://github.com/jhol01720/-must-campus-market/blob/267914d586a6a48615da422dc29b486a477e3c64/docs/stage1-handoff.md)
- [客户端交付记录](https://github.com/jhol01720/-must-campus-market/blob/267914d586a6a48615da422dc29b486a477e3c64/docs/handoffs/stage2-a-delivery.md)
- [UDP 监听器交付记录](https://github.com/jhol01720/-must-campus-market/blob/267914d586a6a48615da422dc29b486a477e3c64/docs/handoffs/stage3-a-delivery.md)
- [并发场景底稿与实际适配记录](https://github.com/jhol01720/-must-campus-market/blob/267914d586a6a48615da422dc29b486a477e3c64/docs/handoffs/stage4-a-delivery.md)

这些链接用于核对真实贡献和当时测试证据；当前产品行为以 [功能与交易规则](features.md) 为准。
