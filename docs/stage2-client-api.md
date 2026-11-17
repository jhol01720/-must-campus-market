# 第二阶段客户端调用指南

开工包版本：`S2-B1-20261115`。B 已提供共享头、业务编解码、C 调用入口和模拟服务。A 只维护 `src/client/client.c` 与 `docs/handoffs/stage2-a-delivery.md`。该开工快照中的 `client.c` 仅有第一阶段交互；当前仓库已接入 A 的 8 个业务命令并完成 [阶段验收](results/stage2-checks.md)。

## 1. 开始运行

在解压后的项目根目录执行，使用 C11 编译器、Make、Python 3 和 POSIX 终端。Windows 在 WSL 的 Linux 终端操作。本次实测平台为 macOS arm64，Linux/WSL 尚未实测。

```sh
python3 scripts/verify_starter.py   # 仅发出的压缩包有清单；在开始修改前核验
make
make test-stage1
sh scripts/test_stage2_client.sh
```

S2-B1-20261115 开工包内的 `bin/mcm-server` 只支持登录，业务交互开发继续使用独立模拟服务。仓库中的 B 正式业务服务器现已实现并通过 [服务器检查](results/stage2-server-checks.md)，公共 API 与开工包一致，当前仓库已接入并完成真实客户端联调：

```sh
# 终端 1：保持运行；Ctrl+C 停止。默认 24022，不占用正式服务器 24020。
python3 scripts/stage2_mock_server.py --port 24022 --seed-demo
# 终端 2（其他账号另开终端）：
./bin/mcm-client 127.0.0.1 24022
```

模拟账号 `demo_seller`、`demo_buyer1`、`demo_buyer2`，密码均为 `demo123`。`--seed-demo` 预置卖家 1 的 11 件商品，以及商品 1 的两条待处理报价（买家 2/3，报价 ID 1/2）。不带该参数从空业务数据开始。服务支持全部 8 个操作、权限、分页和双方确认；断线不清业务数据，停止服务会清空。重新启动服务即可重置场景。此服务只用于开发，不等于正式 C 服务器已完成第二阶段。

## 2. 接入现有 client.c

增加 `#include "client_market.h"`。保留原 `fd`、`reader`、`next_id`、`session` 和登录处理；在这些变量初始化后、命令循环前初始化一次：

```c
mcm_market_client market;
if (mcm_client_init(&market, fd, &reader, &next_id,
                    &session, (int)timeout) != MCM_CLIENT_OK) {
    fprintf(stderr, "ERROR client API initialization\n");
    close(fd);
    return 1;
}
```

这里借用现有变量，不复制一套会话。登录仍更新原 `session` 和 `next_id`；业务接口自动读取更新后的值。所有业务命令都复用同一 `market`。每次业务调用已经自动分配请求号，A **不要再递增 `next_id`**，不要新建 reader 或自行收发业务帧。`mcm_client_login` 是可选统一入口，保留现有登录代码即可。

命令缓冲当前只有 32 字节，需要在 `client.c` 中扩大（例如 512），并继续使用 `read_line` 的超长行/NUL/断线处理。按空格拆分命令参数，检查参数数量及完整十进制范围；文本通过 `post` 的三个独立提示输入，保留空描述。先清零整个请求结构体，再写入字段，不能留下非零补齐字节。输入超长时提示重输，不截断。

## 3. 八个业务调用

所有函数声明在 `include/client_market.h`。公共记录位于 `market.h`，请求和页类型位于 `protocol.h`；可直接查字段，不发送结构体内存。

| CLI | 函数 | 请求类型与字段 | 成功输出 |
|---|---|---|---|
| post | `mcm_client_post_item` | `mcm_post_item_request`：title、description、price_cents | `mcm_item` |
| items | `mcm_client_list_items` | `mcm_list_items_request`：after_id、limit、state_filter | `mcm_item_page` |
| offer | `mcm_client_make_offer` | `mcm_make_offer_request`：item_id、price_cents | `mcm_offer` |
| offers | `mcm_client_list_offers` | `mcm_list_offers_request`：item_id、after_id、limit、scope、state_filter | `mcm_offer_page` |
| accept | `mcm_client_accept_offer` | `mcm_offer_id_request`：offer_id | `mcm_trade` |
| reject | `mcm_client_reject_offer` | `mcm_offer_id_request`：offer_id | `mcm_offer` |
| trades | `mcm_client_list_trades` | `mcm_list_trades_request`：item_id、after_id、limit、role_filter、state_filter | `mcm_trade_page` |
| confirm | `mcm_client_confirm_trade` | `mcm_trade_id_request`：trade_id | `mcm_trade` |

调用形式全部为 `(mcm_market_client *c, const 请求类型 *request, 输出类型 *out)`。单线程调用，所有输入、输出和上下文对象必须互不重叠且非 NULL；它们在调用期间必须有效。socket 所有权仍在 `client.c`，接口不会关闭或重连它。

例如查询首页：

```c
mcm_list_items_request query = {0};
query.limit = 10;
mcm_item_page result;
mcm_client_result rc = mcm_client_list_items(&market, &query, &result);
/* 只在 rc == MCM_CLIENT_OK 时读取 result；按下一节处理失败。 */
```

页含 `count`、`next_after_id`、`records[10]`。只遍历 `i < count`，不是 10 个都打印。下一页使用返回的非零游标和同样的筛选条件；0 表示结束，改变筛选条件从 0 开始。`offers` 的 scope：received=0、sent=1；`trades` 的 role_filter：all=0、seller=1、buyer=2。状态码和字段规则见 [S2 v1](stage2-protocol.md)。

