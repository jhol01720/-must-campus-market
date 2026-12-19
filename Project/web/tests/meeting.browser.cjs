const assert = require("node:assert/strict");

const futureDay=(days)=>new Date(Date.now()+(days*24+8)*3600000).toISOString().slice(0,10);
const firstDay=futureDay(2), secondDay=futureDay(3), thirdDay=futureDay(4);

// Two accounts use independent cookie jars. A second buyer tab keeps version 1
// visible while both participants operate on the live order in their main tabs.
module.exports = async function meetingScenario(seller, buyer) {
  const button = (page, name) =>
    page.getByRole("button", { name, exact: true });
  const panel = (page) =>
    page.getByRole("region", { name: "见面交接", exact: true });
  const firstTime = firstDay+"T10:30",
    nextTime = secondDay+"T14:45";
  await panel(buyer).getByText("尚未约定", { exact: true }).waitFor();
  await button(buyer, "提出见面约定").click();
  assert.equal(await buyer.getByLabel("交接区域").inputValue(), "macau_campus");
  await buyer.getByLabel("交接区域").selectOption("macau_offcampus");
  await buyer.getByLabel("见面时间").fill(firstTime);
  await button(buyer, "改约校内").click();
  assert.equal(await buyer.getByLabel("见面时间").inputValue(), firstTime);
  await buyer.getByLabel("具体地点").fill("图书馆服务台 A 点");
  await button(buyer, "提交约定").click();
  await panel(buyer).getByText("图书馆服务台 A 点", { exact: true }).waitFor();

  const old = await buyer.context().newPage();
  try {
    old.setDefaultTimeout(6500);
    await old.goto(process.env.MCM_BROWSER_URL);
    await button(old, "我的交易").click();
    const row = old.locator("article.row").filter({
      has: old.getByText("网络编程教材",{exact:true}),
    });
    assert.match(await row.innerText(), /MOP\s*38(?:\.00)?/);
    await button(row,"查看订单").click();
    await old.locator(".name-price").filter({hasText:"网络编程教材"}).getByText(/^MOP\s*38(?:\.00)?$/).waitFor();
    await old.getByRole("dialog").getByText("珠海",{exact:true}).waitFor();
    await old.keyboard.press("Escape");
    await button(old,"我的交易").click();
    await button(row,"进入对话").click();
    await panel(old).getByText("图书馆服务台 A 点", { exact: true }).waitFor();
    // Delay background reads in this tab only; all writes reach the real gateway.
    let release;
    const held = new Promise((resolve) => {
      release = resolve;
    });
    const path = "**/api/trades/*/meeting";
    const delayReads = async (route) => {
      if (route.request().method() === "GET") await held;
      await route.continue();
    };
    await button(old, "确认时间和地点").waitFor();
    await old.route(path, delayReads);
    try {
      await button(buyer, "确认时间和地点").waitFor();
      await button(buyer, "确认时间和地点").click();
      await panel(buyer).getByText("等待卖家确认", { exact: true }).waitFor();
      await button(seller, "确认时间和地点").waitFor();
      await button(seller, "确认时间和地点").click();
      await panel(buyer).getByText("见面已约定", { exact: true }).waitFor();
      await button(seller, "更换时间地点").click();
      await seller.getByLabel("交接区域").selectOption("macau_offcampus");
      await seller.getByLabel("具体地点").fill("澳门商场服务台 B 点");
      await seller.getByLabel("见面时间").fill(nextTime);
      await panel(seller)
        .getByText("约在人多或有人值守的公共场所，先验货再付款。", {
          exact: true,
        })
        .waitFor();
      await button(seller, "提交约定").click();
      await panel(seller)
        .getByText("等待买家和卖家确认", { exact: true })
        .waitFor();
      const response = old.waitForResponse(
        (r) => r.url().endsWith("/meeting") && r.request().method() === "POST",
      );
      await button(old, "确认时间和地点").click();
      assert.equal((await response).status(), 409);
    } finally {
      release();
    }
    await panel(old)
      .getByText("澳门商场服务台 B 点", { exact: true })
      .waitFor();
    assert.match(await panel(old).innerText(), new RegExp(secondDay+" 14:45"));
    assert.match(await panel(old).innerText(), /地点、时间/);
    for (const name of ["改约校内", "更换时间地点", "取消交接", "举报"]) {
      assert.equal(await button(panel(old), name).isVisible(), true);
    }
    await button(old, "更换时间地点").click();
    const draftTime = thirdDay+"T11:00";
    await old.getByLabel("见面时间").fill(draftTime);
    await button(old, "改约校内").click();
    assert.equal(await old.getByLabel("交接区域").inputValue(), "macau_campus");
    assert.equal(await old.getByLabel("具体地点").inputValue(), "图书馆服务台");
    assert.equal(await old.getByLabel("见面时间").inputValue(), draftTime);
    await button(old, "放弃修改").click();
    await button(old, "复制约定").click();
    assert.match(
      await old.getByLabel("将复制的内容").inputValue(),
      /澳门商场服务台 B 点/,
    );
    await old.context().grantPermissions(["clipboard-read", "clipboard-write"]);
    await button(old, "确认复制").click();
    assert.match(
      await old.evaluate(() => navigator.clipboard.readText()),
      new RegExp(secondDay+" 14:45"),
    );
    await button(old, "确认时间和地点").waitFor();
    await button(old, "确认时间和地点").click();
    await panel(old).getByText("等待卖家确认", { exact: true }).waitFor();
    await button(seller, "确认时间和地点").waitFor();
    await button(seller, "确认时间和地点").click();
    await panel(old).getByText("见面已约定", { exact: true }).waitFor();
    // A reviewed proposal can also become stale through live polling, before the click.
    const editTime = async (time) => {
      await button(seller, "更换时间地点").click();
      await seller.getByLabel("见面时间").fill(time);
      await button(seller, "提交约定").click();
      await panel(seller)
        .getByText("等待买家和卖家确认", { exact: true })
        .waitFor();
    };
    // The shortcut changes the venue on the draft being edited, even if polling
    // fetches a newer version underneath it.
    await panel(buyer).getByText("见面已约定", { exact: true }).waitFor();
    await button(buyer, "更换时间地点").click();
    await buyer.getByLabel("见面时间").fill(draftTime);
    await editTime(thirdDay+"T15:00");
    await button(buyer, "按最新约定编辑").waitFor();
    await button(buyer, "改约校内").click();
    assert.equal(await buyer.getByLabel("见面时间").inputValue(), draftTime);
    assert.equal(await button(buyer, "按最新约定编辑").isVisible(), true);
    assert.equal(await button(buyer, "提交约定").count(), 0);
    await button(buyer, "放弃修改").click();
    await panel(old)
      .getByText(new RegExp(thirdDay+" 15:00"))
      .waitFor();
    await button(old, "确认时间和地点").waitFor();
    await button(old, "复制约定").click();
    await button(old, "确认时间和地点").focus();
    await editTime(thirdDay+"T16:00");
    await panel(old)
      .getByText(new RegExp(thirdDay+" 16:00"))
      .waitFor();
    assert.equal(await button(old, "确认时间和地点").evaluate(el=>el===document.activeElement), false);
    assert.equal(await button(old, "确认复制").count(), 0);
    await button(old, "确认时间和地点").waitFor();
    await button(old, "确认时间和地点").click();
    await button(seller, "确认时间和地点").waitFor();
    await button(seller, "确认时间和地点").click();
    await panel(old).getByText("见面已约定", { exact: true }).waitFor();
  } finally {
    await old.close();
  }
  console.log(
    "跨城与 BB-04 通过：珠海教材 40→38、原会话与订单、旧页 HTTP 409、校外提醒、手动复制和新版双确认",
  );
};

