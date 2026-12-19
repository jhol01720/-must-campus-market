const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");
const fs = require("node:fs/promises");
const path = require("node:path");

const button = (page, name) => page.getByRole("button", {name, exact:true});
const base = process.env.MCM_BROWSER_URL;

async function request(page, route, data) {
  const url = base + "/api" + route;
  const reply = data === undefined ? await page.request.get(url) :
    await page.request.post(url, {data, headers:{"X-MCM-Client":"web","X-Operation-Id":randomUUID()}});
  assert.equal(reply.status(), 200, await reply.text());
  return reply.json();
}

module.exports = async function receiptScreens(seller, buyer) {
  const output = process.env.MCM_ACCEPTANCE_OUTPUT || path.resolve(__dirname,"../../tests/results/acceptance/recovery");
  await fs.mkdir(output, { recursive:true });
  seller.setDefaultTimeout(10000);
  buyer.setDefaultTimeout(10000);
  const pub = {};
  await button(seller, "发布闲置").click();
  await seller.getByLabel("添加商品媒体").setInputFiles(
    path.resolve(__dirname, "../../tests/enhanced/fixtures/book.jpg"));
  await seller.getByLabel("封面来源").selectOption("illustration");
  await seller.getByLabel("物品名称").fill("回执教材");
  await seller.getByLabel("物品所在地").selectOption("zhuhai");
  await seller.getByLabel("你的价格（MOP）").fill("40");
  await seller.route("**/api/items", async route => {
    pub.key = route.request().headers()["x-operation-id"];
    pub.payload = route.request().postDataJSON();
    const upstream = await route.fetch();
    assert.equal(upstream.status(), 200, await upstream.text());
    pub.committed = await upstream.json();
    await route.abort("connectionreset");
  }, { times:1 });
  // Simulate a failed automatic lookup, then restore the connection on reload.
  await seller.route("**/api/publications/*",route=>route.abort("failed"),{times:1});
  await button(seller,"发布这件物品").click();
  const check = button(seller, "核对发布结果");
  await check.waitFor();
  await check.locator("..").getByText(/草稿已保留.*恢复连接后会自动核对/).waitFor();
  pub.pending_screen = await check.locator("..").innerText();
  assert.equal(await button(seller,"重新发布").count(), 0);
  const lookup = seller.waitForResponse(r => r.url().endsWith("/publications/" + pub.key));
  await seller.reload();
  const recovered = await lookup;
  assert.equal(recovered.status(),200);
  pub.recovered = await recovered.json();
  assert.equal(pub.committed.item_id, pub.recovered.item_id);
  const title = seller.getByRole("button", {name:/^回执教材，MOP 40，/});
  try { await title.waitFor(); } catch(error) { console.log("Publication screen",await seller.locator("main").innerText()); throw error; }
  assert.equal(await title.count(), 1);
  console.log("A05 browser", JSON.stringify(pub));

  // Prepare a normal reservation via the two authenticated browser contexts.
  const tomorrow = new Date(Date.now() + 2 * 86400000).toISOString().slice(0,10);
  const start = tomorrow + "T14:00", end = tomorrow + "T18:00";
  const upload = await seller.request.post(base+"/api/images", {headers:{"X-MCM-Client":"web"}, multipart:{
    file:{name:"lamp.jpg",mimeType:"image/jpeg",buffer:await fs.readFile(path.resolve(__dirname,"../../tests/enhanced/fixtures/lamp.jpg"))}
  }});
  assert.equal(upload.status(),200,await upload.text());
  const ref = (await upload.json()).ref;
  const batch = await request(seller,"/move-batches",{scene:"zhuhai",deadline:end,windows:[{start,end}],
    items:[{title:"回执台灯",city:"zhuhai",price_cents:4000,description:"需自提",images:[ref],declarations:{[ref]:"actual"}}]});
  const item = batch.item_ids[0];
  const offer = (await request(buyer, "/items/"+item+"/inquiry", {})).offer_id;
  const thread = "/offers/"+offer;
  await request(buyer,thread+"/price",{version:0,price_cents:3800});
  await request(buyer,thread+"/pickup",{version:1,batch_id:batch.batch_id,start,end});
  const version = (await request(buyer,thread+"/conversation")).version;
  const consent = {version,batch_id:batch.batch_id};
  assert.equal((await request(seller,thread+"/move-agree",consent)).trade_id,0);

  await buyer.goto(base);
  await button(buyer,"我的交易").click();
  const row = buyer.locator("article.row").filter({hasText:"回执台灯"});
  await button(row,"进入对话").click();
  try { await button(buyer, "确认 MOP 38").waitFor(); } catch (e) { console.log("Buyer workspace",await buyer.locator("body").innerText()); throw e; }

  const attempts = [];
  let order;
  await buyer.route("**/api"+thread+"/move-agree", async route => {
    attempts.push({key:route.request().headers()["x-operation-id"], body:route.request().postData()});
    if (attempts.length === 2) {
      const upstream = await route.fetch();
      assert.equal(upstream.status(), 200, await upstream.text());
      order = await upstream.json();
    }
    // First attempt never reaches the service. The second loses only its reply.
    await route.abort("connectionreset");
  }, {times:2});
  await button(buyer, "确认 MOP 38").click();
  const dialog = buyer.getByRole("dialog",{name:"核对出清操作",exact:true});
  const checkOrder = button(dialog, "查看操作结果"), retry = button(dialog, "重新提交");
  await checkOrder.waitFor();
  assert.equal(await retry.count(), 0);
  const missingReply = buyer.waitForResponse(r => r.url().endsWith("/move-operations/"+attempts[0].key));
  await checkOrder.click();
  assert.equal((await missingReply).status(), 404);
  await retry.waitFor();
  const missing = await dialog.innerText();
  assert.match(missing,/暂未查到结果。内容已保留，可以重新提交/);
  await dialog.screenshot({path:path.join(output,"move-retry.png")});
  const dropped = buyer.waitForEvent("requestfailed",r=>r.url().endsWith(thread+"/move-agree"));
  await retry.click();
  await dropped;
  assert.deepEqual(attempts[0],attempts[1]);
  await buyer.reload();
  await checkOrder.waitFor();
  const foundReply = buyer.waitForResponse(r => r.url().endsWith("/move-operations/"+attempts[0].key));
  await checkOrder.click();
  const found = await foundReply;
  assert.equal(found.status(),200);
  assert.deepEqual(await found.json(),order);
  const toast = buyer.getByText("已核对订单 #"+order.trade_id,{exact:true});
  await toast.waitFor();
  const outcome = await toast.innerText();
  await button(buyer,"我的交易").click();
  const traded = buyer.locator("article.row").filter({hasText:"回执台灯"});
  await button(traded,"查看订单").waitFor();
  const orderText = await traded.innerText();
  const trades = (await request(buyer,"/exchanges")).trades.filter(t=>t.item_id===item);
  assert.deepEqual(trades.map(t=>[t.trade_id,t.state]),[[order.trade_id,2]]);
  const move = {item,offer,attempts,missing_screen:missing,verified_screen:outcome,order_screen:orderText,order,trades};
  console.log("M02 browser",JSON.stringify(move));
  await fs.writeFile(path.join(output,"receipt-screens.json"), JSON.stringify({publication:pub,move},null,2)+"\n");
};
