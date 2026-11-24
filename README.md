# MUST Campus Market

面向校园闲置交易的平台。把散落在宿舍群和树洞里的转让信息集中起来，方便按图片、描述和价格浏览，再与对方咨询议价、约定线下交接。

`main` 是完整 Demo 的唯一交付分支。项目包含 React 网页、FastAPI 网关、C11 / POSIX Socket 服务端、C 命令行客户端和独立 UDP 监听器。

[运行指南](docs/running.md) · [功能与交易规则](docs/features.md) · [架构与实现](docs/architecture.md) · [测试方法与结果](docs/testing.md) · [实际分工与开发来源](docs/contributions.md) · [Demo 视频](docs/demo.mp4)

![校园集市](docs/screenshots/market.jpg)

## 可以做什么

- 注册和登录；一个账号既能发布闲置，也能购买其他同学的商品。
- 发布商品、上传最多三张图片，查看详情、搜索和按预算筛选。
- 保存关键词和预算心愿，查看符合条件的新商品提醒。
- 先咨询再报价，双方可以聊天、改价和同意成交。
- 可选本地 Qwen 图片识别，辅助起草商品名称与描述；用户核对后发布。
- 保存账号、商品、对话与交易记录，服务重启后继续查询。

## 交易规则

**线上议价、线下付款。双方对同一报价都点“成交”后预留，线下交接后由买家点“交易完成”。**

改价会清除之前的同意，双方需要重新确认。预留不等于付款，网站不核实到账。预留后任意一方取消交接，商品下架；卖家可以沿用原编号重新上架，不会自动恢复在售。商品卡显示发布标价，交易记录显示双方同意的价格。

## 快速启动

需要 C11 编译器、Make、Python 3.12 和 Node.js 24。Windows 使用 WSL Ubuntu；Linux 另需 OpenSSL 开发库。首次安装环境见[运行指南](docs/running.md)。在项目根目录执行：

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r gateway/requirements.lock
npm --prefix web ci
make all udp-listener
npm --prefix web run build
.venv/bin/python scripts/run_web_demo.py --no-ai
```

浏览器打开 http://127.0.0.1:8000 。演示账号 `user1`、`user2`、`user3`，密码均为 `test123`；也可自行注册。多用户体验请使用不同浏览器身份。

`--no-ai` 只关闭本地图片识别，图片上传及交易功能照常使用。安装模型后去掉此参数即可启用识别。macOS 完成准备后也可双击 `启动Demo.command`。

按 Ctrl+C 停止；下次只需再次运行启动命令。业务数据和图片保存在 `data/runtime/web/`，不提交到 Git。

## 项目结构

| 路径 | 内容 |
|---|---|
| `web/` | React 页面与交互 |
| `gateway/` | HTTP 接口、会话、图片和本地模型调用，桥接 C TCP 协议 |
| `include/`、`src/common/` | 协议声明、编解码、帧解析与公共收发 |
| `src/server/` | 多连接管理、业务规则、快照保存与 UDP 事件 |
| `src/client/` | C 交互客户端、业务 API 和 UDP 监听器 |
| `tests/`、`scripts/` | 自动测试、启动和验证工具 |
| `docs/` | 当前功能、运行、实现、来源和实测说明 |

## 验证

```sh
make test-core
make test-core-sanitize
.venv/bin/python -m pytest tests/enhanced -q
npm --prefix web test
npm --prefix web run build
```

测试记录注明实际源码、环境和范围，见[测试说明](docs/testing.md)。网页交易结论以当前接口用例为依据；本地模型结果由独立推理检查记录。
