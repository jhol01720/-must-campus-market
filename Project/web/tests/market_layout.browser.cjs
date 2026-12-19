const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");

module.exports = async function verifyMarketLayout(context) {
  const page = await context.newPage();
  const items = [
    { item_id: 13, title: "宿舍台灯", description: "灯罩边缘有轻微划痕", price_cents: 8000, city: "macau_campus", images: ["lamp"] },
    { item_id: 12, title: "网络编程教材 TCP/IP Sockets in C 第二版，附课堂笔记", description: "少量铅笔笔记", price_cents: 9999800, price_max_cents: 9999999, pricing_mode: "expected", city: "zhuhai", images: ["book"] },
    { item_id: 11, title: "陶瓷杯", description: "杯口无缺口", price_cents: null, city: "macau_offcampus", images: ["mug"] },
  ].map(item => ({ seller_id: 2, state: 1, ...item }));

  const home = "https://market.test/";
  const quote = { offer_id: 25, item_id: 13, state: 1, price_cents: 7000, buyer_id: 9, trade_id: 0 };
  const messages = [
    {id: 1, sender_id: 9, text: "台灯可以 70 吗？"},
    {id: 2, sender_id: 2, text: "可以，周五在校内交接。"},
  ];
  await page.route("**/api/catalog?**", route => route.fulfill({json: {items, next_before: 0}}));
  await page.route("**/api/images/*", route => {
    const name = new URL(route.request().url()).pathname.split("/").pop();
    return route.fulfill({path: path.resolve(__dirname, "../../tests/enhanced/fixtures", name + ".jpg"), contentType: "image/jpeg"});
  });
  await page.route("**/api/exchanges", route => route.fulfill({json: {items, incoming: [quote], outgoing: [], trades: []}}));
  await page.route("**/api/offers/25/conversation?**", route => {
    const after = Number(new URL(route.request().url()).searchParams.get("after"));
    return route.fulfill({json: { ...quote, seller_id: 2, offer_state: 1, item_state: 1, version: 1, trade_state: 0,
      buyer_agreed: true, seller_agreed: false, more: false, messages: messages.filter(m => m.id > after),
      agreement: { version: 1, promised_specs: "照明正常", defects: "灯罩边缘有轻微划痕", return_24h: false },
    }});
  });

  const evidence = process.env.MCM_LAYOUT_EVIDENCE;
  if (evidence) await fs.mkdir(evidence, {recursive:true});
  try {
    for (const [width, cols] of [[1536,3],[1440,3],[1220,3],[820,2],[390,1],[320,1]]) {
      await page.setViewportSize({width, height: width === 1536 ? 1024 : width > 900 ? 900 : 844});
      await page.goto(home);
      const cards = page.locator(".product-grid .product-card");
      await cards.last().waitFor();
      const nav = page.getByRole("navigation", {name:"主导航"});
      await nav.getByRole("button", {name:"我的心愿", exact:true}).waitFor();
      const sections = page.getByRole("group", {name:"集市栏目"});
      await sections.getByRole("button", {name:"同学在找", exact:true}).waitFor();
      await sections.getByRole("button", {name:"我的发布", exact:true}).waitFor();
      if (width > 960) {
        const account = await nav.getByLabel("账户菜单").boundingBox();
        const search = await page.getByRole("search").boundingBox();
        assert.ok(account.x + account.width <= search.x, "Account menu must clear the search field");
      }
      if (width === 1536) {
        assert.equal(await page.locator("html").evaluate(el => getComputedStyle(el).backgroundColor), "rgb(238, 244, 248)");
        const photo = await page.locator(".product-visual").first().boundingBox();
        assert.ok(Math.abs(photo.y - 333) <= 2 && Math.abs(photo.height - 202) <= 2);
      }
      const geometry = await cards.evaluateAll(nodes => nodes.map(card => {
        const box = node => node.getBoundingClientRect();
        const title = box(card.querySelector("h3")), price = box(card.querySelector(".price-tag"));
        return {x:box(card).left, y:box(card).top, right:box(card).right, titleEnd:title.right, priceX:price.left, priceEnd:price.right};
      }));
      assert.equal(geometry.filter(c => c.y === geometry[0].y).length, cols);
      for (const card of geometry) {
        assert.ok(card.titleEnd <= card.priceX && card.priceEnd <= card.right);
        assert.ok(card.right - card.priceEnd < 21, "Price should follow the right edge of its card");
      }
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      await page.evaluate(() => document.fonts.ready);
      if (evidence && [1440,390].includes(width)) await page.screenshot({path:path.join(evidence, 'market-' + width + '.png'),fullPage:true});

      await page.getByRole("button", {name:"我的交易",exact:true}).click();
      await page.getByRole("button", {name:"聊一聊",exact:true}).click();
      const sheet = page.getByRole("region", {name:"交接单"});
      await sheet.getByRole("button", {name:"确认 MOP 70"}).waitFor();
      assert.equal(await sheet.locator(".sheet-confirmations .confirmed dt").innerText(), "买家");
      const chatBox = await page.locator(".message-pane").boundingBox();
      const sheetBox = await sheet.boundingBox();
      const mark = await sheet.locator(".handover-mark").boundingBox();
      const paper = await sheet.locator(".sheet-paper").boundingBox();
      assert.ok(mark.y + mark.height + 8 <= paper.y, "Pictogram must fit inside the blue band");
      if (width === 1536) {
        assert.equal(await sheet.evaluate(el => getComputedStyle(el).backgroundColor), "rgb(218, 231, 239)");
        assert.equal(await page.getByRole("dialog").evaluate(el => getComputedStyle(el).backgroundColor), "rgb(238, 244, 248)");
        assert.ok(Math.abs(sheetBox.y - 207) <= 2 && Math.abs(chatBox.height - sheetBox.height) <= 1,
          `交接单顶部 ${sheetBox.y}，对话与交接单高度 ${chatBox.height} / ${sheetBox.height}`);
      }
      if (width > 760) assert.ok(sheetBox.x >= chatBox.x + chatBox.width);
      else assert.ok(sheetBox.y >= chatBox.y + chatBox.height);
      assert.ok(await page.getByRole("dialog").evaluate(el => el.scrollWidth <= el.clientWidth + 1));
      if (evidence && [1440,390].includes(width)) await page.screenshot({path:path.join(evidence, 'conversation-' + width + '.png')});
      await page.keyboard.press("Escape");
      await page.getByRole("dialog").waitFor({state:"hidden"});
    }
  } finally {
    await page.close();
  }
};
