# 墨蓝、瓷白与香槟金 · 2026-11-21

用户确认第一套配色后，先备份，再修改增强版网页。备份位置：`../backups/mcm-before-navy-20261121-235036`（相对增强版仓库根目录）；完整恢复方法见该目录 README.txt。

源码只修改 web/src/style.css、web/src/HandMarked.tsx、web/index.html。Rough Notation 继续直接复用，通过 CSS --gold 读取标记颜色。按钮墨蓝 #20354D、页面瓷白 #FAFAF7、细节香槟金 #B6A078、价格底色 #EFE9DD；弱化卡片边框和偏移硬阴影。布局、依赖锁文件、API、图片识别/发布/交易逻辑都保持原样。

原仓库 569 个基线文件不变；增强版 783 个既有非 Web 基线文件不变。A 第四阶段交付仍按原清单继续，本轮不构成其第四阶段验收。

生产构建和既有 4 项草稿测试通过。浏览器验证真实列表、照片上传、本地 Qwen 起草及手改标题保留；1280 px 桌面与 390 px 手机页面无横向溢出，控制台未记录 error。本轮是配色修改，没有再次提交测试商品、重跑后端 sanitizer。对比度检查：白字/主按钮 12.52:1，价格文字/浅香槟底 10.35:1，次要文字/背景 5.19:1。

预览使用独立 `data/runtime/navy-preview-20261121` 数据副本，图片为合成演示插画；原默认业务数据保持不变，预览进程已停止。双击原来的启动增强版.command 即可看新样式。截图相同数据可用 `.venv/bin/python scripts/run_web_demo.py --data-dir data/runtime/navy-preview-20261121` 启动。

截图：screenshots/navy-palette/market-desktop.jpg、publish-desktop.jpg、market-mobile.jpg、publish-mobile.jpg。
详细记录：navy-palette-validation.json。
