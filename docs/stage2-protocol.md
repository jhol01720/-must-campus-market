# 第二阶段字段与接口约定

版本：S2 v1，2026-11-14；实现进度更新于 2026-11-15，字段与接口约定不变。依据用户确认的范围：暂不增加商品分类，商品包含标题、可空描述和正数标价，支持中文，登录后查询商品，默认每页 10 件。本稿覆盖商品、报价与交易；**共享头、业务 codec、客户端调用入口与正式 C 服务器业务已实现并测试通过；等待 A 的交互命令交付后接入联调，第二阶段整体尚未验收**。实测范围见 [B 服务器检查](results/stage2-server-checks.md)。

第一阶段代码基线为 `c2b82b0`。公共头、登录、错误封装和请求缓存沿用 [公共协议](protocol.md)。本稿与 [需求说明](requirements.md) 配套；[成功与失败样例](stage2-examples.md) 提供预期字节和前置条件。

## 1. 范围与统一规则

- 内部先实现“发布 → 列表”，再实现报价与处理报价，最后实现交易查询与双方确认；A 完成全部交互后一次正式交付。第二阶段业务保存在内存，断线不清除，服务器重启恢复及 UDP 属于第三阶段。
- 无分类、图片、联系方式、商品编辑/删除、搜索、取消交易或自动释放预留；`quit` 关闭 TCP，不新增 LOGOUT 消息。
- 仍为 MCM1 v1，16 字节头，最多 4096 字节负载；整数大端，偏移从负载第 0 字节算起；不发送 C 结构体内存。
- 请求 flags=0；成功使用原 message_type、flags=1；错误 type=0x7F、flags=3。响应回显 request_id。每次调用只返回一帧，不把一页拆成多帧。
- 本稿全部业务请求必须登录。操作身份来自当前连接，不接收客户端自行声明的卖家或买家身份。
- user_id、item_id、offer_id、trade_id 均为非零 uint32；对象 ID 各自独立编号，在业务数据存续期间单调增加、不复用、不回绕。请求中的 0 仅在明确标注为筛选通配符或起始游标时有效。
- 实施容量：最多 1024 件商品、8192 条报价、1024 笔交易，包含已完成/失效记录；对象满额或对应 ID 耗尽返回 2006，不覆盖旧记录。第三阶段须保存编号进度。
- 所有标为 reserved 的线字段必须为 0；解码拒绝非零值、非法枚举、错误精确长度和多余尾字节。

与旧计划书的差异在此明确收敛：删除 category；列表改用 ID 游标且每页最多 10 条；CONFIRM_TRADE 不传 role，服务器按身份判断；0x02、0x03、0x04、0x12、0x30 暂不作为第二阶段 TCP 消息支持。

## 2. 文本与金额

| 字段 | 线上空间 | 有效内容 | 规则 |
|---|---:|---|---|
| title | 64 字节 | 1～63 字节 UTF-8 | 必填，不能全部由 U+0020 空格或 U+3000 全角空格构成 |
| description | 256 字节 | 0～255 字节 UTF-8 | 可空；空值为 256 个零字节 |
| price_cents | 4 字节 | uint32，1～9,999,999 | 澳门币分，即 MOP 0.01～99,999.99；标价与报价同范围 |

两种文本都必须有终止 0，首个 0 后全补 0；长度按 UTF-8 字节计，不按汉字个数计。正文必须是有效 UTF-8，不允许过长编码、代理区码点、超出 U+10FFFF 的码点，以及 U+0000～U+001F、U+007F～U+009F 控制字符。因此描述是单行文本，不含换行或制表符。保持输入原文，不静默裁剪、截断或做 Unicode 归一化。

客户端金额输入使用十进制文本：`200` 对应 20000 分，`200.5` 和 `200.50` 均对应 20050 分。允许前导零；不接受正负号、空格、指数、逗号或超过两位小数。使用整数解析、检查溢出，不能先用浮点运算再舍入。客户端显示固定两位小数；线上始终发送整数分。

## 3. 状态与统一记录布局

