# 仓库整理后干净目录复验

日期：2026-11-24（Asia/Macau）。执行：Codex。环境：macOS 14.6.1 arm64、Apple clang 15、Python 3.12、Node.js 24.11.1。源码基于 `267914d586a6a48615da422dc29b486a477e3c64` 加本次整理，准确文件见 [测试源码 SHA-256](../../tests/results/repository-cleanup-20261124/tested-source-sha256.json)。

从待交付文件创建独立临时目录，没有复制原项目的虚拟环境、node_modules、C 二进制、网页构建产物或业务数据。按运行指南新建虚拟环境、安装锁定依赖、重新编译，再执行检查。

| 检查 | 结果 | 证据 |
|---|---|---|
| Python 3.12 环境与锁定依赖 | 通过 | [安装日志](../../tests/results/repository-cleanup-20261124/python-install.log) |
| npm ci | 通过 | [安装日志](../../tests/results/repository-cleanup-20261124/npm-install.log) |
| make all udp-listener | 通过 | [C 构建](../../tests/results/repository-cleanup-20261124/c-build.log) |
| TypeScript 与生产网页构建 | 通过 | [网页构建](../../tests/results/repository-cleanup-20261124/web-build.log) |
| make test-core | 退出码 0 | [普通回归](../../tests/results/repository-cleanup-20261124/core-normal.log) |
| make test-core-sanitize | 退出码 0 | [内存检查](../../tests/results/repository-cleanup-20261124/core-sanitize.log) |
| 当前网页接口与真实 C 服务 | 18/18 通过 | [普通联调](../../tests/results/repository-cleanup-20261124/web-api.log) |
| 同组接口与 ASan/UBSan C 构建 | 18/18 通过 | [内存检查联调](../../tests/results/repository-cleanup-20261124/web-api-sanitize.log) |
| 前端 Vitest | 4/4 通过 | [前端测试](../../tests/results/repository-cleanup-20261124/frontend.log) |
| 实际网页启动、交易与恢复 | 通过 | [HTTP 检查](../../tests/results/repository-cleanup-20261124/http-smoke.log) |
| HTTP 图片上传及真实本地 Qwen 草稿 | 通过 | [模型结果](../../tests/results/repository-cleanup-20261124/vision-http.json) |

## 实际 HTTP 启动检查

通过 `scripts/run_web_demo.py` 启动真实 uvicorn 和 C 服务，而不是仅使用 ASGI 测试传输。验证首页及生产 JS/CSS 返回 200；买卖双方登录、发布、咨询、消息、改价清除同意、拒绝过期版本、双方确认预留；卖家完成被拒、买家完成；取消后由卖家沿用商品编号重新上架。停止后重新启动相同临时数据，已完成和已取消的交易仍存在。停止后 HTTP 与 C 端口释放。

## 模型与验证边界

完整启动器使用已安装的本地 Ollama 和 Qwen 权重，未重新下载约 1.9 GB 模型。在干净项目中新建图片存储，经 HTTP 上传 `tests/enhanced/fixtures/book.jpg`，提交识别任务并查询到真实模型草稿。样本是合成测试图，仅证明真实本地推理链路，不是实拍识别准确率评估。此前两张实拍记录见 [功能实测](ppt-current-20261124.md)。

首次模型检查在网页刚就绪、Ollama 尚未监听时立即请求，返回可手填提示；[首次输出](../../tests/results/repository-cleanup-20261124/vision-http-first-attempt.log)保留。验证脚本等待模型 `/api/version` 就绪后通过。运行指南已说明模型启动与重试；未将此描述为生产代码修复。

首次 HTTP 检查脚本的客户端上下文使用错误已修正，见 [记录](../../tests/results/repository-cleanup-20261124/http-smoke-first-attempt.txt)。两次脚本调整都未改变产品行为。

本次未执行浏览器自动点击或 Windows/WSL 实机验证；网页启动与交互经真实 HTTP 检查。临时模型、网页和 C 服务均由本次启动器清理，日常演示数据未修改。

## 文档与归档

首页、运行、功能、协议与协作说明采用同一 Demo 规则；旧交付材料、历史测试输出、UI 试稿和打包工具已在本地按原路径归档并生成 SHA-256 清单。Git 提交历史和作者信息保留，贡献说明提供原件的固定提交链接。
