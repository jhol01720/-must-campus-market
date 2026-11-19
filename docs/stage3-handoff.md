# 第三阶段接入运行与贡献

A 交付于 2026-11-19 接收，B 于 11 月 19～20 日接入并复测。原交付说明保持原文，验收和修复以 [第三阶段检查](results/stage3-checks.md) 为准。原说明的实测栏未填，不将 B 后续复测记为 A 已执行测试。

## 启动与恢复

在仓库根目录构建，分别打开监听器、服务器和三个客户端终端：

```sh
make all udp-listener
# 终端 1：先启动监听器
./bin/mcm-udp-listener --bind 127.0.0.1 --port 24021
# 终端 2：启动服务器
./bin/mcm-server 24020 --snapshot data/runtime/market.snapshot --udp-host 127.0.0.1 --udp-port 24021
# 终端 3、4、5：每个终端运行一次，分别登录三个预置账号
./bin/mcm-client 127.0.0.1 24020
```

预置账号为 demo_seller、demo_buyer1、demo_buyer2，测试密码沿用原项目约定。客户端 `help` 列出商品/报价/交易命令。监听器显示 NEW_ITEM、RESERVED、COMPLETED；状态以 TCP 查询为准。Ctrl-C 停止服务器后，用同一工作目录、同一快照路径重启，客户端重新连接登录并查询；不会重播历史 UDP。监听器可单独 Ctrl-C/SIGTERM 停止，输出 STOP，业务继续运行。

不接收通知时，服务器可使用 `--no-udp`，此时省略显式 UDP 参数。需要新数据时选新的快照路径，不删除异常快照来掩盖加载错误。目录与快照权限、失败语义和不保证断电耐久性的边界见 [根 README](../README.md#第三阶段-b-端运行与恢复)。

## 验证命令

```sh
make test-stage3                       # 第三阶段本机完整普通验收
make test-stage3-sanitize              # 对应 ASan/UBSan
make test-stage3-integration           # 正式服务器 + 三 C CLI + A 监听器
make test-stage3-integration-sanitize
make test-stage3-listener-faults test-stage3-listener-faults-sanitize
make test-stage2 test-stage2-sanitize test-b
```

权限检查使用普通用户，容器也不能用 root 代替。完整监听器验收要求默认 UDP 24021 空闲。广播地址必须来自实际网络；本次回环测试不证明广播或跨机器送达。第四阶段另行安排。

## 实际贡献

| 成员 | 已有实际产物 |
|---|---|
| A | 两个文件一次交付；监听器主体实现，复用 B 的公共解码与端口解析；交付说明实测栏尚缺证据。 |
| B | 公共 UDP 合同/编解码/开工包；完整快照、恢复、失败回滚、正式发送；测试与构建；接入时检查 sigaction、非阻塞接收、poll 异常和停止竞态；真实联调、回归、平台记录及运行说明。 |

原交付和 B 后续修改可用收包摘要区分，修复不回写到 A 原始 ZIP。无需 A 再次交付；不宣称广播、跨机器或第四阶段已完成。2026-11-20 项目负责人已授权本轮调试后提交和推送第三阶段，见 [提交前检查](results/stage3-prepush-checks.md)；第四阶段保持未开展。
