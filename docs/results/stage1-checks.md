# 第一阶段技术验收记录

日期：2026-11-14（澳门时间）。环境：macOS arm64，Apple clang 15.0.0，Python 3.14.0。基准提交 `2bd4b18a2000382177344f79de1f7948eeafb769` 加本次工作区改动；本记录对应本地验证，不表示已经合并或发布到 GitHub。

## 结论

第一阶段“连接与登录”已完成本地技术验收。公共编解码、有界帧解析、超时 IO、会话模型、select 服务器、真实 C 客户端、构建入口及测试均具备。三账号同时登录、重复登录拒绝、慢速分片不阻塞其他客户端、断线重登已实测通过。

## 实际执行

```sh
make all test-frame build/tests/test-net-io
make test-stage1
make test-sanitize
make test-stage1 test-sanitize
git diff --check
```

前几轮验证后补充最大长度 CRLF 处理及终端测试，最后一条 make 命令复测最终 C 代码。编译使用 `-std=c11 -Wall -Wextra -Werror -pedantic`；内存检查追加 `-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer`。

| 项目 | 普通构建 | ASan/UBSan 构建 |
|---|---|---|
| 登录协议编解码 | 198420/198420 断言通过 | 198420/198420 通过 |
| 增量帧解析 | PASS | PASS |
| 公共 IO 与故障注入 | PASS | PASS |
| 既有服务器 TCP 套件 | 25/25 | 25/25 |
| 新增真实 C 客户端套件 | 11/11 | 11/11 |
| 既有会话与服务器 IO 单测 | PASS | 本轮仅普通构建执行 |
| 黄金字节与公共接口检查 | 7 组向量、4 个场景、49 个常量、3 个数组通过 | 共用同一检查 |

服务器的 25 项含 3 个框架自检和 22 个服务器用例。客户端 11 项中有 7 种非法响应子情形。断言数包含 flags 穷举，不作为业务场景数量或个人工作量。

## 新增验证覆盖

- 帧解析：登录请求每个分割点、逐字节响应、粘连帧、尾部残片、零负载、4096 字节上限；非法头在 16 字节处拒绝。
- 公共 IO：真实 socketpair 传输，确定性注入 send/recv/poll 的 EINTR、EAGAIN、短 IO；部分接收超时后恢复；反压下部分发送超时；完整/截断 EOF；关闭对端不触发进程 SIGPIPE 退出。
- 期限：定时信号持续中断等待，绝对超时不会被重置。
- 真实客户端：三个 C 进程分别登录卖家、买家 1、买家 2，并同时保持连接；第四个同账号连接得到 1003。
- 重试：错误密码 1004 后使用新编号重试成功；已登录再登录得到 1005，原身份保留。
- 断线重登：C 客户端正常退出后，新 C 客户端登录同账号并获得新会话编号；服务器退出时空闲客户端及时提示断线。
- 分片：代理暂扣一个真实 C 客户端请求，仅转发前三字节；另一个真实 C 客户端仍成功登录；随后逐字节转发剩余请求和响应，原客户端成功。
- 异常响应：错误 request_id/original_type、零身份、错误方向、超长声明、未知类型、错误文本中的 NUL 均被拒绝；截断响应和无响应有明确提示。
- 输入与终端：空字段/过长字段不发送、不消耗编号；15/31 字节上限加 CRLF 正常；PTY 验证密码不回显，成功后及 Ctrl-C 中断密码输入后恢复回显。

## 输出与复现资料

最终日志位于本地 `tests/results/local/stage1/final.log`，按既有约定被 Git 忽略。摘要：

```text
PASS frame: every split, byte fragments, coalescing, trailing fragments, header rejection, 4096 boundary
PASS net_io: short IO, EINTR/EAGAIN, absolute timeout, partial resume, EOF/truncation, SIGPIPE, framing
Ran 25 tests
OK
Ran 11 tests
OK
```

普通和内存检查构建各自得到上述结果，未出现 sanitizer 诊断。最终源文件 SHA256 保存在 `tests/results/local/stage1/source-manifest.txt`。

## 提交前复验（2026-11-14）

执行 `make clean` 后重新构建，并运行 `make test-stage1 test-sanitize`。普通沙箱不允许绑定本机回环端口，首次 TCP 集成测试因此无法启动；获准使用本机临时端口后，完整命令退出码为 0，上表全部结果再次通过，未出现 ASan/UBSan 诊断。

本次完整日志为 `tests/results/local/stage1/pre-push.log`；提交文件的 SHA256 清单为 `tests/results/local/stage1/pre-push-manifest.txt`，包含更新后的需求和贡献文档。两者均按仓库约定保留在本地，不纳入 Git。文档链接和 `git diff --check` 也通过。

## 范围与下一步

仅验证同机 IPv4 回环环境。未运行 Linux、跨机器局域网、IPv6 或 DNS 解析；客户端当前明确接受数字 IPv4。商品、报价、交易、持久化与 UDP 不在第一阶段范围；market.h 当前仅含共享会话模型。第一阶段通过不表示整个交易 Demo 完成。

运行步骤与第一阶段成员贡献汇总见 [第一阶段交接](../stage1-handoff.md)。
