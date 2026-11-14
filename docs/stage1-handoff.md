# 第一阶段交接：连接与登录

2026-11-14，第一阶段已完成 macOS 本地技术验收。现在可启动一个 C 服务器和三个 C 客户端，完成登录、重复登录拒绝、断线重登、错误提示及会话查询。商品、报价、交易、持久化和 UDP 属于后续阶段。

## 手动运行

在仓库根目录执行：

```sh
make
./bin/mcm-server
```

另开三个终端，分别在同一仓库根目录运行：

```sh
./bin/mcm-client 127.0.0.1 24020
```

每个客户端输入 `login`，按提示分别填写下表账号；密码在交互终端中隐藏。成功后保持终端打开，再登录其他账号。

| 角色 | student_id | password | user_id |
|---|---|---|---:|
| 卖家 | demo_seller | demo123 | 1 |
| 买家 1 | demo_buyer1 | demo123 | 2 |
| 买家 2 | demo_buyer2 | demo123 | 3 |

客户端命令：`login` 登录或重试，`status` 查看当前连接的会话，`help` 查看帮助，`quit` 关闭连接。成功输出 `LOGIN_OK session_id=... user_id=... request_id=...`；失败输出 `LOGIN_ERROR code=... message=...`。密码错误后可以在同一连接重新 login，客户端自动使用新的 request_id。已登录连接再次登录会得到 1005，并保留原会话。

第四个客户端登录同一卖家会得到 1003；卖家退出、服务器处理断线后可再次登录并获得新 session_id。Ctrl-C 或输入 EOF 可退出客户端，服务器用 Ctrl-C 停止。

可修改端口和等待期限，例如服务器执行 `./bin/mcm-server 24030`，客户端执行 `./bin/mcm-client 127.0.0.1 24030 3000`。客户端只接收数字 IPv4 地址；timeout_ms 范围 1–60000，默认 3000。期限覆盖每次连接或一次登录请求的完整收发，普通命令输入不计入该期限。

连接断开、超时、半帧 EOF、响应 request_id/类型不符或非法负载会显示错误并退出，不自动重连或重放。无效/超长输入会提示重新输入，不静默截断，也不会消耗请求编号。

## 公共接口与服务器边界

| 文件 | 作用 |
|---|---|
| protocol.h / protocol.c | 既有 9 个登录消息编解码/校验函数，线格式保持不变 |
| frame.h / frame.c | 固定 4112 字节缓冲；先校验完整头，再接收有界负载；每次返回一帧及已消费长度 |
| net_io.h / net_io.c | 非阻塞 socket、数字 IPv4 连接、完整发送、收取一帧、单调时钟绝对期限 |
| market.h | 第一阶段共享的连接会话模型；两端使用 session_id/user_id |
| src/client/client.c | 交互式 C 登录客户端，核对响应关联关系并维护连接身份 |

调用 `mcm_frame_reader_init` 后可多次 `mcm_frame_feed`。输入有多帧时，按 consumed 继续喂入剩余数据；残片留在 reader。非法头使 reader 进入失败状态，需要重新初始化；未知消息类型由调用方判断。

公共 IO 的 fd 必须经过 `mcm_socket_prepare`；`mcm_tcp_connect` 已自动准备。`mcm_send_all` 失败时报告实际已发送字节；`mcm_recv_frame` 保留超时前收到的残片，并区分干净 EOF 与截断帧。绝对 deadline 不因 EINTR/EAGAIN 或分片重置。接收精确读取一帧，把后续帧留在 socket 中。

这些等待式接口供客户端使用。服务器继续使用原非阻塞收发状态机，不能在 select 回调中调用 mcm_send_all 等待全部数据。

## 自动验收

```sh
make test-stage1       # 等同 make test，含真实 C 客户端联调
make test-sanitize     # ASan/UBSan，发现错误立即失败
```

单独定位：`make test-frame`、`make test-net-io`、`make test-client`。详细结果见 [第一阶段测试记录](results/stage1-checks.md)。测试只操作自己的子进程和本机临时端口，结束后清理。

## 第一阶段贡献记录

记录范围为第一阶段“连接与登录”，截至 2026-11-14。按承担模块及阶段交付结果汇总。

| 成员 | 第一阶段贡献 |
|---|---|
| A 同学 | 提供公共协议编解码实现，包含 9 个编解码与校验函数；提供协议单元测试、登录样例、样例生成与检查脚本，以及检查记录模板。 |
| B 同学 | 完成 select 多客户端服务器、连接管理、非阻塞收发队列、账号与会话、重复请求处理；完成公共帧解析、超时 IO、C 登录客户端和共享会话模型；负责公共接口对接、Makefile 与构建接入、协议及客户端和服务器测试、第一阶段联调验收与运行文档整理。 |

第二阶段按 [需求说明](requirements.md) 推进，先完成“发布商品 → 查询商品列表”，再逐步增加报价与交易。
