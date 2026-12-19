// Exercise a competing reservation and a lost decision response against the rendered UI.
const assert = require("node:assert/strict");

module.exports = async function verifyWishManagement(context) {
  const page = await context.newPage();
  const item = {
    item_id: 17,
    seller_id: 81,
    state: 1,
    manually_unlisted: false,
    title: "旧教材",
    images: [],
    description: "",
    price_cents: 1200,
  };
  let wishes = [
    { rule_id: 5, keywords: "自习灯", max_price: 0, enabled: false },
  ];
  let prompts = [6, 7].map((id) => ({
    trade_id: 21,
    rule_id: id,
    item_id: 22,
    title: "二手英语课本",
    keywords: id === 6 ? "英语" : "课本",
  }));
  let cancelCount = 0,
    unlistCount = 0,
    account = 81;
  let failCatalog = false;
  const decisions = [];
  const button = (scope, name) =>
    scope.getByRole("button", { name, exact: true });
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    const reply = (json, status = 200) => route.fulfill({ json, status });
    if (path === "/api/auth/password") return reply({has_password:true});
    if (path === "/api/exchange-notices/unread") return reply({count:0});
      if (path === "/api/exchange-notices") return reply({notices:[]});
      if (path === "/api/home-summary") return reply({handover:null, seeking:0, posts:[]});
    if (path === "/api/me")
      return reply({ user_id: account, username: "tester" });
    if (path === "/api/logout") return reply({});
    if (path === "/api/auth/challenges")
      return reply({ challenge_id: "switch" });
    if (path === "/api/auth/verify")
      return reply({ user_id: ++account, username: "seller" });
    if (path === "/api/catalog")
      return failCatalog
        ? reply({ detail: "列表暂不可用" }, 503)
        : reply({ items: [item], next_before: 0 });
    if (path === "/api/items/17") return reply(item);
    if (path === "/api/offers/37/conversation")
      return reply({
        offer_state: 4,
        item_state: 4,
        trade_state: 0,
        seller_id: 81,
        buyer_id: 79,
        trade_id: 0,
        price_cents: 0,
        version: 1,
        messages: [{ id: 5, sender_id: 79, text: "还有现货吗？" }],
        more: false,
      });
    if (path === "/api/exchanges")
      return reply({
        items: [item],
        incoming: item.manually_unlisted
          ? [
              {
                offer_id: 37,
                item_id: 17,
                buyer_id: 79,
                price_cents: 0,
                trade_id: 0,
                state: 4,
              },
            ]
          : [],
        outgoing: [],
        trades: [
          {
            trade_id: 40,
            item_id: item.item_id,
            offer_id: 35,
            seller_id: 81,
            buyer_id: 77,
            price_cents: 1200,
            state: 4,
            buyer_confirmed: 0,
            seller_confirmed: 0,
          },
        ],
      });
    if (path === "/api/inbox") return reply({ items: [], wishes, notices: [] });
    if (path === "/api/wanted") {
      assert.equal(new URL(route.request().url()).searchParams.get("mine"), "true");
      return reply({posts:[{id:32, title:"求一盏阅读灯", own:true, status:"open"}], next_before:0});
    }
    if (path === "/api/wishes/5/cancel") {
      cancelCount++;
      wishes = [];
      return reply({ rule_id: 5 });
    }
    if (path === "/api/wish-prompts") return reply({ prompts });
    if (path.startsWith("/api/wish-prompts/21/")) {
      const id = Number(path.split("/").at(-1));
      const { decision } = req.postDataJSON();
      decisions.push([id, decision]);
      prompts = prompts.filter((p) => p.rule_id !== id);
      if (id === 6) return route.abort("connectionreset"); // response lost after commit
      return reply({ trade_id: 21, rule_id: id, decision });
    }
    if (path === "/api/items/17/unlist") {
      unlistCount++;
      if (unlistCount === 2) {
        item.state = 4;
        return reply({ detail: "交接已取消，无法手动下架" }, 409);
      }
      if (unlistCount === 3) {
        item.state = 4;
        item.manually_unlisted = true;
        failCatalog = true;
        return route.abort("connectionreset");
      }
      item.state = 2;
      return reply({ detail: "这件商品已预留" }, 409);
    }
    return route.fallback();
  });
  try {
    await page.clock.install();
    await page.goto("https://market.test/");
    const region = page.getByRole("region", { name: "成交后的心愿" });
    const row = (keyword) =>
      region.getByRole("article").filter({ hasText: "“" + keyword + "”" });
    await button(row("英语"), "保留心愿").click();
    await row("英语").waitFor({ state: "detached" });
    await button(row("课本"), "取消心愿").click();
    await region.waitFor({ state: "detached" });
    assert.deepEqual(decisions, [
      [6, "keep"],
      [7, "cancel"],
    ]);
    await page.getByRole("button", { name: "我的心愿", exact: true }).click();
    const wish = page.locator(".wish-row").filter({ hasText: "自习灯" });
    const filters = page.getByRole("group", {name:"心愿类型"});
    const publicPost = page.getByRole("heading", {name:"求一盏阅读灯"});
    await publicPost.waitFor();
    await button(filters, "私人心愿").click();
    assert.equal(await publicPost.count(), 0);
    await wish.waitFor();
    await button(filters, "公开求购").click();
    await publicPost.waitFor();
    assert.equal(await wish.count(), 0);
    await button(filters, "全部心愿").click();
    await publicPost.waitFor();
    await button(wish, "重新启用").waitFor();
    await button(wish, "取消心愿").click();
    await button(wish, "返回").click();
    assert.equal(cancelCount, 0);
    await button(wish, "取消心愿").click();
    await button(wish, "确认取消心愿").click();
    await wish.waitFor({ state: "detached" });
    assert.equal(cancelCount, 1);
    await button(page, "校园集市").click();
    await button(page, "我的发布").click();
    await page.getByRole("button", { name: /旧教材，.*查看详情/ }).click();
    const detail = page.getByRole("dialog", { name: "旧教材" });
    await button(detail, "下架商品").click();
    await button(detail, "返回").click();
    assert.equal(unlistCount, 0);
    await button(detail, "下架商品").click();
    await button(detail, "确认下架").click();
    await detail.getByText("已预留", { exact: true }).waitFor();
    assert.equal(await button(detail, "下架商品").count(), 0);
    await button(detail, "关闭").click();
    await page
      .getByRole("button", { name: /旧教材，.*已预留，查看详情/ })
      .waitFor();
    assert.equal(unlistCount, 1);

    // Both a cancelled handoff and a manual withdrawal use state 4.
    item.state = 1;
    await button(page, "刷新").click();
    await page
      .getByRole("button", { name: /旧教材，.*可交易，查看详情/ })
      .click();
    await button(detail, "下架商品").click();
    await button(detail, "确认下架").click();
    await page.getByText("交接已取消，无法手动下架", { exact: true }).waitFor();
    await detail.getByText("已下架", { exact: true }).waitFor();
    await button(detail, "关闭").click();
    await button(page, "我的交易").click();
    await button(page, "重新上架").waitFor();
    await button(page, "校园集市").click();
    await button(page, "我的发布").click();

    // Detail reconciliation knows the authoritative state even if the catalog refresh fails.
    item.state = 1;
    await button(page, "刷新").click();
    await page
      .getByRole("button", { name: /旧教材，.*可交易，查看详情/ })
      .click();
    await button(detail, "下架商品").click();
    await button(detail, "确认下架").click();
    await detail.getByText("已下架", { exact: true }).waitFor();
    assert.doesNotMatch(await detail.innerText(), /收到的报价会出现在/);
    await button(detail, "关闭").click();
    await page
      .getByRole("button", { name: /旧教材，.*已下架，查看详情/ })
      .waitFor();
    failCatalog = false;
    await button(page, "我的交易").click();
    await page.getByText("已取消交接", { exact: true }).waitFor();
    assert.equal(await button(page, "重新上架").count(), 0);
    await button(page, "查看对话").click();
    const chat = page.getByRole("dialog");
    await chat
      .getByText("商品已下架，本次协商已结束", { exact: true })
      .waitFor();
    await chat.getByText("还有现货吗？", { exact: true }).waitFor();
    assert.equal(await chat.getByRole("textbox", { name: "消息" }).count(), 0);
    await button(chat, "关闭").click();

    // Finish the old buyer's prompt read only after the next account is logged in.
    let held;
    await page.route(
      "**/api/wish-prompts",
      (route) => {
        held = route;
      },
      { times: 1 },
    );
    const requested = page.waitForRequest("**/api/wish-prompts");
    await page.clock.fastForward(12000);
    await requested;
    await page.getByLabel("账户菜单", {exact:true}).click();
    await button(page, "退出登录").click();
    await button(page, "登录逛逛").click();
    await page.locator(".other-login summary").click();
    await button(page, "验证码登录").click();
    await page.getByLabel("学生邮箱").fill("seller@student.must.edu.mo");
    await button(page, "获取验证码").click();
    await page.getByLabel("邮箱验证码").fill("123456");
    const newAccountRead = page.waitForResponse("**/api/wish-prompts");
    await button(page, "确认登录").click();
    await newAccountRead;
    const staleRead = page.waitForResponse("**/api/wish-prompts");
    await held.fulfill({
      json: {
        prompts: [
          {
            trade_id: 33,
            rule_id: 45,
            item_id: 22,
            title: "旧账号购买",
            keywords: "私人关键词",
          },
        ],
      },
    });
    await staleRead;
    await button(page, "我的发布").click();
    await page.getByTitle("seller · 账户菜单", {exact:true}).waitFor();
    assert.equal(await region.count(), 0);
    console.log(
      "心愿与下架界面回归通过：独立决策、回包丢失、停用心愿取消、抢先预留、列表失败和跨账号迟到响应。",
    );
  } finally {
    await page.close();
  }
};
