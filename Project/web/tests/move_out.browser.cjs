const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { execFileSync } = require("node:child_process");

const button = (view, name) => view.getByRole("button", { name, exact: true });
const start = "2030-06-02T14:00";
const deadline = "2030-06-02T18:00";
const names = ["搬家台灯", "书桌椅子", "置物架", "校内教材"];
const recordDirectory = process.env.MCM_MOVE_EVIDENCE;

function records(sql) {
  const file = path.join(process.env.MCM_MAIL_FIXTURE, "campus.sqlite3");
  const json = execFileSync("sqlite3", ["-readonly", "-json", file, sql], {
    encoding: "utf8",
  });
  return JSON.parse(json || "[]");
}

async function capture(view, name) {
  await view.screenshot({ path: path.join(recordDirectory, name + ".png") });
}

async function openItem(page, title) {
  await page.getByRole("button", {name:new RegExp("^"+title+"，.*查看详情$")}).click();
}

async function prepareBuyer(buyer, name, amount, message) {
  await buyer.bringToFront();
  await buyer.goto(process.env.MCM_BROWSER_URL);
  await openItem(buyer, name);
  await button(buyer, "联系卖家").click();
  await buyer.getByRole("textbox", { name: "消息", exact: true }).fill(message);
  await button(buyer, "发送").click();
  await buyer.getByText(message, { exact: true }).waitFor();
  await button(buyer, "提出报价").click();
  await buyer.getByLabel("报价（MOP）").fill(amount);
  await button(buyer, "提交报价").click();
  await button(buyer, "确认 MOP " + amount).waitFor();
  const saved = buyer.waitForResponse(
    (r) => r.url().endsWith("/pickup") && r.request().method() === "POST",
  );
  await button(buyer, "保存取件时段").click();
  assert.equal((await saved).status(), 200);
}

async function sellerConsent(seller, name, amount) {
  await seller.bringToFront();
  await seller.goto(process.env.MCM_BROWSER_URL);
  await button(seller, "我的交易").click();
  const row = seller
    .locator("article.row")
    .filter({ has: seller.getByText(name, { exact: true }) })
    .filter({ has: seller.getByText(new RegExp("^MOP\\s*" + amount + "(?:\\.00)?$")) });
  await button(row, "进入对话").click();
  const accepted = seller.waitForResponse(
    (r) => r.url().endsWith("/move-agree") && r.request().method() === "POST",
  );
  await button(seller, "确认 MOP " + amount).click();
  assert.equal((await accepted).status(), 200);
  await seller.keyboard.press("Escape");
}

