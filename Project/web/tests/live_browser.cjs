const path = require("node:path"),
  fs = require("node:fs/promises"),
  assert = require("node:assert/strict");
const { chromium } = require("playwright-core");
async function verifyPublicLocations(seller, buyer) {
  const button = (page, name) => page.getByRole("button", {name, exact:true});
  const areas = [["zhuhai", "珠海"], ["macau_campus", "澳门校内"], ["macau_offcampus", "澳门校外"]];
  await seller.goto(process.env.MCM_BROWSER_URL);
  for (const [code, label] of areas) {
    await button(seller, "发布闲置").click();
    await seller.getByLabel("添加商品媒体").setInputFiles(path.resolve(__dirname, "../../tests/enhanced/fixtures/lamp.jpg"));
    await seller.getByLabel("封面来源").selectOption("illustration");
    await seller.getByLabel("物品名称").fill("台灯");
    await seller.getByLabel("物品所在地").selectOption(code);
    await seller.getByLabel("你的价格（MOP）").fill("29");
    await seller.locator(".publish-preview summary").click();
      await seller.getByRole("region", {name:"买家商品卡预览"}).getByText(label, {exact:true}).waitFor();
    await button(seller, "发布这件物品").click();
    await seller.getByRole("article").filter({hasText:"台灯"}).getByText("我的发布 · " + label, {exact:true}).waitFor();
  }
  const query = buyer.getByLabel("搜索物品");
  const budget = buyer.getByLabel("最高价格");
  if (!await budget.isVisible()) await buyer.locator(".extra-filters summary").click();
  await query.fill("台灯");
  await budget.fill("30");
  const cards = buyer.locator(".product-grid .good");
  for (const [label, expected] of [["全部", ["珠海", "澳门校内", "澳门校外"]],
    ["珠海", ["珠海"]], ["澳门", ["澳门校内", "澳门校外"]],
    ["澳门校内", ["澳门校内"]], ["澳门校外", ["澳门校外"]]]) {
    if(label==="澳门" && !await budget.isVisible()) await buyer.locator(".extra-filters summary").click();
    await button(buyer, label).click();
    if(await budget.isVisible()) await buyer.locator(".extra-filters summary").click();
    await buyer.getByLabel("本页 " + expected.length + " 件", {exact:true}).waitFor();
    // Two filters can have the same result count. Wait for the expected locations.
    await buyer.waitForFunction(locations => {
      const cards = document.querySelectorAll(".product-grid .good");
      const actual = Array.from(cards, c => c.querySelector(".product-location")?.textContent);
      return actual.length === locations.length &&
        locations.every(location => actual.includes(location));
    }, expected);
    assert.equal(await query.inputValue(), "台灯");
    assert.equal(await budget.inputValue(), "30");
    for (const location of expected) {
      const card = cards.filter({has:buyer.getByText(location, {exact:true})});
      await card.getByRole("button", {name:"台灯，MOP 29，可交易，查看详情"}).click();
      await buyer.getByRole("dialog").locator("dd").filter({hasText:new RegExp("^"+location+"$")}).waitFor();
      await buyer.keyboard.press("Escape");
    }
    assert.equal(await cards.count(), expected.length);
  }
  await button(buyer, "全部").click();
  await query.fill("");
  if(!await budget.isVisible()) await buyer.locator(".extra-filters summary").click();
  await budget.fill("");
  console.log("BB-11 通过：三地实际发布，搜索词和预算保留，全部、珠海、澳门、校内、校外分别 3/1/2/1/1 件，卡片和详情地点一致。");
}

