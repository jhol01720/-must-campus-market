# A 同学第二阶段交付说明

## 1. 版本与交付物

| 项 | 内容 |
|---|---|
| 开工包版本 | `S2-B1-20261115`（`PACKAGE_VERSION.txt` / `PACKAGE_MANIFEST.json`） |
| 交付日期 | 2026-11-17 |
| 交付方式 | 无 `.git` 快照，按原相对路径交付，不使用 Git 分支/提交号 |
| 本次交付文件 | `src/client/client.c`、`docs/handoffs/stage2-a-delivery.md` |
| `client.c` SHA-256 | `eff66147bce9bdaa78213fbdfe7c842a10220fd791c972acfc779156b734ea21`（655 行） |

未修改共享头、公共库、服务端、Makefile、测试脚本或协议文档。开工包内的 B 文件均按 `PACKAGE_MANIFEST.json` 的 SHA-256 原样还原；同名文件按哈希反查到正确路径（`README.md` → `src/server/README.md`，`vectors.json` → `tests/fixtures/stage2/vectors.json`）。

**运行环境**：Linux 6.6.69 x86_64，GCC/Ubuntu `cc` 11.4.0（C11、`-Wall -Wextra -Werror -pedantic`），GNU Make 4.3，Python 3.10.12，POSIX 终端。指南注明已实测 macOS arm64、Linux/WSL 尚未实测；本次在 Linux 容器实测通过。

## 2. 开工包校验

`python3 scripts/verify_starter.py` → **退出码 1**。报错仅为 14 个文件 `missing or invalid path`，**没有任何 `changed`**：即已收到的 53 个文件全部与清单哈希一致，无解压遗漏或改写。缺失清单见第 6 节遗留问题 ③。

`Makefile` 与 `tests/fixtures/login/vectors.json` 在对话中以文本形式提供，写入后哈希与清单完全一致（`Makefile` 8623 字节、`login/vectors.json` 4448 字节），已计入上述 53 个通过项，未对任何 B 文件做内容改动。此校验按指南在**修改前**执行；交付后再跑 `verify_starter.py` 会因 `src/client/client.c` 被 A 正常修改而报一条 `changed`，属预期，不代表开工包异常。

## 3. `client.c` 改动内容

**保留的第一阶段功能**：`read_line`（含超长行/NUL/CRLF 处理、断线检测、密码 `ECHO` 关闭与终端恢复）、`number`、`login_exchange`、`SIGINT/SIGTERM` 处理、`status` / `help` / `quit` / `login` 及 `LOGIN_OK`、`LOGIN_ERROR`、`STATUS`、`INPUT_ERROR`、`BYE` 原有输出格式。

**新增部分**：

- `#include "client_market.h"`；在 `reader` / `session` / `next_id` 初始化后、命令循环前调用一次 `mcm_client_init`，借用原 fd、reader、请求号计数和会话，不新建连接或收发逻辑，业务调用后不手动递增 `next_id`。
- 命令缓冲 `32` → `512`；新增 `split_fields`（`strtok_r` 按空格/制表符拆分，最多 8 段，超量报错）。
- 新增 `parse_u32`（纯十进制、可设上限与是否允许 0，拒绝符号/空格/指数/溢出）与 `parse_price`（整数分解析：`200`/`200.5`/`200.50` → `20000`/`20050`/`20050`；至少一位整数，小数点后 1～2 位；范围 1～9,999,999 分即 0.01～99,999.99；拒绝 0、负数、指数、逗号、超过两位小数）。
- 新增 `item_state_name` / `offer_state_name` / `trade_state_name` 与 `print_item` / `print_offer` / `print_trade`。金额一律用整数商和余数输出 `price=200.50`，不使用浮点；状态显示枚举名；确认位输出 0/1。
- 新增 `handle_result` 统一处理 6 类返回：`OK` 展示；`INVALID_INPUT` 打印 `INPUT_ERROR` 并继续；`REMOTE_ERROR` 打印 `BUSINESS_ERROR code=… message=…`，`usable=1` 继续、`usable=0` 结束循环；`IO_ERROR` / `PROTOCOL_ERROR` / `CLOSED` / `ID_EXHAUSTED` 打印 `ERROR` 并提示重启客户端重登后查询写操作结果，非零退出。
- 新增 8 个命令处理函数 `cmd_post/items/offer/offers/accept/reject/trades/confirm`，全部只调用 B 的 `mcm_client_*`，请求结构体先清零再填字段，零填充由编码器严格校验。
- `help()` 与 `--help` 均列出 8 个命令及其参数格式；`post` 的三个提示独立输入，标题必填、描述可直接回车、超长不静默截断；标题/描述缓冲按 64/256 字节设置，天然满足 63/255 UTF-8 字节上限。

