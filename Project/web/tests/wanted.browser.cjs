const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs/promises");

const button = (page, name) => page.getByRole("button", {name, exact:true});
const openWishes = page => button(page, "我的心愿").click();
const article = (page, text) => page.getByRole("article").filter({hasText:text});

async function read(page, path) {
  const response = await page.request.get(process.env.MCM_BROWSER_URL + "/api" + path,
    {headers:{"X-MCM-Client":"web"}});
  assert.equal(response.status(), 200, await response.text());
  return response.json();
}

async function writeFromPage(page, path, click) {
  const [response] = await Promise.all([
    page.waitForResponse(r => new URL(r.url()).pathname === "/api" + path &&
      r.request().method() === "POST"),
    click(),
  ]);
  return response;
}

async function publishItem(page, title) {
  await button(page, "发布闲置").click();
  await page.getByLabel("添加商品媒体").setInputFiles(path.resolve(__dirname,"../../tests/enhanced/fixtures/book.jpg"));
  await page.getByLabel("封面来源").selectOption("illustration");
  await page.getByLabel("物品名称").fill(title);
  await page.getByLabel("物品所在地").selectOption("zhuhai");
  await page.getByLabel("你的价格（MOP）").fill("40");
  await button(page, "发布这件物品").click();
  await button(page, title + "，MOP 40，可交易，查看详情").waitFor();
}

async function wantedHome(page) {
  await page.goto(process.env.MCM_BROWSER_URL);
  await button(page.getByRole("group",{name:"集市内容"}), "同学在找").click();
}

async function saveWish(page, title) {
  await page.goto(process.env.MCM_BROWSER_URL);
  await openWishes(page);
  await button(page,"＋ 填写心愿").click();
  await page.getByLabel("想找什么").fill(title);
  await page.getByLabel("私人预算（MOP，可留空）").fill("40");
  await button(page,"保存为私人心愿").click();
  await article(page,title).waitFor();
}

async function preview(page, title, area, budget) {
  await button(article(page,title), "转为公开求购").click();
  assert.equal(await page.getByLabel("公开预算（MOP，可留空）").inputValue(), "");
  assert.equal(await page.getByLabel("想找什么").inputValue(), title);
  await page.getByRole("combobox", {name:"地区",exact:true}).selectOption(area);
  if (budget) await page.getByLabel("公开预算（MOP，可留空）").fill(budget);
  await button(page, "预览求购").click();
}

async function confirmPost(page) {
  const response = await writeFromPage(page, "/wish-cards", () => button(page, "确认发布").click());
  assert.equal(response.status(), 200, await response.text());
  const {rule_id}=await response.json();
  const card=(await read(page,"/wish-cards")).cards.find(c=>c.rule_id===rule_id);
  assert(card.public && card.post_id);
  return card.post_id;
}

