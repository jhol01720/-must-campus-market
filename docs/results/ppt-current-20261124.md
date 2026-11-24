# 当前项目汇报前实测记录

日期：2026-11-24（Asia/Macau）。环境：macOS 14.6.1 arm64、Apple clang 15.0.0、Python 3.14.0。Git 基线 `267914d586a6a48615da422dc29b486a477e3c64`，本次工作树增加一个当前交易规则的并发用例；生产代码未修改。准确测试源码见 [SHA-256 清单](../../tests/results/ppt-current-20261124/tested-source-sha256.json)。

## 当前业务流程与验证结果

所有操作示例采用同一规则：双方同意当前报价后预留，改价清除已有同意，线下交接后由买家确认完成。取消交接后商品下架，由卖家决定重新上架。

| 实测项目 | 命令／方式 | 实际结果 | 原始证据 |
|---|---|---|---|
| 当前网页接口与真实 C 服务联调 | `.venv/bin/python -m pytest tests/enhanced -v -s` | 18/18 通过 | [普通联调](../../tests/results/ppt-current-20261124/current-web-final.log) |
| 当前接口＋C 服务端／CLI 内存检查构建 | 同上，设置 `MCM_TEST_SERVER=build/tests/server-sanitize`、`MCM_TEST_CLIENT=build/tests/client-sanitize` | 18/18 通过 | [ASan/UBSan 联调](../../tests/results/ppt-current-20261124/current-web-sanitize-final.log) |
| 核心完整回归 | `make test-stage4` | 退出码 0，全部目标通过 | [普通回归](../../tests/results/ppt-current-20261124/core-normal.log) |
| 核心内存与未定义行为检查 | `make test-stage4-sanitize` | 退出码 0，全部目标通过 | [ASan/UBSan 回归](../../tests/results/ppt-current-20261124/core-sanitize.log) |
| 前端逻辑 | `npm --prefix web test` | 4/4 通过 | [Vitest](../../tests/results/ppt-current-20261124/frontend-tests.log) |
| TypeScript 与生产构建 | `npm --prefix web run build` | 通过 | [构建日志](../../tests/results/ppt-current-20261124/frontend-build.log) |
| 真实本地图片识别 | 独立本机 Ollama，调用项目 `Vision.describe` 处理现有两张实拍图 | 2/2 返回符合字段约束的草稿 | [结果与草稿](../../tests/results/ppt-current-20261124/real-vision.json)、[调用日志](../../tests/results/ppt-current-20261124/real-vision.log) |

### 新增 20 买家当前规则用例

位置：`tests/enhanced/test_web.py::test_twenty_buyers_current_agreement_and_replay`。本次由 Codex 编写与执行，用于验证当前业务流程；不归为许皓珵此前亲手编写的测试代码。

1. 真实 C 服务由测试夹具启动；一名卖家、20 名买家各用独立会话。18 名买家通过当前注册接口创建，另外两名使用测试预置账号。
2. 通过同步释放的异步任务发出报价，查询到 20 条不同的待处理报价、0 笔交易。
3. 卖家分别同意各报价的当前版本，此时仍为 0 笔交易；20 名买家同时同意各自报价。
4. 实际返回 1 个成功、19 个冲突；最终只有 1 笔预留交易，1 条选中报价、19 条失效报价。
5. 使用获胜操作相同的 `x-operation-id` 和内容重发，响应与交易编号相同，最终交易总数仍为 1。此处验证网页操作重放；TCP 请求编号重放由核心回归另测，两者不混称。
6. 卖家尝试完成交易被拒；获胜买家确认完成及重复确认均保持同一笔已完成交易。

该用例在普通和 C 服务端／客户端 ASan+UBSan 构建中均通过，详见日志中的 `CURRENT20`。

### 其余当前流程覆盖

18 项联调还覆盖：注册与重复身份、图片归属、心愿去重及持久化、真实网页接口与 CLI 的 `agree/confirm` 互通、改价清除同意与过期报价版本拒绝、取消／卖家重新上架、取消与完成竞争、角色权限、重启恢复、分页、模型失败手填及本地模型地址约束。

核心回归另包含短读写、EINTR/EAGAIN、慢连接和背压、TCP 请求重放、30 组保存失败回滚组合、UDP 的 25 组报文检查与 14 组系统调用／停止／清理检查。具体断言和结果见完整日志，不将断言数当成人工测试次数。

## 首次失败与处理

- 受限环境首次禁止 `bind(127.0.0.1)`，接口测试未能启动。取得本机 socket 执行权限后运行；保留 [原失败](../../tests/results/ppt-current-20261124/sandbox-socket-denied.log)，不记为产品缺陷。
- 新增用例初稿误用 `/api/market` 的 `offers` 字段，实际字段为 `incoming`；另一次写死了报价版本 1。按实际接口改为 `incoming` 并读取每条报价返回的版本，没有改变生产规则或删掉断言。[字段失败](../../tests/results/ppt-current-20261124/current-web-final-test-field-failure.log)、[版本失败](../../tests/results/ppt-current-20261124/current-web-test-version-failure.log)。
- 修正后先定向通过，再完成 18 项普通与内存检查联调。本轮没有发现需要修改生产代码的失败。

## 范围与可用于 PPT 的结论

本轮是真实 C TCP 服务＋ASGI 网页接口联调、前端逻辑／构建，以及独立真实本地推理；没有运行浏览器自动点击流程，也没有重做视频。测试用临时数据，不改日常演示交易。临时模型服务结束后已停止。

测试在本机回环执行；不写成跨机器或 Linux 本轮实测。两张实拍图证明真实推理和合法草稿返回，不是识别准确率、安全鉴定或质量保证。模型输出仍需人工核对。

可在 PPT 写：**当前交易接口 18/18、普通及内存检查构建均通过；20 买家竞争只产生一笔交易，重发结果不增加交易；前端 4/4 与构建通过；两张实拍图完成真实本地草稿生成。**