## 4. 返回值与断线处理

| 返回值 | A 的处理 |
|---|---|
| `MCM_CLIENT_OK` | 读取输出记录/页面并展示。 |
| `MCM_CLIENT_INVALID_INPUT` | 显示 `INPUT_ERROR` 并继续输入。没有发送请求，没有消耗编号。 |
| `MCM_CLIENT_REMOTE_ERROR` | 显示 `market.error.status_code` 与 `market.error.message`；若 `market.usable` 为 1 可继续，否则结束循环并关闭连接。 |
| `MCM_CLIENT_IO_ERROR` | 用 `mcm_io_message(market.io_result)` 显示原因，结束循环并关闭连接。写操作可能已提交，提示重登查询。 |
| `MCM_CLIENT_PROTOCOL_ERROR` | 显示协议错误，结束循环并关闭连接。 |
| `MCM_CLIENT_CLOSED` / `MCM_CLIENT_ID_EXHAUSTED` | 提示连接不可用/编号耗尽，结束循环并关闭连接。 |

`mcm_client_message(rc)` 提供英文说明。输出对象只在成功时改变。一次绝对截止时间覆盖全部发送与接收；不会自动重试、重连或重放写请求。接口会核验响应编号/类型/长度、业务错误、记录结构、分页与请求筛选的关系；真实服务器及交互客户端结果另见阶段验收记录。

`last_request_id` 是本次实际发送的编号（没有发送为 0）；失败输出不要作为旧数据展示。有效业务错误会保留会话；1006、9001、9002 令 `usable=0`。不要在致命错误后继续使用这个连接。

## 5. 输入与结果格式

金额用整数解析，允许 `200`、`200.5`、`200.50` 和前导零；拒绝符号、空格、逗号、指数、零、超过两位小数以及超过 99999.99。至少要有一位整数，若有小数点其后要有 1～2 位数字。标题/描述分别最多 63/255 个 UTF-8 字节；编码器也会严格校验。ID 为 1～UINT32_MAX；游标和指定的筛选通配符允许 0。

为让 B 的自动化检查直接运行，保留下列 ASCII 结果标记与字段名；提示语可以用中文，额外说明不限。现有 LOGIN_OK、LOGIN_ERROR、STATUS、INPUT_ERROR、BYE 格式保持原样。将 8 个命令同时列入运行时 help 和 `--help`。

| 场景 | 第一行格式 |
|---|---|
| 发布成功 | `POST_OK item_id=<id>` |
| 新报价成功 | `OFFER_OK offer_id=<id>` |
| 接受成功 | `ACCEPT_OK trade_id=<id>` |
| 拒绝成功 | `REJECT_OK offer_id=<id>` |
| 确认成功 | `CONFIRM_OK trade_id=<id>` |
| 商品列表 | `ITEMS_OK count=<n> next_after_id=<id>` |
| 报价列表 | `OFFERS_OK count=<n> next_after_id=<id>` |
| 交易列表 | `TRADES_OK count=<n> next_after_id=<id>` |
| 业务错误 | `BUSINESS_ERROR code=<数字> message=<说明>` |
| 本地输入错误 | `INPUT_ERROR <说明>` |
| 连接/协议错误 | `ERROR <原因与处理提示>`，非零退出 |

成功首行之后（也可同一行）打印完整记录：商品含 item_id、seller_id、title、description、price、state；报价含 offer_id、item_id、buyer_id、price、state、trade_id；交易含 trade_id、item_id、offer_id、seller_id、buyer_id、price、state、seller_confirmed、buyer_confirmed。状态显示枚举名，例如 `state=AVAILABLE`、`state=INVALIDATED`、`state=COMPLETED`；确认位为 0/1；金额使用 `price=200.50`。价格可用整数商和余数输出两位小数，禁止浮点舍入。

## 6. 自查和一次交付

开发过程中先跑底层检查：

```sh
make test-stage1
make test-sanitize
sh scripts/test_stage2_client.sh
sh scripts/test_stage2_client.sh --sanitize
```

前两项回归既有功能；后两项验证 B 的 codec、调用入口、模拟服务，以及当前 C 客户端登录。**它们不能证明 A 的 8 个交互命令完成。** 完成交互层后必须增加：

```sh
sh scripts/test_stage2_client.sh --require-cli
sh scripts/test_stage2_client.sh --sanitize --require-cli
```

`--require-cli` 直接驱动编译出的 `client.c`，测试 8 命令、中文/空描述/金额、分页、报价与失效、越权、重登和双方确认。只有登录功能时明确以退出码 2 报告 `PENDING A CLI`，不会假装通过。完整异常界面和终端密码隐藏也按 Word 自查清单手动检查；测试框架问题交 B 处理，不增加 A 的维护文件。

交付时只交 `src/client/client.c` 与新增的 `docs/handoffs/stage2-a-delivery.md`，记录开工包版本 `S2-B1-20261115`、检查命令/退出码、通过/失败/未运行项和问题复现方法。可以不使用 Git；若使用无 `.git` 的 ZIP，不要运行 `git switch`，先按此快照工作，交付时附包版本即可。不要回退到第一阶段提交。

当前 CLI 允许省略 `trades` 的角色词直接输入商品编号，等价于 `trades all ...`；线上仍发送 role_filter=0。所有列表的下一页提示沿用本次角色/范围、商品、limit 和状态筛选。
