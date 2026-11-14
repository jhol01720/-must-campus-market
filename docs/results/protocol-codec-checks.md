# 第一批公共编解码修复与接入记录

2026-11-14（澳门时间），本地 `feat/server-login`，基于提交 `5e15b38302635700e119b72814dde46973b35bac` 加本次未提交工作区改动。先在隔离副本验收，再接入现有项目并重新回归。原始 A 交付保留在 `/Users/xuhaocheng/Desktop/mcm_a_dropin`；本次可使用的修正版在此仓库。

## 验收结论

公共头文件的函数签名、字段、常量、线格式及原 `vectors.json` 均保持兼容。9 个真实编解码/校验函数已接入正式服务器；未采用 `codec_stub.c` 替代生产实现。第一批编解码验收通过；A1 的公共 IO、共享增量帧解析和真实 C 客户端仍待完成。

| 检查 | 实际结果 |
|---|---|
| C11 严格编译 | `-Wall -Wextra -Werror -pedantic` 通过 |
| 黄金字节与协议 | 7 个向量、4 个场景、49 个常量、3 个数组大小通过 |
| C 黄金数组一致性 | 7 组全部匹配仓库原 JSON |
| 编解码单测 | 198420/198420 个断言通过，0 失败 |
| 独立初验边界复现 | 原失败输入已按约定拒绝 |
| B 会话测试 | 凭证、重复登录、断线清理、过期清理、编号耗尽通过 |
| B IO 故障注入 | 短写、环形缓冲、EINTR/EAGAIN、背压、关闭期限、EPIPE、半关闭通过 |
| 真实公共编解码 + 正式服务器 | 25/25 项通过 |
| B 原测试替身回归 | 25/25 项通过 |
| ASan/UBSan 编解码单测 | 198420/198420 个断言通过，无诊断 |
| ASan/UBSan 真实服务器 | 25/25 项通过，无失败 |
| 差异空白检查 | `git diff --check` 通过 |

25 项包含 3 个测试框架自检、22 个服务器用例。单测的大量断言来自 flags 穷举，不等于同等数量的独立业务场景。网络检查包含三个账号、错误凭证、非法字段、分片/粘连、重放/冲突、20 连接竞争登录、慢读端及半关闭；20 连接测试验证的是登录互斥，尚未测试商品竞争。

## 修复内容

- 登录编码和解码均拒绝空账号/空密码，服务器因此按约定返回 1001；错误响应仍允许 0 字节文本。
- 错误文本严格校验前 `message_length` 个字节为 0x20..0x7E，另检查主机侧终止符，拒绝内嵌 NUL。
- `out_size` 必须非空且不与输入/线上输出重叠；失败时全部输出不变。地址重叠判断改用地址差，避免区间终点加法回绕。
- 错误负载不足 4 字节统一返回 INVALID_PAYLOAD，保留 decode_header 的 BUFFER_TOO_SMALL 语义。
- 修复单测 PROBE 的 4112 字节越界读取与字符串常量过读；测试构造器限制拷贝长度。
- 非法填充测试保留首个终止符，额外验证合法字符串延长；正确验证 request_id 四个字节，去除所谓头部 reserved 的错误预期。
- 补充空字段双向校验、错误字符 256 种取值、文本长度 0–255、NUL、短负载和输出别名回归。
- 保留仓库 `vectors.json` 的 schema_version、vectors 数组和 cases；从它生成 `vectors.h`，由 `check_local_contract.py` 检查文档、头文件与生成数组一致性。`gen_vectors.py --json` 输出同一 schema；旧生成器未引入仓库。
- 增加 `make test` / `make test-sanitize` 等入口，并更新 README、任务状态和接口说明。头文件仅更新注释，没有修改函数签名或线上常量。

## 环境与实际命令

macOS arm64；Apple clang 15.0.0；Python 3.14.0；git 2.39.2 (Apple Git-144)。

隔离副本运行：

```sh
make test-protocol test-protocol-sanitize
make test test-sanitize
```

接入现有项目后运行：

```sh
make test test-b test-sanitize
make test-sanitize
git diff --check
```

最后一次 `make test-sanitize` 使用 `-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer`，发现任一内存或未定义行为问题会立即失败，不能被服务器测试的日志捕获掩盖。该目标使用独立二进制，不替换 `bin/mcm-server`。

输出摘录：

```text
PASS: 7 golden byte vectors, document hex, and 4 scenario mappings
PASS: C11 standalone header, include guard, 49 constants, and 3 array sizes
PASS: generated C arrays match all 7 repository golden vectors
==== protocol tests: 198420/198420 passed, 0 failed ====
Ran 25 tests
OK
```

本地原始日志（按仓库约定被 Git 忽略）：[最终全量回归](../../tests/results/local/protocol-codec-2026-11-14/project-final.log)、[最终严格内存检查](../../tests/results/local/protocol-codec-2026-11-14/project-sanitize-final.log)、[隔离回归](../../tests/results/local/protocol-codec-2026-11-14/isolated-full.log)、[独立边界复现](../../tests/results/local/protocol-codec-2026-11-14/boundary-probe-fixed.log)。本次文件哈希见同目录 `source-manifest.txt`。

## 接入方式与边界

运行 `make server`，再执行 `./bin/mcm-server`（默认 TCP 24020，可追加自定义端口）。正常开发运行 `make test`；检查内存运行 `make test-sanitize`。改变普通编译选项后按原约定 `make clean` 再构建。

收包先 decode_header 获取原始字段，再按协议检查 magic、request_id、版本、payload_length；收满 `16 + h.payload_length` 才解码负载。服务器继续使用非阻塞发送队列。密码不允许空格；flags bit1 为 ERROR；消息头没有独立 reserved 字节，也没有 FRAG 位。

测试端是 Python TCP 驱动，不能据此宣称真实 C 客户端已交付。未验证 Linux、跨机器局域网；未实现商品、报价、交易、持久化或 UDP。第一批测试通过后，下一步为公共 IO 和最小客户端。