| 对象 | 编码 | 含义 |
|---|---:|---|
| Item | 1 AVAILABLE | 可报价、可接受报价 |
| Item | 2 RESERVED | 已绑定唯一交易，等待双方确认 |
| Item | 3 COMPLETED | 双方已确认 |
| Offer | 1 PENDING | 等待卖家处理 |
| Offer | 2 ACCEPTED | 已生成交易，trade_id 非零 |
| Offer | 3 REJECTED | 卖家已拒绝，trade_id=0 |
| Offer | 4 INVALIDATED | 同商品另一报价被接受，trade_id=0 |
| Trade | 2 RESERVED | 至少一方尚未确认 |
| Trade | 3 COMPLETED | 双方确认位均为 1 |

### Item：336 字节

| 偏移 | 字段 | 类型/长度 |
|---:|---|---|
| 0 | item_id | uint32 |
| 4 | seller_id | uint32 |
| 8 | price_cents | uint32，商品标价 |
| 12 | state | uint8，1/2/3 |
| 13 | reserved | 3 个零字节 |
| 16 | title | 64 字节 |
| 80 | description | 256 字节 |

### Offer：24 字节

| 偏移 | 字段 | 类型/长度 |
|---:|---|---|
| 0 | offer_id | uint32 |
| 4 | item_id | uint32 |
| 8 | buyer_id | uint32 |
| 12 | price_cents | uint32，报价金额 |
| 16 | trade_id | uint32；仅 ACCEPTED 时非零 |
| 20 | state | uint8，1/2/3/4 |
| 21 | reserved | 3 个零字节 |

### Trade：28 字节

| 偏移 | 字段 | 类型/长度 |
|---:|---|---|
| 0 | trade_id | uint32 |
| 4 | item_id | uint32 |
| 8 | offer_id | uint32 |
| 12 | seller_id | uint32 |
| 16 | buyer_id | uint32，不等于 seller_id |
| 20 | price_cents | uint32，接受时的报价金额，不是商品标价 |
| 24 | state | uint8，2/3 |
| 25 | seller_confirmed | uint8，0/1 |
| 26 | buyer_confirmed | uint8，0/1 |
| 27 | reserved | 1 个零字节 |

PENDING/REJECTED/INVALIDATED 报价的 trade_id 必须为 0；ACCEPTED 报价必须指向其唯一交易，即使交易已完成也保持 ACCEPTED。Trade 为 COMPLETED 当且仅当两个确认位都为 1，否则为 RESERVED。服务器同时维护：关联对象存在、商品卖家和报价买家与交易一致、同商品最多一笔交易、已预留/完成商品不再存在 PENDING 报价。客户端解码检查单条记录字段，服务器负责跨记录一致性。

## 4. 消息目录

| 编号 | 名称 | 请求负载 | 成功负载 | 实现顺序 |
|---|---|---:|---:|---|
| 0x10 | POST_ITEM | 324 | Item，336 | 2.1 |
| 0x11 | LIST_ITEMS | 8 | 8 + count × 336 | 2.1 |
| 0x20 | MAKE_OFFER | 8 | Offer，24 | 2.2 |
| 0x21 | ACCEPT_OFFER | 4 | Trade，28 | 2.2 |
| 0x22 | REJECT_OFFER | 4 | Offer，24 | 2.2 |
| 0x23 | CONFIRM_TRADE | 4 | Trade，28 | 2.3 |
| 0x24 | LIST_OFFERS | 12 | 8 + count × 24 | 2.2 |
| 0x25 | LIST_TRADES | 12 | 8 + count × 28 | 2.3 |

0x10/11/20/21/22/23 沿用原计划编号；0x24/25 为补齐的查询接口。LOGIN=0x01、ERROR_RESPONSE=0x7F 保持不变。未实现的类型仍按现有行为返回 1001，不能以空成功响应代替。

### POST_ITEM

请求偏移 0：title[64]；64：description[256]；320：price_cents(uint32)。成功返回完整 Item：seller_id 取登录用户，state=AVAILABLE。标题可以与已有商品相同；不同的新请求可发布同样内容的另一件商品。

格式/金额不合法返回 1001，未登录返回 1002，容量或 ID 耗尽返回 2006。失败不创建商品。

### LIST_ITEMS

