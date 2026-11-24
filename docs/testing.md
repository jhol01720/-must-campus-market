# 测试方法与结果

## 从项目根目录复现

先按 [运行指南](running.md) 安装依赖并构建。测试使用独立的临时端口和数据目录，不操作日常 Demo 数据。

```sh
make test-core
make test-core-sanitize
.venv/bin/python -m pytest tests/enhanced -q
MCM_TEST_SERVER=build/tests/server-sanitize MCM_TEST_CLIENT=build/tests/client-sanitize .venv/bin/python -m pytest tests/enhanced -q
npm --prefix web test
npm --prefix web run build
```

`test-core` 汇总核心 C、协议、CLI、UDP、保存恢复和并发回归；`test-core-sanitize` 用 ASan/UBSan 检查对应 C 构建。内部测试文件名和目标名保留，以保持测试追溯。网页行为以当前接口用例为依据。

## 当前网页用例

18 项联调启动真实 C TCP 服务，通过 ASGI HTTP 接口检查：注册、图片归属、心愿匹配和去重、分页、持久化、咨询改价、过期版本拒绝、双方同意、取消和重新上架、角色权限、完成与取消竞争、CLI 互通及模型失败手填。

其中 20 买家用例先同时报价，再由卖家分别同意，最后让 20 名买家同时同意自己的报价；检查仅一笔预留交易、其余竞争失败、重复请求仍返回同一交易、卖家无法代替买家完成。它直接验证当前交易规则。

## 已记录的结果

- [2026-11-24 功能实测](results/ppt-current-20261124.md)：18/18 普通及内存检查联调、核心回归、4/4 前端测试、构建和两张实拍图的真实本地识别。
- [仓库整理后干净目录复验](results/repository-cleanup-20261124.md)：依赖安装、编译、测试和实际 HTTP 启动结果。

每份记录注明环境、命令、源码和原始日志。接口测试不等于浏览器自动点击；模型返回合法草稿不等于识别准确率或商品安全鉴定；本机回环结果不推断为跨机器测试。
