# 架构与实现

```mermaid
flowchart TB
    Web[React 网页] -->|HTTP| API[FastAPI 网关]
    API -->|MCM1 / TCP| C[C 服务端]
    CLI[C 命令行客户端] -->|MCM1 / TCP| C
    API --> Media[本地图片文件]
    API --> Model[Ollama / Qwen 本地识别]
    C --> Store[业务快照]
    C -.->|UDP 事件，可选| UDP[独立监听器]
```

## TCP 收发与多客户端

网页网关维护已登录用户对应的 C 连接，将 HTTP 操作编码成 MCM1 请求。C 服务端是交易状态的最终来源，身份取自连接，不接受客户端自行声明的业务身份。

一帧包含 16 字节头和最多 4096 字节负载。先累计完整头、校验长度，再累计负载；处理粘连帧并保留半帧。服务器使用单线程 `select`、非阻塞 socket、每连接接收状态及发送队列。短写保留偏移，遇到 EAGAIN 回到事件循环，让其他连接继续运行。

每条连接维护请求编号和最近 32 条请求的响应缓存。相同编号及相同内容返回原响应；相同编号不同内容被拒；已淘汰的过期编号不会重新执行。网关另有 HTTP 操作重放处理。断线后不能依赖原连接缓存，应重新登录查询结果。

## 交易状态与持久化

`src/server/deals.c` 处理咨询、报价版本、双方同意、取消和完成。服务端检查参与者、商品状态及报价版本，再一次性更新交易、商品和竞争报价。单线程事件循环将业务处理顺序化，20 个买家同时同意时仍需逐个通过状态检查。

保存流程为：构造候选状态 → 同目录临时文件 → 写入、刷新、关闭 → 原子替换快照 → 提交内存状态 → 排队成功响应。失败时原状态和编号保持不变。不能将进程重启恢复理解为机器断电耐久性保证。

账号密码使用随机盐和 PBKDF2-HMAC-SHA256 校验值保存。图片引用在 C 端登记并绑定归属，实际文件由网关保存，关联商品时与业务变更一起提交。

## UDP 与站内提醒

独立 UDP 监听器接收发布、预留和完成事件。UDP 丢失不改变交易状态，查询结果以 TCP 为准。默认网页启动器使用 `--no-udp`；网页铃铛通过 HTTP 查询持久化心愿提醒，不依赖 UDP。

## 代码入口

| 模块 | 文件 |
|---|---|
| 连接与会话 | `src/server/server.c`、`connection.c`、`session.c` |
| 商品与交易 | `src/server/market_store.c`、`deals.c` |
| 图片、心愿与提醒 | `src/server/enhanced.c`、`gateway/media.py` |
| 保存恢复与注册 | `src/server/snapshot.c`、`market_runtime.c`、`accounts.c` |
| 网关与模型 | `gateway/app.py`、`protocol.py`、`vision.py` |
| C 客户端与 UDP | `src/client/client.c`、`market_api.c`、`udp_listener.c` |

具体协议见 [TCP 与消息说明](protocol.md)，界面规则见 [功能说明](features.md)。
