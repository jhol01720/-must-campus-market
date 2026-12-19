const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { randomUUID } = require("node:crypto");

const origin = process.env.MCM_BROWSER_URL;
const evidence = process.env.MCM_RESALE_EVIDENCE;
const fixture = name => path.resolve(__dirname, "../../tests/enhanced/fixtures", name);
const button = (page, name) => page.getByRole("button", { name, exact: true });
const headers = () => ({"X-MCM-Client":"web", "X-Operation-Id":randomUUID()});
const post = (page, endpoint, data = {}) => page.request.post(origin + "/api" + endpoint, { headers: headers(), data });
const get = (page, endpoint) => page.request.get(origin + "/api" + endpoint);
async function result(pending) {
  const response = await pending;
  assert(response.ok(), await response.text());
  return response.json();
}

async function originalPurchase(seller, buyer, itemId) {
  const { offer_id } = await result(post(buyer, "/items/" + itemId + "/inquiry"));
  const thread = "/offers/" + offer_id;
  const promise = await result(post(seller, thread + "/promise", {
    version:0, promised_specs:"LED 三档", defects:"旧单瑕疵，背板有划痕", return_24h:true,
  }));
  await result(post(buyer, thread + "/messages", {text:"旧单私信，见面后验货。"}));
  await result(post(buyer, thread + "/price", {version:promise.version, price_cents:3700}));
  await result(post(seller, thread + "/agree", {version:promise.version + 1}));
  const { trade_id } = await result(post(buyer, thread + "/agree", {version:promise.version + 1}));
  const order = "/trades/" + trade_id;
  const day = new Date(Date.now() + 3 * 86400000).toISOString().slice(0,10);
  await result(post(seller, order + "/meeting", {
    action:"set", version:0, area:"macau_campus", place:"旧单交接地点，图书馆服务台", time:day + "T14:00",
  }));
  const completed = await result(post(buyer, order + "/complete"));
  await result(post(buyer, order + "/after-sale", {action:"open", version:0, note:"旧单售后记录，询问配件。"}));
  return completed;
}

