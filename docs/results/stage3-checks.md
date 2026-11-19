# 第三阶段 A 接入与本机验收

收包日期：2026-11-19；接入与复测：2026-11-19～20。Git 仍为 `feat/server-login` / `e8d68b8ebf9a30e9da0e4a06a05431c1f310e6bf`，保留 11 月 18 日 B 的未提交工作。未提交、未推送；未开展第四阶段。

## 收包与证据边界

收到 `stage3-A-delivery.zip`，仅有 `src/client/udp_listener.c` 和 `docs/handoffs/stage3-a-delivery.md`，无额外文件。原包原样归档在项目外 `../../deliverables/stage3-A-received-20261119.zip`，SHA-256 为 `4d2ad14c94c3d7088e8b7d31c2a16b63bcfb0e0c4f8c75b824818ff35646dba1`。[收包清单](../../tests/results/stage3-receipt-2026-11-19.json)记录交付文件摘要和接入前工作区文件摘要；[相对 A 原版的接入差异](../../tests/results/stage3-listener-integration-2026-11-20.diff)单列 B 的代码修改。

A 说明的环境、退出码、关键输出仍为“执行后补录/据实补录”，不能视为 A 已执行测试的证据。说明中的包基线 `5bd231307035f9cf45d43d790ecf8b1d83ce3721` 存在笔误，历史包实际标识为 `5bd231307035f9cf45f43d790ecf8b1d83ce3721`；这不是要求当前仓库回退到包基线。A 说明按收到的字节原样保留，没有代填、修写或虚构 A 的测试贡献。运行验证和接入修复由 B 在本记录中单列，无需 A 再次交付。

## 原版复测与接入修复

直接接入原版代码后，macOS 执行 `make test-stage3-listener test-stage3-listener-sanitize` 退出 0：[原版验收日志](../../tests/results/stage3-a-as-delivered-macos-2026-11-19.log)。覆盖参数、绑定冲突、默认地址/端口、25 组数据报、坏包后恢复、重复乱序、空闲退出及端口重绑。这是 B 的复测结果。

代码审查和新增系统调用故障检查发现原有验收尚未覆盖以下路径，由 B 完成兼容修复：

- 检查两次 sigaction 返回值，注册失败明确报错退出，不继续启动。
- UDP fd 设置 O_NONBLOCK，poll 后再次检查停止标志；虚假/过时可读和信号落在 poll/recvmsg 之间时不进入无限接收等待。
- 检查 POLLERR/POLLHUP/POLLNVAL，只在 POLLIN 时接收，避免异常就绪后错误接收或循环。
- socket 失败标记为 `ERROR socket`，recvmsg 失败标记为 `ERROR recvmsg`，保留既有参数、READY/EVENT/DROP/STOP 和线协议合同。

新增 `tests/test_udp_listener_faults.c/.py`：在加载系统声明后替换调用点，采用虚拟 fd、确定性结果和有界子进程；不在生产程序中加入故障开关。14 种场景检查 sigaction 两处失败、socket/fcntl/poll/recvmsg 失败、三种异常 revents、虚假就绪 EAGAIN、停止竞态、空闲停止及 EINTR，并断言资源关闭次数。原版在该补充检查中失败，修复后普通及 ASan/UBSan 通过。fcntl 和更精确操作名检查是 B 新增的加固要求，不意味着此前 25 组基础报文验收未通过。

[修复前故障证据](../../tests/results/stage3-a-faults-before-2026-11-20.log)；[修复后普通与 sanitizer](../../tests/results/stage3-a-faults-after-2026-11-20.log)。故障夹具首次编译曾因原版不引用 fcntl 辅助函数触发 unused-function；只调整测试辅助函数的链接可见性后重新编译，没有关闭警告或 sanitizer，[该次构建记录](../../tests/results/stage3-a-faults-before-2026-11-19.log)保留。

## 正式服务器与真实客户端联调

新增 `tests/test_stage3_integration.py` 和普通/sanitizer Make 入口。Python 驱动三个独立 `mcm-client` 的 stdin/stdout，所有业务请求由真实 C 客户端编码发送；另启动正式 C 服务器和 A 的 C 监听器。不是用 Python UDP 接收器替代监听器。

两组定向集成测试：

1. 中文发布 → 两买家报价 → 拒绝和重新报价 → 接受预留 → 单方确认 → 买家断线重登查询 → 服务器重启恢复单方确认 → 买家完成确认 → 再重启查询完成状态。监听器严格匹配 NEW_ITEM/RESERVED/COMPLETED 的字段、标题、金额和事件号；拒绝、重复接受/确认、越权和单方确认均无额外通知。先发一个坏数据报确认 DROP 后仍能收到正式服务器的好事件。之后关闭监听器、正常发布并查询，再启动监听器；确认没有补发历史通知，后续事件号继续递增。
2. 实际 C CLI 分别执行发布、接受和最终确认时注入一次 rename 保存失败；显示 9999 和固定错误文本，不显示业务成功，监听器无成功事件，旧快照字节不变；新请求恢复后显示成功且恰收一次对应事件。其余五故障点 × 六业务写的 30 组完整矩阵由 `test-stage3-b` 继续覆盖。

