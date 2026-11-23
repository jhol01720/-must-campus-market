# 第四阶段异常覆盖与验收矩阵

复用已存在的有效测试，不把历史通过记录充当本轮执行。统一入口 `make test-stage4-b` / `make test-stage4-b-sanitize`，实际结果见 [B 检查](results/stage4-b-checks.md)。四组并发已纳入整套验收，结果见[接入复测](handoffs/stage4-a-delivery.md)。

| 检查 | 实际测试入口/文件 | 责任和阶段 |
|---|---|---|
| 非法头、类型、字段、长度、半包粘包、残帧 | test-protocol、test-frame、`src/server/tests/test_network.py` | B 回归，沿用 S1 |
| 短 IO、EINTR/EAGAIN、EOF、超时、背压和慢连接隔离 | test-net-io、test-io、test-io-fortify、test_network | B 回归；保留故障注入及 FORTIFY |
| 登录错误、重复登录、断线清理 | test-session、test_network、test_client | B 回归；20 登录连接不计交易并发 |
| 八类操作未登录、越权、字段和状态错误 | `tests/test_stage2_server.py` | B 回归 |
| 商品/报价/交易分页、身份隔离和筛选 | test_stage2_server；新增 starter 的 20 报价全页检查 | B 回归及账号依赖自检 |
| 请求缓存、冲突关闭、过期编号、重复接受和确认 | test_network、test_stage2_server | B 回归；已有双接受流水线不替代 A 的 20 买家测试 |
| 容量上限、编号耗尽、失败不覆盖旧状态 | test-market-store、test_stage2_server、test_stage3_server | B 回归 |
| 六种写操作 × 五个保存故障点 | test-snapshot、test_stage3_server | B 回归，30 格故障矩阵；内存/文件/计数/UDP 均检查 |
| 每个状态节点重启恢复、成功回复前后断线 | test_stage3_server | B 回归 |
| 缺失、损坏、权限及读错快照，非正式故障开关隔离 | test_stage3_server | B 回归 |
| UDP 格式、中文、非法/截断、丢通知后查询 | test-udp-event、test_udp_listener、test_stage3_integration | B 回归；无 UDP 送达保证 |
| 监听器系统调用失败和退出清理 | test_udp_listener_faults | B 回归，14 个故障/退出用例 |
| 21 账号登录、重复登录、重登、最高 ID 持久化、默认构建隔离、线程异常传播 | `tests/test_stage4_starter.py` | B 新增 4 项自检，交易准备是串行，不能据此宣布 N-05 通过 |
| C01～C04 真实交易并发 | `tests/test_stage4_concurrency.py` | A 提供场景底稿，B 对齐接口并实测 |
| 两个干净数据完整主流程、三真实 CLI＋监听器＋重启 | `scripts/stage4_demo.py` | B 新增；每轮独立保存全部输出、命令和状态，N-06 |
| 局域网广播、跨机器、原生 Linux | 无本轮实际设备证据 | 未运行，不以容器/回环代替 |

最终完成条件：A 四组用例与 B 回归均通过，真实双次演示完成，平台及限制据实记录。
