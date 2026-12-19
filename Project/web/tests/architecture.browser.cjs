const { chromium } = require("playwright-core");
const fs = require("node:fs/promises");
const path = require("node:path");
const assert = require("node:assert/strict");
const base = path.resolve(__dirname, "../dist");
const item = {
  item_id: 9,
  seller_id: 9,
  price_cents: 4000,
  state: 1,
  title: "台灯",
  description: "灯光已测试",
  images: [],
  city: "zhuhai",
};
const trade = {
  trade_id: 3,
  item_id: 9,
  offer_id: 17,
  seller_id: 9,
  buyer_id: 2,
  price_cents: 3800,
  state: 3,
  buyer_confirmed: 1,
  seller_confirmed: 1,
};
const user = { user_id: 2, username: "friend" };
let signed = false,
  sent = [],
  pageErrors = [],
  requests = [],
  publications = [],
  caseRequests = [];
let alternateUser = false,
  authPurpose,
  reviewer = false,
  claimed = false,
  decision = null,
  denyPost = false;
let historicalMeeting = false;
const reportAttempts = [];
const committedReports = new Map();
let dropReportResponse = false, rejectNextReport = false;
let record = {
  state: "none",
  version: 0,
  requester_id: 0,
  actor_id: 0,
  note: "",
  confirmations: 0,
};
async function verifyCatalogPolling(context) {
  const page = await context.newPage();
  const listing = (id, city = "zhuhai") => ({...item, item_id:id, title:"台灯 #" + id, city});
  let stock = Array.from({length:11}, (_, i) => listing(i + 1));
  const returned = {...listing(20), state:4};
  stock.push(returned);
  const queries = [];
  await page.clock.install();
  await page.route("**/api/catalog?**", async route => {
    const params = new URL(route.request().url()).searchParams;
    queries.push(Object.fromEntries(params));
    const before = Number(params.get("before"));
    const matches = stock.filter(row =>
      [1, 2].includes(row.state) && (!before || row.item_id < before) &&
      (params.get("city") === "all" || params.get("city") === row.city) &&
      row.title.includes(params.get("q")) &&
      (!Number(params.get("max_price")) || row.price_cents <= Number(params.get("max_price")))
    ).sort((a, b) => b.item_id - a.item_id);
    const items = matches.slice(0, Number(params.get("limit")));
    await route.fulfill({json:{items, next_before:matches.length > items.length ? items.at(-1).item_id : 0}});
  });
  const rows = page.locator(".product-grid .name-price > strong");
  const titles = (...ids) => ids.map(id => "台灯 #" + id);
  const heading = id => page.locator(".product-grid").getByText("台灯 #" + id, {exact:true});
  const button = name => page.getByRole("button", {name, exact:true});
  const banner = page.locator("button.new-items");
  const state = (id, value) => { stock.find(row => row.item_id === id).state = value; };
  try {
    await page.goto("https://market.test/");
    await button("珠海").click();
    await page.getByLabel("搜索物品").fill("台灯");
    await page.getByText("更多筛选", {exact:true}).click();
    await page.getByLabel("最高价格").fill("40");
    const filtered = page.waitForResponse(r => new URL(r.url()).searchParams.get("include_unpriced") === "true");
    await page.getByLabel("也看未标价商品").check();
    await filtered;
    await heading(11).waitFor();
    assert.deepEqual(await rows.allTextContents(), titles(11,10,9,8,7,6,5,4));

    // A lower ID fills a vacancy on the current page without an arrival banner.
    state(11, 4);
    await page.clock.fastForward(12000);
    await heading(3).waitFor();
    assert.deepEqual(await rows.allTextContents(), titles(10,9,8,7,6,5,4,3));
    assert.equal(await banner.count(), 0);

    // A whole page of arrivals masks every old card in the newest response.
    // The old page must still show relisting, reservation, removal and the right cursor.
    stock.push(...Array.from({length:8}, (_, i) => listing(i + 12)));
    state(11, 1);
    state(10, 2);
    state(9, 4);
    await page.clock.fastForward(12000);
    await banner.waitFor();
    await button("台灯 #10，MOP 40，已预留，查看详情").waitFor();
    assert.deepEqual(await rows.allTextContents(), titles(11,10,8,7,6,5,4,3));
    const anchored = queries.find(q => q.before === "12");
    assert.deepEqual(anchored, {...queries.find(q => q.include_unpriced === "true"), before:"12"});
    await button("下一页").click();
    await heading(2).waitFor();
    assert.deepEqual(await rows.allTextContents(), titles(2,1));
    await button("上一页").click();
    await heading(19).waitFor();

    // Reopening the page accepts its current head. A later relisting above that
    // head may be viewed on demand, and the accepted ID does not trigger it again.
    returned.state = 1;
    await page.clock.fastForward(12000);
    await banner.click();
    await heading(20).waitFor();
    assert.equal(await banner.count(), 0);
    returned.state = 4;
    await page.clock.fastForward(12000);
    await heading(20).waitFor({state:"detached"});
    returned.state = 1;
    await page.clock.fastForward(12000);
    await heading(20).waitFor();
    assert.equal(await banner.count(), 0);

    await button("澳门校内").click();
    await page.getByText(/暂时没有找到/).waitFor();
    stock.push(listing(21, "macau_campus"));
    await page.clock.fastForward(12000);
    await banner.waitFor();
    assert.equal(await rows.count(), 0);
    await banner.click();
    await heading(21).waitFor();
    assert.equal(await banner.count(), 0);
  } finally {
    await page.close();
  }
}

