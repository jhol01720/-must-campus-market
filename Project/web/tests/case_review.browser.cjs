const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { randomUUID } = require("node:crypto");

const api = process.env.MCM_BROWSER_URL + "/api";
const fixture = (name) =>
  path.resolve(__dirname, "../../tests/enhanced/fixtures", name);
const headers = () => ({
  "X-MCM-Client": "web",
  "X-Operation-Id": randomUUID(),
});
const button = (page, name) => page.getByRole("button", { name, exact: true });
async function json(response) {
  assert.ok(response.ok(), response.url() + " " + response.status());
  return response.json();
}
async function post(page, route, data) {
  return json(
    await page.request.post(api + route, { data, headers: headers() }),
  );
}
async function photo(page) {
  return (
    await json(
      await page.request.post(api + "/media", {
        headers: headers(),
        multipart: {
          file: {
            name: "disk.jpg",
            mimeType: "image/jpeg",
            buffer: await fs.readFile(fixture("book.jpg")),
          },
        },
      }),
    )
  ).ref;
}
async function openOrder(page, label) {
  await page.goto(process.env.MCM_BROWSER_URL);
  await button(page, "我的交易").click();
  await button(page, label).click();
}

// Lose one reply only after the real gateway has acknowledged its committed write.
async function dropReply(page, route) {
  await page.evaluate((route) => {
    const send = window.fetch;
    window.fetch = async (...args) => {
      const response = await send(...args);
      if (
        new URL(response.url).pathname === "/api" + route &&
        args[1]?.method === "POST" &&
        response.ok
      ) {
        window.fetch = send;
        await response.arrayBuffer();
        throw new TypeError("Simulated lost response");
      }
      return response;
    };
  }, route);
}