| 请求偏移 | 字段 | 类型与规则 |
|---:|---|---|
| 0 | after_id | uint32，0 表示首页 |
| 4 | limit | uint16，1～10；客户端默认发送 10 |
| 6 | state_filter | uint8，0 全部，1/2/3 对应商品状态 |
| 7 | reserved | uint8，0 |

所有登录用户可查看全部商品，包括预留和完成的商品；不含分类筛选。不存在商品或没有匹配项时返回空页。游标和分页语义见第 5 节。

### MAKE_OFFER

请求偏移 0：item_id(uint32)；4：price_cents(uint32)。成功创建 Offer，buyer_id 取当前用户，state=PENDING、trade_id=0。

同一买家对同一商品最多一条 PENDING 报价；新 request_id 再次报价返回 2005，即使金额相同。报价被拒绝后，只要商品仍 AVAILABLE，可用新请求再次报价。不能报价自己的商品（2004）；报价可低于、等于或高于标价，不自动成交。

业务检查顺序：商品存在（否则 2001）→ 非本人商品（2004）→ AVAILABLE（2003）→ 无该买家的 PENDING 报价（2005）→ 容量/ID 可用（2006）。金额等结构错误在此之前返回 1001。

### ACCEPT_OFFER

请求仅含 offer_id(uint32)。仅该商品卖家可以接受，成功返回完整 Trade。

按顺序检查：报价存在（2001）→ 操作者为卖家（2004）→ 若报价已 ACCEPTED，返回对应交易的当前记录，不新建、不改变状态 → 商品 AVAILABLE（否则 2003）→ 报价 PENDING（否则 2002）→ 交易容量/ID 可用（2006）。

首次成功须作为一个完整操作：商品转 RESERVED；所选报价转 ACCEPTED 并绑定新 trade_id；创建双方确认位为 0 的 RESERVED 交易；其余 PENDING 报价全部转 INVALIDATED；已 REJECTED 报价保持原状。任何失败都不能留下部分变更。

接受同一报价的新编号请求也能返回已有交易；接受同商品的其他报价不会生成第二笔交易。成交后再次接受原已接受报价，返回该笔 COMPLETED 交易。

### REJECT_OFFER

请求仅含 offer_id(uint32)。报价不存在返回 2001，非商品卖家返回 2004。已 REJECTED 时返回同一 Offer，不再变更；ACCEPTED 或 INVALIDATED 返回 2002；PENDING 时商品必须 AVAILABLE（否则 2003），成功只将该报价改为 REJECTED，其他报价及商品保持不变。

### CONFIRM_TRADE

请求仅含 trade_id(uint32)，不含角色字段。交易不存在返回 2001；操作者既非卖家又非买家返回 2004。服务器根据当前用户设置对应确认位；已确认过仍返回当前 Trade，不重复改变状态。

仅一方确认时商品和交易仍 RESERVED；两位都为 1 时二者一起转 COMPLETED。已经完成的交易再次确认仍成功，返回原交易的当前记录。确认不会新建交易。后续 UDP 成交事件只能在状态首次转为 COMPLETED 时产生。

### LIST_OFFERS

| 请求偏移 | 字段 | 类型与规则 |
|---:|---|---|
| 0 | item_id | uint32，0 不限定商品 |
| 4 | scope | uint8，0 收到的报价，1 我发出的报价 |
| 5 | state_filter | uint8，0 全部，1～4 对应报价状态 |
| 6 | limit | uint16，1～10，默认 10 |
| 8 | after_id | uint32，报价 ID 游标，0 首页 |

scope=0 只返回当前用户所售商品收到的报价；若指定非本人商品，返回 2004。scope=1 只返回当前用户发出的报价，不展示其他买家的报价。非零 item_id 不存在返回 2001；合法筛选无匹配项返回空页。记录按 offer_id 升序。

### LIST_TRADES

| 请求偏移 | 字段 | 类型与规则 |
|---:|---|---|
| 0 | item_id | uint32，0 不限定商品 |
| 4 | role_filter | uint8，0 我的全部交易，1 我是卖家，2 我是买家 |
| 5 | state_filter | uint8，0 全部，2 RESERVED，3 COMPLETED |
| 6 | limit | uint16，1～10，默认 10 |
| 8 | after_id | uint32，交易 ID 游标，0 首页 |