async function verifyReservedCard(visitor) {
  const button = (name) => visitor.getByRole("button", {name, exact:true});
  const card = visitor.getByRole("article").filter({
    has: visitor.getByText("网络编程教材", {exact:true}),
  });
  const details = card.getByRole("button", {name:"网络编程教材，MOP 40，已预留，查看详情", exact:true});
  const privateText = /图书馆服务台 A 点|澳门商场服务台 B 点|\d{4}-\d{2}-\d{2}|38 可以吗|MOP 38/;

  await details.waitFor();
  assert.equal(await button("校园集市").getAttribute("aria-current"), "page");
  await button("珠海").click();
  await visitor.getByLabel("搜索物品").fill("网络编程教材");
  const budget = visitor.getByLabel("最高价格");
  if (!await budget.isVisible()) await visitor.locator(".extra-filters summary").click();
  await budget.fill("39");
  await visitor.getByRole("heading",{name:/暂时没有找到/}).waitFor();
  await card.waitFor({state:"detached"});
  await budget.fill("40");
  await visitor.locator(".extra-filters summary").click();
  await card.getByText("珠海", {exact:true}).waitFor();
  assert.doesNotMatch(await card.innerText(), privateText);
  await details.click();
  const detail = visitor.getByRole("dialog");
  await detail.getByText("已预留", {exact:true}).waitFor();
  await detail.locator("dd").filter({hasText:/^珠海$/}).waitFor();
  await detail.getByText("MOP 40", {exact:true}).waitFor();
  assert.equal(await detail.getByRole("button", {name:/聊一聊|报价|确认|交接/}).count(), 0);
  assert.doesNotMatch(await detail.innerText(), privateText);
  await visitor.keyboard.press("Escape");
}

