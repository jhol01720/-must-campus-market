const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const base = process.env.MCM_BROWSER_URL;
const dir = process.env.MCM_ACCEPTANCE_OUTPUT;
const button = (page, name) => page.getByRole("button", { name, exact: true });

module.exports = async function studentTrades(seller, buyer, secondSeller) {
  const observations = [];
  async function record(row) {
    observations.push(row);
    await fs.writeFile(path.join(dir, "students.json"), JSON.stringify(observations, null, 2));
  }
  async function publish(title, category, mode) {
    await seller.goto(base);
    await button(seller, "发布闲置").click();
    await seller.getByLabel("品类").selectOption(category);
    const prompt = category === "book" ? "请说明课程、版次、笔迹和缺页情况。" :
      "请说明型号、功能、已知故障、配件和搬运要求。";
    await seller.getByText(prompt, {exact: true}).waitFor();
    await seller.getByLabel("添加商品媒体").setInputFiles(path.resolve(__dirname,
      "../../tests/enhanced/fixtures/" + (category === "book" ? "book.jpg" : "lamp.jpg")));
    await seller.getByLabel("封面来源").selectOption("illustration");
    await seller.getByLabel("物品名称").fill(title);
    await seller.getByLabel("使用情况").fill(category === "book" ? "第 3 版，无缺页。" : "型号 A，功能未测试。");
    await seller.getByLabel("物品所在地").selectOption("zhuhai");
    await seller.getByLabel("定价方式").selectOption(mode);
    if (mode === "expected") {
      await seller.getByLabel("期望价形式").selectOption("range");
      await seller.getByLabel("你的价格（MOP）").fill("35");
      await seller.getByLabel("区间上限（MOP）").fill("45");
    } else if (mode === "fixed") await seller.getByLabel("你的价格（MOP）").fill("40");
    const write = seller.waitForResponse(r => r.url().endsWith("/api/items") && r.request().method() === "POST");
    await button(seller, "发布这件物品").click();
    const response = await write;
    assert.equal(response.status(), 200, await response.text());
    await record({title, mode, prompt, item_id:(await response.json()).item_id});
  }

  await publish("成交教材", "book", "fixed");
  await publish("议价教材", "book", "fixed");
  await publish("区间教材", "book", "expected");
  await publish("待议台灯", "electric", "unpriced");
  await buyer.goto(base);
  const range = buyer.getByRole("button", {name:/^区间教材，期望 MOP 35–45，/});
  const lamp = buyer.getByRole("button", {name:/^待议台灯，暂未标价 · 聊聊价格，/});
  await lamp.waitFor();
  await buyer.getByText("更多筛选", {exact:true}).click();
  await buyer.getByLabel("最高价格").fill("40");
  await lamp.waitFor({state:"detached"});
  await range.waitFor();
  await buyer.getByLabel("也看未标价商品").check();
  await lamp.waitFor();
  await record({budget:40, visible:await range.getAttribute("aria-label"), optional:await lamp.getAttribute("aria-label")});
  for (const [title, amount] of [["成交教材",40], ["议价教材",38]]) {
    await buyer.goto(base);
    await buyer.getByRole("button", {name:new RegExp("^"+title+"，MOP 40，")}).click();
    await button(buyer, "联系卖家").click();
    if (amount === 38) {
      await button(buyer, "提出报价").click();
      await buyer.getByLabel("报价（MOP）").fill("38");
      await button(buyer,"确认出价 MOP 38").click();
    }
    if(amount===38) await buyer.getByText("你已确认，等待对方确认。").waitFor(); else await button(buyer,"按 MOP 40 确认").click();
    await seller.goto(base);
    await button(seller, "我的交易").click();
    const row = seller.locator("article.row").filter({hasText:title});
    await button(row, "进入对话").click();
    await button(seller, "确认 MOP "+amount).click();
    await button(buyer, "已收到物品，确认完成").waitFor();
    const history = await (await buyer.request.get(base + "/api/exchanges")).json();
    const reserved = history.trades.filter(t=>t.item_id === observations.find(x=>x.title===title).item_id);
    assert.equal(reserved.length, 1);
    assert.equal(reserved[0].state, 2);
    const terms = await (await buyer.request.get(base+"/api/trades/"+reserved[0].trade_id+"/terms")).json();
    assert.equal(terms.price_cents, amount * 100);
    await buyer.screenshot({path:path.join(dir,"reserved-"+amount+".png")});
    await record({title, trade:reserved[0], agreed_price_cents:terms.price_cents});
    if (amount === 38) {
      await button(buyer, "提出见面约定").click();
      await buyer.getByLabel("交接区域").selectOption("macau_offcampus");
      const warning = "约在人多或有人值守的公共场所，先验货再付款。";
      await buyer.getByText(warning, {exact:true}).waitFor();
      const place = "澳门商场 B 服务台";
      await buyer.getByLabel("具体地点").fill(place);
      await buyer.getByLabel("见面时间").fill("2030-06-02T15:45");
      await button(buyer, "提交约定").click();
      await seller.getByText(place, {exact:true}).waitFor();
      await button(buyer, "举报与联系设置").waitFor();
      await button(buyer, "取消交接").waitFor();
      const hidden = await secondSeller.request.get(base+"/api/trades/"+reserved[0].trade_id+"/meeting");
      assert.equal(hidden.status(), 404);
      await record({trade_id:reserved[0].trade_id,place,warning,outsider_status:hidden.status()});
    }
  }

  await buyer.goto(base);
  await button(buyer, "我的心愿").click();
  await button(buyer, "＋ 填写心愿").click();
  await buyer.getByLabel("想找什么").fill("课堂教材求购");
  await buyer.getByLabel("私人预算（MOP，可留空）").fill("40");
  await button(buyer, "保存为私人心愿").click();
  await button(buyer, "转为公开求购").click();
  assert.equal(await buyer.getByLabel("公开预算（MOP，可留空）").inputValue(), "");
  await button(buyer, "预览求购").click();
  const preview=buyer.getByRole("region",{name:"求购预览"});
  assert.doesNotMatch(await preview.innerText(), /预算|40/);
  assert(!(await (await seller.request.get(base+"/api/wanted")).json()).posts.some(p=>p.title==="课堂教材求购"));
  await button(preview,"确认发布").click();
  await buyer.getByRole("article").filter({hasText:"公开求购"}).getByText("课堂教材求购").waitFor();
  const get = async (page, route) => {
    const r = await page.request.get(base+"/api"+route);
    assert.equal(r.status(), 200, await r.text());
    return await r.json();
  };
  const write = async (page, route, json) => {
    const r = await page.request.post(base+"/api"+route,{data:json,headers:{
      "X-MCM-Client":"web","X-Operation-Id":require("node:crypto").randomUUID()}});
    assert.equal(r.status(), 200, await r.text());
    return await r.json();
  };
  const pub = (await get(seller,"/wanted")).posts.find(p=>p.title==="课堂教材求购");
  assert(pub && !("budget_cents" in pub));
  const ownerCard = (await get(buyer,"/wish-cards")).cards.find(p=>p.title===pub.title);
  assert.equal(ownerCard.private_budget,4000);
  const cover = await secondSeller.request.post(base+"/api/media",{headers:{
    "X-MCM-Client":"web","X-Operation-Id":require("node:crypto").randomUUID()},
    multipart:{file:{name:"book.jpg",mimeType:"image/jpeg",
      buffer:await fs.readFile(path.resolve(__dirname,"../../tests/enhanced/fixtures/book.jpg"))}}});
  assert.equal(cover.status(),200,await cover.text());
  const bItem = await write(secondSeller,"/items",{title:"另一卖家的教材",price_cents:3900,
    description:"已有的第 3 版",city:"zhuhai",images:[(await cover.json()).ref]});
  const route = "/wanted/"+pub.id+"/responses";
  const aResponse = await write(seller,route,{item_id:observations.find(x=>x.title==="区间教材").item_id});
  const bResponse = await write(secondSeller,route,{item_id:bItem.item_id});
  const replies = (await get(buyer,route)).responses;
  assert.deepEqual(replies.map(r=>r.id).sort((a,b)=>a-b), [aResponse.response_id,bResponse.response_id]);
  const chosen = await write(buyer,route+"/"+aResponse.response_id+"/chat",{});
  const denied = await secondSeller.request.get(base+"/api/offers/"+chosen.offer_id+"/conversation");
  assert([403,404].includes(denied.status()));
  await button(buyer,"标记已找到").click();
  await buyer.getByRole("region",{name:"已找到",exact:true}).getByText("课堂教材求购").waitFor();
  const closed = await get(seller,"/wanted/"+pub.id);
  assert.equal(closed.status,"found");
  await buyer.screenshot({path:path.join(dir,"wanted-found.png")});
  await record({post_id:pub.id,private_budget:ownerCard.private_budget,public_view:pub,
    responses:replies,chosen,closed_status:closed.status});
};
