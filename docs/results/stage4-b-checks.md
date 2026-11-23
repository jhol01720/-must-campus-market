# 第四阶段 B 开工依赖与独立检查

2026-11-20。基线 `b15139178d6f16d914491e681da07b5a70ad6909`，本轮工作树为第四阶段 B 实现。A 的并发测试尚未交付，第四阶段整体未完成。

## 本轮改动

- 独立 `server-stage4` / sanitizer 构建提供 21 个模拟账号，正式构建仍为原三个账号。沿用同一服务器、业务、快照和网络实现，没有跳过登录或交易校验。
- 公共 Python 工具提供严格响应检查、完整分页、同步释放工作线程、有界重登和进程/socket 清理，线程异常传回主线程；无需第三方库。
- 4 项工具自检验证账号和重复登录、重登、正式构建隔离、20 条串行报价的跨页查询、最高用户编号的快照恢复及完整交易、同步工具和异常传播。它们不计作 A 的交易并发验收。
- 完整 Demo 编排只驱动真实 C 客户端标准输入；两次使用不同空目录，检查三类通知、重登、双方确认、重启查询以及全部最终状态和快照摘要。
- 新增 B 独立检查和最终检查入口、冻结接口、分工、A 指南及一次交付打包工具。A 占位明确失败，打包工具拒绝未完成模板；不将 B 自检冒记为 A 实测。

## 命令与环境

macOS 14.6.1 arm64、Apple clang 15.0.0、GNU Make 3.81、Python 3.14.0：

```sh
make clean
make all test-stage4-b test-stage4-b-sanitize test-b
```

完整命令退出 0。后续给公共工具增加类型化错误和有界重登后，追加执行 `make test-stage4-starter test-stage4-starter-sanitize`，两组各 4 项检查均退出 0。没有修改生产交易代码，也没有关闭 sanitizer 检查。

Linux 使用 Docker Desktop 上的 Ubuntu 22.04.5 / linux/amd64 专用容器，GCC 11.4.0、Make 4.3、Python 3.10.12、glibc 2.35、Linux 6.12.76-linuxkit，以 UID/GID 65534 测试，避免 root 绕过权限失败检查。运行前核对 [72 个源码摘要](../../tests/results/stage4-b-source-2026-11-20.json)，与 macOS 工作树一致；同样的完整命令退出 0，证据取回后已清理本次临时容器。

最初在受限执行沙箱中尝试本机 socket 自检，`bind` 被环境禁止；取得本机测试执行权限后重跑通过。没有把该环境拒绝写为业务缺陷或测试通过。

## 结果

| 项目 | macOS 普通 / ASan+UBSan | Ubuntu 容器普通 / ASan+UBSan |
|---|---|---|
| 第一、二阶段完整回归及 FORTIFY 故障 I/O | 通过 | 通过 |
| 第三阶段保存恢复、30 格回滚、UDP、监听器及真实 CLI 联调 | 通过 | 通过 |
| 第四阶段 4 项 B 工具自检 | 各 4/4 通过 | 各 4/4 通过 |
| 真实 C 完整 Demo，两个独立空数据目录 | 两种构建各连续两轮通过 | 两种构建各连续两轮通过 |
| A 的 C01～C04 交易并发 | 未实现，入口按预期非零退出 | 待 A 交付 |

两平台、两种构建、各两轮，共 8 轮归档结果的最终 JSON 完全一致，快照 SHA-256 均为 `9c17ae4e234e3aafac5179fca7279082d7977e057433ec7b5d1d05435943887c`。最终为 1 件已完成商品、2 条报价、1 笔已完成交易、双方确认位 1/1、事件编号 3。保存的客户端输出包含实际操作和查询结果，非拼接预期文本。

## 证据入口

- [macOS 全量回归与工具更新复测](../../tests/results/stage4-b-macos-2026-11-20.log)
- [Linux 全量回归与源码核对](../../tests/results/stage4-b-linux-2026-11-20.log)
- [源码摘要](../../tests/results/stage4-b-source-2026-11-20.json)
- [工具语法、占位失败及打包阻止检查](../../tests/results/stage4-b-tools-2026-11-20.log)
- macOS Demo：[普通摘要](../../tests/results/stage4-demo-macos-2026-11-20/normal/summary.json)、[sanitizer 摘要](../../tests/results/stage4-demo-macos-2026-11-20/sanitize/summary.json)。同级 run-1/run-2 目录含启动命令、客户端/服务器/监听器原始日志和 final-state.json。
- Linux Demo：[普通摘要](../../tests/results/stage4-demo-linux-2026-11-20/normal/summary.json)、[sanitizer 摘要](../../tests/results/stage4-demo-linux-2026-11-20/sanitize/summary.json)。保留同样的逐轮原始日志和状态。

归档保留文本/JSON 与快照摘要；原始运行快照留在隔离测试目录，不进入开工依赖。历史第三阶段交付包、原始 A 说明和旧证据保持原样。

## 限制与下一步

A 的占位、依赖自检和真实交易并发三者明确区分。收到 A 一次交付后，B 复跑 C01～C04，处理修复、跨平台差异与最终贡献记录，才能更新第四阶段整体状态。

本轮 IPv4 回环测试不代表跨机器、局域网广播或原生 Linux 设备测试。未测量额外响应时间、请求成功率或 UDP 到达率；无扩展业务功能开发。当前第四阶段改动仍为本地工作树，未提交或推送到 GitHub。