module.exports = async function (seller, buyer, staff, visitor) {
  const item = await post(seller, "/items", {
    city: "zhuhai",
    title: "标记硬盘",
    description: "容量 512 GB",
    price_cents: 3800,
    images: [await photo(seller)],
  });
  const offer = await post(buyer, "/items/" + item.item_id + "/offers", {
    price_cents: 3800,
  });
  const thread = "/offers/" + offer.offer_id;
  for (const p of [seller, buyer]) await post(p, thread + "/agree", {});
  const { trade_id } = await json(
    await buyer.request.get(api + thread + "/conversation"),
  );
  await post(buyer, "/trades/" + trade_id + "/complete", {});
  await post(seller, thread + "/contact", { blocked: true });
  await openOrder(buyer, "查看订单");
  await button(buyer, "联系交易对方").click();
  await buyer.getByLabel("添加聊天附件").waitFor({ state: "attached" });
  assert.ok(await buyer.getByLabel("添加聊天附件").isDisabled());
  await openOrder(buyer, "查看订单");
  await button(buyer, "举报订单").click();
  await buyer.locator(".report-evidence summary").click();
  const form = buyer.locator(".incident-form");
  await form.getByLabel("简单说说发生了什么").fill("容量");
  await form.getByLabel("具体情况").fill("请核对照片的硬盘标记");

  assert.equal(
    await form.getByLabel("附上新材料", { exact: true }).count(),
    1,
    "屏蔽普通私聊后，原单争议表单仍须允许上传新证物",
  );
  await dropReply(buyer, "/media");
  const uploadRequests = [];
  const trackUpload = (request) => {
    if (request.method() === "POST" && request.url() === api + "/media")
      uploadRequests.push(request.headers()["x-operation-id"]);
  };
  buyer.on("request", trackUpload);
  const recovered = buyer.waitForResponse((r) =>
    r.url().startsWith(api + "/media-operations/"),
  );
  await form
    .getByLabel("附上新材料", { exact: true })
    .setInputFiles(fixture("case-a-overview.jpg"));
  await form.getByText("已选 1 项材料").waitFor();
  const receiptLookup = await recovered;
  buyer.off("request", trackUpload);
  assert.equal(receiptLookup.status(), 200);
  assert.deepEqual(uploadRequests, [receiptLookup.url().split("/").at(-1)]);
  await dropReply(buyer, "/incidents");
  await button(form, "提交举报").click();
  await form.getByRole("alert").waitFor();
  await button(form, "提交举报").click();
  const receipt = await buyer.locator(".incident-detail h3").textContent();
  const cid = Number(receipt.match(/#(\d+)/)[1]);
  const route = "/incidents/" + cid;
  const filed = await json(await buyer.request.get(api + route));
  assert.equal(filed.events.filter((e) => e.kind === "file").length, 1);
  const original = filed.events[0].media[0];
  assert.ok(original);
  await openOrder(seller, "查看订单");
  await button(seller, "举报订单").click();
  await seller
    .getByRole("button", { name: new RegExp("案件 #" + cid + " ·") })
    .click();
  const reply = seller.locator(".incident-form");
  await reply.getByLabel("案件操作").selectOption("evidence");
  await reply.getByLabel("陈述与回应").fill("卖家补交接盘记录");
  await reply
    .getByLabel("附上新材料", { exact: true })
    .setInputFiles(fixture("case-a-capacity.mp4"));
  await reply.getByText("已选 1 项材料").waitFor();
  const saved = seller.waitForResponse(
    (r) =>
      r.url() === api + route + "/actions" && r.request().method() === "POST",
  );
  await button(reply, "补充证据").click();
  await json(await saved);
  const record = await json(await buyer.request.get(api + route));
  const [clip] = record.events.find((e) => e.kind === "evidence").media;
  const video = "/media/" + clip + "/play?case_id=" + cid;
  assert.equal((await buyer.request.get(api + video)).status(), 200);
  assert.equal((await visitor.request.get(api + video)).status(), 403);
  assert.equal((await staff.request.get(api + video)).status(), 403);
  await post(staff, route + "/actions", {
    action: "claim",
    version: record.version,
  });
  assert.equal((await staff.request.get(api + video)).status(), 200);
  assert.equal(
    (await json(await seller.request.get(api + thread + "/conversation")))
      .messages.length,
    0,
  );
  console.log(
    "屏蔽下原单双方分别提交新照片和视频；上传与立案回包丢失后只有一个事件，聊天消息 0，案内媒体授权通过。",
  );
  await post(seller, thread + "/contact", { blocked: false });
  for (let i = 0; i < 12; i++)
    await post(seller, thread + "/messages", { text: "正常消息 " + i });
  const throttled = await seller.request.post(api + thread + "/messages", {
    headers: headers(),
    data: { text: "超限消息" },
  });
  assert.equal(throttled.status(), 429);
  await openOrder(seller, "查看订单");
  await button(seller, "联系交易对方").click();
  await seller.getByLabel("添加聊天附件").waitFor({ state: "attached" });
  assert.ok(await seller.getByLabel("添加聊天附件").isDisabled());
  await openOrder(seller, "查看订单");
  await button(seller, "举报订单").click();
  await seller
    .getByRole("button", { name: new RegExp("案件 #" + cid + " ·") })
    .click();
  await reply.getByLabel("案件操作").selectOption("evidence");
  await reply.getByLabel("陈述与回应").fill("冷却期间补交材料");

  await reply
    .getByLabel("附上新材料", { exact: true })
    .setInputFiles(fixture("case-a-listing.jpg"));
  await reply.getByText("已选 1 项材料").waitFor();
  const received = seller.waitForResponse(
    (r) =>
      r.url() === api + route + "/actions" && r.request().method() === "POST",
  );
  await button(reply, "补充证据").click();
  await json(await received);
  const updated = await json(await seller.request.get(api + route));
  assert.equal(updated.events.at(-1).media.length, 1);
  console.log("普通消息冷却期间，结构化案件补交新照片成功。");

  const listing = await post(seller, "/items", {
    city: "zhuhai",
    title: "新刊登",
    price_cents: 1500,
    images: [await photo(seller)],
  });
  const complaint = await post(visitor, "/incidents", {
    item_id: listing.item_id,
    fact_key: "容量标记",
    note: "请核验刊登中的容量标记",
  });
  const publicRoute = "/incidents/" + complaint.case_id;
  const sourceId = (await json(await visitor.request.get(api + "/me"))).user_id;
  const sellerId = (await json(await seller.request.get(api + "/me"))).user_id;
  await staff.goto(process.env.MCM_BROWSER_URL);
  await staff.getByRole("heading", { name: "案件受理" }).waitFor();
  await staff
    .locator("article.transaction")
    .filter({ hasText: "争议案件 #" + complaint.case_id })
    .getByRole("button", { name: "接手并查看" })
    .click();
  const desk = staff.locator(".incident-detail");
  await desk.getByLabel("案件操作").selectOption("request_evidence");
  const recipient = desk.getByLabel("处理或通知对象");
  const values = () =>
    recipient
      .locator("option")
      .evaluateAll((options) => options.map((o) => o.value));
  assert.deepEqual(
    await values(),
    [String(sellerId), String(sourceId)],
    "对公开商品索证时，可选择卖家及本案的独立来源",
  );
  await recipient.selectOption(String(sourceId));
  await desk.getByLabel("案件操作").selectOption("decide");
  assert.deepEqual(await values(), [String(sellerId)]);
  assert.equal(await recipient.inputValue(), String(sellerId));
  for (const [kind, caption, note] of [
    ["request_evidence", "要求补证", "请补充原始外观照片"],
    ["notify", "发送案件通知", "材料可以继续在本案提交"],
  ]) {
    await desk.getByLabel("案件操作").selectOption(kind);
    await recipient.selectOption(String(sourceId));
    await desk.getByLabel("陈述与回应").fill(note);
    const sent = staff.waitForResponse(
      (r) =>
        r.url() === api + publicRoute + "/actions" &&
        r.request().method() === "POST",
    );
    await button(desk, caption).click();
    const { event_id } = await json(await sent);
    await desk
      .locator(".incident-events")
      .getByText(note, { exact: true })
      .waitFor();
    for (const [viewer, expected] of [
      [visitor, true],
      [buyer, false],
      [seller, false],
    ]) {
      const { notices } = await json(
        await viewer.request.get(api + "/case-notices"),
      );
      assert.equal(
        notices.some((n) => n.event_id === event_id),
        expected,
      );
    }
  }
  for (const viewer of [visitor, seller]) {
    const view = await json(await viewer.request.get(api + publicRoute));
    assert.ok(!("contact_source_ids" in view));
  }
  console.log(
    "公开举报索证和通知均只到本案指定来源，切换至决定后对象恢复为卖家。",
  );
};