## 4. 八个命令用法与输出

先启动模拟服务，再另开终端运行客户端：

```sh
python3 scripts/stage2_mock_server.py --port 24022 --seed-demo
./bin/mcm-client 127.0.0.1 24022
```

账号 `demo_seller` / `demo_buyer1` / `demo_buyer2`，密码均为 `demo123`。`--seed-demo` 预置 11 件商品和商品 1 的两条待处理报价；不带该参数从空数据开始。`items` 等命令的省略参数默认 `after_id=0, limit=10, state_filter=0`；`offers` 的 `received|sent` 必填；`trades` 默认 `all`。下一页沿用返回的 `next_after_id`，0 表示结束；改变筛选条件从 0 开始。

| 命令 | 输入 | 成功首行 | 随后打印的完整记录字段 |
|---|---|---|---|
| `post` | 依次提示 title（必填）、description（可空）、price | `POST_OK item_id=<id>` | `item_id seller_id title description price state` |
| `items [after_id] [limit] [state_filter]` | 状态 0 全部 / 1 AVAILABLE / 2 RESERVED / 3 COMPLETED；limit 1～10 | `ITEMS_OK count=<n> next_after_id=<id>` | 同上，每条一行 |
| `offer <item_id> <price>` | 商品编号 + 金额 | `OFFER_OK offer_id=<id>` | `offer_id item_id buyer_id price state trade_id` |
| `offers <received\|sent> [item_id] [after_id] [limit] [state_filter]` | received=0 / sent=1；状态 0～4 | `OFFERS_OK count=<n> next_after_id=<id>` | 同上，每条一行 |
| `accept <offer_id>` | 只传报价编号 | `ACCEPT_OK trade_id=<id>` | 交易完整记录 |
| `reject <offer_id>` | 只传报价编号 | `REJECT_OK offer_id=<id>` | 报价完整记录 |
| `trades [all\|seller\|buyer] [item_id] [after_id] [limit] [state_filter]` | all=0 / seller=1 / buyer=2；状态 0/2/3 | `TRADES_OK count=<n> next_after_id=<id>` | 交易完整记录 |
| `confirm <trade_id>` | 只传交易编号 | `CONFIRM_OK trade_id=<id>` | 交易完整记录 |

交易记录字段：`trade_id item_id offer_id seller_id buyer_id price state seller_confirmed buyer_confirmed`；报价状态 `PENDING/ACCEPTED/REJECTED/INVALIDATED`，交易状态 `RESERVED/COMPLETED`。

**其余结果标记**（`docs/stage2-client-api.md` 第 5 节）：业务错误 `BUSINESS_ERROR code=<数字> message=<英文说明>`（如 1002 需要登录、2003 商品不可用、2004 无权限、2005 已有待处理报价）；本地输入错误 `INPUT_ERROR <中文说明>` 且不发出请求；连接/协议错误 `ERROR <原因与处理提示>` 到 stderr 并非零退出。空页额外打印 `(no items/offers/trades on this page)`；有下一页时打印可直接复制的 `next page:` 提示行。重复接受已接受报价、重复确认均直接展示接口返回的当前交易，不在客户端新建交易或改状态。

## 5. 检查结果

完整 stdout/stderr 保存在本次运行环境的 `/data/workspace/checks/*.log`（不属于两个交付文件）；下面给出命令、退出码与关键输出摘录，全部命令均在还原后的项目根目录执行。

### 5.1 构建与开工校验

