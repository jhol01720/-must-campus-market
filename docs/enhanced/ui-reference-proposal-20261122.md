# A 版之后的开源设计参考 · 2026-11-22

用户已批准并完成 A：墨蓝外背景、瓷白主页面、灰鼠尾草绿点缀，保留原商品插画。本文最初是研究提案，目标是减少重复装饰和组件模板感，保留直接搜索、上传、填写、发布的低操作成本。

后续状态：用户查看并批准标题区和商品卡片示意图，这两处已按确认稿落地，见 [目录式排版与验收](catalogue-layout.md)，未新增依赖。侧栏、提醒及发布页的进一步调整仍未实施；下文候选表保留最初建议。

## 候选与实际借法

| 项目 | 本次核对来源 | 值得借鉴的地方 | 拟适配到本项目 |
| --- | --- | --- | --- |
| Ghost Source，MIT | [仓库](https://github.com/TryGhost/Source)、[官方演示](https://source.ghost.io/)、[样式目录](https://github.com/TryGhost/Source/tree/main/assets/css) | 用字体大小、留白和细分隔线建立内容层次，图片和文字不用层层盒子包围 | 压缩首页口号区；保留一句校园文案，降低重复标题的字重；手绘标记最多保留首页一处。发布标题改为直接的“发布闲置”。按现有 DOM 适配选中的 CSS 规则，保留复制片段的 MIT 归属。 |
| Medusa DTC Starter，MIT | [现行仓库](https://github.com/medusajs/dtc-starter)、[商品目录](https://next.medusajs.com/dk/collections/clothing)、[前端目录](https://github.com/medusajs/dtc-starter/tree/main/apps/storefront) | 商品图是主角，文字位于图下方，侧栏简洁，装饰不会盖过物品 | 只给图片区浅底和小圆角；弱化卡片整圈边框，让文字落在瓷白页面上；名称与价格作为第一层，描述、卖家与状态作为第二层。保持三列/手机两列、原图片比例与原图文件。保留标题换行和键盘焦点。 |
| Karakeep，AGPL-3.0 | [仓库及许可证](https://github.com/karakeep-app/karakeep)、[官方截图](https://docs.karakeep.com/getting-started/screenshots/) | 侧栏分组、搜索入口、次要操作的层次 | 仅参考导航和信息组织，作为辅助参考，不作为整套视觉模板，也不直接搬其 AGPL 代码。范围筛选和预算更紧凑；心愿提醒默认的小提示维持可关闭，用真实交易状态和现有内容丰富页面。 |

Medusa 旧仓库 nextjs-starter-medusa 已归档，官方 README 指向 DTC Starter；演示站的 Source code 也指向 DTC Starter，因此后续复用以现行仓库为准。现场演示的 All products 有一件商品缺图，服装目录截图用于观察布局，不把演示数据质量当成我们的实现要求。

本轮查看了 Shopify Dawn，但其 LICENSE.md 限定 Shopify 使用场景，未纳入可搬用源码的候选：[许可原文](https://github.com/Shopify/dawn/blob/main/LICENSE.md)。

## 建议先改的四处

1. **标题区**：减少上下空白和反复出现的“宣传语＋手绘下划线”。首页保留一处个性；发布页采用明确动作标题，表单说明平铺在字段附近。
2. **商品卡片**：减少包边和大面积纯白卡底；原插画、名称、价格形成主次。交易状态继续常显，商品仍整齐排列，便于横向比较；不使用随机错落的瀑布流。
3. **侧栏与提醒**：保留现有筛选数量、预算、可关闭心愿提示。降低提醒的视觉面积，按钮文案直说作用，例如“到货提醒”；不增加新步骤。
4. **发布表单**：借用同一套细线和间距，弱化照片区与字段区的“大盒子”感；AI 辅助保持照片下方的一条状态提示。延续已接入的字段反馈、手改保护与手填降级。

第一批建议只做标题区和商品卡片，让用户看实际效果后再决定侧栏和表单细调。所有改动继续放在增强版 web 层，不新增 A 所需交付字段、接口、协议或后端要求，不引入付费服务。

## 复用边界

已经接入的 Lightbox、Radix Dialog、Lucide、Sonner、AutoAnimate 继续直接复用。Ghost 是 Handlebars 主题，Medusa 是带商用购物流程的 Next.js 前端；不能把完整项目无适配地装进现有 Vite/C React 项目。后续优先摘取兼容的纯展示组件和样式，接到已有商品数据及事件；具体复制文件须固定版本并保留许可证。本次只核对了项目、官方演示和目录，尚未完成逐文件移植评估。

这里的“减少 AI 风格”指减少视觉套式，不能据页面外观判定项目是否使用 AI 编写。

## 实际图片

本次第三方页面截图在工作区 `project/ui-reference-review/`：

- ghost-source-desktop.jpg：官方演示首页。
- medusa-clothing-desktop.jpg：官方演示服装目录。
- karakeep-official-screenshot.jpg：官方文档提供的应用截图，非本机自建实例。

最终 A 版首页和发布页截图在本目录 `screenshots/navy-frame/`。第三方图片仅用于参考说明，没有加入应用资产。
