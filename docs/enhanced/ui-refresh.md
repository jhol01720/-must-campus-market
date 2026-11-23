# 首页与发布页视觉改版 · 2026-11-21

本轮只实现首页、发布页及它们共用的导航/基础样式。业务协议、C 服务、网关、识图逻辑、原测试和 A 的第四阶段交付内容均未调整。新增的是前端 Rough Notation 依赖及小型 React 生命周期封装。

## 备份与恢复

改版前备份：`../backups/mcm-before-ui-20261121-222955/source`（相对增强版仓库根目录）。已校验 794 个备份文件。包含原构建、业务快照、上传图片和验证记录；不重复存储 node_modules、.venv、.tools 模型/运行包及 Git 元数据。

如果只回退界面：停止增强版服务，把当前 `web` 目录改名留存，再把备份中的 `source/web` 整个复制回本仓库，执行 `npm --prefix web ci`。不要只覆盖同名源码，否则新增文件可能残留。原备份的 `web/dist` 可直接预览，也可重新构建。不要回退业务快照来回退样式。

## 复用来源

- **Gumroad**：https://github.com/antiwork/gumroad 。参考紧凑搜索导航、清晰边框、商品图片与价格标签的视觉关系；未拷贝其品牌字体、商标或商品素材，也未引入 Rails 后台。
- **Mercur**：https://github.com/mercurjs/mercur 。参考筛选侧栏和商品目录排版；未复制旧归档前端的代码或引入 Medusa/Next.js。
- **Rough Notation 0.5.1**：https://github.com/rough-stuff/rough-notation 。直接安装并锁定开源包，`HandMarked.tsx` 只管理 React 挂载与清理。实际下划线绘制、窗口尺寸更新由库提供，关闭绘制动画。MIT 原文保存在 `web/public/third-party/rough-notation-LICENSE.txt` 并随构建分发。
- 继续复用原有 React、Radix Dialog、Lucide、Sonner、AutoAnimate 和现有 Publish 状态处理。没有新增付费 API 或云端服务。

## 页面变化

首页采用暖白、墨色和黄色价格标签。搜索上移至顶部，桌面侧栏提供既有的商品范围/预算/心愿入口，右侧为三列商品；手机变为两列，筛选保持直接可用。移除了原大幅营销区和装饰购物袋。商品计数来自真实查询结果，未硬编码展示数据。

发布页桌面采用照片与信息并列，手机上下排列。第一张照片作封面，保留添加、移除、设封面、重新识别操作。识图状态收为一行，价格和提交更突出。原字段手改保护、过期识图丢弃、手填降级和写入结果不确定保护继续使用原逻辑。

## 验证

- TypeScript + Vite 生产构建通过；既有 4 项草稿保护测试通过。
- 使用独立 `data/runtime/ui-preview-20261121` 数据副本，真实 C 服务与网关运行。
- 浏览器完成照片上传、本地 Qwen 自动起草、识图期间手改标题保留、提交商品、刷新后回查。
- 关键词筛选、最高价筛选、全部/可交易/我的发布计数、商品详情与交易页入口检查通过。
- 320 px、390 px 和 1280 px 检查无横向溢出；手机发布表单可用；最终前端控制台无 error 日志。
- 哈希核对原仓库 569 个基线文件全部不变；除文档索引更新外，增强版 777 个既有非 Web 文件全部不变。原默认演示数据也未变化。
- 本轮没有修改后端，因此未重复整套 C sanitizer 验收；A 第四阶段完整验收仍待其正式交付，不能把这次 UI 验证视为第四阶段验收。

机器可读记录：`ui-refresh-validation.json`。

## 查看

双击增强版根目录 `启动增强版.command`，打开 http://127.0.0.1:8000 ，使用公开演示账号登录。默认数据仍是原来的两件演示商品；本次第三件杯子仅在独立 UI 验证副本中。

如需查看与截图相同的三件演示数据，执行 `.venv/bin/python scripts/run_web_demo.py --data-dir data/runtime/ui-preview-20261121`。不能和默认启动器同时占用同一端口。测试预览服务在本轮结束时已停止。

截图均来自实际运行网页，物品图片为先前的合成测试插画，非实拍商品：

- `screenshots/ui-refresh/market-desktop.jpg`
- `screenshots/ui-refresh/publish-desktop.jpg`
- `screenshots/ui-refresh/market-mobile.jpg`
- `screenshots/ui-refresh/publish-mobile.jpg`