| 命令 | 退出码 | 结果 |
|---|---|---|
| `make client` | 0 | `-std=c11 -Wall -Wextra -Werror -pedantic` 严格编译通过，产出 `bin/mcm-client` |
| `python3 scripts/verify_starter.py` | 1 | 53 个已收文件哈希全一致；仅 14 个文件缺失，详见第 6 节 |
| `./bin/mcm-client --help` | 0 | 输出含 post/items/offer/offers/accept/reject/trades/confirm 8 个命令 |

### 5.2 指南第 7 步的 6 项检查

| # | 命令 | 退出码 | 结果 |
|---|---|---|---|
| 1 | `make test-stage1` | **2** | 失败，见 5.3 |
| 2 | `make test-sanitize` | **2** | 失败，同一断言（ASan/UBSan 版），见 5.3 |
| 3 | `sh scripts/test_stage2_client.sh` | 0 | 通过：`market codec vectors and boundaries: 223/223 passed`、`API flow passed: 8 operations, 3 C peers...`、`client API/mock checks: 61/61 passed`、模拟服务 6/6 |
| 4 | `sh scripts/test_stage2_client.sh --sanitize` | 0 | 通过：ASan/UBSan 编译的 codec/probe/client 全部通过，同上 223/223、61/61、6/6 |
| 5 | `sh scripts/test_stage2_client.sh --require-cli` | 0 | 通过：`A stage-2 CLI acceptance passed: 8 commands, 3 accounts, pagination, states, errors and reconnect` |
| 6 | `sh scripts/test_stage2_client.sh --sanitize --require-cli` | 0 | 通过：`build/tests/client-sanitize` 驱动 8 命令，stdout 含上述通过行，stderr 无 `AddressSanitizer` / `runtime error:` |

第 5、6 项是 A 的交互验收：脚本以 3 个账号、11 次发布、跨页查询、两买家报价、拒绝/接受、报价失效、越权、重复接受/确认、断线重登、双方确认，以及 5 组非法输入（`offer 0 1`、`offer 2 -1`、`offer 2 1.001`、`items 0 0`、`confirm nope`）驱动真实 C 客户端；`--require-cli` 已不再报 `PENDING A CLI`。

### 5.3 `make test-stage1` / `test-sanitize` 的失败定位

两者都在 B 的 `test-net-io` 目标终止：

