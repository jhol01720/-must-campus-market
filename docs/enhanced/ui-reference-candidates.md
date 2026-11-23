# 下一轮 UI 复用候选 · 2026-11-21

本轮仅研究以下候选，未接入代码或新增依赖。统一保留墨蓝、瓷白、香槟金外观，并使用原有业务接口。

| 项目 | 已核对来源 | 适合借鉴的部分 | 接入判断 |
| --- | --- | --- | --- |
| Coss UI（原 Origin UI，Cal.com 官方设计系统） | https://github.com/cosscom/ui 、https://coss.com/ui | Field/Form 的标签与错误反馈、Input Group、Empty、Sheet | MIT；从独立组件选取，评估 Base UI/Tailwind 依赖，适配当前 React/CSS，不整体迁移 |
| Yet Another React Lightbox | https://github.com/igordanchenko/yet-another-react-lightbox 、https://yet-another-react-lightbox.com/examples | 商品大图、手机滑动、缩放和缩略图 | MIT，README 明确支持 React 19；最适合直接安装并连接当前 images 数组 |
| Twenty | https://github.com/twentyhq/twenty/blob/main/DESIGN.md | 克制的信息层级、轻边框、交易列表及筛选组织 | 先参考设计规则；页面适配现有状态，不引入 CRM 后台 |
| Papermark | https://github.com/papermark/papermark/blob/main/components/documents/add-document-modal.tsx | 上传入口、选中文件、处理中/失败反馈及提交状态 | 先参考上传流程；沿用本地上传网关，不引入其存储、支付和账户体系 |

优先顺序：商品看大图，其次发布表单与字段反馈，再整理我的交易。未来如复制大型产品源码，须核对具体文件许可并保留来源；本轮不将这些产品的全部代码视为 MIT。
