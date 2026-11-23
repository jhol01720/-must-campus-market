# MUST Campus Market 第四阶段接入验收

2026-11-22，B 接续 A 的并发测试准备包完成技术验收。S4-B1 固定源码副本、网页增强版均通过两种构建和两个平台的回环测试。项目工作区中的 A 原件及开工基线独立保留。

## 收件与分工

A 提供了五个文件，包括 C01–C04 场景底稿、交付说明模板和日志辅助脚本。收到的压缩包未附普通或 sanitizer 运行日志。B 在实际接口上原样运行底稿，四组均在创建服务器时遇到不支持的 `accounts` 参数，退出码 1。[原件实跑日志](../../tests/results/stage4-integration-20261122/received-draft-mac.log)

B 保留 A 的场景分组，适配 `Server/Peer`、二进制请求和分页记录，补上资源清理、原请求重放和确认位断言。双商品用例先查验另一件商品的状态，再接受它的报价。重登时保留卖家已确认的状态。脚本只依赖开工包和 Python 标准库。[最终测试脚本](../../tests/test_stage4_concurrency.py)

| 对象 | SHA-256 |
|---|---|
| A 的原始 `stage4-A-交付准备包.zip` | `03aa2afa34812c8f7a8072d5ee9820c6d3641652664df658c643747b3268bf88` |
| S4-B1-20261120 开工 ZIP，解包后通过 258 文件清单校验 | `db7d21c4b6b8d4d7a01ed64d4f5a7dcbeeccf0b3245268500e2968aee872b3b4` |
| B 接入后的并发脚本，两边使用同一文件 | `346d7cd2e616b12782f07caa813d7fbed1ca4cc13a5b435be9053e7669ed68a3` |

## 执行结果

每次普通验收运行 `make test-stage4`，每次 sanitizer 验收运行 `make test-stage4-sanitize`。以下日志包含完整输出和实际退出码 0。macOS 14.6.1 使用 Apple clang 和 Python 3.14.0。Ubuntu 22.04.5 容器使用 GCC 11.4.0、Python 3.10.12 和非 root 用户。

| 源码 | 环境 | 普通 | ASan/UBSan |
|---|---|---|---|
| S4-B1 冻结基线 | macOS arm64 | [通过，4/4](../../tests/results/stage4-integration-20261122/frozen-mac-normal.log) | [通过，4/4](../../tests/results/stage4-integration-20261122/frozen-mac-sanitize.log) |
| S4-B1 冻结基线 | Ubuntu 容器 x86_64 | [通过，4/4](../../tests/results/stage4-integration-20261122/frozen-linux-normal.log) | [通过，4/4](../../tests/results/stage4-integration-20261122/frozen-linux-sanitize.log) |
| 网页增强版中的 C 实现 | macOS arm64 | [通过，4/4](../../tests/results/stage4-integration-20261122/enhanced-mac-normal.log) | [通过，4/4](../../tests/results/stage4-integration-20261122/enhanced-mac-sanitize.log) |
| 网页增强版中的 C 实现 | Ubuntu 容器 x86_64 | [通过，4/4](../../tests/results/stage4-integration-20261122/enhanced-linux-normal.log) | [通过，4/4](../../tests/results/stage4-integration-20261122/enhanced-linux-sanitize.log) |

| 场景 | TCP 实测结果 |
|---|---|
| C01 同时报价 | 1 名卖家和 20 名买家登录。20 个不同报价编号，各买家仅查到自己的一条，商品仍可交易，交易数为 0。 |
| C02 接受竞争与重放 | 一条报价被接受，其余 19 条失效。接受其他报价返回 2003。再次接受选中报价、用原请求编号重放，最终均只有同一笔交易。 |
| C03 双方确认 | 卖家和中选买家同时确认，查询结果为同一笔已完成交易，确认位为 1/1。重复确认后状态稳定，第三方确认返回 2004。 |
| C04 断线与商品隔离 | 20 名买家分组向两件商品报价，两笔交易分别归属正确。中选买家重登后读到卖家已确认，再完成本笔交易。另一件仍为预留，其余买家查看结果符合归属。 |

每个完整目标都从两份空数据启动真实服务器、三个 C 客户端和独立 UDP 监听器。8 个完整目标合计 16 轮演示，最终快照摘要均为 `9c17ae4e234e3aafac5179fca7279082d7977e057433ec7b5d1d05435943887c`。各目录保存运行命令、原始客户端/服务器/监听器输出、最终状态和摘要。[演示证据目录](../../tests/results/stage4-integration-20261122/demos)

Linux 首次装入测试目录时遗漏了合同自检读取的文档，补入同版文档后复跑。首次退出信息已保留。本轮网络范围为 IPv4 回环。跨机器、局域网广播送达和原生 Linux 硬件未实测。[容器准备记录](../../tests/results/stage4-integration-20261122/setup-missing-contract.log)

## 重跑

在增强版根目录直接执行下列命令。复验纯 CLI 时，可将 B 接入补丁解压到 S4-B1 开工包的独立副本中，再执行相同命令。

```sh
make test-stage4
make test-stage4-sanitize
```
