# C 服务端

服务端负责连接身份、商品与交易状态、图片引用、心愿通知和快照保存。当前网页运行和交易规则统一见仓库根目录 [README](../../README.md)。

- `server.c`：监听、select 事件循环与启动参数。
- `connection.c`：非阻塞收发、帧校验、请求缓存与分派。
- `session.c`、`accounts.c`：身份与本地账号。
- `market_store.c`、`deals.c`、`enhanced.c`：商品、议价、交接、图片引用与提醒。
- `market_runtime.c`、`snapshot.c`：候选状态保存、失败回滚和重启恢复。

[架构](../../docs/architecture.md) · [协议](../../docs/protocol.md) · [测试](../../docs/testing.md)
