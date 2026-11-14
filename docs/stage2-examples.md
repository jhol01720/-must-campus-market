# 第二阶段成功与失败样例

这些是 [S2 v1 接口约定](stage2-protocol.md) 的设计字节，**不是真实服务器执行结果**。机器可读的全部请求、响应和场景保存在 [vectors.json](../tests/fixtures/stage2/vectors.json)。第一阶段登录样例保持原文件不变。

每个场景独立，不能直接串成一条连接上的操作记录。成功业务场景假定连接已经登录、请求编号 42 为新编号；失败场景的身份和状态以表中前置条件为准。相同请求在不同前置条件下可能成功或失败。示例卖家 user_id=1、买家为 2/3；商品标价 200.00 MOP、报价 180.00 MOP。

## 场景索引

| 场景 | 用户 | 前置条件 | 预期结果 | 请求 / 响应向量 |
|---|---|---|---|---|
| post_item_success | 1 | 商品容量有空位，下一个 item_id=1。 | 新增 Item 1，seller_id=1，AVAILABLE。 | `post_item_request` / `post_item_success` |
| post_item_failure | 1 | 商品容量已经达到 1024。 | 不创建商品。 | `post_item_request` / `post_item_error` |
| list_items_success | 2 | 仅有样例 Item 1。 | 返回一条商品，next_after_id=0；无业务变更。 | `list_items_request` / `list_items_success` |
| list_items_failure | 未登录 | 当前连接尚未登录。 | 不返回商品。 | `list_items_request` / `list_items_error` |
| make_offer_success | 2 | Item 1 为 AVAILABLE，卖家为 1，买家 2 没有待处理报价，下一个 offer_id=1。 | 创建 PENDING Offer 1，trade_id=0。 | `make_offer_request` / `make_offer_success` |
| make_offer_failure | 1 | 操作者为用户 1，即 Item 1 的卖家。 | 不创建报价。 | `make_offer_request` / `make_offer_error` |
| accept_offer_success | 1 | Offer 1 为 PENDING，Item 1 为 AVAILABLE，卖家为 1，下一个 trade_id=1。 | 创建 Trade 1，商品预留，Offer 1 接受，其他待处理报价失效。 | `accept_offer_request` / `accept_offer_success` |
| accept_offer_failure | 1 | Item 1 已因另一个报价被接受而预留；Offer 1 为 INVALIDATED。 | 不创建第二笔交易。 | `accept_offer_request` / `accept_offer_error` |
| reject_offer_success | 1 | Offer 1 为 PENDING，Item 1 为 AVAILABLE，卖家为 1。 | 仅 Offer 1 转为 REJECTED。 | `reject_offer_request` / `reject_offer_success` |
| reject_offer_failure | 3 | 操作者为用户 3，不是 Item 1 的卖家。 | 报价及商品不变。 | `reject_offer_request` / `reject_offer_error` |
| confirm_trade_success | 2 | Trade 1 为 RESERVED，卖家 1 已确认，买家 2 尚未确认。 | 买家确认，交易和商品转 COMPLETED。 | `confirm_trade_request` / `confirm_trade_success` |
| confirm_trade_failure | 2 | Trade 1 不存在。 | 不创建或变更交易。 | `confirm_trade_request` / `confirm_trade_error` |
| list_offers_success | 1 | Item 1 的卖家为 1，只有样例 Offer 1。 | 返回收到的一条报价；无业务变更。 | `list_offers_request` / `list_offers_success` |
| list_offers_failure | 2 | 操作者为用户 2，试图查询非本人商品收到的报价。 | 不返回其他买家的报价。 | `list_offers_request` / `list_offers_error` |
| list_trades_success | 2 | 用户 2 仅参与样例 Trade 1，卖家已确认，买家未确认。 | 返回同一交易及确认位；无业务变更。 | `list_trades_request` / `list_trades_success` |
| list_trades_failure | 未登录 | 当前连接尚未登录。 | 不返回交易。 | `list_trades_request` / `list_trades_error` |
| post_item_zero_price | 1 | 已登录；请求格式中的金额为 0。 | 返回 1001，不创建商品。 | `post_item_zero_price` / `post_item_invalid_message` |
| list_items_full_page | 2 | 共有 ID 1～11 的 11 件商品；前 10 件使用最大长度标题与描述。 | 返回 10 条、负载 3368 字节、next_after_id=10。 | `list_items_request` / `list_items_full_page` |
| list_items_last_page | 2 | 共有 ID 1～11 的 11 件商品，翻页期间未变更。 | 返回 Item 11、next_after_id=0。 | `list_items_next_request` / `list_items_last_page` |
| list_items_empty_page | 2 | 没有任何商品。 | 成功空页，count=0，next_after_id=0。 | `list_items_request` / `list_items_empty_page` |

## 首批字节样例

空格和换行不发送。所有 00 都是实际线字节。`POST_ITEM` 请求 payload=324，成功 payload=336；`LIST_ITEMS` 请求 payload=8，空页 payload=8。标题“显示器”和描述“九成新”各占 9 个 UTF-8 字节。

### post_item_request

总长 340 字节；负载 324 字节。

<!-- vector:post_item_request -->
```hex
4D 43 4D 31 01 10 00 00 00 00 00 2A 00 00 01 44
E6 98 BE E7 A4 BA E5 99 A8 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
E4 B9 9D E6 88 90 E6 96 B0 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 4E 20
```

### post_item_success

总长 352 字节；负载 336 字节。

<!-- vector:post_item_success -->
```hex
4D 43 4D 31 01 10 00 01 00 00 00 2A 00 00 01 50
00 00 00 01 00 00 00 01 00 00 4E 20 01 00 00 00
E6 98 BE E7 A4 BA E5 99 A8 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
E4 B9 9D E6 88 90 E6 96 B0 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
```

### post_item_error

总长 34 字节；负载 18 字节。

<!-- vector:post_item_error -->
```hex
4D 43 4D 31 01 7F 00 03 00 00 00 2A 00 00 00 12
07 D6 10 0E 72 65 73 6F 75 72 63 65 20 6C 69 6D
69 74
```

### list_items_request

总长 24 字节；负载 8 字节。

<!-- vector:list_items_request -->
```hex
4D 43 4D 31 01 11 00 00 00 00 00 2A 00 00 00 08
00 00 00 00 00 0A 00 00
```

### list_items_empty_page

总长 24 字节；负载 8 字节。

<!-- vector:list_items_empty_page -->
```hex
4D 43 4D 31 01 11 00 01 00 00 00 2A 00 00 00 08
00 00 00 00 00 00 00 00
```

## 实现后如何使用

1. A 的真实编码器输出与 JSON 中的完整帧逐字节比较；B 依据独立的字段表解析相同字节，核对返回值与状态变化。
2. 每个业务接口分别跑成功、失败场景；失败时验证原业务状态保持不变。JSON 的 `valid_payload` 只表示结构是否有效，不代表当前登录身份和业务状态允许操作。
3. 额外检查 `list_items_full_page` 的 3368 字节负载、最大字段和游标 10，再用新 request_id 查询下一页。表中两页仅作为独立字节样例，所以样例 request_id 都为 42。
4. 对相同请求编号重放的缓存结果，不能改用新状态重新生成响应。另用新编号检查重复报价、重复接受、重复拒绝和重复确认的业务规则。
5. 本次仅核对了样例编码、字段长度、保留字节、页面大小与文档一致性；实际 C 编解码和 TCP 联调留到对应批次完成。
