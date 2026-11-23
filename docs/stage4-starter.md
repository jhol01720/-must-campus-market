# A 同学第四阶段开工指南

开工包：`S4-B1-20261120`。先阅读本页，再阅读 [分工](stage4-work-plan.md) 和 [接口合同](stage4-interfaces.md)。B 已提供账号、服务器、通信工具、进程清理及运行器；你只需要实现四组测试并记录结果。

## 1 解压后先核验

在解压出的项目根目录运行，尚未修改、构建时执行：

```sh
python3 scripts/verify_stage4_package.py
make test-stage4-starter
make test-stage4-starter-sanitize
```

需要 POSIX 系统（macOS 或 Linux）、C11 编译器、Make、Python 3，以及本机 socket 权限。无需安装 Python 第三方依赖。两个 starter 目标各有 4 项 B 的工具自检；其串行交易不计作你的并发测试。

收到包时 `make test-stage4-concurrency` 会明确失败并提示尚未实现，这是预期状态。不要把该占位失败写成服务器故障，也不要把 starter 通过写成四组并发用例通过。

## 2 仅修改交付文件

- `tests/test_stage4_concurrency.py`：替换占位入口，实现合同的 C01～C04。推荐 unittest，完整失败信息不得吞掉。
- `docs/handoffs/stage4-a-delivery.md`：填写包版本、环境、实际命令、退出码、各组结果及遗留问题。
- `tests/results/stage4-a/*.log`：保存真实普通与 sanitizer 原始日志。

不要修改公共头、服务器、`stage4_support.py`、Makefile 和旧测试。依赖问题记录复现步骤，B 接入时处理。不要改用默认三账号服务器跑 21 账号测试。

## 3 编写与验证

先用公共示例熟悉单条操作，再按 C01～C04 实现。所有客户端先完成登录，再同步释放交易操作；不要用 sleep 将竞争请求排成串行。只需一个卖家会话，卖家连续接受多个候选报价。

```sh
make test-stage4-concurrency
make test-stage4-concurrency-sanitize
```

需要保存日志时，用下面的脚本保留真正退出码；日志不是模板输出：

```sh
python3 - <<'PY'
from pathlib import Path
import subprocess
directory = Path('tests/results/stage4-a')
directory.mkdir(parents=True, exist_ok=True)
for target, name in [('test-stage4-concurrency', 'normal.log'),
                     ('test-stage4-concurrency-sanitize', 'sanitize.log')]:
    with (directory / name).open('w') as log:
        log.write('COMMAND make ' + target + '\n'); log.flush()
        result = subprocess.run(['make', target], stdout=log, stderr=subprocess.STDOUT)
        log.write('EXIT ' + str(result.returncode) + '\n')
    print(name, 'exit=', result.returncode)
PY
```

普通或 sanitizer 若失败，先检查自己的断言、分页、线程共享和编号假设。无法处理的依赖问题也可一次交付，说明里如实标为失败，保留复现；不要把失败改成 skip。

## 4 一次正式交付

说明全部据实填写，确认日志不含密码后运行：

```sh
python3 scripts/package_stage4_a.py ../stage4-A-delivery.zip
```

该工具只打包约定文件，拒绝未填写模板、占位脚本、缺少日志；不会把失败结果改成通过。发送生成的 ZIP 给 B 即可，后续接入、修复和最终验收由 B 负责，不要求第二次正式交付。

## B 的独立工作

B 的普通/ASan/UBSan 回归入口为 `make test-stage4-b`、`make test-stage4-b-sanitize`。真实三 C 客户端的双次 Demo 为 `make demo-stage4`；详见 [运行说明](stage4-demo.md)。这些目标不依赖 A 的并发脚本。

最终入口 `make test-stage4`、`make test-stage4-sanitize` 同时包含 B 检查与 A 并发检查；当前 A 尚未交付，不能把 B 通过写作第四阶段整体通过。
