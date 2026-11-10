# 参考资料与使用记录

这些资料供学习网络编程和模块组织。仓库初始化时尚未引入第三方源代码，也没有本项目业务测试结果。详细阅读方法见 [GitHub 参考与使用指南](plans/github-reference-guide.docx)。

## 网络基础和服务器事件循环

Beej 网络编程教程源码仓库：[https://github.com/beejjorgensen/bgnet](https://github.com/beejjorgensen/bgnet)

select、多客户端、短发送与数据封装教程：[https://beej.us/guide/bgnet/html/split/slightly-advanced-techniques.html](https://beej.us/guide/bgnet/html/split/slightly-advanced-techniques.html)

TCP 客户端服务器与 UDP 数据报示例：[https://beej.us/guide/bgnet/html/split/client-server-background.html](https://beej.us/guide/bgnet/html/split/client-server-background.html)

A 参考编解码、收发和 UDP 示例；B 参考 select 连接循环，并自行实现非阻塞连接缓冲和发送队列。

## C 交易业务组织

C 交易系统项目与业务需求说明：[https://github.com/Chugh3012/trading-system](https://github.com/Chugh3012/trading-system)

C 交易服务器源码与请求处理：[https://github.com/Chugh3012/trading-system/blob/master/server.c](https://github.com/Chugh3012/trading-system/blob/master/server.c)

B 学习请求处理和查询的组织方式。我们的业务是卖家接受报价、预留商品和双方确认，需要按自己的规则实现和验证。

## C 客户端和协议组织

C 多客户端聊天项目与构建说明：[https://github.com/BaseMax/c-tcp-chat](https://github.com/BaseMax/c-tcp-chat)

协议头文件与字段定义：[https://github.com/BaseMax/c-tcp-chat/blob/main/protocol.h](https://github.com/BaseMax/c-tcp-chat/blob/main/protocol.h)

消息方向、字段与响应说明：[https://github.com/BaseMax/c-tcp-chat/blob/main/PROTOCOL.md](https://github.com/BaseMax/c-tcp-chat/blob/main/PROTOCOL.md)

客户端源码与收发处理：[https://github.com/BaseMax/c-tcp-chat/blob/main/client.c](https://github.com/BaseMax/c-tcp-chat/blob/main/client.c)

构建、启动与日志检查的 Demo 脚本：[https://github.com/BaseMax/c-tcp-chat/blob/main/demo.sh](https://github.com/BaseMax/c-tcp-chat/blob/main/demo.sh)

A 学习文件组织、客户端交互和演示步骤。本项目需要自行实现完整帧收发、短写处理、超时及受控子进程清理，不能把参考项目直接当作实现。

## TCP 业务与 UDP 动态的职责划分

双通道交易系统架构参考：[https://github.com/ali-soomro/Trading-Simulator](https://github.com/ali-soomro/Trading-Simulator)

两人共同参考交易通道和动态监听器的职责。本项目保持 C11 命令行方案。

## 实际使用时记录

采用某项参考后，填写下列字段；复制或改写代码前核对适用许可，并保留要求的声明。

| 字段 | 内容 |
|---|---|
| 来源 | 作者、仓库、完整网址和源文件 |
| 版本 | 实际使用的 commit SHA 或 release、访问日期 |
| 用途 | 设计参考、直接复用或改写代码 |
| 对应实现 | 本项目的文件和函数 |
| 修改内容 | 针对协议、并发、错误处理和业务规则的修改 |
| 许可 | 已核实的条款及声明存放位置 |
| 验证 | 实际测试命令、项目提交版本、结果和日志位置 |

许可证信息以实际采用版本为准；当前不将资料列表视为已采用代码的声明。
