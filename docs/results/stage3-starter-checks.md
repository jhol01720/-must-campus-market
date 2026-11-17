# 第三阶段开工依赖检查

日期：2026-11-18；包：S3-B1-20261118；历史 Git 基线：5bd231307035f9cf45f43d790ecf8b1d83ce3721。打包时工作目录含尚未提交的第三阶段内容，包清单标识精确文件。本次不完成 A 的监听器，也不实现服务器快照或业务发送，不开展第四阶段。

## 通过的检查

macOS Darwin 23.6.0 arm64、Apple clang 15.0.0；Docker Desktop 上 Ubuntu 22.04 linux/amd64、GCC 11.4.0、Python 3.10.12、glibc 2.35。Linux 使用独立临时容器和干净源码目录，未混入 macOS 编译产物。amd64 是宿主 arm64 的兼容运行环境，不等同于原生 x86_64 设备。

两平台均执行并退出 0：

```sh
make clean all test-stage3-deps test-stage3-deps-sanitize test-stage2 test-stage2-sanitize test-b
```

| 检查 | macOS | Linux |
|---|---|---|
| C11 严格构建，原 TCP 两程序和 UDP 骨架 | 通过 | 通过 |
| UDP 公共编解码、CRC 黄金值、0..4095 长度边界、错误不改输出、重叠参数、UTF-8、端口 | 普通及 ASan/UBSan 通过 | 普通及 ASan/UBSan 通过 |
| Python 独立线编码与 C 解码/回编码互验 | 25/25，两种 C 构建通过 | 25/25，两种 C 构建通过 |
| 实际模拟发送器 → 测试 UDP 接收 socket | 25 个数据报逐字节匹配 | 25 个数据报逐字节匹配 |
| 第一阶段协议、帧、公共 I/O、网络及真实 CLI | 协议 198420/198420；网络 25/25；CLI 11/11；两种构建通过 | 同样通过 |
| 第二阶段 codec、API/mock、缓存 | 223/223、61/61、6/6；两种 C 构建通过 | 同样通过 |
| 正式服务器业务及三个真实 C CLI 联调 | 14/14、5/5；两种构建通过 | 同样通过 |
| 八命令 CLI、会话单元、test-b | 通过 | 通过 |
| 显式 FORTIFY=2 公共/服务器 I/O 故障注入 | 通过 | 通过，另核对符号 |

Python 工具本身不受 C sanitizer 插桩；ASan/UBSan 覆盖 C 公共依赖和既有服务器/客户端。未关闭 sanitizer 或删减断言。模拟发送是回环单播，接收者是测试 socket，不能当成 A 监听器通过。

完整日志：[macOS](../../tests/results/stage3-macos-2026-11-18.log)、[Linux](../../tests/results/stage3-linux-2026-11-18.log)。Linux `nm -u` 显示两个加固故障对象引用 test_recv/test_send，公共 I/O 另引用 test_poll；生产 net_io.o 仍引用 __recv_chk/send/poll，无测试替身。原有故障注入机制未退化为真实 libc 调用。

## 失败与未完成的检查

`make test-stage3-listener` 和 `make test-stage3-listener-sanitize` 在当前骨架均退出 2：验收脚本收到 UNIMPLEMENTED，按失败处理，无跳过/空测试。它们是 A 完成后必须通过的门槛；本次只确认门槛能拒绝骨架，未执行后续监听接收分支的正向验收。日志：[普通](../../tests/results/stage3-listener-negative-2026-11-18.log)、[sanitizer](../../tests/results/stage3-listener-sanitize-negative-2026-11-18.log)。

最初 macOS 沙箱运行模拟 socket 时 bind 被系统权限限制（Operation not permitted），不是代码通过或监听器失败；获得允许本机 socket 的执行环境后，整组普通及 sanitizer 重跑均退出 0。没有留存未解决的依赖测试失败。

未运行：A 完整监听器验收（尚未实现）；正式服务器持久化、失败回滚和成功通知（B 后续范围）；局域网广播及跨机器（未设置第二接收主机和已验证的局域网广播环境）；原生 Linux 物理机；第四阶段并发/最终 Demo。单播结果不推及广播或跨机器。

## 文档与交付工具

两份 Word 使用 bundled LibreOffice 渲染，分工表 2 页，执行指南 4 页，逐页检查中文、表格、命令和分页。字体配置修正后最终 6 页无乱码、截断或多余空白页。两份文档未包含迭代描述或编写工具归因。

`package_stage3_a.py` 实测输出恰为约定两个相对路径。完整包使用 `package_stage3_starter.py` 排除 .git、缓存、编译产物、运行数据、私密配置和历史 Word 交付；保留源码目录层级。

最终 ZIP 的 SHA-256、重新解压、清单校验和干净构建/依赖自检结果见 [最终包验证日志](../../tests/results/stage3-package-2026-11-18.log)，同份记录也保存在 ZIP 同目录的 `mcm-stage3-A-S3-B1-20261118.release-checks.txt`。验证在全新临时目录执行，不借用源工作区的 build/bin。清单在构建前核验；构建后多出文件再核验会明确失败。