module.exports = async function wantedScenario(buyer, sellerA, sellerB) {
  const title = "计算机网络", secondTitle = "网络实验手册";
  const bookA = "计算机网络教材 A", bookB = "计算机网络教材 B", spare = "备用教材";
  const message = "第七章练习页有笔记吗？";
  await saveWish(buyer, title);
  for (const seller of [sellerA, sellerB]) {
    await openWishes(seller);
    assert.deepEqual((await read(seller, "/inbox")).wishes, []);
    assert.equal(await seller.getByRole("article").count(), 0);
    await button(seller, "校园集市").click();
  }
  await preview(buyer, title, "both");
  const proof=process.env.MCM_LEGACY_FAILURE_DIR;
  if(proof)await buyer.screenshot({path:path.join(proof,"private-to-public-preview.png")});
  assert.deepEqual((await read(sellerA, "/wanted")).posts, []);
  const id = await confirmPost(buyer);
  await saveWish(buyer, secondTitle);
  await preview(buyer, secondTitle, "macau", "35");
  // Drop the browser reply only after the real gateway has observed a committed write.
  let convertedWrite;
  await buyer.route("**/api/wish-cards", async route => {
    convertedWrite=route.request().headers()["x-operation-id"];
    const committed = await route.fetch();
    assert(committed.ok(), await committed.text());
    await route.abort("failed");
  }, {times:1});
  await button(buyer, "确认发布").click();
  await button(buyer, "核对求购结果").waitFor();
  await buyer.reload();
  await button(buyer, "核对求购结果").click();
  await buyer.getByText("求购已发布", {exact:true}).waitFor();
  const own = (await read(buyer, "/wanted?mine=true")).posts;
  assert.equal(own.length, 2);
  const secondId = own.find(post => post.title === secondTitle).id;

  for (const seller of [sellerA, sellerB]) {
    const posts = (await read(seller, "/wanted")).posts;
    assert.equal(posts.length, 2);
    const empty = posts.find(p => p.id === id);
    assert.equal(empty.title, title);
    assert(!("budget_cents" in empty));
    const detail = await read(seller, "/wanted/" + id);
    assert(!("budget_cents" in detail));
    assert.doesNotMatch(JSON.stringify([posts, detail]), /4000|max_price|rule_id|keywords/);
    assert.equal((await read(seller, "/wanted/" + secondId)).budget_cents, 3500);
  }
  await wantedHome(sellerA);
  for (const [area, expected] of [["珠海",[title]], ["澳门",[title,secondTitle]], ["全部",[title,secondTitle]]]) {
    await button(sellerA.getByRole("group",{name:"交接区域"}), area).click();
    for (const name of expected) await article(sellerA,name).waitFor();
    if (expected.length === 1) await article(sellerA,secondTitle).waitFor({state:"detached"});
    assert.equal(await sellerA.getByRole("article").count(), expected.length);
    assert.doesNotMatch(await article(sellerA,title).innerText(), /40|预算上限/);
  }
  console.log("BB-09/03：两个卖家只读到选定公开字段；预览未发布，空预算省略，另一帖公开 35、浏览器丢包后刷新查回；珠海、澳门、全部 1/2/2。");

  await publishItem(sellerA,bookA);
  await publishItem(sellerB,spare);
  await wantedHome(sellerA);
  await button(article(sellerA,title), "查看求购").click();
  const inventory = sellerA.getByLabel("随附我的物品（可选）");
  const aOption = inventory.getByRole("option").filter({hasText:bookA});
  const aItem = Number(await aOption.getAttribute("value"));
  await inventory.selectOption(String(aItem));
  const aWrite = await writeFromPage(sellerA, "/wanted/" + id + "/responses",
    () => button(sellerA,"发送回应").click());
  assert(aWrite.ok(), await aWrite.text());

  await wantedHome(sellerB);
  await button(article(sellerB,title),"查看求购").click();
  await button(sellerB,"补拍并发布商品").click();
  await sellerB.getByLabel("添加商品媒体").setInputFiles(path.resolve(__dirname, "../../tests/enhanced/fixtures/book.jpg"));
  await sellerB.getByLabel("封面来源").selectOption("illustration");
  await sellerB.getByLabel("物品名称").fill(bookB);
  await sellerB.getByLabel("使用情况").fill("第八版，封面有折痕，无缺页。");
  await sellerB.getByLabel("物品所在地").selectOption("macau_campus");
  await sellerB.getByLabel("你的价格（MOP）").fill("39");
  const bWrite = await writeFromPage(sellerB, "/wanted/" + id + "/responses",
    () => button(sellerB,"发布商品并回应").click());
  assert(bWrite.ok(), await bWrite.text());
  const bItem = (await bWrite.json()).item_id;
  assert.equal((await read(sellerB,"/items/" + bItem)).images.length, 1);

  // Keep an actual form open across the buyer's close operation.
  await wantedHome(sellerB);
  await button(article(sellerB,title), "查看求购").click();
  const bInventory = sellerB.getByLabel("随附我的物品（可选）");
  await bInventory.selectOption(await bInventory.getByRole("option").filter({hasText:spare}).getAttribute("value"));

  await wantedHome(buyer);
  await button(article(buyer,title),"管理求购").click();
  const responses = (await read(buyer,"/wanted/" + id + "/responses")).responses;
  assert.equal(responses.length, 2);
  assert.equal(new Set(responses.map(r => r.seller_id)).size, 2);
  assert(responses.every(r => r.offer_id === 0));
  const photographed = article(buyer,bookB);
  await button(photographed,"查看商品").click();
  const detail = buyer.getByRole("dialog");
  await detail.getByText("第八版，封面有折痕，无缺页。", {exact:true}).waitFor();
  await detail.locator("img").first().evaluate(img => img.decode());
  await buyer.keyboard.press("Escape");
  assert.deepEqual((await read(buyer,"/exchanges")).outgoing, []);
  const rid = responses.find(r => r.item_id === aItem).id;
  const chat = await writeFromPage(buyer,"/wanted/" + id + "/responses/" + rid + "/chat",
    () => button(article(buyer,bookA),"继续聊").click());
  assert(chat.ok(), await chat.text());
  const oid = (await chat.json()).offer_id;
  await buyer.getByText("咨询中，还没有报价").waitFor();
  await buyer.getByRole("textbox", {name:"消息",exact:true}).fill(message);
  await button(buyer,"发送").click();
  await buyer.getByText(message, {exact:true}).waitFor();
  await buyer.keyboard.press("Escape");
  await wantedHome(buyer);
  await button(article(buyer,title),"管理求购").click();
  await button(article(buyer,bookA),"继续聊").click();
  await buyer.getByText(message, {exact:true}).waitFor();

  await button(sellerA,"我的交易").click();
  await button(article(sellerA,bookA),"进入对话").click();
  await sellerA.getByText(message, {exact:true}).waitFor();
  const hidden = await sellerB.request.get(process.env.MCM_BROWSER_URL + "/api/offers/" + oid + "/conversation",
    {headers:{"X-MCM-Client":"web"}});
  assert([403,404].includes(hidden.status()));
  assert(!(await hidden.text()).includes(message));
  const isolated = (await read(sellerB,"/wanted/" + id + "/responses")).responses;
  assert.deepEqual(isolated.map(r => r.item_id), [bItem]);
  await button(buyer,"提出报价").click();
  await buyer.getByLabel("报价（MOP）").fill("38");
  await button(buyer,"确认出价 MOP 38").click();
  await buyer.getByText("你已确认，等待对方确认。").waitFor();
  await buyer.locator(".role-states > div").filter({hasText:"买家"}).getByText("已确认",{exact:true}).waitFor();
  assert.equal((await read(buyer,"/items/" + aItem)).state, 1);
  assert.deepEqual((await read(buyer,"/exchanges")).trades, []);
  await button(sellerA,"确认 MOP 38").click();
  await buyer.getByText("双方已成交，待交接").waitFor();
  const orders = (await read(buyer,"/exchanges")).trades;
  assert.equal(orders.length, 1);
  assert.equal(orders[0].price_cents, 3800);
  assert.equal(orders[0].offer_id, oid);
  const reserved = await read(buyer,"/items/" + aItem);
  assert.equal(reserved.state, 2);
  assert.equal(reserved.price_cents, 4000);
  assert.equal((await read(buyer,"/items/" + bItem)).state, 1);
  await buyer.keyboard.press("Escape");

  await wantedHome(buyer);
  await button(article(buyer,title),"管理求购").click();
  const close = await writeFromPage(buyer,"/wanted/" + id + "/close", () => button(buyer,"标记已找到").click());
  assert(close.ok(), await close.text());
  const stale = await writeFromPage(sellerB,"/wanted/" + id + "/responses", () => button(sellerB,"发送回应").click());
  assert.equal(stale.status(), 409);
  await sellerB.getByRole("region", {name:"求购详情"}).getByText(/已找到/).first().waitFor();
  assert.equal(await button(sellerB, "发送回应").count(), 0);
  assert.equal((await read(buyer,"/wanted/" + id)).status, "found");
  assert.equal((await read(buyer,"/wanted/" + id + "/responses")).responses.length, 2);
  assert((await read(buyer,"/offers/" + oid + "/conversation")).messages.some(m => m.text === message));
  await sellerA.getByText(message, {exact:true}).waitFor();
  await publishItem(sellerB,"计算机网络课后习题");
  const matched = (await read(sellerB, "/catalog?scope=mine")).items.find(i => i.title === "计算机网络课后习题");
  assert(matched);
  const reminders = await read(buyer,"/inbox");
  assert(reminders.wishes.some(w => w.keywords === title && w.max_price === 4000 && w.enabled));
  assert(reminders.notices.some(n => n.item_id === matched.item_id));
  await buyer.getByRole("button", {name:/^通知/}).click();
  await buyer.getByRole("heading",{name:"计算机网络课后习题"}).waitFor();
  console.log("BB-10：买家、卖家 A、卖家 B 三个独立 Edge 会话。A 以现货回应，B 补拍；买家查看照片与简述后仍无咨询。先发文字后报价，单方确认仍在售，双方同版确认后仅一笔 38 MOP 预留。B 的书在售，旧页回应被拒，原私聊及私人到货提醒可重查。");
  await buyer.keyboard.press("Escape");
  await button(buyer,"我的交易").click();
  await button(article(buyer,bookA),"进入对话").click();
  await button(buyer,"已收到物品，确认完成").click();
  const prompt = buyer.getByRole("region",{name:"成交后的心愿"}).getByRole("article").filter({hasText:"“" + title + "”"});
  await button(prompt,"保留心愿").click();
  await prompt.waitFor({state:"detached"});
  await openWishes(buyer);
  const saved = article(buyer,title);
  await saved.getByText("私人到货提醒",{exact:true}).click();
  await button(saved,"取消心愿").click();
  await button(saved,"确认取消心愿").click();
  await saved.getByText("私人到货提醒",{exact:true}).waitFor({state:"detached"});
  assert(!(await read(buyer,"/inbox")).wishes.some(w=>w.keywords===title));
  assert.equal((await read(buyer,"/wanted/" + id)).status,"found");

  await sellerB.goto(process.env.MCM_BROWSER_URL);
  await button(sellerB,"我的发布").click();
  await article(sellerB,bookB).getByRole("button",{name:/可交易，查看详情/}).click();
  await button(sellerB,"下架商品").click();
  await button(sellerB,"确认下架").click();
  await sellerB.getByRole("dialog").getByText("已下架",{exact:true}).waitFor();
  assert.equal((await read(sellerB,"/items/" + bItem)).manually_unlisted,true);
  assert.equal((await read(buyer,"/exchanges")).trades[0].state,3);
  // A new post has no prior rule ID. Even with two identical titles, only the
  // original nonce can identify this write; a lookup alone must never publish.
  await wantedHome(buyer);
  await button(buyer,"＋ 发布求购").click();
  await buyer.getByLabel("想找什么").fill(title);
  await buyer.getByLabel("具体需求").fill("直接发帖的独立求购");
  await button(buyer,"预览求购").click();
  const draft=buyer.getByRole("region",{name:"求购预览"});
  await draft.getByText("直接发帖的独立求购",{exact:true}).waitFor();
  assert.doesNotMatch(await draft.innerText(),/预算/);
  const before=(await read(buyer,"/wanted?mine=true")).posts.length;
  const attempts=[];
  await buyer.route("**/api/wish-cards",async route=>{
    if(route.request().method()!=="POST")return route.continue();
    attempts.push([route.request().headers()["x-operation-id"],route.request().postData()]);
    if(attempts.length===1)return route.abort("failed");
    return route.continue();
  });
  await button(draft,"确认发布").click();
  await button(buyer,"核对求购结果").click();
  await button(buyer,"重新提交").waitFor();
  assert.equal((await read(buyer,"/wanted?mine=true")).posts.length,before);
  assert.equal(attempts.length,1);
  await button(buyer,"重新提交").click();
  await buyer.getByText("求购已发布",{exact:true}).waitFor();
  assert.deepEqual(attempts[0],attempts[1]);
  assert.equal(attempts.length,2);
  assert.equal((await read(buyer,"/wanted?mine=true")).posts.length,before+1);
  await buyer.unroute("**/api/wish-cards");
  if(proof)await fs.writeFile(path.join(proof,"wanted-recovery.json"),JSON.stringify({
    converted:{operation_id:convertedWrite,post_id:secondId,public_budget_cents:3500},
    not_submitted:{operation_id:attempts[0][0],attempts:attempts.length,identical_payload:attempts[0][1]===attempts[1][1],
      posts_before:before,posts_after:(await read(buyer,"/wanted?mine=true")).posts.length},
    selected_order:orders[0],private_rule_removed:true
  },null,2)+"\n");
  console.log("BB-09a/b 与 BB-10b：同一组三账号完成交接，买家保留后手动取消心愿，B 下架自己的书；原帖已找到，A 的订单已完成。");
};