无论筛选条件如何，只返回当前用户参与的交易。非零 item_id 不存在返回 2001；商品存在但无本人的匹配交易返回空页，不泄露他人交易。按 trade_id 升序。重登后用此接口逐页找回交易编号和确认位，不需要恢复旧 session_id。

## 5. 三种列表的共同响应

| 响应偏移 | 字段 | 类型与规则 |
|---:|---|---|
| 0 | next_after_id | uint32，有后续匹配项时为本页最后一条记录的 ID，否则为 0 |
| 4 | count | uint16，0～请求 limit |
| 6 | reserved | uint16，0 |
| 8 | records | 连续 count 条对应记录，无额外填充 |

先按权限和筛选条件选出 ID > after_id 的记录，再按 ID 升序取 limit 条。多检查一条匹配记录判断是否有下一页。after_id 不必真实存在，可以大于全部 ID，此时返回 count=0、next_after_id=0；limit=0 或 >10 返回 1001。返回记录 ID 必须严格递增且大于本次 after_id。

最后一页即使恰好 limit 条也返回 next_after_id=0；空页固定为 8 个零字节。next_after_id 非零时，count 必须等于请求 limit，且游标等于末条 ID。下一页使用该游标及相同筛选条件；改变筛选条件从 after_id=0 开始。

每个请求读取处理时的当前状态，不提供跨页快照。新发布的较大 ID 可能出现在后续页；因状态变化而进入筛选范围的旧 ID 需从首页刷新才能看到。用旧 request_id 重发会得到缓存的旧页面；主动刷新必须用新编号。

容量证明：商品页最大负载 `8 + 10 × 336 = 3368` 字节，整帧 3384；报价页最大负载 248，交易页 288；均不超过 4096。不要把旧计划的 limit=20 直接用于完整商品记录。

## 6. 错误、权限与重放顺序

继续使用统一 ERROR_RESPONSE 的 `uint16 status_code + uint8 original_type + uint8 message_length + ASCII message`。错误文案不参与判断，客户端可按错误码显示中文。

| 错误码 | 名称 | 本阶段含义 |
|---:|---|---|
| 1001 | INVALID_MESSAGE | 长度、文本、补零、枚举、金额、limit 或请求方向不合法；未知类型 |
| 1002 | UNAUTHORIZED | 格式正确的受保护业务请求来自未登录连接 |
| 2001 | NOT_FOUND | 操作的商品、报价或交易不存在 |
| 2002 | INVALID_STATE | 报价当前状态不允许接受/拒绝等操作，按各接口顺序判定 |
| 2003 | ITEM_NOT_AVAILABLE | 商品不处于 AVAILABLE，不能新报价或接受另一报价 |
| 2004 | FORBIDDEN | 自己给自己报价、非卖家处理报价、非交易参与者确认或越权查询 |
| 2005 | CONFLICT | 同一买家、商品已存在 PENDING 报价 |
| 2006 | RESOURCE_LIMIT | 商品/报价/交易容量已满或对象编号耗尽 |
| 9999 | INTERNAL_ERROR | 内部操作失败；第三阶段也用于保存失败，不能报告成功 |

2001～2004 保留原计划含义；2005 具体化为待处理报价冲突，不接收客户端“版本号”；2006 新增。1003～1007、9001/9002 的原有含义保持不变。表中业务错误保留连接，且不改变业务状态。

处理顺序：公共头安全检查 → 收齐有界帧 → 最近 32 条请求缓存/冲突/过期检查 → 方向、消息类型和负载结构检查 → 当前连接已登录检查 → 对象是否存在 → 权限 → 接口规定的状态、冲突和容量检查 → 准备完整变更及成功响应 → 一次性提交 → 缓存并排队响应。

缓存命中时返回原始完整响应，包括此前查询的旧状态，不重新执行或重新判断权限；缓存与身份都绑定当前连接，断线释放。新编号的成功和非关闭型错误均缓存。1006 关闭、1007 不执行的规则不变。

同编号重放与业务重复操作分开处理：POST_ITEM/MAKE_OFFER 的原编号重放不会新增对象；POST_ITEM 新编号可新建同内容商品；MAKE_OFFER 新编号受 PENDING 唯一性约束；ACCEPT/REJECT/CONFIRM 对已成功完成的同一操作按上述规则返回当前记录。连接丢失后先查询，不自动重放写请求，也不承诺跨连接或跨重启的请求去重。

