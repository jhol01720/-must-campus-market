# 第四阶段 S4-B1 接口与断言合同

开工包 `S4-B1-20261120`；公共 Python API `S4-B1`。仅 Python 3 标准库，不用 pip。A 仅修改约定测试脚本及说明、日志。业务协议以 [S2 v1](stage2-protocol.md) 为准。

## 账号和二进制

以下账号适用于当前增强副本。复验已归档的 S4-B1 开工包时，使用包内同名文档所列凭据。

- `build/tests/server-stage4`：相同正式服务器源码，仅以 `MCM_TEST_STAGE4_ACCOUNTS` 编译扩展模拟账号。
- `build/tests/server-stage4-sanitize`：相同 21 账号配置及 ASan/UBSan。
- `bin/mcm-server`：三个默认账号；拒绝扩展账号，B 自检验证隔离。
- `user1` 的 user_id=1；`user2`～`user21` 的 user_id=2～21。全部为公开测试密码 `test123`，不涉及真实身份。会话编号不固定，禁止写死。
- `Server` 自动创建独立临时快照。21 账号快照只能交给同配置测试构建；默认程序会拒绝其中未知用户，不能当作损坏后删除。Demo 使用另一个空目录。
- 原服务器监听地址仍为 `0.0.0.0`；测试连接和 UDP 目标使用 `127.0.0.1`，不向外部主机发送业务请求。

## 运行约定

测试脚本入口为 `python3 tests/test_stage4_concurrency.py TEST_SERVER`，接收第一个参数作为二进制路径，支持普通与 sanitizer 路径。全部测试通过退出 0；任何失败、未实现或异常退出非零。不允许 skip、吞异常、零用例通过。

`make test-stage4-concurrency` 和 `make test-stage4-concurrency-sanitize` 经外层运行器执行，整套限时 90 秒；超时会终止该测试进程组。每个业务响应期限 3 秒、服务启动 5 秒、进程退出 5 秒；不要用睡眠错开竞争请求。只允许在断线重登等待旧会话清理时进行有界重试。

## 公共工具 `tests/stage4_support.py`

| API | 行为 |
|---|---|
| `Server(binary, directory=None, udp_port=None)` | 上下文管理器；默认临时目录、随机 TCP 端口、关闭 UDP；退出检查服务状态并关闭全部 socket/进程。指定目录可跨实例恢复，日志保留在该目录 |
| `server.peer(name=None)` | 建立连接；给出 name 时真实登录，失败抛异常；自动登记清理 |
| `server.relogin(name)` | 关闭旧 Peer 后建立新连接并登录；只对旧会话尚未清理的 1003 在 1 秒内有界重试，其他错误立即失败 |
| `peer.login(name, status=0)` | 成功填充 `user_id/session_id`；status 为期望错误码时检查该错误 |
| `peer.post(title='并发测试商品', price=8800, description='九成新')` | 返回 Item；金额为整数分 |
| `peer.offer(item_id, price=8000, status=0)` | 返回 Offer；期望失败时返回 None |
| `peer.accept(offer_id, status=0)` / `reject(...)` | 返回 Trade / Offer；期望失败时返回 None |
| `peer.confirm(trade_id, status=0)` | 返回 Trade；期望失败时返回 None |
| `peer.records(kind, item=0, role=0, state=0, limit=10)` | 自动取完所有页；kind 为 `items/offers/trades`；返回有序记录列表 |
| `peer.call(kind, payload, status=0, request_id=None)` | 低层调用，返回响应 body；校验帧、响应编号和错误。缺省编号单调递增；显式编号只用于准确重复请求 |
| `peer.close()` | 关闭单个连接；可与服务退出时的清理重复调用 |
| `run_together(jobs)` | 每个 callable 一个线程，barrier 同步释放；按 jobs 原顺序返回结果，任一异常传给主线程 |

常量：`SELLER`、`BUYERS`（长度 20 的账号元组）、`AVAILABLE/RESERVED/COMPLETED=1/2/3`、`PENDING/ACCEPTED/REJECTED/INVALIDATED=1/2/3/4`。