module.exports.reportScenario = async function reportScenario(
  buyer,
  staff,
  seller,
) {
  const button = (page, name) =>
    page.getByRole("button", { name, exact: true });
  await button(buyer, "我的交易").click();
  const row = buyer.locator("article.row").filter({
    has: buyer.getByText("原价教材",{exact:true}),
  });
  await button(row, "进入对话").click();
  await button(buyer, "提出见面约定").click();
  await buyer.getByLabel("交接区域").selectOption("zhuhai");
  await buyer.getByLabel("具体地点").fill("珠海客运站服务台");
  await buyer.getByLabel("见面时间").fill(thirdDay+"T09:00");
  await button(buyer, "提交约定").click();
  await button(buyer, "举报").click();
  await buyer.getByLabel("具体原因").fill("对方要求先转账才到服务台");
  // The terms cited in the draft stay the same; confirmations are frozen at filing.
  const sellerRow = seller.locator("article.row").filter({
    has: seller.getByText("原价教材",{exact:true}),
  });
  await button(seller, "我的交易").click();
  await button(sellerRow, "进入对话").click();
  await button(seller, "确认时间和地点").waitFor();
  await button(seller, "确认时间和地点").click();
  await buyer.getByText("等待买家确认", { exact: true }).waitFor();
  assert.doesNotMatch(
    await buyer.locator(".meeting-reports form").innerText(),
    /等待买家和卖家确认/,
  );
  await seller.keyboard.press("Escape");
  // Deliver the write to the real gateway, then lose only the browser response.
  const attempts = [];
  let committed;
  const reportPath = "**/api/trades/*/safety-reports";
  const dropFirstResponse = async route => {
    const req = route.request();
    if (req.method() !== "POST") return route.continue();
    attempts.push({ id: req.headers()["x-operation-id"], body: req.postData(), url:req.url() });
    if (attempts.length > 1) return route.continue();
    const result = await route.fetch();
    assert.equal(result.status(), 200);
    committed = await result.json();
    await route.abort("connectionreset");
  };
  await buyer.route(reportPath, dropFirstResponse);
  await button(buyer, "提交举报").click();
  await button(buyer, "重新提交举报").waitFor();
  await buyer.getByText("双方已成交，待交接").waitFor();
  await buyer.reload();
  await button(buyer, "我的交易").click();
  const otherOrder = buyer.locator("article.row").filter({
    has:buyer.getByText("网络编程教材",{exact:true})
  });
  await button(otherOrder, "查看订单").click();
  await button(buyer, "查看举报进度").waitFor();
  assert.equal(await buyer.locator(".meeting-reports form").count(), 0);
  await buyer.keyboard.press("Escape");
  await button(row, "进入对话").click();
  await button(buyer, "重新提交举报").waitFor();
  assert.equal(await buyer.getByLabel("具体原因").inputValue(), "对方要求先转账才到服务台");
  await button(buyer, "取消交接").click();
  await button(buyer, "确认取消交接").click();
  await button(row, "查看成交记录").click();
  await staff.reload();
  await button(staff, "接手并查看").click();
  await staff.getByText(/对方要求先转账才到服务台/).waitFor();
  await staff.getByText(/珠海客运站服务台/).waitFor();
  await staff.getByText("买家未确认，卖家已确认", { exact: true }).waitFor();
  await staff.getByLabel("处理意见").fill("已受理，请保留原会话记录");
  await button(staff, "提交处理意见").click();
  await staff.getByText("暂无待处理的介入申请。", {exact:true}).waitFor();
  await button(buyer, "重新提交举报").click();
  await buyer.getByText("举报 #" + committed.report_id + " · 已回复", {exact:true}).waitFor();
  await buyer.getByText("已受理，请保留原会话记录", {exact:true}).waitFor();
  await buyer.unroute(reportPath, dropFirstResponse);
  assert.equal(attempts.length, 2);
  assert.deepEqual(attempts[0], attempts[1]);
  assert.deepEqual(JSON.parse(attempts[0].body), { version:1, reason:"对方要求先转账才到服务台" });
  const list = await buyer.request.get(attempts[0].url);
  assert.deepEqual((await list.json()).reports.map(r => r.report_id), [committed.report_id]);
  await button(buyer, "查看举报进度").click();
  await buyer.getByText("已受理，请保留原会话记录", { exact: true }).waitFor();
  await buyer.keyboard.press("Escape");
  console.log(
    "安全举报通过：真实落库后丢弃响应，刷新、其他订单隔离、取消后原编号重试，仅一条回执，维护者认领并回复",
  );
};
