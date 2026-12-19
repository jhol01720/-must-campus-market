// Drives the built page through two transport failures that a healthy live server cannot reliably reproduce.
const assert = require("node:assert/strict");

module.exports = async function verifyWantedRecovery(context) {
  const page = await context.newPage();
  let account = 21;
  const attempts = [];
  const receipt = { post_id: 42, response_id: 0, offer_id: 0, item_id: 0 };
  let savedKey;
  let inventoryReads = 0;
  const chatWrites = [];
  const responsePair = [11, 12].map((id) => ({
    id,
    title: "同款教材",
    item_id: id,
    seller_id: 22,
    offer_id: 0,
  }));
  let blockedPath = "";
  let blockedStatus = 0;
  const post = {
    id: 42,
    own: true,
    title: "流体力学",
    area: "both",
    status: "open",
  };
  const button = (name) => page.getByRole("button", { name, exact: true });
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const reply = (json, status = 200) => route.fulfill({ json, status });
    if (path === blockedPath)
      return reply({ detail: "记录不可用" }, blockedStatus);
    if (path === "/api/me")
      return reply({ user_id: account, username: "reader" + account });
    if (path === "/api/inbox")
      return reply({
        items: [],
        notices: [],
        wishes:
          account === 21
            ? [
                {
                  rule_id: 5,
                  keywords: post.title,
                  max_price: 9600,
                  enabled: true,
                },
              ]
            : [],
      });
    if (path === "/api/wanted" && request.method() === "POST") {
      assert.equal(account, 21);
      attempts.push({
        key: request.headers()["x-operation-id"],
        body: request.postData(),
      });
      if (attempts.length === 2) savedKey = attempts[1].key;
      return route.abort("connectionreset");
    }
    if (path === "/api/wanted")
      return reply({
        posts: savedKey ? [{ ...post, own: account === 21 }] : [],
        next_before: 0,
      });
    if (
      path === "/api/catalog" &&
      new URL(request.url()).searchParams.get("scope") === "mine"
    ) {
      inventoryReads++;
      if (inventoryReads === 1)
        return reply({ detail: "商品清单连接中断" }, 503);
      const item = {
        item_id: 7,
        seller_id: 22,
        state: 1,
        title: "物理笔记",
        description: "",
        images: [],
        price_cents: 2900,
      };
      const newer = { ...item, item_id: 8, title: "计算机导论" };
      return reply({
        items:
          inventoryReads === 2
            ? [item]
            : inventoryReads === 3
              ? [item, newer]
              : [newer],
        next_before: 0,
      });
    }
    if (path === "/api/wanted/42")
      return reply({ ...post, own: account === 21 });
    if (path === "/api/wanted/42/responses")
      return reply({
        responses:
          account === 22
            ? [
                {
                  id: 9,
                  title: "我的旧回应",
                  item_id: 11,
                  seller_id: 22,
                  offer_id: 17,
                },
              ]
            : responsePair,
        next_before: 0,
      });
    if (path === "/api/items/11") return reply({ detail: "商品暂不可用" }, 404);
    if (path === "/api/items/12")
      return reply({
        item_id: 12,
        seller_id: 22,
        title: "同款教材",
        description: "第二本的附录有笔记",
        images: ["book.jpg"],
        price_cents: 3800,
        state: 1,
        city: "zhuhai",
      });
    if (path === "/api/media/book.jpg/info")
      return reply({ref: "book.jpg", kind: "image", url: "/api/images/book.jpg"});
    if (path === "/api/images/book.jpg")
      return route.fulfill({
        path: require("node:path").join(
          __dirname,
          "../../tests/enhanced/fixtures/book.jpg",
        ),
        contentType: "image/jpeg",
      });
    if (path.endsWith("/inquiry") || path.endsWith("/chat")) {
      chatWrites.push(path);
      assert.equal(path, "/api/wanted/42/responses/12/chat");
      responsePair[1].offer_id = 38;
      return reply({ post_id: 42, item_id: 12, response_id: 12, offer_id: 38 });
    }
    if (path === "/api/offers/38/conversation")
      return reply({
        seller_id: 22,
        buyer_id: 21,
        trade_id: 0,
        price_cents: 0,
        seller_agreed: false,
        buyer_agreed: false,
        offer_state: 5,
        item_state: 1,
        version: 0,
        trade_state: 0,
        more: false,
        messages: [],
      });
    if (path.startsWith("/api/wanted-operations/")) {
      assert.equal(account, 21);
      assert.equal(path, "/api/wanted-operations/" + attempts[0].key);
      return savedKey ? reply(receipt) : reply({ detail: "无此回执" }, 404);
    }
    return route.fallback();
  });
  try {
    await page.goto("https://market.test/");
    await page.getByRole("button", { name: "我的心愿", exact: true }).click();
    await button("发布求购").click();
    await page.getByText("发布求购不会改变当前到货提醒设置。", {exact:false}).waitFor();
    assert.equal(await page.getByLabel("公开预算（MOP）").inputValue(), "");
    await page.getByLabel("交接区域").selectOption("both");
    await button("预览求购").click();
    const preview = page.getByRole("region", { name: "求购预览" });
    await preview.getByRole("heading", { name: post.title }).waitFor();
    assert.doesNotMatch(await preview.innerText(), /预算|96/);
    assert.equal(attempts.length, 0);
    await button("返回修改").click();
    await button("预览求购").click();
    await button("确认发布").click();
    await button("核对求购结果").waitFor();
    assert.deepEqual(JSON.parse(attempts[0].body), {
      rule_id: 5,
      title: post.title,
      area: "both",
    });

    await page.getByLabel("账户菜单", {exact:true}).click();
    await button("退出登录").click();
    await button("登录逛逛").waitFor();
    account = 22;
    await page.reload();
    await button("同学在找").click();
    await page.getByText("当前区域暂无公开求购。").waitFor();
    assert.equal(await button("核对求购结果").count(), 0);
    assert.equal(await page.getByText(post.title).count(), 0);

    account = 21;
    await page.reload();
    await button("核对求购结果").click();
    await button("重新提交").click();
    await button("核对求购结果").waitFor();
    assert.deepEqual(attempts[0], attempts[1]);
    await page.reload();
    await button("核对求购结果").click();
    await page
      .getByRole("region", { name: "求购详情" })
      .getByRole("heading", { name: post.title })
      .waitFor();
    assert.equal(attempts.length, 2);
    assert.equal(await button("核对求购结果").count(), 0);
    const responses = page.getByRole("region", { name: "求购回应" });
    assert.equal(
      await responses.getByRole("heading", { name: "同款教材" }).count(),
      2,
    );
    const second = responses
      .getByRole("article")
      .filter({ hasText: "商品 #12" });
    await second.getByRole("button", { name: "查看商品" }).click();
    const product = page.getByRole("dialog", { name: "同款教材" });
    await product.getByText("第二本的附录有笔记").waitFor();
    assert.equal(
      await product.getByRole("button", { name: "聊一聊" }).count(),
      0,
    );
    await product.getByRole("button", { name: /查看.*大图/ }).click();
    await page.waitForFunction(() =>
      [...document.querySelectorAll(".market-lightbox img")].some(
        (img) => img.naturalWidth > 0,
      ),
    );
    await button("关闭大图").click();
    await product.getByText("第二本的附录有笔记").waitFor();
    await button("关闭").click();
    assert.deepEqual(chatWrites, []);
    await second.getByRole("button", { name: "继续聊" }).click();
    await product.getByRole("textbox", { name: "消息" }).waitFor();
    assert.deepEqual(chatWrites, ["/api/wanted/42/responses/12/chat"]);
    await button("关闭").click();

    // A known conversation is usable while its optional catalog detail is still in flight.
    let releaseDetail;
    const delayedDetail = new Promise(resolve => { releaseDetail = resolve; });
    await page.route("**/api/items/12", async route => {
      await delayedDetail;
      await route.fallback();
    }, {times:1});
    const requested = page.waitForRequest("**/api/items/12");
    await second.getByRole("button", { name: "继续聊" }).click();
    await requested;
    await page.getByRole("dialog").getByRole("textbox", {name:"消息"}).waitFor();
    await button("关闭").click();
    await button("我的交易").click();
    const returned = page.waitForResponse("**/api/items/12");
    releaseDetail();
    await returned;
    await page.getByRole("heading", {name:"交易记录"}).waitFor();
    assert.equal(await page.getByRole("dialog").count(), 0);
    assert.deepEqual(chatWrites, Array(2).fill("/api/wanted/42/responses/12/chat"));
    account = 22;
    await page.reload();
    await button("同学在找").click();
    await button("我有").click();
    await button("重新读取在售商品").waitFor();
    const inventory = page.getByLabel("我的在售商品");
    assert.equal(await inventory.isDisabled(), true);
    await button("重新读取在售商品").click();
    await inventory.selectOption("7");
    await button("刷新").click();
    await inventory.locator('option[value="8"]').waitFor({ state: "attached" });
    assert.equal(await inventory.inputValue(), "7");
    await button("刷新").click();
    await inventory.locator('option[value="7"]').waitFor({ state: "detached" });
    assert.equal(await inventory.inputValue(), "");
    assert.equal(await button("提交回应").isDisabled(), true);
    assert.equal(inventoryReads, 4);
    await page.getByRole("article").filter({hasText:"我的旧回应"}).getByRole("button", {name:"继续聊"}).click();
    await page.getByRole("dialog").getByText("旧消息", {exact:true}).waitFor();
    await button("关闭").click();
    assert.equal(chatWrites.length, 2);
    const detail = page.getByRole("region", { name: "求购详情" });
    for (const [path, status] of [
      ["/api/wanted/42", 403],
      ["/api/wanted/42/responses", 404],
    ]) {
      await detail.getByRole("heading", { name: post.title }).waitFor();
      await detail.getByRole("heading", { name: "我的旧回应" }).waitFor();
      blockedPath = path;
      blockedStatus = status;
      const denied = page.waitForResponse(
        (r) => new URL(r.url()).pathname === path && r.status() === status,
      );
      await button("刷新").click();
      await denied;
      await detail
        .getByRole("heading", { name: post.title })
        .waitFor({ state: "detached" });
      assert.equal(await detail.getByText("我的旧回应").count(), 0);
      assert.equal(await button("提交回应").count(), 0);
      assert.equal(await button("继续聊").count(), 0);
      await detail
        .getByRole("alert")
        .filter({ hasText: /当前无法查看这条求购/ })
        .waitFor();
      await button("返回求购列表").click();
      blockedPath = "";
      if (status === 403) await button("我有").click();
    }
    console.log(
      "详情权限回归通过：详情 403 或回应 404 后清除旧内容和操作，并可返回列表。",
    );
    console.log(
      "库存弱网回归通过：失败可重试、刷新保留仍在售选择、下架商品自动清除。",
    );
    console.log(
      "求购弱网回归通过：草稿预览无写入、原私人预算省略、跨账号隔离、404 后按原载荷重试、已提交回执只查询。",
    );
  } finally {
    await page.close();
  }
};
