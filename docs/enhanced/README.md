# MUST Campus Market · B 增强开发

此目录是网页增强版。B 已将 A 的四组交易并发场景接入此副本，使用 S4-B1 冻结开工包的副本交叉验证。[第四阶段接入验收](../handoffs/stage4-a-delivery.md)

## 免费与本地

图片识别固定为 **Ollama + 本地 Qwen3-VL 2B Instruct**，没有付费 API、云端密钥或回退路径。网关只接受本机地址和指定本地模型；运行器设置 OLLAMA_NO_CLOUD=1。初始化需下载开源运行包和约 1.9 GB 模型，之后照片在本机推理，不要求联网。模型不随 Git 提交。

复用：React、Radix Dialog、Lucide、Sonner、AutoAnimate、FastAPI、Pydantic、Pillow、Ollama 官方 SDK；自写部分集中在既有 MCM 协议桥接、C 状态扩展和页面业务组合。ai-marketplace-monitor 参考条件匹配和去重流程，不引入其外部站点抓取系统。

## 首次准备

在此增强副本根目录执行：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r gateway/requirements.lock
npm --prefix web ci
make all udp-listener
npm --prefix web run build
.venv/bin/python scripts/setup_local_vision.py
```

macOS 安装脚本校验固定官方 Ollama 运行包的 SHA-256，不修改原仓库或系统服务；本地运行包在 .tools/ollama，模型在 .tools/models。固定使用官方 qwen3-vl:2b-instruct，避免默认思考标签耗尽短输出预算；已安装摘要见 tests/results/local-model-install.json。Ollama 自身首次运行可能创建用户目录 ~/.ollama 中的本地身份文件；项目不登录 Ollama 云服务。

其他系统安装官方 Ollama，并设置 MCM_OLLAMA_BIN 为其路径；使用本项目的 OLLAMA_MODELS 目录与本地地址准备 qwen3-vl:2b-instruct。C 验证范围与 Web/模型环境分别记录，不推断全平台模型可用。

## 启动与停止

这台 Mac 已完成首次准备，可在 Finder 双击仓库根目录的 **启动增强版.command**，然后在浏览器打开下方地址。也可以在终端执行：

```sh
.venv/bin/python scripts/run_web_demo.py
```

打开 http://127.0.0.1:8000 。运行器管理 C 服务（24030）、网关/静态网页（8000）以及需要时的本地模型服务（11435）。三者均与原 CLI 的默认 24020 数据隔离。Ctrl-C 停止本次启动的进程，保留业务和图片；不会停止原有服务。

公开演示账号：user1（卖家）、user2（买家一）、user3（买家二），密码均为 test123。同账号只允许一个有效 C 连接，多标签页共享一个 Web 会话。模拟多个用户可用不同浏览器身份；单浏览器依次退出、切换账号也能演示。不要同时用 CLI 与 Web 登录同账号。

可选参数：--data-dir 选择新的演示数据目录，--port / --tcp-port 更换网页及 C 端口，--no-ai 验证手填降级。不要删除旧数据来制造“恢复成功”。网关默认只监听回环，不开放到公网。

## 操作

- 集市搜索关键词及最高价；“有新货提醒我”保存心愿。
- Demo 发布页的照片可选，最多 3 张静态 JPG/PNG/WebP，每张最多 5 MB、2000 万像素。重编码移除元数据，长边缩至 1600 像素。视频与“至少一项图片或视频”规则仅列入期末完整版 E09，当前未实现。
- 选择照片自动调用本地模型生成可编辑标题与描述；手改字段不会被覆盖。价格自行填写。模型冷启动可能较慢，超时后可手填。
- 图片可移除、设为封面；换图后的旧结果被丢弃，成功发布后不接受迟到草稿。
- 所有账号都可以发布和报价，买卖身份取决于本单。可从商品详情点“先问问卖家”，也可直接报价。双方可在同一对话改价，改价后须重新同意。在“我的交易”打开“聊一聊”，均可先发文字或先点“成交”。仅当双方同意同一报价时，C 服务才预留商品。交接后由买家点“交易完成”。任一方也可取消待交接的交易，卖家可按原编号重新上架。
- 通知点 × 只关闭该条；“停止订阅”独立操作。离线期间的新商品提醒在重登后补拉。
- 12 秒定期查询负责恢复及页面更新，WebSocket 提示接口也已提供；当前页面用定期查询，不能宣称已依赖 WebSocket 实时推送。批量新商品先显示入口，不突然移动卡片。
- 一账号最多保存 16 条心愿（含停用）；启用只匹配之后的新商品。

标题 63、描述 255 为 UTF-8 字节限制；页面显示字节计数。超长模型输出失败降级，不静默截断。写请求结果不确定时先查询，发布表单阻止再次直接提交。

## 验证入口

本次真实结果及范围见 [验收记录](validation.md)。
课堂操作顺序见 [五分钟演示流程](demo-runbook.md)。

```sh
make test-stage4-b
make test-stage4-b-sanitize
.venv/bin/python -m pytest tests/enhanced -q
npm --prefix web test
npm --prefix web run build
# 本地 Ollama 已启动且模型已下载时：
.venv/bin/python scripts/check_local_vision.py
```

完整第四阶段入口为 `make test-stage4` 和 `make test-stage4-sanitize`。

模型 smoke test 的三张样例是明确标注的合成物品插画，仅证明真实本地推理及结构化草稿链路；不等于实拍识别准确率，期末的真实照片样本评测另行补齐。

## 数据与恢复

登录窗口的“注册账号”可创建本地账号并直接进入集市。录屏可继续使用预设账号。常驻增强版启动器保留数据；中期录屏启动器每次创建独立场次目录，账号与交易均存于对应场次的快照中。Linux 构建还需要 OpenSSL 开发库（Ubuntu 的 libssl-dev）。

默认业务数据：data/runtime/web/market.snapshot；图片：data/runtime/web/media；日志：data/runtime/web/logs。备份或迁移增强演示需同时保存快照和图片目录。完整线格式与 v1–v5 迁移规则见 protocol.md。

图片引用在 C 注册、绑定归属；发布时原子关联。上传时清理本人的超过 24 小时且未关联的临时图片；已关联引用由 C 拒绝删除。缺失文件显示占位，不改写交易。异常中断留下无法归属的孤儿文件需要人工核对，不能猜测后批量删除。

## 第四阶段接入记录

A 的准备包提供了 C01–C04 的脚本底稿和交付模板；B 完成接口适配、状态断言及实测。原 ZIP 单独归档。[源码、环境和运行日志](../handoffs/stage4-a-delivery.md)

## 首页与发布页改版

2026-11-21 完成第一轮 UI 改版，备份、复用来源、截图及验证范围见 [改版记录](ui-refresh.md)。

2026-11-22 按确认稿完成墨蓝＋瓷白＋灰鼠尾草绿首页/发布页，保留原商品插画并复用 Lightbox，随后落地 A 方案墨蓝外框，见 [改版与恢复记录](sage-palette.md)。

用户随后批准了标题区与商品卡片示意图，已完成 [目录式排版与验收](catalogue-layout.md)。

2026-11-22 完成 [发布页整理与外框轻渐变](publish-polish.md)：沿用现有字体及原插画，发布按钮仅在悬停／键盘聚焦时出现微光；Demo 发布规则保持不变。完整版计划书已补充由 B 承担的 E09 图片与视频发布、T13 验收及估算。此前 [开源设计参考与拟改动](ui-reference-proposal-20261122.md) 中其他未落实内容仍只是提案。

当前界面采用墨蓝同色渐变外框、实色瓷白顶栏和墨蓝按钮。图片上的状态签及封面控件使用半透明瓷白底。[首页实拍](screenshots/tonal-frame/market.jpg) · [发布页实拍](screenshots/tonal-frame/publish.jpg)