业务提交前应确保响应缓冲/发送队列空间以及本次对象存储资源可用。第二阶段的提交点是完整内存变更；第三阶段改为完整快照成功替换后再响应和发事件。提交后发送失败不撤销已提交业务，客户端重登查询结果。内部关联损坏属于 9999，不应伪装成用户对象不存在。

## 7. C 接口与接入交接

本节公共 API 已随开工包 S2-B1-20261115 实现；客户端封装调用示例见 [API 指南](stage2-client-api.md)。按缩减 A 文件范围后的安排，B 统一提供全部共享头、Item/Offer/Trade 公共记录、状态与容量常量、业务 codec、错误码及客户端统一收发入口，并保留既有会话类型。A 只修改 `src/client/client.c` 的输入与展示，另写 `docs/handoffs/stage2-a-delivery.md`。B 同时负责服务器、测试框架、构建和最终合并。`market.h` 只依赖标准整数类型，`protocol.h` 可包含它，避免循环包含；禁止两端另写一套私有协议。

B 在 A 开工前提供可编译的 `include/client_market.h` 与 `src/client/market_api.c`，封装请求编号、编解码、超时收发和响应关联检查，附调用说明。A 直接调用这些入口，不承担底层协议实现；公共声明和精确 API 在开工包中一次固定。这些文件及 `scripts/test_stage2_client.sh` 已包含在开工包，测试记录见 [开工包检查](results/stage2-starter-checks.md)。

主机记录类型为 `mcm_item`、`mcm_offer`、`mcm_trade`，字段名与第 3 节一致，不包含线上 reserved；文本数组仍为 64/256 字节。请求类型对应第 4 节字段，同样不包含 reserved。页类型包含 `uint32_t next_after_id`、`uint16_t count` 及对应记录的 `records[10]`，不要求调用者分配动态内存。

公共命名统一为：消息 `MCM_MSG_<消息名>`，错误 `MCM_STATUS_<错误名>`，状态 `MCM_ITEM_<状态名>` / `MCM_OFFER_<状态名>` / `MCM_TRADE_<状态名>`。`market.h` 定义 `MCM_ITEM_TITLE_SIZE=64`、`MCM_ITEM_DESCRIPTION_SIZE=256`、`MCM_PRICE_MIN_CENTS=1`、`MCM_PRICE_MAX_CENTS=9999999`、`MCM_MAX_ITEMS=1024`、`MCM_MAX_OFFERS=8192`、`MCM_MAX_TRADES=1024`。`protocol.h` 定义 `MCM_ITEM_WIRE_SIZE=336`、`MCM_OFFER_WIRE_SIZE=24`、`MCM_TRADE_WIRE_SIZE=28`、`MCM_PAGE_PREFIX_SIZE=8`、`MCM_PAGE_LIMIT=10`；各固定请求长度用 `MCM_<API后缀大写>_SIZE` 命名。不要用 sizeof(主机类型) 替代这些常量。

| API 后缀 | 主机类型 | 线上长度 |
|---|---|---:|
| post_item_request | mcm_post_item_request | 324 |
| list_items_request | mcm_list_items_request | 8 |
| make_offer_request | mcm_make_offer_request | 8 |
| offer_id_request | mcm_offer_id_request（仅 offer_id，接受和拒绝共用） | 4 |
| trade_id_request | mcm_trade_id_request（仅 trade_id，确认使用） | 4 |
| list_offers_request | mcm_list_offers_request | 12 |
| list_trades_request | mcm_list_trades_request | 12 |
| item / offer / trade | mcm_item / mcm_offer / mcm_trade | 336 / 24 / 28 |
| item_page / offer_page / trade_page | mcm_item_page / mcm_offer_page / mcm_trade_page | 8 + count × 记录长度 |

