const { chromium } = require("playwright-core");
const assert = require("node:assert/strict");
const {
  TEST_URL: DEMO,
  MCM_UX_SHOTS: OUT,
  PLAYWRIGHT_BROWSER_PATH,
} = process.env;
const run = async () => {
  const browser = await chromium.launch(
    PLAYWRIGHT_BROWSER_PATH
      ? { executablePath: PLAYWRIGHT_BROWSER_PATH }
      : { channel: "msedge" },
  );
  const errors = [];
  const btn = (p, n) => p.getByRole("button", { name: n, exact: true }).first();
  const click = (p, n) => btn(p, n).click();
  const field = (p, n) => p.getByLabel(n, { exact: true }).first();
  const mobile = { width: 375, height: 812 };
  const date = (n) =>
    new Date(Date.now() + 3600000 * (n + 8)).toISOString().slice(0, 16);
  async function login(name, screen = mobile) {
    const p = await browser.newPage({ viewport: screen });
    p.setDefaultTimeout(8000);
    p.on("pageerror", (e) => errors.push(e.message));
    await p.goto(DEMO);
    await btn(p, "登录逛逛").waitFor();
    assert.equal(
      await p.getByRole("complementary", { name: "商品筛选" }).count(),
      0,
    );
    await click(p, "登录逛逛");
    await click(p, name);
    await click(p, "确认登录");
    await btn(p, "账户菜单").waitFor();
    return p;
  }
  async function shot(p, id) {
    const overhang = await p.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    assert.ok(overhang <= 1, id + " 横向超出屏幕 " + overhang);
    if (OUT) {
      await p.waitForTimeout(290);
      await p.screenshot({ path: OUT + "/ux-" + id + ".png" });
    }
  }
  async function attempt(group, fn) {
    await fn();
    assert.deepEqual(errors, []);
    console.log("PASS", group);
  }
  const textbook = (p) =>
    p
      .getByRole("button", { name: /^课程教材，/ })
      .first()
      .click();
  try {
    const a = await login("stuA", { width: 1280, height: 850 }),
      b = await login("stuB");
    await attempt("D H I", async () => {
      const pictures = a.locator(".product-grid img.tile-photo");
      await pictures.nth(2).waitFor();
      await pictures.evaluateAll((images) =>
        Promise.all(images.map((image) => image.decode())),
      );
      assert.equal(
        await pictures
          .first()
          .evaluate((image) => getComputedStyle(image).objectFit),
        "contain",
      );
      await shot(a, "market");
      await textbook(b);
      await btn(b, "联系卖家").waitFor();
      await b
        .getByText("实物参考照 · 测试样品", { exact: true })
        .first()
        .waitFor();
      assert.equal(await b.getByText("AI 检测能力有限，见面时请核对实物和成色。", { exact: true }).count(), 1);
      await shot(b, "D0");
      await click(b, "联系卖家");
      await btn(b, "提出报价").waitFor();
      await shot(b, "D1");
      await field(b, "消息").fill("38 可以吗？");
      await click(b, "发送");
      await b.getByText("38 可以吗？", { exact: true }).waitFor();
      await click(b, "提出报价");
      await field(b, "报价（MOP）").fill("38");
      await shot(b, "D2");
      await click(b, "确认出价 MOP 38");
      await b.getByText("你已确认，等待对方确认。", { exact: true }).waitFor();
      assert.equal(
        await b.getByRole("button", { name: "已同意成交" }).count(),
        0,
      );
      await shot(b, "D3");
      await click(a, "我的交易");
      await btn(a, "进入对话").waitFor();
      await shot(a, "D4a");
      await click(a, "进入对话");
      await btn(a, "确认 MOP 38").waitFor();
      await click(a, "确认 MOP 38");
      await btn(b, "已收到物品，确认完成").waitFor({ timeout: 8500 });
      await shot(b, "D4b");
      await click(b, "提出见面约定");
      await field(b, "见面时间").fill(date(12));
      await field(b, "具体地点").fill("图书馆正门");
      await click(b, "提交约定");
      await btn(b, "确认时间和地点").waitFor();
      await shot(b, "D5");
      await click(b, "确认时间和地点");
      await btn(a, "确认时间和地点").waitFor({ timeout: 9000 });
      await click(a, "确认时间和地点");
      await b
        .getByText("见面已约定", { exact: true })
        .first()
        .waitFor({ timeout: 8500 });
      await shot(b, "D6");
      await click(b, "已收到物品，确认完成");
      await btn(b, "订单售后").waitFor();
      await shot(b, "H0");
      await click(b, "订单售后");
      await shot(b, "H2");
      const note = b.locator(".case-panel textarea");
      await note.fill("模拟检查缺页");
      await click(b, "反馈问题");
      await b.getByText("待协商", { exact: true }).first().waitFor();
      await b.locator(".case-panel select").selectOption("escalate");
      await shot(b, "H3");
      await note.fill("模拟双方无法达成一致");
      await click(b, "申请介入");
      await b.getByText("已申请介入", { exact: true }).first().waitFor();
      await shot(b, "H4");
      const z = await browser.newPage({
        viewport: { width: 1152, height: 800 },
      });
      z.setDefaultTimeout(5000);
      await z.goto(DEMO + "?portal=staff");
      await click(z, "获取验证码");
      await click(z, "填入");
      await click(z, "确认登录");
      await btn(z, "接手并查看").waitFor();
      await shot(z, "I1");
      z.on("pageerror", (e) => errors.push(e.message));
      await click(z, "接手并查看");
      await z
        .getByText(/案件 #1 · 已认领/)
        .first()
        .waitFor();
      await z.getByText("模拟检查缺页", { exact: false }).first().waitFor();
      await shot(z, "I2");
    });
    const r = await login("stuD");
    await attempt("C G drafts", async () => {
      await click(r, "发布闲置");
      assert.equal(
        await r.getByRole("checkbox", { name: "看图生成名称和简介" }).count(),
        0,
      );
      await field(r, "物品名称").fill("保留我的草稿");
      await shot(r, "draft1");
      await click(r, "借出／出租");
      await click(r, "返回发布闲置");
      await field(r, "物品名称").scrollIntoViewIfNeeded();
      await shot(r, "draft2");
      assert.equal(await field(r, "物品名称").inputValue(), "保留我的草稿");
      await field(r, "物品名称").fill("要保留的标题");
      await click(r, "搬离出清");
      await click(r, "‹ 返回发布闲置");
      assert.equal(await field(r, "物品名称").inputValue(), "要保留的标题");
    });
    await attempt("C J", async () => {
      await click(r, "‹ 返回首页");
      await click(r, "我的发布");
      await btn(r, "发布第一件闲置").waitFor();
      assert.equal(await r.getByRole("group", { name: "发布状态" }).count(), 0);
      await click(r, "发布第一件闲置");
      await shot(r, "Cempty");
      await field(r, "物品名称").fill("二手台灯");
      await field(r, "你的价格（MOP）").fill("40");
      await field(r, "物品所在地").selectOption("macau_campus");
      await click(r, "使用台灯实物照");
      await r.getByLabel("封面来源").waitFor();
      assert.equal(await r.getByLabel("封面来源").inputValue(), "illustration");
      assert.doesNotMatch(
        await r.locator("body").innerText(),
        /SHA-256|Swin|UFD/,
      );
      await shot(r, "Cfull");
      await r.route(
        "**/api/items",
        (route) =>
          route.request().method() === "POST"
            ? route.abort()
            : route.continue(),
        { times: 1 },
      );
      await click(r, "发布这件物品");
      await btn(r, "重新发布").waitFor();
      await shot(r, "J");
      await click(r, "重新发布");
      await btn(r, "编辑商品").waitFor();
      const cards = r.locator("article.good");
      assert.equal(await cards.count(), 1);
      const iid = await cards.first().getAttribute("data-key");
      await shot(r, "Ccreated");
      await click(r, "编辑商品");
      await field(r, "你的价格（MOP）").fill("38");
      await field(r, "品类").selectOption("daily");
      await click(r, "保存修改");
      await r.getByRole("button", { name: /^二手台灯，MOP 38/ }).waitFor();
      assert.equal(await cards.first().getAttribute("data-key"), iid);
      assert.equal(await r.getByRole("dialog").count(), 0);
      await shot(r, "Cedit");
      await click(r, "已下架");
      await btn(r, "查看全部").waitFor();
      // The second interruption happens *after* committing the item.
      await click(r, "发布闲置");
      await field(r, "物品名称").fill("回信丢失的课本");
      await field(r, "你的价格（MOP）").fill("18");
      await field(r, "物品所在地").selectOption("zhuhai");
      await r
        .getByLabel("添加商品媒体")
        .setInputFiles("tests/enhanced/fixtures/book.jpg");
      await r.getByLabel("封面来源").selectOption("illustration");
      let committed;
      await r.route(
        "**/api/items",
        async (route) => {
          const response = await route.fetch();
          assert.equal(response.status(), 200);
          committed = await response.json();
          await route.abort("failed");
        },
        { times: 1 },
      );
      await click(r, "发布这件物品");
      await r
        .getByRole("button", { name: /^回信丢失的课本，MOP 18/ })
        .waitFor();
      assert.equal(await cards.count(), 2);
      assert.equal(
        await cards
          .filter({ hasText: "回信丢失的课本" })
          .getAttribute("data-key"),
        String(committed.item_id),
      );
      assert.equal(await btn(r, "重新发布").count(), 0);
      await shot(r, "J-recovered");
    });
    await attempt("Catalog, wish privacy and rentals", async () => {
      await click(r, "校园集市");
      await click(r, "珠海");
      const search = field(r, "搜索物品");
      await search.fill("蓝色复印机");
      await r.locator(".extra-filters summary").click();
      await field(r, "最高价格").fill("35");
      await btn(r, "发布公开求购").waitFor();
      await shot(r, "filters");
      const fields = await r.locator(".filter-fields").boundingBox();
      const reset = await btn(r, "清空筛选").boundingBox();
      assert.ok(
        fields.y >= reset.y + reset.height &&
          fields.x >= 0 &&
          fields.x + fields.width <= 375,
      );
      await click(r, "发布公开求购");
      assert.equal(await field(r, "公开预算（MOP，可留空）").inputValue(), "");
      assert.equal(await field(r, "想找什么").inputValue(), "蓝色复印机");
      await click(r, "‹ 返回首页");
      await click(r, "加入心愿");
      assert.equal(
        await field(r, "私人预算（MOP，可留空）").inputValue(),
        "35",
      );
      await click(r, "‹ 返回首页");
      await click(r, "我的发布");
      await r.getByRole("button", { name: /^二手台灯，MOP 38/ }).waitFor();
      assert.equal(await search.inputValue(), "");
      await click(r, "‹ 返回首页");
      assert.equal(await search.inputValue(), "蓝色复印机");
      assert.equal(await btn(r, "珠海").getAttribute("aria-pressed"), "true");
      await click(r, "清空筛选");
      await r.getByRole("button", { name: /^二手台灯，MOP 38/ }).waitFor();
      await click(r, "借／租");
      await btn(r, "＋ 借出／出租").waitFor();
      await shot(r, "rentals");
      await field(r, "搜索借租物品").fill("蓝色复印机");
      await click(r, "查找可借物品");
      await r.getByText(/没有符合条件的物品/).waitFor();
      await click(r, "＋ 借出／出租");
      await click(r, "返回借租列表");
      assert.equal(await field(r, "搜索借租物品").inputValue(), "蓝色复印机");
      await click(r, "清空筛选");
      await r.getByText("还没有同学发布借租物品。").waitFor();
    });
    await attempt("E", async () => {
      const c = await login("stuC");
      await click(c, "我的心愿");
      await click(c, "＋ 填写心愿");
      await field(c, "想找什么").fill("绿色桌垫");
      await c.locator("input[type=number]").first().fill("35");
      await shot(c, "E1");
      await click(c, "保存为私人心愿");
      await btn(c, "转为公开求购").waitFor();
      await shot(c, "E2");
      await click(c, "转为公开求购");
      await click(c, "预览求购");
      const preview = c.getByRole("region", { name: "求购预览" });
      await preview.waitFor();
      assert.match(await preview.innerText(), /绿色桌垫/);
      assert.doesNotMatch(await preview.innerText(), /35|预算/);
      await shot(c, "E3");
    });
    await attempt("A F", async () => {
      const e = await login("stuE");
      await click(e, "账户菜单");
      await click(e, "修改昵称");
      await field(e, "新昵称").fill("helloWorldName9");
      await click(e, "保存昵称");
      await e.getByText(/本月还可修改 2 次/).waitFor();
      await shot(e, "A");
      await click(e, "‹ 返回首页");
      await click(e, "发布闲置");
      await shot(e, "long");
      await click(e, "搬离出清");
      await btn(e, "再加一件").waitFor();
      await shot(e, "F");
      await field(e, "时段 1 开始").fill(date(24));
      await field(e, "时段 1 结束").fill(date(27));
      for (const [index, title] of ["台灯", "课本"].entries()) {
        if (index) await click(e, "再加一件");
        const row = e.getByRole("group", {
          name: "第 " + (index + 1) + " 件物品",
        });
        await row
          .getByLabel("添加出清媒体")
          .setInputFiles(
            "tests/enhanced/fixtures/" + (index ? "book" : "lamp") + ".jpg",
          );
        await row.getByLabel("封面来源").selectOption("illustration");
        await row.getByLabel("物品名称").fill(title);
        await row.getByLabel("金额（MOP）").fill("20");
      }
      await shot(e, "F2");
      const batch = e.waitForResponse(
        (r) =>
          r.url().endsWith("/api/move-batches") &&
          r.request().method() === "POST",
      );
      await click(e, "发布整批");
      const receipt = await batch;
      assert.equal(receipt.status(), 200, await receipt.text());
      assert.equal((await receipt.json()).item_ids.length, 2);
    });
  } finally {
    await browser.close();
  }
};
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