日志保存 CLI 结果和监听器实收行，不保存输入密码。使用临时目录和临时端口、有限等待、子进程回收和 socket 清理。原监听器门槛中的默认 24021 占用检查仍保留，不因占用跳过。[首轮定向集成](../../tests/results/stage3-integration-first-2026-11-20.log)退出 0；最终全量包含补充的同进程断线重登验证。

## 平台、命令与实际结果

macOS：Darwin 23.6.0 arm64、Apple clang 15.0.0、GNU Make 3.81、Python 3.14.0，普通用户。完整命令退出 0，普通及 ASan/UBSan 全部通过。

Linux：Docker Desktop 上 Ubuntu 22.04.5 LTS / linux/amd64，内核 6.12.76-linuxkit x86_64、GCC 11.4.0、GNU Make 4.3、Python 3.10.12，UID/GID 65534。从干净源码在独立 `/work` 构建，71 个源码文件摘要与 macOS 一致。宿主是 arm64 Mac，不等同于原生 x86_64 设备；不混入 macOS 产物。完整命令退出 0，普通及 ASan/UBSan 全部通过。

```sh
make clean all test-stage3 test-stage3-sanitize \
  test-stage2 test-stage2-sanitize test-b
```

`test-stage3` 包含公共 UDP 依赖、A 监听器、14 个监听器故障检查、B 快照/回滚/正式 UDP，以及真实服务器/三 CLI/监听器联调；`test-stage3-sanitize` 使用独立 ASan+UBSan 二进制。保留既有 test-stage3-deps、test-stage3-listener 和 test-stage3-b 入口。

| 检查 | macOS 普通 / sanitizer | Linux 容器普通 / sanitizer |
|---|---|---|
| UDP codec、25 组公共工具与监听器验收 | 通过 / 通过 | 通过 / 通过 |
| 14 个监听器系统调用/停止/关闭检查 | 通过 / 通过 | 通过 / 通过 |
| B 快照 codec、30 组回滚、7 组正式服务器检查 | 通过 / 通过 | 通过 / 通过 |
| 正式服务器 + 三真实 CLI + A 监听器 | 2/2 / 2/2 | 2/2 / 2/2 |
| 第一、二阶段完整回归及原 test-b | 通过 / 通过 | 通过 / 通过 |

第一、二阶段回归继续覆盖登录 codec 198420 个检查、帧与公共/服务器故障 I/O、网络 25 项、真实 CLI 11 项、S2 codec 223 项、API/mock 61 项、缓存 6 项、正式交易 14 项、三 CLI 5 项以及容量/编号边界。显式 FORTIFY=2 检查通过。Linux `nm -u` 确认公共故障对象引用 test_recv/test_send/test_poll，服务器故障对象引用 test_recv/test_send，均无 recv/send/poll/__recv_chk/__poll_chk；单独加固编译的生产 net_io 对象引用 __recv_chk/send/poll，无测试替身。生产服务器和监听器不含测试故障入口。未禁用 sanitizer 或删除既有断言。

证据入口：[macOS 完整日志](../../tests/results/stage3-accept-macos-2026-11-20.log)、[Linux 完整日志](../../tests/results/stage3-accept-linux-2026-11-20.log)、[Linux 源码与符号核验](../../tests/results/stage3-accept-linux-symbols-2026-11-20.log)、[源码摘要](../../tests/results/stage3-accept-source-2026-11-20.json)。三份最终执行日志退出码均为 0。本次 Docker 初始未启动，启动既有 Docker Desktop 后创建独立容器，验证完成后只清理该临时容器。

## 结论范围与贡献

A 的实际交付是监听器参数、绑定、公共解码、展示、异常报文和信号退出主体，以及包含尚未填写实测栏的说明。B 完成公共依赖、服务器保存恢复/原子回滚/发送、独立测试、接入时的系统错误与停止处理加固、真实联调和两平台验证记录。没有为 A 代填实测或沿用原分工百分比作为实际贡献。

本次第三阶段 macOS 本机及 Linux 容器回环技术验收通过，没有遗留的运行测试失败；A 原说明缺少本人实测记录的证据缺口仍如实保留，不代填。局域网广播送达、跨机器收发、原生 Linux/x86_64 设备未验证，缺少真实第二端接收证据；回环单播和 SO_BROADCAST 配置不替代广播送达。第四阶段 20 客户端交易并发、最终完整 Demo 和额外性能指标未开展。原 B 独立测试记录、历史开工 ZIP/清单及 A 原交付均保留；未提交、未推送。
