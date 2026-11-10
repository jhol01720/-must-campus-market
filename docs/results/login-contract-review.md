# 登录协议草案检查记录

检查日期：2026-11-10，澳门时间。首次检查基于提交 `9ae16d5431aee157c3bef566118be85fccc61a1b`；提交候选版前再次执行相同检查通过。本记录随 `draft/login-protocol` 分支的协议候选版提交，采用状态以合并请求为准。

环境：macOS arm64，Apple clang 15.0.0，Python 3.14.0。

在仓库根目录执行：

```sh
python3 scripts/check_login_contract.py
git diff --check
```

脚本实际输出：

```text
PASS: 7 golden byte vectors, document hex, and 4 scenario mappings
PASS: C11 standalone header, include guard, 49 constants, and 3 array sizes
Scope: review artifacts only; no login, codec implementation, or network tests run.
```

`git diff --check` 未报告空白格式问题。头文件检查使用 `-std=c11 -Wall -Wextra -Werror -pedantic -fsyntax-only`，只检查声明及静态断言，不调用尚未实现的函数。

字节样例包括登录请求、成功响应、错误密码请求、凭证错误响应、重复登录响应、非法尾部填充请求与格式错误响应；对应成功、密码错误、重复登录和填充错误四种独立情境。

未运行真实认证、编解码函数、socket 收发、分片粘连、并发会话或跨平台联调，因为实现尚未完成。这些验收仍保持未勾选。B 已转述 A 对整份草稿无异议；由 B 在合并请求中最终核对并采用接口基线，不能据此填写功能测试通过。

实际阅读的参考章节、源码固定版本与设计映射见 [参考记录](../references.md)。
