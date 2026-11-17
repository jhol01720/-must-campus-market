# A 同学开工包使用说明

版本：S2-B1-20261115。解压后直接在当前项目目录开工，不需要再复制第一阶段代码。包内不包含 .git、构建产物或个人凭据，只有预置演示账号。包内两份 Word 位于 docs/handoffs：先看分工表，再按执行指南的 8 步推进。

A 只改两个文件：
- src/client/client.c：8 个命令、输入与结果展示。
- docs/handoffs/stage2-a-delivery.md：完成后新增，记录用法、检查结果和问题。

B 的公共接口、编解码、模拟服务和测试脚本已包含并验证。开工包内的交互客户端仍只有登录等第一阶段命令，需由 A 补齐；包内正式 C 服务器只支持登录。仓库中的 B 业务服务器现已完成并通过 [服务器检查](results/stage2-server-checks.md)，公共接口保持兼容；本文描述原开工快照；当前仓库已接入 A 的交付并完成 [第二阶段验收](results/stage2-checks.md)，运行当前代码请见 [阶段交接](stage2-handoff.md)。

准备环境：C11 编译器、Make、Python 3、POSIX 终端。macOS 可使用现有开发工具；Windows 使用 WSL 内的 Linux 终端。已实测 macOS arm64；Linux/WSL 尚未实测。Python 工具仅使用标准库，不需要 pip 安装。

收到包后，在项目根目录依次执行：

    python3 scripts/verify_starter.py
    make
    make test-stage1
    sh scripts/test_stage2_client.sh

开发测试服务（终端 1 保持运行）：

    python3 scripts/stage2_mock_server.py --port 24022 --seed-demo

客户端（终端 2；多个账号可另开终端）：

    ./bin/mcm-client 127.0.0.1 24022

账号：demo_seller / demo_buyer1 / demo_buyer2；密码均为 demo123。输入 login，再按提示输入账号密码，status 查看会话，quit 退出。当前包输入 post 等命令提示不支持是预期状态，这正是 A 要补齐的部分。

模拟数据：商品 1～11 属于卖家 1；报价 1/2 是两个买家对商品 1 的待处理报价。服务重启即重置；不带 --seed-demo 则从空业务数据开始。可先让卖家拒绝报价 2、接受报价 1，卖家和买家 1 分别确认。开工包的业务开发连接 24022；包内正式服务器 24020 仅支持登录。

具体函数、初始化示例、参数和输出标记全部见 docs/stage2-client-api.md。需要复用原登录的 fd、reader、next_id、session；业务接口已经管理请求编号，调用后不要再手动加一。

完成 8 个命令后运行：

    make test-stage1
    make test-sanitize
    sh scripts/test_stage2_client.sh --require-cli
    sh scripts/test_stage2_client.sh --sanitize --require-cli

不加 --require-cli 只验证 B 的开工依赖；加上后才驱动 A 的业务交互。未实现交互时会以退出码 2 提示 PENDING A CLI。请如实记录失败或未运行项；公共库或测试工具问题由 B 处理。

最终一次交付上述两个文件，写明开工包版本、使用环境、命令用法和实际测试结果。包中没有 Git 历史，直接交文件即可，不需要先切换分支或退回旧提交。后续合并、真实 C 服务器联调和收尾均由 B 完成。

测试证据：docs/results/stage2-starter-checks.md。PACKAGE_MANIFEST.json 记录此次快照每个交付文件的 SHA-256；verify_starter.py 用它检测解压遗漏或文件变化，适合开工前使用。
