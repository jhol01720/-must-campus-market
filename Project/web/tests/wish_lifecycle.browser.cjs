const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");

const button = (scope, name) => scope.getByRole("button", { name, exact: true });
const base = process.env.MCM_BROWSER_URL;
const wishRow = (page, words) =>
  page.locator(".grouped-list article.row").filter({
    has: page.getByRole("button", { name: words, exact: true }),
  });

async function api(page, path, body) {
  const headers = { "X-MCM-Client": "web", Origin: base };
  const url = base + "/api" + path;
  let response;
  if (body === undefined) {
    response = await page.request.get(url, { headers });
  } else {
    headers["X-Operation-Id"] = randomUUID();
    response = await page.request.post(url, { headers, data: body });
  }
  assert(response.ok(), path + " " + response.status() + " " + await response.text());
  return response.json();
}

async function openWishes(page) {
  await page.getByRole("button", { name: "我的心愿", exact: true }).click();
}

module.exports = async function wishLifecycle(buyer, seller) {
  const title = "计算机网络教材", spare = "备用阅读灯";
  async function listing(name) {
    const file=require("node:path").resolve(__dirname,"../../tests/enhanced/fixtures/book.jpg");
    const uploaded=await seller.request.post(base+"/api/media",{headers:{"X-MCM-Client":"web"},
      multipart:{file:{name:"book.jpg",mimeType:"image/jpeg",buffer:require("node:fs").readFileSync(file)}}});
    assert(uploaded.ok(),await uploaded.text());
    return {title:name,city:"zhuhai",price_cents:4000,description:"无标记",images:[(await uploaded.json()).ref]};
  }
  const { rule_id: manual } = await api(buyer, "/wishes", { keywords: "词典" });
  await api(buyer, "/wishes/" + manual, { enabled: false });
  const { post_id: independent } = await api(buyer, "/wanted", { rule_id: manual, title: "词典" });
  await api(buyer, "/wishes", { keywords: "网络" });
  const { rule_id: linked } = await api(buyer, "/wishes", { keywords: "教材" });
  const { post_id: bookPost } = await api(buyer, "/wanted", { rule_id: linked, title: "网络课程教材" });
  const { item_id: iid } = await api(seller, "/items", await listing(title));
  await api(seller, "/wanted/" + bookPost + "/responses", { item_id: iid });
  const { item_id: spareId } = await api(seller, "/items", await listing(spare));

  await buyer.reload();
  await openWishes(buyer);
  const paused = wishRow(buyer, "词典").filter({ hasText: "私人到货提醒" });
  await paused.locator("summary").click();
  await button(paused, "取消心愿").click();
  await button(paused, "返回").click();
  await paused.getByText("词典", { exact: true }).waitFor();
  await button(paused, "取消心愿").click();
  await button(paused, "确认取消心愿").click();
  await paused.waitFor({ state: "detached" });
  assert.equal((await api(seller, "/wanted/" + independent)).status, "open");
  await button(buyer, "校园集市").click();

  const { offer_id: oid } = await api(buyer, "/items/" + iid + "/inquiry", {});
  await api(buyer, "/offers/" + oid + "/messages", {text:"周五收书"});
  await api(buyer, "/offers/" + oid + "/agree-listed", { version: 0 });
  await api(seller, "/offers/" + oid + "/agree", { version: 1 });
  assert.deepEqual((await api(buyer, "/wish-prompts")).prompts, []);
  await buyer.reload();
  await button(buyer, "我的交易").click();
  await button(buyer.locator("article.row").filter({ hasText: title }), "进入对话").click();
  await button(buyer, "已收到物品，确认完成").click();
  const prompts = buyer.getByRole("region", { name: "成交后的心愿" });
  const question = words => prompts.getByRole("article").filter({ hasText: "“" + words + "”" });
  await prompts.waitFor();
  assert.equal((await api(seller, "/wish-prompts")).prompts.length, 0);
  await button(question("网络"), "保留心愿").click();
  await question("网络").waitFor({state:"detached"});
  await buyer.reload();
  await button(question("教材"), "取消心愿").click();
  await prompts.waitFor({ state: "detached" });
  await buyer.reload();
  await openWishes(buyer);
  await wishRow(buyer, "网络").waitFor();
  assert.equal(await wishRow(buyer, "教材").count(), 0);
  assert.deepEqual((await api(buyer, "/wish-prompts")).prompts, []);
  await button(buyer, "校园集市").click();

  await seller.reload();
  await button(seller, "我的发布").click();
  await button(seller, spare + "，MOP 40，可交易，查看详情").click();
  await button(seller, "下架商品").click();
  await button(seller, "返回").click();
  await button(seller, "下架商品").click();
  await button(seller, "确认下架").click();
  await seller.getByRole("dialog").getByText("已下架", { exact: true }).waitFor();
  await seller.getByRole("button", { name: /返回我的发布/ }).click();
  await button(seller, spare + "，MOP 40，已下架，查看详情").waitFor();
  await buyer.reload();
  await buyer.getByRole("button", { name: /^通知/ }).waitFor();
  const catalog = await api(buyer, "/catalog?scope=available&city=all");
  assert(!catalog.items.some(item => item.item_id === spareId));
  assert.equal(await buyer.getByRole("button", {name: new RegExp(spare)}).count(), 0);
  await button(buyer.getByRole("group", { name: "集市内容" }), "同学在找").click();
  await button(buyer, "我的求购").click();
  const myPost = buyer.getByRole("article").filter({ hasText: "网络课程教材" });
  await button(myPost, "管理求购").click();
  await button(buyer, "标记已找到").click();
  await buyer
    .getByRole("region", { name: "求购详情" })
    .locator("article.pane")
    .filter({ hasText: /已找到/ })
    .first()
    .waitFor();
  assert.equal((await api(buyer, "/wanted/" + bookPost)).status, "found");
  await button(buyer.getByRole("article").filter({hasText: title}), "继续聊").click();
  await buyer.getByText("周五收书", {exact:true}).waitFor();
  assert.equal((await api(buyer, "/exchanges")).trades.length, 1);
  console.log("PASS closed wanted response reopens the same completed order from product chat");
  console.log("PASS wish-lifecycle: manual cancel, separate public post, two owner decisions after completion, seller unlisting");
};
