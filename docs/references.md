# 参考与复用

## 网络和业务组织参考

| 来源 | 实际用途 |
|---|---|
| [Beej 网络编程指南，第 7 章](https://beej.us/guide/bgnet/html/split/slightly-advanced-techniques.html) | 参考 select、短发送、消息封装；本项目按自身协议实现接收状态、发送队列、长度上限和错误处理。 |
| [BaseMax/c-tcp-chat，固定版本](https://github.com/BaseMax/c-tcp-chat/tree/573fbdfdf94e557680134f0f922af8f4cf8adee5) | 参考公共头、消息方向和客户端组织；完整帧、短读写、超时和账号权限按本项目规则实现。 |
| [Chugh3012/trading-system，固定 server.c](https://github.com/Chugh3012/trading-system/blob/1a5fbed03bdd15dc431325e57ac548a055bccc21/server.c) | 许皓珵参考连接身份、认证和请求分派的组织方式；当前议价与交接状态按本项目规则实现。 |
| [Trading-Simulator](https://github.com/ali-soomro/Trading-Simulator) | 交易通道和动态监听器职责划分的参考。 |
| [ai-marketplace-monitor](https://github.com/BoPeng/ai-marketplace-monitor) | 参考关键词、价格匹配和通知去重流程；没有引入其站点抓取和外部通知系统。 |

上述项目作为设计参考，不将其测试结果作为本项目的验证结果。逐文件核读记录及采用边界可在 [原始来源记录](https://github.com/jhol01720/-must-campus-market/blob/267914d586a6a48615da422dc29b486a477e3c64/docs/references.md) 查阅。

## 直接使用的依赖

- 网页：React、Vite、TypeScript、Radix Dialog、Lucide、Sonner、AutoAnimate、Rough Notation、Yet Another React Lightbox。
- 网关：FastAPI、Pydantic、Uvicorn、Pillow、HTTPX、Ollama Python SDK。
- 图片识别：[Ollama](https://github.com/ollama/ollama) 与 [Qwen3-VL](https://github.com/QwenLM/Qwen3-VL)，模型为 `qwen3-vl:2b-instruct`。
- Linux 密码派生使用 OpenSSL，macOS 使用系统 CommonCrypto。

确切安装版本以 `web/package-lock.json` 和 `gateway/requirements.lock` 为准。依赖的许可证与声明随其发行包保留。AI 辅助使用和成员实际工作见 [贡献说明](contributions.md)。
