# 第三阶段开工入口

包版本：S3-B1-20261118。基线提交：5bd231307035f9cf45f43d790ecf8b1d83ce3721。
本包为该提交上的工作目录快照，包含未提交的第三阶段依赖和分工文档；准确内容以 PACKAGE_MANIFEST.json 的 SHA-256 清单为准，不声称包内容已在 Git 提交。

解压保留顶层 mcm-stage3-A-S3-B1-20261118，在含 Makefile 的根目录运行。环境：C11/POSIX、Make、Python 3 标准库；ASan/UBSan 需编译器支持。macOS 或 Linux 可用，Windows 用 WSL。无需 pip、正式服务器或互联网。

```sh
python3 scripts/verify_stage3_package.py
make all udp-listener
make test-stage3-deps
make test-stage3-deps-sanitize
```

先校验再改文件。预期 PASS S3-B1-20261118 和文件数；依赖测试分别显示 PASS UDP codec、PASS UDP tools。骨架能编译，help 可用；直接启动返回 2、输出 UNIMPLEMENTED 属于尚待实现状态，不代表监听器验收成功。

阅读 docs/stage3-interfaces.md 和 docs/handoffs/A同学第三阶段执行指南.docx。A 只修改 src/client/udp_listener.c 与 docs/handoffs/stage3-a-delivery.md，完成 TODO A1..A5。其余依赖、测试、构建及服务器归 B。接口问题写入交付说明，不自行另改协议。

完成 A 的实现后再执行完整验收（骨架当前应失败，脚本不跳过）：

```sh
make test-stage3-listener
make test-stage3-listener-sanitize
make test-stage2
make test-stage2-sanitize
```

监听器验收预期 PASS A listener，覆盖参数、占用、默认端口、25 组报文、坏包后恢复、重复乱序、信号和重绑；只证明本机回环。默认 24021 必须空闲，不能跳过占用检查。普通与 sanitizer 分开运行，无需在 A 开发前执行完整功能检查。

手动演示在两个终端运行：

```sh
./bin/mcm-udp-listener --bind 127.0.0.1 --port 24021
python3 scripts/stage3_udp_sender.py --host 127.0.0.1 --port 24021 --scenario all
```

广播方法见接口说明，未实际运行时写“未运行”。测试实况见 docs/results/stage3-starter-checks.md。B 后续负责快照与正式发送、联调、广播/跨机器条件验证、兼容与收尾；本次不包含第四阶段。

A 一次性交付：填好说明，从项目根目录运行以下命令，只打包约定两文件并保留层级；不要发送整个开工包或 build/bin。

```sh
python3 scripts/package_stage3_a.py ../stage3-A-delivery.zip
```

也可交只改两文件的分支及提交号；本次不要求提交或推送。B 接入后负责后续适配，不要求 A 再正式交付。

完整包外部校验：在 ZIP 所在目录，macOS 用 shasum -a 256 -c mcm-stage3-A-S3-B1-20261118.zip.sha256；Linux 可用 sha256sum -c 同名文件。解压后再次运行 verify_stage3_package.py。清单不自包含自身，ZIP 外部校验覆盖清单；摘要用于检错，不是签名。
