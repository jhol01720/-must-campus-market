# 第四阶段完整 Demo 运行说明

本演示使用正式 C 服务器、三个真实 C 客户端和 C UDP 监听器。Python 仅驱动进程、标准输入及证据检查；所有业务请求由 C 客户端编码发送。

## 自动连续两次

```sh
make demo-stage4
make demo-stage4-sanitize
```

每次命令自动创建一个新的 `tests/results/local/stage4-demo-*` 目录，其中 `run-1`、`run-2` 分别从空快照开始。需要指定证据目录时使用 `make demo-stage4 DEMO_OUTPUT=/path/to/new-directory`。目录必须不存在；脚本拒绝覆盖，且不会删除现有业务数据。

两轮都必须验证：空列表 → 中文商品发布 → 三端查询 → 两个买家报价 → 卖家拒绝第二个、接受第一个 → 另一买家报价失败 → 被接受买家退出并重新登录查询 → 卖家单方确认仍预留 → 买家确认后成交 → 服务器重启 → 三端重登并核对权限范围内的商品、报价和交易。

监听器必须实际看到 NEW_ITEM、RESERVED、COMPLETED 各一次。最终快照 CRC、编号、全部对象和确认位由独立读取检查；重启前后文件不变，两次干净运行的最终状态和快照摘要一致。任何检查失败退出非零，保留当轮已生成的记录；成功才生成顶层 `summary.json`。

证据包括：`commands.json`（启动参数）、各 `client-*.log`（操作及原始输出）、`listener.log`、`data/server-*.log`、`final-state.json`、`summary.json`。本地 `data/market.snapshot` 仅作该次测试的运行数据；归档记录使用 JSON 与摘要，不把运行快照混入 A 开工依赖。

最终预期：1 件 COMPLETED 商品、2 条报价（ACCEPTED/REJECTED）、1 笔 COMPLETED 交易、双方确认位均为 1、last_event_id=3。商品标价 88.00，成交价 80.00。固定模拟账号信息见第一阶段文档；密码不会写入演示记录。

## 手工演示

在新的专用目录保存数据，先运行：

```sh
make all udp-listener
./bin/mcm-udp-listener --bind 127.0.0.1 --port 24021
# 另一个终端，替换为新的专用快照路径：
./bin/mcm-server 24020 --snapshot /tmp/mcm-demo-new/market.snapshot --udp-host 127.0.0.1 --udp-port 24021
# 再开三个终端，各运行一次：
./bin/mcm-client 127.0.0.1 24020
```

三个客户端分别 `login` 到 user1、user2、user3，密码均为公开模拟密码 test123。`post` 会继续提示标题、描述、价格。

| 顺序 | 终端 | 操作 | 核对 |
|---|---|---|---|
| 1 | 卖家 | `items`；`post`，填二手显示器、九成新、88 | 原本为空；item_id=1；NEW_ITEM |
| 2 | 三个客户端 | `items` | 同一件 AVAILABLE 商品 |
| 3 | 买家 1 / 买家 2 | `offer 1 80` / `offer 1 82` | offer_id=1/2 |
| 4 | 卖家 | `offers received`；`reject 2`；`accept 1` | 两条报价；trade_id=1；RESERVED |
| 5 | 买家 2 | `offer 1 83` | 2003 商品不可用 |
| 6 | 买家 1 | `quit`，重新启动并登录，`trades` | 原交易仍 RESERVED |
| 7 | 卖家 / 买家 1 | 各执行 `confirm 1` | 单方仍 RESERVED，双方后 COMPLETED；成交动态 |
| 8 | 全部 | 客户端 quit，停止服务器并用相同快照路径启动，三端重登查询 | 商品已完成；卖家和买家 1 可见交易，买家 2 不可见；报价与确认位一致 |

第二次完整演示使用另一个全新快照路径，编号重新从 1 开始。端口被占用时统一换一组端口。以上是回环单播演示，不作为跨机器广播或额外性能指标证据。
