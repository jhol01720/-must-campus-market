# B 增强开发 / 2026-11-21

2026-11-22 后续状态见[第四阶段接入验收](../handoffs/stage4-a-delivery.md)。以下记录保留 11 月 21 日当时的范围和结果。

原仓库完全保留；本副本基于原工作树（包含未提交的第四阶段 B 工作），分支 feature/b-web-photos。原 HEAD b15139178d6f16d914491e681da07b5a70ad6909 不是完整开工内容。备份及哈希见项目上级 backups/LATEST-WEB-BACKUP.txt。

A 继续按 S4-B1 原合同交付，不修改 tests/test_stage4_concurrency.py、docs/handoffs/stage4-a-delivery.md、tests/results/stage4-a。B 负责全部增强及 A 交付后的兼容接入。第四阶段整体状态仍为待 A。

## 复用优先
- FastAPI/Pydantic/Uvicorn：HTTP、输入校验、会话接口与 ASGI 服务。
- Ollama 官方 Python SDK + 本地 Qwen3-VL 2B Instruct：直接使用开源模型和成熟推理服务。仅允许回环地址及本地模型，无云端接入、无密钥、无付费 API。用户在 2026-11-21 明确要求整个项目不使用付费服务。
- React、Radix Dialog：页面组件、键盘与模态对话框；Lucide 图标；Sonner 状态提示。
- AutoAnimate：照片、商品和通知的元素过渡，尊重减少动态效果。
- ai-marketplace-monitor：参考关键词/价格筛选与去重通知的流程；其 Facebook 抓取、外部通知和账户系统不符合本项目的 C 权威状态结构，不引入整套运行栈，不复制其源码。

来源：[Qwen3-VL](https://github.com/QwenLM/Qwen3-VL)、[官方 Instruct 模型](https://ollama.com/library/qwen3-vl:2b-instruct)、[Ollama SDK](https://github.com/ollama/ollama-python)、[ai-marketplace-monitor](https://github.com/BoPeng/ai-marketplace-monitor)、[AutoAnimate](https://auto-animate.formkit.com/)、[FastAPI 上传](https://fastapi.tiangolo.com/tutorial/request-files/)。具体安装版本记录在锁文件；新增原创代码集中在 MCM 协议桥接、C 扩展和页面业务组合。

## 实施顺序
1. 保存基线、复跑原 B 检查。
2. 冻结扩展，接通网页真实交易。
3. 图片上传、草稿与商品引用保存。
4. 页面动效、心愿与持久提醒。
5. 新旧回归与真实浏览器验收。

所有结果只按实际命令记录。没有真实模型成功时不能宣称 AI 联调通过；A 的测试不由本次代写。