记录是不可变 namedtuple，可按属性访问及比较：

```text
Item: item_id seller_id price_cents state title description
Offer: offer_id item_id buyer_id price_cents trade_id state
Trade: trade_id item_id offer_id seller_id buyer_id price_cents state seller_confirmed buyer_confirmed
```

报价查询 role：0 收到、1 发出；交易查询 role：0 自己参与的全部、1 卖方、2 买方。每页最多 10 条，公共工具已循环翻页；只查第一页不能断言“总共 20 报价”。商品查询不使用 item/role 参数。

示例仅验证依赖，不是并发测试实现：

```python
from stage4_support import Server, SELLER, BUYERS
with Server(server_binary) as server:
    seller = server.peer(SELLER)
    buyer = server.peer(BUYERS[0])
    item = seller.post()
    offer = buyer.offer(item.item_id)
    trade = seller.accept(offer.offer_id)
    assert trade.buyer_id == buyer.user_id
```

每个 Peer 同时只能由一个线程使用。先登录全部参与者，再把不同 Peer 的操作放入 jobs；循环中捕获变量必须绑定，如 `lambda peer=peer: ...`。不能对同一卖家连接开多个并发读写线程，也不能用多个同名卖家绕过重复登录规则。

## A 的四组用例

| 编号 | 触发方法 | 必须检查 |
|---|---|---|
| C01 多买家报价 | 1 卖家＋20 买家登录；发布一件商品；20 买家经 barrier 同时报价，先不接受 | 20 次成功；20 个不同报价编号；每名买家恰有一条自己的 PENDING；卖家查全 20 条，商品仍 AVAILABLE，无交易 |
| C02 接受冲突及重复 | 在多人报价基础上，唯一卖家连接连续尝试接受候选报价；重复接受已选报价 | 首次生成唯一 trade_id；已选报价 ACCEPTED，其余 19 条 INVALIDATED；接受其他报价返回 2003；重复接受原报价返回同一交易，交易总数仍 1，商品 RESERVED。再用相同 request_id/body 重放原成功请求，响应相同且无新增交易 |
| C03 同时及重复确认 | 卖家和被接受买家两个不同 Peer 经 barrier 发起确认，之后各再确认 | 两次原确认可能分别看到 RESERVED/COMPLETED，不能假设哪方先到；最终双方查询为同一 COMPLETED 交易，两确认位均 1；重复确认不增交易、不改编号；第三方确认返回 2004 |
| C04 断线及商品隔离 | 20 买家分两组，向两件商品并发报价；卖家分别接受一个；选定买家断线重登查询，再完成确认 | 两件商品有各自唯一交易；报价与 item、buyer、price 对应正确；处理一件商品不改变另一件的报价/状态；重登后的编号、确认位一致，其他买家看不到不属于自己的交易 |

C04 重登使用 `old_peer.close()`、`server.relogin(name)`。公共工具已处理旧会话清理的短暂等待；不得忽略永久重复登录。意外业务状态抛出 `StatusMismatch`（AssertionError 子类），带 `kind/expected/actual` 属性，供失败诊断使用。

每组使用新 `Server`，不依赖其他组的 ID 或运行顺序。C02 可以复用脚本内“并发创建报价”的准备函数。C03 只需两个交易参与方同时确认，但 C01/C02/C04 必须有完整的 20 买家真实业务参与。

## 失败和证据

每组输出参与客户端数量、动作、预期/实际状态和 PASS/FAIL；按实际结果退出。合法竞争拒绝是预期业务结果，不能统计成服务器故障。不得输出登录密码或完整登录帧。

A 不负责重新实现 UDP 编解码、故障注入、快照格式、正式 Demo 或 Linux 环境。用例出错时保留失败日志与复现步骤；B 负责后续修复和两平台复测。UDP 是尽力通知，N-05 的交易真值由 TCP 查询验证，不能根据通知数量判断成交次数。