(async () => {
  const browser = await chromium.launch(
    process.env.PLAYWRIGHT_BROWSER_PATH
      ? { executablePath: process.env.PLAYWRIGHT_BROWSER_PATH }
      : { channel: "msedge" },
  );
  try {
    const context = await browser.newContext();
    context.setDefaultTimeout(5000);
    context.on("page", (p) =>
      p.on("pageerror", (e) => pageErrors.push(String(e))),
    );
    let page = await context.newPage();
    await context.route("https://market.test/**", async (route) => {
      const req = route.request(),
        url = new URL(req.url()),
        p = url.pathname,
        m = req.method();
      if (!p.startsWith("/api/")) {
        const file = path.join(base, p === "/" ? "index.html" : p);
        try {
          const body = await fs.readFile(file);
          const ct = {
            ".html": "text/html",
            ".js": "text/javascript",
            ".css": "text/css",
            ".png": "image/png",
            ".woff2": "font/woff2",
          }[path.extname(file)];
          return route.fulfill({ body, contentType: ct });
        } catch {
          return route.fulfill({ status: 404 });
        }
      }
      const reply = (json, status = 200) => route.fulfill({ json, status });
      requests.push(p);
      if (m === "GET" && p === "/api/case-notices/unread") return reply({ count: 0 });
      if (m === "GET" && p === "/api/case-notices") return reply({ notices: [] });
      if (m === "GET" && p === "/api/incidents") return reply({ cases: [] });
      if (m === "GET" && p === "/api/inbox") return reply({ items: [], notices: [], wishes: [] });
      if (m === "GET" && p === "/api/wanted" && url.searchParams.get("mine") === "true") return reply({posts:[], next_before:0});
      if (p === "/api/wish-prompts") return reply({ prompts: [] });
      if (p === "/api/move-reminders") return reply({ batch_ids: [] });
      if (p === "/api/exchange-notices/unread") return reply({count:0});
      if (p === "/api/exchange-notices") return reply({notices:[]});
      if (p === "/api/home-summary") return reply({handover:null, seeking:0, posts:[]});
      if (p === "/api/health") return reply({ student_login: true });
      if (p === "/api/auth/password" && m === "GET") return reply({has_password:true});
      if (p === "/api/me")
        return reply(
          signed
            ? { ...user, user_id: alternateUser ? 9 : 2, can_review: reviewer }
            : { detail: "login" },
          signed ? 200 : 401,
        );
      if (p === "/api/logout") {
        signed = false;
        return reply({});
      }
      if (p === "/api/auth/challenges") {
        authPurpose = req.postDataJSON().purpose;
        const email = alternateUser ? "seller456@student.must.edu.mo" : "ord123@student.must.edu.mo";
        assert.equal(req.postDataJSON().email, email);
        if (req.postDataJSON().purpose === "register")
          assert.equal(req.postDataJSON().username, "friend");
        else
          assert.deepEqual(req.postDataJSON(), {
            email,
            purpose: "login",
          });
        return reply({ challenge_id: "demo-fixture-challenge" });
      }
      if (p === "/api/auth/verify") {
        assert.deepEqual(req.postDataJSON(), {
          challenge_id: "demo-fixture-challenge",
          code: "123456",
          purpose: authPurpose,
          ...(authPurpose === "register" ? {password:"Campus-fixture-2026"}:{}),
        });
        signed = true;
        return reply({ ...user, user_id: alternateUser ? 9 : 2 });
      }
      if (p === "/api/catalog") {
        const f = url.searchParams;
        const books =
          f.get("scope") === "mine"
            ? [{ ...item, title: "数学教材", seller_id: 2 }]
            : [
                f.get("before") === "9"
                  ? { ...item, item_id: 8, title: "台灯第二页" }
                  : item,
              ];
        return reply({
          items: books,
          next_before: f.get("before") === "0" ? 9 : 0,
          notice_count: 2,
        });
      }
      if (p === "/api/items/9") return reply({ ...item, active_offer_id: 0 });
      if (p === "/api/exchanges")
        return reply({
          incoming: [],
          outgoing: [],
          trades: [trade],
          items: [item],
          notice_count: 2,
        });
      if (p === "/api/trades/3/terms")
        return reply({
          item: { ...item, title: "成交时的台灯" },
          conversation_id: 17,
          price_cents: 3800,
        });
      if (p === "/api/trades/3/meeting" && m === "GET")
        return reply(historicalMeeting ? {
          version:1, area:"macau_campus", place:"图书馆", time:"2027-01-08T10:00", buyer_confirmed:true,
          seller_confirmed:false, changed_place:true, changed_time:true
        } : {version:0, area:null, place:"", time:"", buyer_confirmed:false,
          seller_confirmed:false, changed_place:false, changed_time:false});
      if (p === "/api/trades/3/meeting" && m === "POST")
        return reply({code:9999, detail:"保存失败，本次操作未生效，请稍后重试"},409);
      if (p === "/api/trades/3/safety-reports") {
        const receipt = id => ({report_id:id, trade_id:3, version:0, reason:"同一事实",
          status:"queued", decision:null});
        if (m === "POST") {
          reportAttempts.push({ operation: req.headers()["x-operation-id"], body: req.postData() });
          const operation = req.headers()["x-operation-id"];
          if (rejectNextReport) {
            rejectNextReport = false;
            return reply({detail:"举报未保存，请修改原因"}, 422);
          }
          if (!committedReports.has(operation)) {
            const id = committedReports.size === 0 ? 1 : 3;
            committedReports.set(operation, { ...receipt(id), ...req.postDataJSON() });
          }
          if (dropReportResponse) {
            dropReportResponse = false;
            const saved = await req.frame().evaluate(() =>
              JSON.parse(sessionStorage.getItem("mcm.pending-safety-report.2.3"))
            );
            assert.deepEqual(saved, {
              ...req.postDataJSON(), userId:2, tradeId:3, evidence:"尚未约定", nonce:operation
            });
            return route.abort("connectionreset");
          }
          return reply(committedReports.get(operation));
        }
        const before = url.searchParams.get("before");
        return reply({reports:[receipt(before ? 1 : 2)], next_before:before ? 0 : 2});
      }
      if (p === "/api/trades/3/after-sale") {
        if (m === "POST") {
          caseRequests.push(req.postDataJSON());
          record = {
            ...record,
            state: "open",
            version: 1,
            requester_id: 2,
            actor_id: 2,
            note: "灯不亮",
          };
        }
        return reply(record);
      }
      if (p === "/api/offers/17/conversation")
        return reply({
          seller_id: 9,
          buyer_id: 2,
          trade_id: 3,
          price_cents: 3800,
          seller_agreed: trade.state === 3,
          buyer_agreed: trade.state === 3,
          offer_state: 2,
          item_state: 3,
          version: 7,
          trade_state: trade.state,
          more: false,
          messages:
            Number(url.searchParams.get("after")) === 0
              ? [{ id: 1, sender_id: 9, text: "旧消息" }]
              : sent
                  .map((text, i) => ({ id: i + 2, sender_id: 2, text }))
                  .filter((x) => x.id > Number(url.searchParams.get("after"))),
        });
      if (p === "/api/offers/17/messages") {
        sent.push(req.postDataJSON().text);
        return reply({});
      }
      if (p === "/api/media" && m === "POST") return reply({ref:"book", kind:"image", url:"/api/images/book"});
      if (p === "/api/media/book/info") return reply({ref:"book", kind:"image", url:"/api/images/book"});
      if (p === "/api/images/book") return route.fulfill({path:require("node:path").resolve(__dirname,"../../tests/enhanced/fixtures/book.jpg"), contentType:"image/jpeg"});
      if (p === "/api/vision") return reply({detail:"手填商品信息"},422);
      if (p === "/api/items" && m === "POST") {
        publications.push({
          key: req.headers()["x-operation-id"],
          body: req.postData(),
        });
        if (denyPost) {
          denyPost = false;
          return reply({ detail: "所选图片不可用" }, 409);
        }
        return publications.length === 1
          ? route.abort("connectionreset")
          : reply({ ...item, title: "数学教材", seller_id: 2 });
      }
      if (p.startsWith("/api/publications/"))
        return reply({ detail: "未查到" }, 404);
      if (p === "/api/support/cases")
        return reply({
          cases: decision
            ? []
            : [{ trade_id: 3, version: 7, assigned_to: claimed ? 2 : null }],
        });
      if (p === "/api/support/cases/3/claim") {
        claimed = true;
        return reply({});
      }
      if (p === "/api/support/cases/3")
        return reply({
          trade_id: 3,
          events: [{ version: 7, state: "review", note: "需要客服介入" }],
          item,
          price_cents: 3800,
          decision: null,
        });
      if (p === "/api/support/cases/3/decision") {
        assert.deepEqual(req.postDataJSON(), {
          version: 7,
          note: "请双方协商退货时间",
        });
        decision = req.postDataJSON().note;
        return reply({});
      }
      throw new Error("Unexpected request " + m + " " + p);
    });
    await page.goto("https://market.test/");
    await page.getByRole("button", { name: "登录逛逛" }).click();
    await page.getByRole("button", { name: "注册账号", exact: true }).click();
    await page
      .getByRole("textbox", { name: "学生邮箱" })
      .fill("ord123@student.must.edu.mo");
    await page.getByRole("textbox", { name: "站内昵称" }).fill("friend");
    await page.getByRole("button", { name: "获取验证码" }).click();
    await page.getByRole("textbox", { name: "邮箱验证码" }).fill("123456");
    await page.getByLabel("设置密码",{exact:true}).fill("Campus-fixture-2026");
    await page.getByLabel("确认密码",{exact:true}).fill("Campus-fixture-2026");
    await page.getByRole("button", { name: "确认注册" }).click();
    await page.locator(".product-grid").getByText("台灯",{exact:true}).waitFor();
    assert.ok(
      !requests.includes("/api/market") &&
        !requests.includes("/api/exchanges") &&
        !requests.includes("/api/inbox"),
    );
    await verifyCatalogPolling(context);
    const linkedItemPage = await context.newPage();
    try {
      await linkedItemPage.route("**/api/items/9", route => route.fulfill({json: {...item, active_offer_id: 17}}));
      await linkedItemPage.route("**/api/offers/17/conversation?**", route => route.fulfill({json:{
        seller_id:item.seller_id, buyer_id:user.user_id, trade_id:0, price_cents:3800,
        seller_agreed:false, buyer_agreed:false, offer_state:1, item_state:1,
        version:2, trade_state:0, more:false, messages:[]
      }}));
      await linkedItemPage.goto("https://market.test/?item=9");
      const dialog = linkedItemPage.getByRole("dialog");
      await dialog.getByRole("button", {name:"继续与卖家聊天"}).click();
      await dialog.getByRole("button", {name:"返回商品详情"}).click();
      await dialog.getByRole("heading", {name:"台灯", exact:true}).waitFor();
      await dialog.getByRole("button", {name:"返回首页"}).click();
      await linkedItemPage.locator(".product-grid").getByText("台灯",{exact:true}).waitFor();
      assert.equal(await linkedItemPage.locator("main .parent-link").count(), 0);
    } finally {
      await linkedItemPage.close();
    }
    await require("./market_layout.browser.cjs")(context);
    // This fixture has exactly one 台灯; changing filters can return that same item.
    // Capture transient duplicate controls too, even if an exit animation removes them later.
    await page.evaluate(() => {
      const grid = document.querySelector(".product-grid");
      window.duplicateCatalogCard = false;
      new MutationObserver(() => {
        if (grid.querySelectorAll(".card-link").length > 1) window.duplicateCatalogCard = true;
      }).observe(grid, {childList:true});
    });
    await page.getByLabel("搜索物品").fill("台灯");
    await page.getByRole("button", { name: "珠海", exact: true }).click();
    const next = page.waitForRequest((req) => {
      const q = new URL(req.url()).searchParams;
      return (
        q.get("before") === "9" &&
        q.get("q") === "台灯" &&
        q.get("city") === "zhuhai"
      );
    });
    await page.getByRole("button", { name: "下一页" }).click();
    await next;
    await page.locator(".product-grid").getByText("台灯第二页",{exact:true}).waitFor();
    assert.equal(await page.evaluate(() => window.duplicateCatalogCard), false, "列表刷新时同一份单商品结果出现重复控件");
    await page.getByRole("button", { name: "发布闲置", exact: true }).click();
    await page.getByLabel("添加商品媒体").setInputFiles(require("node:path").resolve(__dirname,"../../tests/enhanced/fixtures/book.jpg"));
    await page.getByLabel("物品名称").fill("数学教材");
    await page.getByLabel("物品所在地").selectOption("macau_campus");
    await page.getByLabel("你的价格（MOP）").fill("12.30");
    await page.getByRole("button", { name: "发布这件物品" }).click();
    await page.getByRole("button", { name: "核对发布结果" }).waitFor();
    await page.getByLabel("账户菜单", {exact:true}).click();
    await page.getByRole("button", { name: "退出登录", exact: true }).click();
    await page.getByRole("button", { name: "登录逛逛" }).click();
    await page.clock.install();
    await page.clock.fastForward(61000);
    await page.locator(".other-login summary").click();
    await page.getByRole("button",{name:"验证码登录",exact:true}).click();
    await page.getByLabel("学生邮箱").fill("ord123@student.must.edu.mo");
    await page.getByRole("button", { name: "获取验证码" }).click();
    await page.getByRole("textbox", { name: "邮箱验证码" }).fill("123456");
    await page.getByRole("button", { name: "确认登录", exact: true }).click();
    await page.getByRole("button", { name: "核对发布结果" }).waitFor();
    await page.close();
    alternateUser = true;
    page = await context.newPage();
    await page.goto("https://market.test/");
    await page.locator(".product-grid").getByText("台灯",{exact:true}).waitFor();
    assert.equal(
      await page.getByRole("button", { name: "核对发布结果" }).count(),
      0,
    );
    await page.close();
    alternateUser = false;
    page = await context.newPage();
    await page.goto("https://market.test/");
    await page.getByRole("button", { name: "核对发布结果" }).click();
    await page.getByRole("button", { name: "重新发布" }).click();
    await page.getByRole("heading", { name: "数学教材" }).waitFor();
    assert.equal(publications.length, 2);
    assert.deepEqual(publications[0], publications[1]);
    await page.getByRole("button", { name: "我的交易", exact: true }).click();
    trade.state = 2;
    await page.reload();
    await page.getByRole("button", { name: "我的交易", exact: true }).click();
    await page.getByRole("button", { name: "交接对话" }).click();
    await page.getByText("双方已成交，待交接", {exact:true}).waitFor();
    await page.getByRole("button", { name:"提出见面约定" }).click();
    await page.getByLabel("具体地点").fill("图书馆服务台");
    await page.getByLabel("见面时间").fill("2027-01-08T10:00");
    await page.getByRole("button", {name:"提交约定"}).click();
    await page.getByText("保存失败，本次操作未生效，请稍后重试", {exact:true}).waitFor();
    assert.equal(await page.getByLabel("具体地点").inputValue(), "图书馆服务台");
    assert.equal(await page.getByLabel("见面时间").inputValue(), "2027-01-08T10:00");
    await page.getByRole("button",{name:"查看举报进度"}).click();
    await page.getByText("举报 #2 · 待受理").waitFor();
    await page.getByRole("button",{name:"举报",exact:true}).click();
    await page.getByLabel("具体原因").fill("同一事实");
    // When session storage is full, do not dispatch a write whose identity would be lost.
    await page.evaluate(() => {
      const setItem = Storage.prototype.setItem;
      Storage.prototype.setItem = function (key, value) {
        if (this === sessionStorage) throw new DOMException("Full", "QuotaExceededError");
        return setItem.call(this, key, value);
      };
      window.restoreStorage = () => { Storage.prototype.setItem = setItem; };
    });
    await page.getByRole("button",{name:"提交举报"}).click();
    await page.getByText("浏览器没能保存这次举报。请允许网站保存数据后再提交。", {exact:true}).waitFor();
    assert.equal(reportAttempts.length, 0);
    await page.evaluate(() => window.restoreStorage());
    rejectNextReport = true;
    await page.getByRole("button",{name:"提交举报"}).click();
    await page.getByText("举报未保存，请修改原因", {exact:true}).waitFor();
    assert.ok(await page.getByLabel("具体原因").isEditable());
    await page.getByRole("button",{name:"提交举报"}).click();
    const receipt = page.getByText("举报 #1 · 待受理");
    await receipt.waitFor();
    await page.getByRole("button",{name:"更早的举报"}).click();
    await page.getByRole("button",{name:"更早的举报"}).waitFor({state:"detached"});
    assert.equal(await receipt.count(), 1);
    assert.notEqual(reportAttempts[0].operation, reportAttempts[1].operation);
    // Lose a second submission response, then change the meeting and close the order.
    // The pending form must survive reload with the original preview and exact request.
    await page.getByRole("button", {name:"举报", exact:true}).click();
    await page.getByLabel("具体原因").fill("  原约定存在风险  ");
    dropReportResponse = true;
    await page.getByRole("button", {name:"提交举报"}).click();
    await page.getByRole("button", {name:"重新提交举报"}).waitFor();
    trade.state = 4;
    historicalMeeting = true;
    await page.reload();
    await page.getByRole("button", {name:"我的交易", exact:true}).click();
    await page.getByRole("button", {name:"查看成交记录"}).click();
    await page.getByRole("region", {name:"见面交接"}).getByText("交接已取消", {exact:true}).waitFor();
    const pendingForm = page.locator(".meeting-reports form");
    await pendingForm.getByText("尚未约定", {exact:true}).waitFor();
    assert.equal(await pendingForm.getByLabel("具体原因").inputValue(), "原约定存在风险");
    assert.ok(await pendingForm.getByLabel("具体原因").isDisabled());
    assert.equal(await page.getByRole("button", {name:"举报", exact:true}).count(), 0);
    async function switchAccount(alternate) {
      await page.getByRole("button", {name:"关闭", exact:true}).click();
      await page.getByLabel("账户菜单", {exact:true}).click();
      await page.getByRole("button", {name:"退出登录", exact:true}).click();
      alternateUser = alternate;
      await page.getByRole("button", {name:"登录逛逛", exact:true}).click();
      await page.clock.fastForward(61000);
      await page.locator(".other-login summary").click();
      await page.getByRole("button",{name:"验证码登录",exact:true}).click();
      await page.getByLabel("学生邮箱").fill(alternate ? "seller456@student.must.edu.mo" : "ord123@student.must.edu.mo");
      await page.getByRole("button", {name:"获取验证码"}).click();
      await page.getByLabel("邮箱验证码").fill("123456");
      await page.getByRole("button", {name:"确认登录", exact:true}).click();
      await page.getByRole("button", {name:"我的交易", exact:true}).click();
      await page.getByRole("button", {name:"查看成交记录"}).click();
      await page.getByRole("region", {name:"见面交接"}).getByText("交接已取消", {exact:true}).waitFor();
    }
    await switchAccount(true);
    assert.equal(await pendingForm.count(), 0);
    await switchAccount(false);
    assert.equal(await pendingForm.getByLabel("具体原因").inputValue(), "原约定存在风险");
    await page.getByRole("button", {name:"重新提交举报"}).click();
    await page.getByText("举报 #3 · 待受理").waitFor();
    assert.equal(committedReports.size, 2);
    assert.deepEqual(reportAttempts[3], reportAttempts[2]);
    assert.equal(reportAttempts.length, 4);
    historicalMeeting = false;
    await page.getByRole("button", { name:"关闭", exact:true }).click();
    trade.state = 3;
    await page.reload();
    await page.getByRole("button", { name: "我的交易", exact: true }).click();
    await page.getByRole("button", { name: "查看订单" }).click();
    await page.getByText("成交时的台灯 · MOP 38.00").waitFor();
    await page.getByText("尚未约定", {exact:true}).waitFor();
    await page.getByText("旧消息").waitFor();
    assert.equal(
      await page.getByRole("button", { name: "修改报价" }).count(),
      0,
    );
    await page
      .getByRole("textbox", { name: "消息", exact: true })
      .fill("收货后反馈");
    await page.getByRole("button", { name: "发送", exact: true }).click();
    await page.getByText("收货后反馈", { exact: true }).waitFor();
    await page
      .getByRole("textbox", { name: "问题、方案或介入原因" })
      .fill("灯不亮");
    await page.getByRole("button", { name: "反馈问题", exact: true }).click();
    await page.getByText("待协商", { exact: true }).waitFor();
    assert.deepEqual(caseRequests, [
      { action: "open", version: 0, note: "灯不亮" },
    ]);
    await page.getByRole("button", { name: "关闭", exact: true }).click();
    historicalMeeting = true;
    await page.getByRole("button", { name: "查看订单" }).click();
    await page.getByText("交接结束时：买家已确认，卖家未确认", {exact:true}).waitFor();
    await page.getByRole("button",{name:"关闭", exact:true}).click();
    assert.equal(
      await page.getByRole("button", { name: "案件受理", exact: true }).count(),
      0,
    );
    await page.getByRole("button", { name: "发布闲置", exact: true }).click();
    await page.getByLabel("添加商品媒体").setInputFiles(require("node:path").resolve(__dirname,"../../tests/enhanced/fixtures/book.jpg"));
    await page.getByLabel("物品名称").fill("缺陷灯");
    await page.getByLabel("物品所在地").selectOption("macau_campus");
    await page.getByLabel("你的价格（MOP）").fill("14");
    denyPost = true;
    await page.getByRole("button", { name: "发布这件物品" }).click();
    await page.getByText("所选图片不可用", { exact: true }).waitFor();
    assert.equal(await page.getByLabel("物品名称").inputValue(), "缺陷灯");
    await page.getByLabel("物品名称").fill("修订后的灯");
    await page.getByRole("button", { name: "发布这件物品" }).click();
    await page.getByRole("heading", { name: "数学教材" }).waitFor();
    assert.notEqual(publications[2].key, publications[3].key);
    reviewer = true;
    await page.reload();
    await page.getByRole("button", { name: "案件受理", exact: true }).click();
    await page.getByRole("button", { name: "接手并查看" }).click();
    await page.getByText("已申请介入 · 需要客服介入").waitFor();
    await page
      .getByRole("textbox", { name: "处理意见" })
      .fill("请双方协商退货时间");
    await page.getByRole("button", { name: "提交处理意见" }).click();
    await page.getByText("暂无待处理的介入申请。").waitFor();
    assert.ok(claimed && decision);
    await require("./wanted_recovery.browser.cjs")(context);
    await require("./wish_management.browser.cjs")(context);
    assert.deepEqual(pageErrors, []);
    console.log(
      "Browser smoke passed: student registration, paginated search, per-account publish recovery after relogin and tab closure, deterministic rejection with an editable draft and a new operation, safety-report storage failure and exact replay after response loss, closure and account switching, completed terms and private chat, after-sale feedback, assigned reviewer decision.",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
