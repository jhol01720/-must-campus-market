# Linux I/O 故障注入修复与验证

日期：2026-11-17。基线：`6211c0e`。A 交付中报告的 `test_net_io.c:62` 断言失败已在干净 Linux 构建中复现、定位并修复；第一、二阶段 Linux 和 macOS 回归均通过。第三阶段未开展。

## 复现环境与证据

使用本机 Docker Desktop 的独立临时容器，平台 `linux/amd64`，Ubuntu 22.04、GCC 11.4.0、glibc 2.35、Python 3.10.12；内核报告 `6.12.76-linuxkit x86_64`。宿主为 macOS arm64，因此这是 Docker 的 x86_64 兼容运行环境，不等同于原生 x86_64 物理机或跨机器局域网测试。Ubuntu 镜像拉取摘要为 `sha256:9abcaffc92a5279fff3a6a41635c0800ea33e528425fb389658806476e7defde`。

将已提交源码导出到空目录 `/work`，不带 Mac 构建产物，安装 `gcc make libc6-dev python3 binutils` 后执行 `make test-net-io`。未修改的代码稳定出现与交付日志相同的断言：

```text
Assertion `recv_calls > 3 && frame.header.request_id == 1' failed.
DIAG recv_calls=0 request_id=1
```

第二行来自只增加诊断打印的独立测试副本；生产代码未修改。完整 [失败及诊断日志](../../tests/results/linux-io-before-2026-11-17.log) 保留了构建命令和符号检查。

## 根因

复现环境中 `_FORTIFY_SOURCE=2`、`__USE_FORTIFY_LEVEL=2`。旧 Makefile 在编译器命令行使用 `-Drecv=test_recv -Dpoll=test_poll`，宏在读取系统头文件之前就已生效，不仅替换业务源码里的调用，也改写了 glibc 内联函数的名字。

glibc 的 `bits/socket2.h`、`bits/poll2.h` 中，加固包装会调用固定的 libc 别名或检查函数。因此改名后的内联包装仍能调用真实 `recv` / `__recv_chk` / `poll`，绕过测试定义的替身。基线对象的 `nm -u` 显示公共 I/O 引用 `__recv_chk` 和 `poll`，却没有引用 `test_recv`、`test_poll`；服务器连接故障对象同样引用真实 `recv`。

这解释了“完整帧读取成功、request_id=1，但 recv_calls=0”：当时根本没有注入短读和可重试错误。问题在测试注入方式，不是商品交易或生产收发实现错误；服务器故障测试使用同一构建方式，也在本次一并修正。

## 修复

- 新增仅供故障对象使用的 `tests/io_faults.h`：先以原名加载 socket、poll 等系统声明和加固包装，再声明测试函数并替换源码调用。公共 I/O 和服务器连接的普通、sanitizer 故障对象均用 `-include` 加载它。
- 生产对象不包含该测试头，保持原系统函数调用和 FORTIFY。没有通过关闭加固、改变收发行为或删除断言获得通过。
- 原接收计数和帧编号断言保留，增加 `fault_poll == 0` 检查，确保 poll 的 EINTR 注入确实被消费，而不仅是收发最终成功。
- 故障对象显式依赖注入头和 Makefile，修改构建规则后会重新编译。
- 新增 `make test-io-fortify`，使用独立的 `-O2 -D_FORTIFY_SOURCE=2` 对象检查公共和服务器 I/O；纳入 `make test-stage2`，避免在默认没有启用加固的编译器上漏掉该回归。

修复后 `nm -u` 确认故障对象引用 `test_recv`、`test_send`，公共 I/O 另外引用 `test_poll`；生产 `net_io.o` 仍引用 `__recv_chk`、`send`、`poll`，未链接替身。结果见 [定向修复及符号日志](../../tests/results/linux-io-after-2026-11-17.log)。

## 最终测试

Linux 容器和 macOS 项目目录分别执行以下命令，均退出 0：

```sh
make clean all test-stage2 test-stage2-sanitize test-b
```

未设置关闭 LeakSanitizer、AddressSanitizer 或 UndefinedBehaviorSanitizer 的环境选项。sanitizer 保持项目原有编译参数和运行默认值。所有测试服务由测试夹具启动和回收，只使用各自环境的 IPv4 回环。

| 检查 | Linux 普通 / ASan+UBSan | macOS 普通 / ASan+UBSan |
|---|---|---|
| 登录 codec | 198420/198420，两版均通过 | 同样通过 |
| 帧、公共 I/O、服务器故障 I/O | 短读写、EINTR/EAGAIN、超时、残帧、背压、EPIPE 等通过 | 同样通过 |
| 第一阶段网络及夹具 | 25/25，两版均通过 | 同样通过 |
| 第一阶段真实 CLI | 11/11，两版均通过 | 同样通过 |
| 第二阶段 codec / API-mock | 223/223、61/61，两版均通过 | 同样通过 |
| mock 缓存 | 两次调用均 6/6；Python 不受 C sanitizer 插桩 | 同样通过 |
| 业务存储容量、编号耗尽、失败原子性 | 两版均通过 | 同样通过 |
| 正式服务器线协议与 API 驱动 | 14/14，两版均通过 | 同样通过 |
| 三个真实 C CLI 的业务联调 | 5/5，两版均通过 | 同样通过 |
| 八命令 mock 交互验收 | 两版均通过 | 同样通过 |
| 显式 FORTIFY=2 的两套 I/O | 普通加固专用目标通过 | 普通加固专用目标通过 |
| 会话单元、旧 test-b 入口 | 普通目标通过 | 普通目标通过 |

完整输出：[Linux 全量回归](../../tests/results/linux-stage2-2026-11-17.log)、[macOS 回归](../../tests/results/macos-linux-io-regression-2026-11-17.log)。原失败日志单独保留，不混入最终通过日志。

本次结论关闭了 A 交付中这项 Linux I/O 失败，也补齐了上述 Ubuntu/GCC 环境的第一、二阶段回归。其他 Linux 发行版、原生 x86_64 设备、IPv6、跨机器网络、20 客户端交易竞争及第三阶段仍不在本次验收范围。