module.exports = async function moveOut(seller, a, b) {
  for (const page of [seller, a, b]) page.setDefaultTimeout(10000);
  await seller.bringToFront();
  await button(seller, "发布闲置").click();
  await button(seller, "搬离出清").click();
  await seller.getByRole("heading",{name:"一次发布多件"}).waitFor();
  await seller.getByLabel("取件地区").selectOption("zhuhai");
  await seller.getByLabel("单独设置取件截止时间").check();
  await seller.getByLabel("最晚取件时间").fill(deadline);
  await seller.getByLabel("时段 1 开始").fill(start);
  await seller.getByLabel("时段 1 结束").fill(deadline);
  for (const [index, name] of names.entries()) {
    if (index) await button(seller, "再加一件").click();
    const row = seller.getByRole("group", {
      name: "第 " + (index + 1) + " 件物品",
    });
    await row.getByLabel("添加出清媒体").setInputFiles(path.resolve(__dirname,"../../tests/enhanced/fixtures/"+["lamp.jpg","ssd-256.mp4","mug.jpg","book.jpg"][index]));
    await row.getByLabel("封面来源").selectOption("illustration");
    await row.getByLabel("物品名称").fill(name);
    await row.getByLabel("使用情况").fill("搬离出清，需自提");
    if (index === 3)
      await row.getByLabel("物品所在地").selectOption("macau_campus");
    await row.getByLabel("金额（MOP）").fill(String([40, 80, 30, 25][index]));
  }
  // Retain the actual two-item fixture payload for the independent subset case.
  const original=seller.waitForRequest(r=>r.method()==="POST" && r.url().endsWith("/api/move-batches"));
  await capture(seller, "01-batch");
  const published = seller.waitForResponse(
    (r) => r.url().endsWith("/move-batches") && r.request().method() === "POST",
  );
  await button(seller, "发布整批").click();
  const result = await published;
  assert.equal(result.status(), 200, await result.text());
  const {
    batch_id: batch,
    item_ids: [lamp, chair, shelf, book],
  } = await result.json();
  console.log(
    "S 已发一批四件。台灯在珠海，书在校内。商品编号",
    lamp,
    chair,
    shelf,
    book,
  );

  const originalItems=(await original).postDataJSON().items;
  await prepareBuyer(a, names[0], "38", "台灯能拆开搬运吗？");
  await prepareBuyer(b, names[0], "36", "灯座有瑕疵吗？");
  await sellerConsent(seller, names[0], "38");
  await sellerConsent(seller, names[0], "36");
  // Release both live POSTs together. The C service decides which connection wins.
  let arrived = 0;
  let release;
  const barrier = new Promise((resolve) => {
    release = resolve;
  });
  async function submit(page, amount) {
    await page.locator(".role-states > div").filter({hasText:"卖家"}).getByText("已确认",{exact:true}).waitFor();
    const pattern = "**/api/offers/*/move-agree";
    await page.route(
      pattern,
      async (route) => {
        if (++arrived === 2) release();
        await barrier;
        await route.continue();
      },
      { times: 1 },
    );
    const response = page.waitForResponse(
      (r) => r.url().endsWith("/move-agree") && r.request().method() === "POST",
    );
    await button(page, "确认 MOP " + amount).click();
    return await response;
  }
  const results = await Promise.all([submit(a, "38"), submit(b, "36")]);
  assert.deepEqual(results.map((r) => r.status()).sort(), [200, 409]);
  const [winner, loser] = results[0].ok() ? [a, b] : [b, a];
  const winningAmount = winner === a ? "38" : "36";
  await winner.getByText("双方已成交，待交接", { exact: true }).waitFor();
  await loser.getByText("已被预留", { exact: true }).waitFor();
  const orders = records(
    "SELECT c.item AS item_id, t.id AS trade_id,c.id AS conversation_id,t.price AS price_cents,c.buyer AS buyer_id,i.state AS item_state FROM order_terms t JOIN conversation c ON c.id=t.thread JOIN catalog i ON i.id=c.item WHERE c.item=" +
      Number(lamp),
  );
  assert.equal(orders.length, 1);
  assert.equal(orders[0].item_state, 2);
  const reserved = JSON.parse(
    execFileSync(
      process.env.MCM_TEST_PYTHON,
      [
        path.resolve(__dirname, "../../tests/move_out_evidence.py"),
        path.join(process.env.MCM_MAIL_FIXTURE, "campus.sqlite3"),
        String(lamp),
      ],
      { encoding: "utf8" },
    ),
  );
  assert.deepEqual(
    reserved.map((row) => row.trade_id),
    [orders[0].trade_id],
  );
  console.log("台灯有效预留 = 1", JSON.stringify(orders));
  await capture(winner, "02-lamp-reserved");
  await capture(loser, "03-other-buyer");
  await prepareBuyer(loser, names[1], "70", "椅子可以整把搬走吗？");
  await sellerConsent(seller, names[1], "70");
  await button(loser, "确认 MOP 70").click();
  await loser.getByText("双方已成交，待交接", { exact: true }).waitFor();

  await seller.bringToFront();
  await button(seller, "校园集市").click();
  await button(seller, "我的发布").click();
  await openItem(seller, names[2]);
  await button(seller, "下架商品").click();
  await button(seller, "确认下架").click();
  await seller
    .getByRole("dialog")
    .getByText("已下架", { exact: true })
    .waitFor();
  await capture(seller, "04-withdraw-shelf");

  await winner.bringToFront();
  await button(winner, "提出见面约定").click();
  await winner.getByLabel("交接区域").selectOption("macau_offcampus");
  await winner.getByLabel("具体地点").fill("澳门校外服务台");
  await winner.getByLabel("见面时间").fill("2030-06-02T17:30");
  await button(winner, "提交约定").click();
  await winner.getByText("澳门校外服务台", { exact: true }).waitFor();
  await loser.goto(process.env.MCM_BROWSER_URL);
  await openItem(loser, names[0]);
  const publicLamp = loser.getByRole("dialog");
  await publicLamp.getByText("已预留", { exact: true }).waitFor();
  assert(!(await publicLamp.innerText()).includes("澳门校外服务台"));
  await loser.keyboard.press("Escape");
  await openItem(loser, names[3]);
  await loser.waitForURL(u => u.searchParams.get("item") === String(book));
  const bookLink = loser.url();
  assert.equal(new URL(bookLink).searchParams.get("item"), String(book));
  await fs.writeFile(
    process.env.MCM_MOVE_CLOCK_FILE + ".next",
    String(Date.parse(deadline + "+08:00") / 1000),
  );
  await fs.rename(
    process.env.MCM_MOVE_CLOCK_FILE + ".next",
    process.env.MCM_MOVE_CLOCK_FILE,
  );
  await winner.goto(process.env.MCM_BROWSER_URL);
  await button(winner, "我的交易").click();
  await button(winner.getByRole("article").filter({hasText:names[0]}), "进入对话").click();
  await winner.getByText("澳门校外服务台", { exact: true }).waitFor();
  await capture(winner, "05-order-after-cutoff");
  await button(winner, "已收到物品，确认完成").click();
  await button(winner, "查看订单").click();
  const orderPrice = winner.locator(".name-price").filter({hasText:names[0]});
  await orderPrice.getByText(new RegExp("^MOP\\s*" + winningAmount + "(?:\\.00)?$")).waitFor();
  await button(winner, "联系交易对方").click();
  await winner
    .getByText(winner === a ? "台灯能拆开搬运吗？" : "灯座有瑕疵吗？", {
      exact: true,
    })
    .waitFor();
  await winner.getByRole("button",{name:"‹ 返回订单与取件"}).click();
  await button(winner, "查看交易反馈").click();
  await winner.getByLabel("物品有什么问题？").fill("收货后发现灯线松动");
  await button(winner, "反馈问题").click();
  await winner.getByText("待协商", { exact: true }).waitFor();
  await capture(winner, "06-original-chat-after-sale");
  await loser.goto(bookLink);
  await loser
    .getByRole("dialog")
    .getByText("取件时段已过，等卖家更新", { exact: true })
    .first()
    .waitFor();
  await capture(loser, "07-expired-still-visible");
  await seller.goto(process.env.MCM_BROWSER_URL);
  await button(seller, "我的发布").click();
  await seller
    .getByRole("button", { name: new RegExp("更新批次 #" + batch + "$") })
    .first()
    .click();
  await button(seller,"更新取件时段").click();
  await seller.getByRole("checkbox", { name: names[3], exact: true }).check();
  for (const name of names.slice(0, 3))
    assert.equal(
      await seller.getByRole("checkbox", { name, exact: true }).count(),
      0,
    );
  await seller.getByLabel("单独设置取件截止时间").check();
  await seller.getByLabel("最晚取件时间").fill("2030-06-03T18:00");
  await seller.getByLabel("时段 1 开始").fill("2030-06-03T14:00");
  await seller.getByLabel("时段 1 结束").fill("2030-06-03T18:00");
  await button(seller, "预览更新").click();
  let writes = 0,
    nonce;
  seller.on("request", (r) => {
    if (r.method() === "POST" && r.url().endsWith("/renew")) writes++;
  });
  // The service commits the renewal. Drop only its return trip to this browser.
  await seller.route(
    "**/api/move-batches/*/renew",
    async (route) => {
      const reply = await route.fetch();
      assert.equal(reply.status(), 200, await reply.text());
      nonce = route.request().headers()["x-operation-id"];
      await route.abort("connectionreset");
    },
    { times: 1 },
  );
  await button(seller, "确认更新时段").click();
  await button(seller, "查看操作结果").waitFor();
  await seller.reload();
  const lookup = seller.waitForResponse((r) =>
    r.url().endsWith("/move-operations/" + nonce),
  );
  await button(seller, "查看操作结果").click();
  const returned = await lookup;
  assert.equal(returned.status(), 200);
  const newBatch = await returned.json();
  assert.equal(writes, 1);
  assert.deepEqual(newBatch.item_ids, [book]);
  assert.notEqual(newBatch.batch_id, batch);
  await loser.goto(bookLink);
  await loser
    .getByRole("dialog")
    .getByText(/2030-06-03 18:00/)
    .first()
    .waitFor();
  await capture(loser, "08-book-renewed");
  const inventory = records("SELECT id,title,state FROM catalog ORDER BY id");
  const cases = records(
    "SELECT trade,version,actor FROM case_event ORDER BY trade,version",
  );
  assert.deepEqual(
    inventory.map((i) => i.state),
    [3, 2, 4, 1],
  );
  assert.equal(cases[0].trade, orders[0].trade_id);
  await fs.writeFile(
    path.join(recordDirectory, "persisted.json"),
    JSON.stringify(
      {
        simultaneous_final_http: results.map((r) => r.status()),
        lamp_at_reservation: orders,
        active_lamp_orders_in_sqlite_core: reserved,
        after_cutoff: deadline,
        final_inventory: inventory,
        after_sale: cases,
        book_renewal: newBatch,
      },
      null,
      2,
    ) + "\n",
  );
  // Two concurrently eligible books. Publish a small fixture through the same
  // gateway; the seller chooses and renews exactly one in the browser.
  const fixtureItems=[];
  for(const [idx,title,file] of [[0,"单独续期台灯","lamp.jpg"],[3,"保留时段教材","book.jpg"]]){
    const upload=await seller.request.post(process.env.MCM_BROWSER_URL+"/api/media",{
      headers:{"X-MCM-Client":"web","X-Operation-Id":require("node:crypto").randomUUID(),Origin:process.env.MCM_BROWSER_URL},
      multipart:{file:{name:file,mimeType:"image/jpeg",buffer:await fs.readFile(path.resolve(__dirname,"../../tests/enhanced/fixtures",file))}}});
    assert.equal(upload.status(),200,await upload.text());
    const {ref}=await upload.json();
    fixtureItems.push({...originalItems[idx],title,images:[ref],declarations:{[ref]:"illustration"}});
  }
  const secondFixture=await seller.request.post(process.env.MCM_BROWSER_URL+"/api/move-batches",{
    headers:{"X-MCM-Client":"web","X-Operation-Id":require("node:crypto").randomUUID(),Origin:process.env.MCM_BROWSER_URL},
    data:{scene:"zhuhai",deadline:"2030-06-03T18:00",windows:[{start:"2030-06-03T14:00",end:"2030-06-03T18:00"}],
      items:fixtureItems}});
  assert.equal(secondFixture.status(),200,await secondFixture.text());
  const second=await secondFixture.json();
  await seller.goto(process.env.MCM_BROWSER_URL);
  await button(seller,"发布闲置").click();
  await button(seller,"搬离出清").click();
  await seller.getByLabel("选择批次").selectOption(String(second.batch_id));
  await button(seller,"更新取件时段").click();
  await seller.getByRole("checkbox",{name:"单独续期台灯"}).check();
  assert.equal(await seller.getByRole("checkbox",{name:"保留时段教材"}).isChecked(),false);
  await seller.getByLabel("单独设置取件截止时间").check();
  await seller.getByLabel("最晚取件时间").fill("2030-06-04T18:00");
  await seller.getByLabel("时段 1 开始").fill("2030-06-04T14:00");
  await seller.getByLabel("时段 1 结束").fill("2030-06-04T18:00");
  await button(seller,"预览更新").click();
  const selected=seller.locator(".move-section").filter({has:seller.getByRole("heading",{name:"本轮更新预览"})});
  await selected.getByText(/单独续期台灯/).waitFor();
  assert.doesNotMatch(await selected.innerText(),/保留时段教材/);
  const picked=seller.waitForResponse(r=>r.request().method()==="POST"&&r.url().endsWith("/renew"));
  await button(seller,"确认更新时段").click();
  const renewal=await picked;
  assert.equal(renewal.status(),200,await renewal.text());
  const one=await renewal.json();
  assert.deepEqual(one.item_ids,[second.item_ids[0]]);
  const schedules=[];
  for(const id of second.item_ids){
    const view=await seller.request.get(process.env.MCM_BROWSER_URL+"/api/items/"+id);
    assert(view.ok(),await view.text());
    schedules.push((await view.json()).move_out);
  }
  assert.deepEqual(schedules.map(s=>s.batch_id),[one.batch_id,second.batch_id]);
  assert.deepEqual(schedules.map(s=>s.deadline),["2030-06-04T18:00","2030-06-03T18:00"]);
  await fs.writeFile(path.join(recordDirectory,"selected-renewal.json"),JSON.stringify({second,one,schedules},null,2)+"\n");
  console.log(
    "截止后重开原订单 → 买家完成 → 原聊天反馈成功。SQLite 商品及售后记录",
    JSON.stringify({ inventory, cases }),
  );
};
