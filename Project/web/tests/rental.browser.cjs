const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");

module.exports = async function rental(seller, borrower, next) {
  const evidence = process.env.MCM_RENTAL_EVIDENCE;
  const clock = process.env.MCM_RENTAL_CLOCK_FILE;
  const local = (epoch) => new Date((epoch+28800)*1000).toISOString().slice(0,16);
  const base = Number(await fs.readFile(clock,"utf8"));
  const shortStart = base + 3600;
  const shortEnd = shortStart + 7200;
  const button = (scope, name) => scope.getByRole("button",{name,exact:true});
  const title = {short:"翻页笔两小时",long:"录音笔两周"};
  const photo = path.resolve(__dirname, "../../tests/enhanced/fixtures/book.jpg");
  const record = [];

  async function perform(page, control, expected=200) {
    const pending=page.waitForResponse(r=>r.url().endsWith("/api/rentals/actions") && r.request().method()==="POST");
    await control.click();
    const response=await pending;
    const result=await response.json();
    assert.equal(response.status(),expected,JSON.stringify(result));
    record.push({action:response.request().postDataJSON().action,status:response.status(),result});
    return result;
  }

  async function list(page) {
    await button(page,"校园集市").click();
    await button(page,"借／租").click();
    await page.getByRole("heading",{name:"借／租",exact:true}).waitFor();
  }

  async function publish(item, paid) {
    await button(seller,"发布闲置").click();
    await button(seller,"借出／出租").click();
    await seller.locator(".rental-form").getByLabel("物品名称").fill(item);
    await seller.locator(".rental-form").getByLabel("使用情况").fill("可正常使用");
    await seller.locator(".rental-form").getByLabel("物品所在地").selectOption("macau_campus");
    await seller.getByLabel("物品实拍").setInputFiles(photo);
    await seller.getByRole("img",{name:"待发布物品实拍"}).waitFor();
    if(paid) {
      await seller.getByText("租金、押金和可借时间",{exact:true}).click();
      await seller.getByLabel("租金方式").selectOption("week");
      await seller.getByLabel("参考租金（MOP）").fill("20");
      await seller.getByLabel("押金方式").selectOption("fixed");
      await seller.getByLabel("押金（MOP）",{exact:true}).fill("100");
    }
    const result=await perform(seller,button(seller,"发布借租物品"));
    assert.equal(result.rate,paid?2000:0);
    assert.equal(result.deposit,paid?10000:0);
  }

  async function apply(page,item,start,end) {
    await list(page);
    assert.equal(await page.getByLabel("取件时间",{exact:true}).isVisible(),false);
    await page.getByText("按地区和时间筛选",{exact:true}).click();
    await page.getByLabel("取件时间",{exact:true}).fill(local(start));
    await page.getByLabel("归还时间",{exact:true}).fill(local(end));
    const loaded=page.waitForResponse(r=>r.url().includes("/api/rentals/items?") && r.url().includes("start="));
    await button(page,"查找可借物品").click();
    assert.ok((await loaded).ok());
    const card=page.locator("article").filter({has:page.getByRole("heading",{name:item,exact:true})});
    const image=card.getByRole("img",{name:item+"实拍"});
    await image.waitFor();
    await image.evaluate(img=>img.decode());
    await button(card,"申请借用").click();
    const summary=await card.locator(".rental-form").innerText();
    assert.ok(summary.includes(local(start).replace("T"," ")));
    assert.ok(summary.includes(local(end).replace("T"," ")));
    await button(card,"修改时间").click();
    assert.equal(await card.getByLabel("取件时间").inputValue(),local(start));
    assert.equal(await card.getByLabel("归还时间").inputValue(),local(end));
    const result=await perform(page,button(card,"提交借用申请"));
    assert.equal(result.end-result.start,end-start);
    return result.id;
  }

  function agreement(page,id) {
    return page.locator("article").filter({has:page.getByRole("heading",{name:new RegExp("约定 #"+id+"$")})});
  }

  async function trades(page,id) {
    await button(page,"我的交易").click();
    const loaded=page.waitForResponse(r=>r.url().includes("/api/rentals/orders?"));
    await button(page,"刷新借租约定").click();
    assert.ok((await loaded).ok());
    const card=agreement(page,id);
    await card.waitFor();
    return card;
  }

  async function revise(page,id,label,start,end,rent,deposit) {
    const card=await trades(page,id);
    await button(card,label).click();
    await card.getByLabel("取件时间").fill(local(start));
    await card.getByLabel("归还时间").fill(local(end));
    await card.getByLabel("本次租金总额（MOP）").fill(rent);
    if(deposit!==null) await card.getByLabel("可退押金（MOP）").fill(deposit);
    return perform(page,button(card,"保存新版约定"));
  }

  async function confirm(page,id) {
    const card=await trades(page,id);
    return perform(page,button(card,"确认借租时间和费用"));
  }

  await publish(title.short,false);
  await publish(title.long,true);
  const sid=await apply(borrower,title.short,shortStart,shortEnd);
  const shortCard=agreement(borrower,sid);
  await shortCard.waitFor();
  assert.equal((await shortCard.getByText("MOP 0.00",{exact:true}).count()),2);
  await button(shortCard,"打开借租对话").click();
  await shortCard.getByLabel("消息",{exact:true}).fill("交接地点双方私下约定");
  await perform(borrower,button(shortCard,"发送借租消息"));
  await confirm(seller,sid);
  assert.equal((await confirm(borrower,sid)).state,"reserved");
  await borrower.screenshot({path:path.join(evidence,"rental-browser-short.png")});

  const lid=await apply(borrower,title.long,shortStart,shortStart+14*86400);
  await revise(seller,lid,"修改约定",shortStart,shortStart+14*86400,"40","100");
  await confirm(seller,lid);
  const longer=await confirm(borrower,lid);
  assert.deepEqual([longer.state,longer.rent,longer.deposit],["reserved",4000,10000]);
  await borrower.screenshot({path:path.join(evidence,"rental-browser-long.png")});

  const nid=await apply(next,title.short,shortEnd,shortEnd+3600);
  await confirm(seller,nid);
  assert.equal((await confirm(next,nid)).state,"reserved");
  await fs.writeFile(clock,String(shortStart));
  const sellerShort=await trades(seller,sid);
  assert.equal((await perform(seller,button(sellerShort,"已交给对方"))).state,"reserved");
  await fs.writeFile(clock,String(shortEnd));
  const borrowerShort=await trades(borrower,sid);
  await borrowerShort.getByText("已到约定归还时间，待核对",{exact:true}).waitFor();
  const acknowledged=await perform(borrower,button(borrowerShort,"已取到"));
  assert.deepEqual([acknowledged.state,acknowledged.overdue],["borrowing",1]);
  const extension=await revise(borrower,sid,"申请续租",shortStart,shortEnd+1800,"0",null);
  assert.equal(extension.active_end,shortEnd);
  await confirm(borrower,sid);
  assert.equal((await perform(seller,button(await trades(seller,sid),"确认借租时间和费用"),409)).code,2005);

  await fs.writeFile(clock,String(shortEnd));
  await (await trades(borrower,sid)).getByText("已到约定归还时间，待核对",{exact:true}).waitFor();
  const nextCard=await trades(next,nid);
  await nextCard.getByText("上一位尚未确认归还，请联系对方改约或取消。",{exact:true}).waitFor();
  assert.ok(await button(nextCard,"已取到").isDisabled());
  await next.screenshot({path:path.join(evidence,"rental-browser-overdue.png")});
  assert.equal((await perform(borrower,button(agreement(borrower,sid),"已交还"))).state,"borrowing");
  assert.equal((await perform(seller,button(await trades(seller,sid),"已收回"))).state,"returned");
  assert.equal((await perform(seller,button(await trades(seller,nid),"已交给对方"))).state,"reserved");
  assert.equal((await perform(next,button(await trades(next,nid),"已取到"))).state,"borrowing");
  const longCard=agreement(borrower,lid);
  await button(longCard,"取消预约").click();
  await button(longCard,"返回").click();
  await button(longCard,"取消预约").click();
  assert.equal((await perform(borrower,button(longCard,"确认取消预约"))).state,"cancelled");
  await fs.writeFile(path.join(evidence,"rental-browser-transactions.json"),JSON.stringify(record,null,2)+"\n");
  console.log(JSON.stringify({scenario:"rental",short:sid,long:lid,adjacent:nid,actions:record.length}));
};