```
./build/tests/test-net-io
test-net-io: tests/test_net_io.c:62: main: Assertion `recv_calls > 3 && frame.header.request_id == 1' failed.
make: *** [Makefile:110: test-net-io] Aborted
```

在此之前已通过：`check_local_contract.py`（7 个黄金向量、49 个常量、生成头一致）、`test-protocol`（`198420/198420 passed`）、`test-frame`（分片/粘连/4096 边界全通过）。Makefile 中 `NET_TEST_SRC = src/common/protocol.c src/common/frame.c tests/test_net_io.c`，`test-net-io` 目标链接的是 `build/tests/net-io-fault.o` + 上述文件，**不含 `src/client/client.c`**；本次未改动 `net_io.c` 或该测试，故与 A 的交互层无关。

### 5.4 手工交互自查（Word 第 6 步）

以 `--seed-demo` 启动模拟服务，用管道驱动客户端，退出码 0、stderr 为空，观察到：

- 登录 `LOGIN_OK session_id=1 user_id=1`、`status` 显示 `authenticated=1`、退出打印 `BYE`；
- `items` → `ITEMS_OK count=10 next_after_id=10` + 10 条 `price=200.00 state=AVAILABLE` + `next page: items 10 10 0`；`items 10 10 0` → `count=1 next_after_id=0`；`items 999 10 0` → `count=0` + 空页提示；
- `offers received` / `trades` 显示报价与交易全部字段、空页提示；
- `post` 输入中文标题、空描述、`200.5` → `POST_OK item_id=12`，记录为 `title=中文标题 description= price=200.50 state=AVAILABLE`；
- 3 组非法输入各打印一条 `INPUT_ERROR`，未发出请求；
- pty 终端自查：输入密码时 `ECHO` 已关闭，客户端 stdout 中不含明文 `demo123`，`quit` 后进程退出码 0、终端状态恢复。

日志：`/data/workspace/checks/manual_interaction.log`。超时/断线/协议错误提示已实现（handle_result 分支），但本次自动化脚本未注入真实断线或超时，按指南留给 B 在真实 C 服务器联调时补测。

## 6. 遗留问题与需 B 处理事项

**① `test-net-io` 断言失败（公共库测试，非 A 改动）**

- 输入 / 最短复现：`make test-net-io`（或 `make test-stage1`、`make test-sanitize`）
- 预期：`PASS net_io: short IO, EINTR/EAGAIN, absolute timeout, partial resume, EOF/truncation, SIGPIPE, framing`
- 实际：`tests/test_net_io.c:62` 断言 `recv_calls > 3 && frame.header.request_id == 1` 失败，Aborted，退出码 2；ASan 版 `test-net-io-sanitize` 同样失败
- 归属：B。该目标不链接 `client.c`，本次也未改 `src/common/net_io.c`；建议 B 在 macOS arm64 基线复核该注入式测试在 Linux 容器的 socketpair/poll 行为。日志：`checks/1_make_test_stage1.log`、`checks/2_make_test_sanitize.log`、`checks/missing_deps.log`

**② `src/server/tests/` 4 个文件未随开工包上传，导致后续目标未运行**

- 缺失：`codec_stub.c`、`test_io.c`、`test_session.c`、`test_network.py`
- 复现与结果：`make test-session` → `No rule to make target 'src/server/tests/test_session.c'`，退出码 2；`make test-client` → `FileNotFoundError: src/server/tests/test_network.py`（`tests/test_client.py` 用 importlib 加载它作为服务端夹具），退出码 2。因此 `test-session`、`test-io`、`test-network`、`integration`、`test-client` 均**未运行**，不能记为通过。
- 预期：补齐全 4 个文件后，`make test-stage1` / `make test-sanitize` 应能继续执行到客户端回归。
- 归属：B 补齐文件后统一回归；A 未新增或修改任何测试框架文件。

**③ `verify_starter.py` 未全通过（14 个历史文档/夹具缺失）**

- 缺失：`.gitignore`、根 `README.md`、`docs/results/` 4 份、`tests/results/` 4 份，以及上条 4 个服务端测试文件。
- 影响：前 10 个为历史记录/说明，不参与编译；53 个已收文件哈希全部与清单一致，未出现 `changed`。`Makefile`、`login/vectors.json`、`stage2/vectors.json`、`vectors.h` 均已按清单哈希还原，stage2 编译与 4 项 stage2 检查不受影响。
- 归属：B 在合并时按原始快照补齐；本次不重打包共享文件。

**④ 真实 C 服务器第二阶段业务与验收仍待 B**

本次全部业务结果来自 `scripts/stage2_mock_server.py`（Python 模拟服务），不等于正式 C 服务器已实现 S2。按分工表，B 负责补齐服务器业务、用 3 个真实 C 客户端验收发布/跨页/两买家报价/失效/断线重登/单双确认/越权/重复请求，并把模拟测试与真实联调结果分开记录。4112 字节帧、满页 3384 字节、请求缓存重放等由 B 覆盖。

**⑤ 建议（不改公共接口）**

`client.c` 当前 655 行，仍控制在单文件内，无需拆文件或调整 `client_market.h`。`trades` 允许省略角色词直接给 `item_id`（自动按 `all` 处理），是对指南参数格式的一处宽容扩展，不改变任何线上报文；如 B 希望严格只接受 `[all|seller|buyer]` 开头，可在接入时收紧，无需改接口。

## 7. 交付边界

只交付 `src/client/client.c` 与 `docs/handoffs/stage2-a-delivery.md` 两个文件，未回退到第一阶段提交、未运行 `git switch`。8 个命令齐全、原登录功能与终端处理保留、输出标记与字段名符合 `docs/stage2-client-api.md` 第 5 节；已运行的 4 项 stage2 检查全部通过，`test-stage1` / `test-sanitize` 的失败与未运行项已如实记录。后续合并、真实服务器联调、回归与文档维护由 B 承担。