(async () => {
  const visible = process.env.MCM_BROWSER_HEADED === "1";
  const b = await chromium.launch({
    ...(process.env.PLAYWRIGHT_BROWSER_PATH
      ? { executablePath: process.env.PLAYWRIGHT_BROWSER_PATH }
      : { channel: "msedge" }),
    headless: !visible,
    slowMo: visible ? 200 : 0,
  });
  try {
    const sellerContext = await b.newContext(), buyerContext = await b.newContext();
    const seller = await sellerContext.newPage(),
      buyer = await buyerContext.newPage(),
      staff = await (await b.newContext()).newPage(),
      errors = [];
    for (const p of [seller, buyer, staff]) {
      p.setDefaultTimeout(6500);
      p.on("pageerror", (e) => errors.push(e.message));
      p.on("response", (r) => {
        if (r.status() >= 400 && !r.url().endsWith("/me"))
          console.log("HTTP", r.status(), new URL(r.url()).pathname);
      });
    }
    async function register(p, addr, nick, administrator=false) {
      await p.goto(process.env.MCM_BROWSER_URL);
      await p.getByRole("button", { name: "登录逛逛" }).click();
      await p.getByRole("button", { name: "注册账号", exact: true }).click();
      await p
        .getByRole("textbox", { name: "学生邮箱" })
        .fill(addr + "@student.must.edu.mo");
      await p.getByRole("textbox", { name: "站内昵称" }).fill(nick);
      await p.getByLabel("设置密码",{exact:true}).fill("Campus-fixture-2026");
      await p.getByLabel("确认密码",{exact:true}).fill("Campus-fixture-2026");
      await p.getByRole("button", { name: "获取验证码" }).click();
      await p.locator("#auth-code:enabled").waitFor();
      await p
        .getByRole("textbox", { name: "邮箱验证码" })
        .fill(
          await fs.readFile(
            path.join(process.env.MCM_MAIL_FIXTURE, addr + ".txt"),
            "utf8",
          ),
        );
      const verified = p.waitForResponse(r => r.url().endsWith("/api/auth/verify"));
      await p.getByRole("button", { name: "确认注册" }).click();
      if (administrator) {
        const reply = await verified;
        assert.equal(reply.status(),403);
        assert.equal((await reply.json()).detail,"请通过管理员入口登录");
        await p.goto(process.env.MCM_BROWSER_URL + "/?portal=staff");
        await p.getByLabel("管理员邮箱").fill(addr + "@student.must.edu.mo");
        await p.getByRole("button", {name:"获取验证码"}).click();
        await p.locator("#auth-code:enabled").waitFor();
        await p.getByLabel("邮箱验证码").fill(await fs.readFile(
          path.join(process.env.MCM_MAIL_FIXTURE, addr+".txt"), "utf8"));
        const signedIn = p.waitForResponse(r => r.url().endsWith("/api/auth/verify"));
        await p.getByRole("button", {name:"确认登录"}).click();
        const staffReply = await signedIn;
        assert.equal(staffReply.status(),200,await staffReply.text());
        await p.getByRole("heading", {name:"案件受理"}).waitFor();
        return;
      }
      assert.equal((await verified).status(),200);
      await p.getByRole("button", {name:"账户菜单",exact:true}).waitFor();
    }
    await register(seller, "test100", "bookfriend");
    await register(buyer, "test200", "lightfriend");
    if (process.env.MCM_BROWSER_SCENARIO === "rental") {
      await register(staff,"test300","chairfriend");
      await require("./rental.browser.cjs")(seller, buyer, staff);
      assert.deepEqual(errors, []);
      return;
    }
    if (process.env.MCM_BROWSER_SCENARIO === "photo-timeout") {
      await require("./photo_timeout.browser.cjs")(seller, buyer);
      assert.deepEqual(errors, []);
      return;
    }
    if (process.env.MCM_BROWSER_SCENARIO === "resale") {
      await register(staff,"test300","chairfriend");
      await require("./resale.browser.cjs")(seller, buyer, staff);
      assert.deepEqual(errors, []);
      return;
    }
    if (process.env.MCM_BROWSER_SCENARIO === "category") {
      await require("./category.browser.cjs")(seller, buyer);
      assert.deepEqual(errors, []);
      return;
    }
    if (process.env.MCM_BROWSER_SCENARIO === "submission-receipts") {
      await require("./submission_receipts.browser.cjs")(seller, buyer);
      assert.deepEqual(errors, []);
      return;
    }
    if (process.env.MCM_BROWSER_SCENARIO === "dispute-and-pickup") {
      await register(staff,"test300","chairfriend");
      const agent = await (await b.newContext()).newPage();
      await register(agent,"test400","casefriend",true);
      await require("./dispute_and_pickup.browser.cjs")(seller,buyer,staff,agent);
      assert.deepEqual(errors, []);
      return;
    }
    if (process.env.MCM_BROWSER_SCENARIO === "student-trades") {
      await register(staff, "test300", "chairfriend");
      await require("./student_trades.browser.cjs")(seller, buyer, staff);
      assert.deepEqual(errors, []);
      return;
    }
    if (process.env.MCM_BROWSER_SCENARIO === "media-checks") {
      await register(staff, "test300", "visitor");
      await require("./media_checks.browser.cjs")(seller, buyer, staff);
      assert.deepEqual(errors, []);
      return;
    }
    if (process.env.MCM_BROWSER_SCENARIO === "media") {
      await register(staff,"test300","visitor");
      await require("./media.browser.cjs")(seller,buyer,staff);
      assert.deepEqual(errors, []);
      return;
    }
    if (["evidence", "case-review"].includes(process.env.MCM_BROWSER_SCENARIO)) {
      await register(staff, "test300", "casefriend", true);
      const visitorContext = await b.newContext();
      const visitor = await visitorContext.newPage();
      await register(visitor, "test400", "visitor");
      const scenario = process.env.MCM_BROWSER_SCENARIO === "case-review"
        ? require("./case_review.browser.cjs") : require("./evidence.browser.cjs");
      await scenario(seller,buyer,staff,visitor);
      assert.deepEqual(errors, []);
      return;
    }
    if (process.env.MCM_BROWSER_SCENARIO === "move-out") {
      await register(staff, "test300", "chairfriend");
      await require("./move_out.browser.cjs")(seller, buyer, staff);
      assert.deepEqual(errors, []);
      return;
    }
    if (process.env.MCM_BROWSER_SCENARIO === "wish-lifecycle") {
      await require("./wish_lifecycle.browser.cjs")(buyer, seller);
      assert.deepEqual(errors, []);
      return;
    }
    if (process.env.MCM_BROWSER_SCENARIO === "wanted") {
      await register(staff, "test300", "secondbook");
      await require("./wanted.browser.cjs")(buyer, seller, staff);
      assert.deepEqual(errors, []);
      return;
    }
    if (process.env.MCM_BROWSER_SCENARIO === "BB-11") {
      await verifyPublicLocations(seller, buyer);
      assert.deepEqual(errors, []);
      return;
    }
    const button = (page, name) => page.getByRole("button", { name, exact: true });
    const card = (page, title, price) => button(page, title + "，" + price + "，可交易，查看详情");
    async function publish(title, mode, price, upper, label, category) {
      await button(seller, "发布闲置").click();
      await seller.getByLabel("物品名称").fill(title);
      await seller.getByLabel("物品所在地").selectOption("zhuhai");
      await seller.getByLabel("品类").selectOption(category);
      if (category === "book") {
        await seller.getByText("请说明课程、版次、笔迹和缺页情况。").waitFor();
        await seller.getByLabel("使用情况").fill("网络编程，第 3 版，练习页有笔迹，无缺页。");
      } else {
        await seller.getByText("请说明型号、功能、已知故障、配件和搬运要求。").waitFor();
        await seller.getByLabel("未测试", {exact:true}).check();
      }
      const disclosure = title === "原价教材" ? "卖家确认无已知瑕疵" :
        title === "网络编程教材" ? "有已知瑕疵" : "卖家未说明";
      await seller.getByLabel("添加商品媒体").setInputFiles(path.resolve(__dirname, "../../tests/enhanced/fixtures/" + (category==="book"?"book.jpg":"lamp.jpg")));
      await seller.getByLabel("封面来源").selectOption("illustration");
      await seller.locator(".publish-preview summary").click();
      await seller.getByRole("region", {name:"买家商品卡预览"}).getByRole("img").waitFor();
      await seller.getByLabel("瑕疵声明").selectOption({ label: disclosure });
      await seller.getByLabel("定价方式").selectOption(mode);
      if (upper) await seller.getByLabel("期望价形式").selectOption("range");
      if (price) await seller.getByLabel("你的价格（MOP）").fill(price);
      if (upper) await seller.getByLabel("区间上限（MOP）").fill(upper);
      assert.equal(await seller.getByLabel("商品卡价格预览").innerText(), label);
      const preview = seller.getByRole("region", {name:"买家商品卡预览"});
      assert.equal(await preview.locator(".name-price strong").innerText(), title);
      assert.equal(await preview.getByText(disclosure, {exact:true}).count(), 1);
      assert.equal(await preview.locator(".product-location").innerText(), "珠海");
      assert.match(await preview.innerText(), /可交易/);
      if(title==="原价教材" && process.env.MCM_LEGACY_FAILURE_DIR)
        await seller.screenshot({path:path.join(process.env.MCM_LEGACY_FAILURE_DIR,"seller-card-preview.png")});
      const description = await preview.locator(".condition-text").innerText();
      const cover = preview.locator("img.tile-photo");
      const coverSrc = title === "原价教材" ? await cover.getAttribute("src") : null;
      if (coverSrc) await cover.evaluate(img => img.decode());
      await button(seller, "发布这件物品").click();
      await card(seller, title, label).waitFor();
      const actual = card(seller, title, label);
      assert.equal(await actual.locator(".amount").innerText(), label);
      assert.equal(await actual.locator(".condition-text").innerText(), description);
      assert.equal(await actual.getByText(disclosure, {exact:true}).count(), 1);
      if (coverSrc) {
        const listed = seller.getByRole("article").filter({has:actual}).locator("img.tile-photo");
        assert.equal(await listed.getAttribute("src"), coverSrc);
      }
    }

    await publish("单价意向", "expected", "40", "", "期望 MOP 40", "book");
    await publish("区间意向", "expected", "35", "45", "期望 MOP 35–45", "book");
    await publish("二手音箱", "unpriced", "", "", "暂未标价 · 聊聊价格", "electric");
    await publish("原价教材", "fixed", "40", "", "MOP 40", "book");
    await buyer.getByRole("button", { name: "珠海", exact: true }).click();
    await buyer.getByText("更多筛选", {exact:true}).click();
    await buyer.getByLabel("最高价格").fill("40");
    await card(buyer, "区间意向", "期望 MOP 35–45").waitFor();
    await card(buyer, "二手音箱", "暂未标价 · 聊聊价格").waitFor({state:"detached"});
    await buyer.getByLabel("也看未标价商品").check();
    await buyer.locator(".extra-filters summary").click();
    await card(buyer, "二手音箱", "暂未标价 · 聊聊价格").click();
    await buyer.getByRole("dialog").getByText("未测试", {exact:false}).waitFor();
    await buyer.getByRole("dialog").getByText("卖家未说明", {exact:true}).waitFor();
    await button(buyer, "联系卖家").click();
    assert.equal(await button(buyer, "按 MOP 40 确认").count(), 0);
    await button(buyer, "提出报价").click();
    assert.equal(await buyer.getByLabel("报价（MOP）").inputValue(), "");
    await buyer.keyboard.press("Escape");
    for (const [title, label] of [["单价意向", "期望 MOP 40"], ["区间意向", "期望 MOP 35–45"]]) {
      await card(buyer, title, label).click();
      await button(buyer, "联系卖家").click();
      await buyer.getByText("咨询中，还没有报价").waitFor();
      assert.equal(await button(buyer, "按 MOP 40 确认").count(), 0);
      await button(buyer, "提出报价").click();
      assert.equal(await buyer.getByLabel("报价（MOP）").inputValue(), "");
      await buyer.keyboard.press("Escape");
    }
    await card(buyer, "原价教材", "MOP 40").click();
    await buyer.getByRole("dialog").getByText("卖家确认无已知瑕疵", {exact:true}).waitFor();
    await button(buyer, "联系卖家").click();
    await button(buyer, "按 MOP 40 确认").click();
    await buyer.locator(".role-states > div").filter({hasText:"买家"}).getByText("已确认",{exact:true}).waitFor();
    await button(seller, "我的交易").click();
    const sellerChat = title => seller.locator("article.row").filter({has:seller.getByText(title,{exact:true})}).getByRole("button",{name:"进入对话"});
    await sellerChat("原价教材").click();
    await button(seller, "确认 MOP 40").click();
    await buyer.getByText("双方已成交，待交接").waitFor();
    await seller.keyboard.press("Escape");
    await buyer.keyboard.press("Escape");

    await publish("网络编程教材", "fixed", "40", "", "MOP 40", "book");
    await buyer.reload();
    async function openTextbook(existing=false) {
      await card(buyer, "网络编程教材", "MOP 40").click();
      await buyer.getByRole("dialog").getByText("有已知瑕疵", {exact:true}).waitFor();
      await button(buyer, existing?"继续与卖家聊天":"联系卖家").click();
    }
    await openTextbook();
    await buyer.getByRole("textbox", { name: "消息", exact: true }).fill("38 可以吗");
    await button(buyer, "发送").click();
    await buyer.getByText("38 可以吗", { exact: true }).waitFor();
    await buyer.keyboard.press("Escape");
    await openTextbook(true);
    await buyer.getByText("38 可以吗", { exact: true }).waitFor();
    await buyer.getByText("咨询中，还没有报价").waitFor();
    await button(buyer, "按 MOP 40 确认").click();
    await buyer.locator(".role-states > div").filter({hasText:"买家"}).getByText("已确认",{exact:true}).waitFor();
    await button(buyer, "修改报价").click();
    await buyer.getByLabel("报价（MOP）").fill("38");
    await button(buyer,"确认出价 MOP 38").click();
    await buyer.getByText("你已确认，等待对方确认。").waitFor();
    assert.equal(await buyer.locator(".handover-confirm").count(),0);
    await button(seller, "我的交易").click();
    await sellerChat("网络编程教材").click();
    await button(seller, "确认 MOP 38").click();
    await require("./meeting.browser.cjs")(seller, buyer);
    await register(staff, "test300", "casefriend", true);
    const visitor=await (await b.newContext()).newPage();
    await register(visitor,"test400","campusvisitor");
    await verifyReservedCard(visitor);
    await buyer.getByRole("button", { name: "已收到物品，确认完成", exact: true }).click();
    await buyer.getByRole("article").filter({hasText:"网络编程教材"}).filter({has:button(buyer,"订单售后")}).getByRole("button", { name: "查看订单" }).click();
    await buyer.locator(".name-price").filter({hasText:"网络编程教材"}).getByText(/^MOP\s*38(?:\.00)?$/).waitFor();
    await button(buyer,"联系交易对方").click();
    await buyer.getByText("38 可以吗", { exact: true }).waitFor();
    await buyer
      .getByRole("textbox", { name: "消息", exact: true })
      .fill("教材已收，谢谢");
    await buyer.getByRole("button", { name: "发送", exact: true }).click();
    await buyer.getByText("教材已收，谢谢", { exact: true }).waitFor();
    await button(buyer,"‹ 返回订单与取件").click();
    await button(buyer,"查看交易反馈").click();
    await buyer
      .getByRole("textbox", { name: "物品有什么问题？" })
      .fill("想确认缺页情况");
    await buyer.getByRole("button", { name: "反馈问题", exact: true }).click();
    await buyer.getByText("待协商", { exact: true }).waitFor();
    await buyer.getByLabel("售后操作").selectOption("escalate");
    await buyer
      .getByRole("textbox", { name: "哪里没谈拢？" })
      .fill("需要维护者协助");
    await buyer.getByRole("button", { name: "申请介入", exact: true }).click();
    await buyer.getByText("已申请介入", { exact: true }).waitFor();
    assert.equal(
      await buyer
        .getByRole("button", { name: "案件受理", exact: true })
        .count(),
      0,
    );
    await staff.reload();
    await staff.getByRole("button", { name: "接手并查看" }).click();
    await staff.getByLabel("案件操作").selectOption("decide");
    await staff.getByLabel("处理范围").selectOption("none");
    await staff.getByLabel("规则依据").fill("尚无可核实的缺页证据");
    await staff.getByLabel("处理理由").fill("请双方核对教材页码");
    await staff.getByRole("button", { name:"作出决定", exact:true }).click();
    await staff.getByText("暂无待处理的介入申请。").waitFor();
    await buyer
      .getByText("维护者处理意见 · 请双方核对教材页码", { exact: true })
      .waitFor({ timeout: 12000 });
    await buyer.keyboard.press("Escape");
    await require("./meeting.browser.cjs").reportScenario(buyer, staff, seller);
    await button(buyer, "校园集市首页").click();
    await verifyPublicLocations(seller, buyer);
    assert.deepEqual(errors, []);
    console.log(
      "Live browser passed: four isolated account registrations with local mail fixture, full buyer card previews, cover photo, four prices, and three defect declarations, city and budget search, inquiry re-entry, listed 40 and revised 38 approvals, completed terms, original chat, after-sale, assigned staff opinion delivered to the buyer.",
    );
  } catch (error) {
    // Optional diagnostic evidence for legacy runs using only temporary test accounts.
    const out = process.env.MCM_LEGACY_FAILURE_DIR;
    if (out) {
      for (const [index, context] of b.contexts().entries()) {
        const page = context.pages().at(-1);
        if (page && !await page.getByLabel("邮箱验证码").isVisible()) {
          await page.screenshot({path:path.join(out,"role-" + (index + 1) + ".png")})
            .catch(() => {});
        }
      }
    }
    throw error;
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