每行提供 `mcm_encode_<后缀>` 与 `mcm_decode_<后缀>`，成功响应复用记录/页编码器。固定长度函数签名沿用既有 `(const T *value, uint8_t *wire, size_t capacity)` 和 `(const uint8_t *wire, size_t wire_size, T *out)`；页编码器额外接收必填 `size_t *out_size`。返回值为 `mcm_codec_result`。指针不允许为 NULL 或互相重叠；失败不修改任何输出；解码精确长度、不分配内存。页 codec 检查记录有效性、count≤10、排序及游标；与请求 limit/after_id/筛选条件的关系由 B 提供的客户端调用入口额外核对。

接入检查清单（第 1～3 项已实现并测试通过，第 4～5 项等待 A 的交互客户端交付后验收）：

1. 扩展公共消息、状态、尺寸常量及业务 codec；错误 codec 的 `mcm__status_is_known` 必须加入 2001～2006，否则现有解码器会拒绝业务错误。
2. 服务器 `SERVER_RESPONSE_SIZE`、响应临时数组、每条请求缓存的 response 和发送队列剩余空间检查已统一支持 `MCM_MAX_FRAME_SIZE`（4112）；保留非阻塞排队与背压，select 回调不调用等待式 send_all。最大商品页及缓存重放已通过测试。
3. 分发器按类型选择 codec/handler/成功响应类型；保留登录检查顺序，业务身份取连接会话；新业务复用现有缓存与编号规则。
4. 客户端新增 `post`（分别提示标题、描述、价格）、`items [after_id] [limit] [state_filter]`；后续新增 `offer <item_id> <price>`、`offers <received|sent> [item_id] [after_id] [limit] [state_filter]`、`accept <offer_id>`、`reject <offer_id>`、`trades [all|seller|buyer] [item_id] [after_id] [limit] [state_filter]`、`confirm <trade_id>`。省略项分别取 0、10 或全状态；`offers` 的 scope 必填，`trades` 默认 all。响应显示 ID、状态、金额及下一页游标；命令实现前不能标记已完成。
5. 第一阶段 `status` 继续显示连接会话，不用它代替交易查询。用户使用新 request_id 刷新列表；写请求超时或断线时提示结果需要重登查询。

## 8. 开发顺序与一次交付

B 先一次发齐可运行的开工包，包括共享头、业务 codec、统一客户端调用入口、构建、测试服务/场景说明和检查脚本。A 只完成 `src/client/client.c` 及 `docs/handoffs/stage2-a-delivery.md`，运行 B 的检查后正式交付一次。B 统一接入真实服务器、运行联调、处理剩余问题和维护后续版本。第一阶段提交 c2b82b0 是历史基线，A 从 B 新开工包的实际版本开始。

| 顺序 | A 完成 | B 完成 | 必须验证 |
|---|---|---|---|
| 开工准备 | 阅读 B 的调用说明 | 共享头、所有 codec、client_market.h/market_api.c、模拟服务、脚本和构建，提供可编译开工包 | 登录兼容、公共 API 可调用、检查入口可运行 |
| 2.1 发布与列表 | post/items 输入、调用与展示 | 商品模型、存储、handler、响应缓存扩容及测试 | 中文、空描述、长度边界、空页、10/11 件跨页、未登录 |
| 2.2 报价与处理 | offer/offers/accept/reject 输入与展示 | 权限、报价唯一性、拒绝、原子预留、失效处理及测试 | 两买家报价、拒绝与接受、其他报价失效、无第二笔交易 |
| 2.3 查询与确认 | trades/confirm 及重登查询交互 | 本人交易查询、确认位、成交转换、完整自动化与真实联调 | 单确认仍预留、双确认完成、越权拒绝、断线查询同一交易 |

2.1～2.3 为内部开发顺序，不另设三轮交接。A 只运行 B 提供的检查并记录结果，不维护共享头、协议、模拟服务或测试脚本。B 完成协议及客户端自动化测试、真实三客户端联调和后续回归；模拟结果不能写成真实联调通过。商品页 3384 字节应完整通过收发队列及缓存重放。

边界验收还包括 UTF-8 上限与截断、非零补零/保留字段、非法 ID/状态、limit=0/11、尾页游标、容量耗尽和失败无部分变更，均由 B 的测试覆盖。具体分工和 A 的 8 步指南见 `docs/handoffs/` 中的两份 Word 文档。第二阶段验收不代替后续持久化、UDP 和 20 客户端交易并发测试。
