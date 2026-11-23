# 首页与发布页：墨蓝、瓷白与灰鼠尾草绿 · 2026-11-22

本轮依据用户确认的插画版示意图实现增强版首页和发布页。墨蓝 #20354D、瓷白 #FAFAF7、灰鼠尾草绿 #A6B3A4、提示浅底 #EEF1EC。随后按用户选择落地 A 方案：墨蓝总背景包住一整张瓷白页面，商品插画保持原样。本文记录该阶段；用户后来批准的标题与卡片更新见 [目录式排版](catalogue-layout.md)。[参考提案](ui-reference-proposal-20261122.md) 中其余区域的细调尚未实施。

## 备份与边界

修改前已保存 `../backups/mcm-before-sage-20261122-001325/source`（相对增强版根目录），821 个文件逐一核对。恢复方式见该备份 README.txt；只回退网页时整目录恢复 web，避免回退业务快照。

A 外框修改前另存 `../backups/mcm-before-navy-frame-20261122/web`，24 个文件核对通过，可独立回退到无墨蓝外框的灰绿版本。A 只修改 CSS、浏览器 theme-color 与构建产物；桌面外边距 28 px，手机 10 px。平板缩小标志字号，360 px 以下隐藏标志旁的重复文字，避免外框占用空间后挤压发布按钮。

原项目 569 个基线文件、deliverables 下 441 个交付文件全部未变化；增强版已有非 Web 文件在记录文档前均未变化。C 服务、网关、协议、默认 data/runtime/web、A 第四阶段交付清单和原插画文件均保持原样。不会要求 A 调整交付；本轮网页验收不构成 A 第四阶段验收。

## 实现与复用

- 首页保留真实搜索、预算和范围筛选，使用三列商品卡，手机两列；缩短图片区及卡片内间距，价格改为墨蓝文字，移除厚重价格底框。标志点、选中标记和手绘下划线使用灰绿。
- 商品图片直接使用原有引用和文件；没有用示意图生成的写实照片替换插画，也没有硬编码示意图中的商品数量。
- 发布页保留照片与表单左右排列、手机上下排列，MOP 为独立前缀，照片辅助填写状态放入浅灰绿小提示。提示可收起和展开，收起本身不取消识图。首页心愿提示收起也不取消任何订阅。
- 新增拖入照片入口，复用原 upload 处理、大小限制和上传接口，空文件列表直接返回。保留移除、封面、手填降级、手改字段保护、旧识图结果丢弃与发布不确定保护。
- **Yet Another React Lightbox 3.33.1**：直接复用缩放、键盘、焦点恢复、缩略图和触摸处理，按需加载，PhotoViewer.tsx 仅适配既有本地图片地址和中文文案。首页点图看大图，点卡片文字进入详情；详情看大图后关闭会回到原详情。MIT 许可原文在 web/public/third-party/yet-another-react-lightbox-LICENSE.txt，随生产构建分发。来源：https://github.com/igordanchenko/yet-another-react-lightbox ，文档：https://yet-another-react-lightbox.com/documentation 。
- 继续直接复用 Rough Notation、Radix Dialog、Lucide、Sonner 和 AutoAnimate；手绘标记改为读取语义变量 --accent。
- **Coss UI** 参考字段标签、说明及轻边框；**Twenty** 参考信息层次和分隔线；**Papermark** 参考清晰上传入口与内联状态。本轮使用现有 React/CSS 完成适配，未宣称整套引入它们，也未增加 Base UI、Tailwind、CRM 后台或付费服务。来源：https://coss.com/ui/docs/components/field 、https://github.com/twentyhq/twenty/blob/main/DESIGN.md 、https://github.com/papermark/papermark/blob/main/components/documents/add-document-modal.tsx 。

## 验证与查看

TypeScript/Vite 构建通过，既有 4 项草稿测试通过。安装时 npm audit 为 0 vulnerabilities。独立 data/runtime/sage-preview-20261122 从先前 navy-preview 副本创建，不动默认业务数据。

浏览器检查登录、筛选、提示收起/展开、上传原插画、本地 Qwen 填写描述、手改内容保护、字节超限提示、双图真实发布与刷新回查、图片缩放/切换/缩略图/Escape/焦点恢复、详情往返。发布后测试副本有 4 件商品；新增一件明确命名“灰绿改版验收样例”。最终 A 版首页桌面与手机截图均为 4 件。

首页在 320/390/768/1280 px、发布页在 320/390/1280 px 无横向溢出。最终控制台无 error/warn。未单独通过系统拖拽实际拖入文件，点击选择上传已验证；没有修改后端，未重复 C sanitizer。

A 外框完成后重新构建通过，并复核首页与发布页的 320/390/768/1280 px、标志和按钮间距、大图弹窗完整显示。再次上传原杯子插画，本地识图完成且手填标题/描述保留；此轮未再次提交商品。控制台无 error/warn。终检散列记录见 navy-frame-integrity.json，原项目与交付文件均无变化。

测试服务已停止。双击原来的 `启动增强版.command` 可打开新界面，仍使用原默认演示数据。若要看本轮测试数据：`.venv/bin/python scripts/run_web_demo.py --data-dir data/runtime/sage-preview-20261122`。不要与默认启动器同时占同一端口。

最终 A 版实际截图在 `screenshots/navy-frame/`：market-desktop.jpg、publish-desktop.jpg、market-mobile.jpg、publish-mobile.jpg，均已逐张查看。`screenshots/sage-palette/` 为前一版历史验收图；其中 market-desktop.jpg 捕获于列表入场动画期间，不作为有效验收图。机器可读记录见 sage-palette-validation.json。
