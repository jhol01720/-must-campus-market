# 第二阶段交接：商品与交易

2026-11-17，第二阶段已完成 macOS arm64 本地技术验收。A 的一次交付已接入现有项目，正式 C 服务器与三个独立 C 交互客户端可完成发布、报价、拒绝/接受、重登查询和双方确认。验收、方案核对与验证边界见 [第二阶段检查](results/stage2-checks.md)。

## 构建与自动验收

在仓库根目录执行：

```sh
make
make test-stage2
make test-stage2-sanitize
```

两个阶段二完整目标均包含第一阶段回归；普通版覆盖业务 codec、C API、模拟 CLI、正式服务器和真实 CLI 联调，sanitizer 版执行对应 ASan/UBSan 检查。只定位真实交互可运行 `make test-stage2-integration` 或 `make test-stage2-integration-sanitize`。

## 三个客户端操作

启动服务器：

```sh
./bin/mcm-server 24020
```

另开三个终端，在项目根目录分别启动：

```sh
./bin/mcm-client 127.0.0.1 24020
```

输入 `login`，三个终端依次使用 `demo_seller`、`demo_buyer1`、`demo_buyer2`，密码均为 `demo123`。默认请求超时 3000 ms；`status` 查看会话，`help` 查看全部命令，`quit` 关闭当前连接。

以下步骤从刚启动、业务为空的服务器开始，ID 因此可预测。已有数据时改用实际返回的编号。

| 顺序 | 终端 | 操作与预期 |
|---|---|---|
| 1 | 卖家 | 输入 `post`；按提示输入标题“显示器”、描述（可直接回车）、价格 `200.50`。得到 item_id=1。 |
| 2 | 任意客户端 | `items`，显示商品、价格 200.50 和 AVAILABLE。 |
| 3 | 买家 1 | `offer 1 180`，得到 offer_id=1。 |
| 4 | 买家 2 | `offer 1 190`，得到 offer_id=2。 |
| 5 | 卖家 | `offers received` 查看两条报价，然后 `reject 2`。 |
| 6 | 买家 2 | `offer 1 195`，得到新的 offer_id=3。 |
| 7 | 卖家 | `accept 1`，得到 trade_id=1，商品和交易为 RESERVED。 |
| 8 | 买家 2 | `offers sent`，报价 2 为 REJECTED、报价 3 为 INVALIDATED；`confirm 1` 得到 2004。 |
| 9 | 卖家 | `confirm 1`，seller_confirmed=1、buyer_confirmed=0，仍为 RESERVED。 |
| 10 | 买家 1 | `quit`；重新启动客户端并登录同一账号，`trades` 找回交易及确认位。 |
| 11 | 买家 1 | `confirm 1`，交易为 COMPLETED、两个确认位均为 1。重复确认仍返回同一交易。 |
| 12 | 卖家 | `accept 1` 返回同一已完成交易；`items 0 10 3` 查到已完成商品。 |

列表默认最多 10 条。有后续匹配记录时，使用输出中的 `next page:` 命令继续；提示保留商品条件、角色/范围、limit 和状态筛选。改变筛选条件从游标 0 开始。`trades seller` 查看自己作为卖家的交易，`trades buyer` 查看自己作为买家的交易；也可省略角色词直接输入商品编号，默认 all。

## 第二阶段贡献记录

记录范围为第二阶段“商品与交易”，截至 2026-11-17；按承担模块及交付结果汇总，不将原计划工作量比例作为实际贡献比例。

| 成员 | 第二阶段贡献 |
|---|---|
| A 同学 | 完成 C 客户端的 post、items、offer、offers、accept、reject、trades、confirm 八个业务命令；完成文本、金额、编号和查询参数输入，业务接口调用、记录及状态展示、分页提示与结果处理；保留登录和终端交互功能；运行提供的检查并提交客户端源码、使用说明、测试结果及遗留事项记录。 |
| B 同学 | 整理需求与 S2 v1 字段/接口，提供共享模型、业务编解码、错误码、统一客户端收发入口、模拟服务、开工包及分工指南；完成正式服务器商品/报价/交易存储、权限、分页、状态转换、请求去重和容量保护；负责构建与自动化测试、分页参数一致性和异常提示完善、交付接入、真实三客户端联调、边界与内存检查、方案核对、阶段验收及文档汇总。 |

A 的 [原始交付说明](handoffs/stage2-a-delivery.md) 原样保存，反映交付时的环境和结果；接入后的结论以 [阶段验收](results/stage2-checks.md) 为准。第一阶段贡献继续保留在其原记录中。

## 本阶段边界

业务数据只保存在服务器内存中：客户端断线不会删除业务，服务器重启会清空。写请求超时、断线或协议异常后，重新登录并查询实际状态，不自动重放写请求。

第三阶段的文件保存/恢复和 UDP 本次未开展；20 客户端交易并发、跨机器局域网和最终完整 Demo 仍属于后续验收。A 报告的 Linux 公共 I/O 失败现已在 Ubuntu 22.04 / GCC 11.4 x86_64 容器复现并修复，Linux 与 macOS 的完整普通及 ASan/UBSan 回归均通过，详见 [Linux 检查](results/linux-io-checks.md)。原生 x86_64 设备及跨机器验证仍待完成。
