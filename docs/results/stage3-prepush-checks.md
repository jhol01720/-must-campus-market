# 第三阶段提交前调试与发布检查

日期：2026-11-20。用户明确要求“debug 一次，将第三阶段改动和测试记录提交并推送到 GitHub，第四阶段先不做”。在现有 `feat/server-login` 分支执行；起点和 fetch 后的 `origin/feat/server-login` 都是 `e8d68b8ebf9a30e9da0e4a06a05431c1f310e6bf`，无远端新增提交、无回退或强制推送。本文随第三阶段实现与测试证据一同提交，提交版本以包含本文的 Git 历史为准。

## 调试检查

重新审查了快照头/长度/CRC 和完整业务关系校验、候选状态保存与失败清理、rename 后内存提交和响应队列边界、缓存重放及无变化操作、UDP 发送失败、监听器停止/非阻塞接收和故障夹具。没有发现新的需要修改实现的问题，本轮不改变已验收源码或线协议。

对 snapshot、market_runtime、market_store、connection、server、session 和 udp_listener 七个生产 C 文件运行 clang 静态分析；全部退出 0，无诊断。使用 C11、POSIX、项目头路径及 `-Wall -Wextra -Werror -pedantic`，记录见 [静态检查日志](../../tests/results/stage3-prepush-static-2026-11-20.log)。

重新核对 71 个源码摘要，与此前 macOS/Linux 全量通过时一致。原 A ZIP、原交付说明、S3-B1 历史 ZIP/清单、B 独立检查和旧日志保持原样，[核对日志](../../tests/results/stage3-prepush-audit-2026-11-20.log)。A 说明中的未填实测栏和基线笔误仍按原文保存，B 的实际验证单独记录。

## 本轮重新执行

环境：macOS Darwin 23.6.0 arm64、Apple clang 15.0.0、Python 3.14.0，普通用户；使用临时数据目录与本机回环 TCP/UDP。

```sh
make clean all test-stage3 test-stage3-sanitize \
  test-stage2 test-stage2-sanitize test-b
```

本轮完整命令退出 0：第三阶段普通及 ASan/UBSan、第一/二阶段回归和原 test-b 全部通过。没有遗留的本轮调试或测试失败。既有第一阶段的 20 连接登录回归仍按原样执行，它不属于第四阶段的 20 客户端交易并发验收。

覆盖内容：公共 UDP codec 和 25 组线格式工具；监听器完整门槛与 14 种系统调用/停止故障；快照编解码、完整业务关系、5 故障点 × 6 写操作的 30 组回滚；7 组正式服务器恢复/通知检查；真实服务器、三个 C CLI 与 A 监听器的 2 组集成检查；全部既有第一、二阶段普通及 ASan/UBSan 回归、会话和显式 FORTIFY=2 I/O 检查。

完整结果保存在 [本轮 macOS 日志](../../tests/results/stage3-prepush-macos-2026-11-20.log)。未关闭 sanitizer、删除断言或跳过失败。

Linux 本轮未重复运行：71 个源码与此前独立 Ubuntu 22.04.5 amd64 容器通过的版本逐字节一致。本次一并提交原 [Linux 完整日志](../../tests/results/stage3-accept-linux-2026-11-20.log)、[FORTIFY 符号证据](../../tests/results/stage3-accept-linux-symbols-2026-11-20.log)及 [源码摘要](../../tests/results/stage3-accept-source-2026-11-20.json)，不把历史验证写成本轮重新运行。

## 提交边界

提交第三阶段服务器保存恢复/回滚/发送、A 监听器交付与 B 接入修复、构建和测试、运行与任务文档、原始失败及后续通过日志、源码和交付摘要。保留 A/B 实际贡献的区分。不包含 build/bin、运行快照、私人配置、历史开工 ZIP 重生成或第四阶段代码。

暂存范围共 54 个文件。`git diff --cached --check` 对归档 `.diff` 的四个空白上下文标记报尾随空白；它们是 unified diff 格式所需内容，已用原 A ZIP 和当前监听器重新生成并逐字节核对一致，保留原记录。其余源码、文档及日志全部通过空白检查，不将补丁上下文格式误改为代码问题。

推送目标为现有 `origin/feat/server-login`，不合并或推送 main，不强制推送；推送后核对远端分支提交号与本地 HEAD 一致。之前记录中的“未提交/未推送”描述的是相应历史验收时点，本次由用户的新授权启动提交发布。

局域网广播送达、跨机器、原生 Linux 设备仍未验证；第四阶段的 20 客户端交易并发、最终完整 Demo 和额外性能指标均未开展。