module.exports = async function resale(seller, buyer, visitor) {
  const originalMedia = await result(seller.request.post(origin + "/api/media", {
    headers: headers(), multipart: {file: {name:"lamp.jpg", mimeType:"image/jpeg", buffer:await fs.readFile(fixture("lamp.jpg"))}},
  }));
  const original = await result(post(seller, "/items", {
    title: "旧订单阅读灯", description: "原卖家说明，灯座完好。",
    city: "macau_campus", price_cents: 4000, images: [originalMedia.ref],
  }));
  const order = await originalPurchase(seller, buyer, original.item_id);
  const resalePath = "/trades/" + order.trade_id + "/resale";
  const termsPath = "/trades/" + order.trade_id + "/terms";
  const originalTerms = await result(get(buyer, termsPath));
  assert.equal((await get(seller, resalePath)).status(), 403);
  assert.equal((await get(visitor, resalePath)).status(), 403);
  assert.equal((await post(buyer, resalePath, {
    title:"漏填瑕疵声明", description:"灯已测试。", city:"zhuhai",
    price_cents:3100, images:[], in_possession:true,
  })).status(), 422);

  await buyer.reload();
  await button(buyer, "我的交易").click();
  const orderRow = buyer.getByRole("article").filter({hasText:original.title});
  await button(orderRow, "查看订单").click();
  await buyer.getByText("转卖与退回",{exact:true}).click();
  await button(buyer, "转卖这件").click();
  assert.equal(await buyer.getByLabel("物品名称").inputValue(), original.title);
  assert.equal(await buyer.getByLabel("你的价格（MOP）").inputValue(), "");
  assert.match(await buyer.getByLabel("使用情况").inputValue(), /LED 三档/);
  await buyer.getByText("查看原单资料", {exact:true}).click();
  await buyer.getByText("旧单瑕疵，背板有划痕", {exact:false}).waitFor();
  assert.equal((await result(get(visitor, "/catalog"))).items.length, 0);
  await buyer.getByLabel("添加商品媒体").setInputFiles(fixture("lamp.jpg"));
  await buyer.getByLabel("封面来源").selectOption("actual");
  assert.equal(await buyer.getByLabel("物品名称").inputValue(), original.title);
  await buyer.getByLabel("物品名称").fill("阅读灯 · 再转让");
  await buyer.getByLabel("使用情况").fill("灯座新增划痕，开关正常。");
  await buyer.getByLabel("当前瑕疵声明").selectOption("known");
  await buyer.getByLabel("物品所在地").selectOption("zhuhai");
  await buyer.getByLabel("你的价格（MOP）").fill("31.5");
  await buyer.getByLabel("物品仍在我手上").check();
  await button(buyer, "预览转卖").click();
  if (evidence) await buyer.screenshot({path: path.join(evidence, "resale-preview.png")});

  // Drop the HTTP response only after the real C transaction has committed.
  let committed;
  await buyer.route("**/api" + resalePath, async route => {
    if (route.request().method() !== "POST" || committed) return route.continue();
    const upstream = await route.fetch();
    assert(upstream.ok(), await upstream.text());
    committed = await upstream.json();
    await route.abort("failed");
  });
  await button(buyer, "确认发布").click();
  await buyer.getByText("网络中断，请先查询最新状态再操作", {exact:true}).waitFor();
  await button(buyer, "确认发布").click();
  await button(buyer, "查看我的转卖").waitFor();
  assert.equal((await result(get(buyer, resalePath))).item_id, committed.item_id);
  const visible = (await result(get(visitor, "/catalog"))).items;
  assert.equal(visible.length, 1);
  assert.equal(visible[0].title, "阅读灯 · 再转让");
  assert.equal(visible[0].price_cents, 3150);
  assert.equal(visible[0].city, "zhuhai");
  assert.notEqual(visible[0].images[0], originalMedia.ref);
  const publicDetail = await result(get(visitor, "/items/" + committed.item_id));
  const publicData = JSON.stringify([visible, publicDetail]);
  for (const secret of ["原卖家说明", "旧单瑕疵", "旧单私信", "旧单交接地点", "旧单售后记录", "bookfriend", "3700", originalMedia.ref])
    assert(!publicData.includes(secret), "Source-only data leaked: " + secret);
  assert.match(publicDetail.description, /^【瑕疵声明：有已知瑕疵】 /);
  assert.equal(publicDetail.seller_id, order.buyer_id);
  assert.notEqual(publicDetail.seller_id, order.seller_id);
  if (evidence) await buyer.screenshot({path: path.join(evidence, "resale-recovered.png")});

  await visitor.reload();
  await button(visitor, "阅读灯 · 再转让，MOP 31.50，可交易，查看详情").click();
  const detail = visitor.getByRole("dialog");
  await detail.getByText("灯座新增划痕，开关正常。", {exact:true}).waitFor();
  if (evidence) await visitor.screenshot({path:path.join(evidence, "resale-third-buyer.png")});
  await button(visitor, "联系卖家").click();
  await button(visitor, "按 MOP 31.50 确认").click();
  await visitor.locator(".role-states > div").filter({hasText:"买家"}).getByText("已确认",{exact:true}).waitFor();

  await buyer.reload();
  await button(buyer, "我的交易").click();
  const newRow = buyer.getByRole("article").filter({hasText:"阅读灯 · 再转让"});
  await button(newRow, "进入对话").click();
  await button(buyer, "确认 MOP 31.50").click();
  await visitor.getByText("双方已成交，待交接", {exact:true}).waitFor();
  const completed = visitor.waitForResponse(r => /\/api\/trades\/\d+\/complete$/.test(r.url()) && r.request().method() === "POST");
  await button(visitor, "已收到物品，确认完成").click();
  const newOrder = await result(completed);
  await button(visitor, "查看订单").click();
  await visitor.getByText("转卖与退回",{exact:true}).click();
  await button(visitor, "转卖这件").waitFor();
  if (evidence) await visitor.screenshot({path:path.join(evidence, "resale-third-completed.png")});
  assert.equal(newOrder.state, 3);
  assert.equal(newOrder.price_cents, 3150);
  assert.deepEqual(await result(get(buyer, termsPath)), originalTerms);
  assert.equal((await get(visitor, termsPath)).status(), 404);
  assert.equal((await result(get(visitor, "/trades/" + newOrder.trade_id + "/resale"))).item_id, 0);
  await buyer.reload();
  await button(buyer, "我的交易").click();
  await button(buyer.getByRole("article").filter({hasText:original.title}), "查看订单").click();
  await buyer.getByText("原卖家说明，灯座完好。", {exact:true}).waitFor();
  await button(buyer, "查看我的转卖").waitFor();
  if (evidence) await fs.writeFile(path.join(evidence, "resale-browser.json"), JSON.stringify({
    original_item:original.item_id, original_trade:order.trade_id, resale_item:committed.item_id,
    resale_trade:newOrder.trade_id, dropped_after_commit:true, public_listing_count:visible.length,
    public_price:newOrder.price_cents, frozen_terms_preserved:true, new_owner_eligible:true,
    third_buyer_handover:"UI", original_listing_fixture:"lamp.jpg",
    resale_upload_fixture:"lamp.jpg independently uploaded by purchaser and declared actual",
    new_media_reference_verified:true, original_private_fields_absent:true
  }, null, 2) + "\n");
  console.log("Resale preview, committed response loss, single listing, later sale and frozen source verified.");
};
