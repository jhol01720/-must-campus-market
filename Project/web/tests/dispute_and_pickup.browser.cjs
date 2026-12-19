const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { randomUUID } = require("node:crypto");
const base = process.env.MCM_BROWSER_URL;
const out = process.env.MCM_ACCEPTANCE_OUTPUT;
const fixture = name => path.resolve(__dirname, "../../tests/enhanced/fixtures", name);
const btn = (p, name) => p.getByRole("button", {name,exact:true});
const headers = () => ({"X-MCM-Client":"web","X-Operation-Id":randomUUID()});
const post = (p, route, data={}) => p.request.post(base+"/api"+route,{headers:headers(),data});
async function read(reply) {
  const r = await reply;
  assert(r.ok(), await r.text());
  return r.json();
}
async function upload(p, name) {
  const file = {name,mimeType:"application/octet-stream",buffer:await fs.readFile(fixture(name))};
  const uploaded = await read(p.request.post(base+"/api/media",{headers:headers(),multipart:{file}}));
  return uploaded.ref;
}

module.exports = async function caseAndMove(seller, buyer, other, staff) {
  // Publish a real batch from the current seller UI. The remaining two regions
  // are covered by M01's generated native inputs in the regression suite.
  await btn(seller, "发布闲置").click();
  await btn(seller, "搬离出清").click();
  await seller.getByRole("heading",{name:"一次发布多件"}).waitFor();
  await seller.getByLabel("取件地区").selectOption("zhuhai");
  // A local time tomorrow also works when the demo is reproduced years later.
  const date = new Intl.DateTimeFormat("sv-SE",{timeZone:"Asia/Macau"}).format(new Date(Date.now()+86400000));
  const start = date+"T14:00", end = date+"T18:00";
  await seller.getByLabel("单独设置取件截止时间").check();
  await seller.getByLabel("最晚取件时间").fill(end);
  await seller.getByLabel("时段 1 开始").fill(start);
  await seller.getByLabel("时段 1 结束").fill(end);
  for (const [i,name] of ["待认领台灯","同批椅子"].entries()) {
    if (i) await btn(seller,"再加一件").click();
    const row = seller.getByRole("group",{name:"第 "+(i+1)+" 件物品"});
    await row.getByLabel("添加出清媒体").setInputFiles(fixture("lamp.jpg"));
    await row.getByLabel("封面来源").selectOption("illustration");
    await row.getByLabel("物品名称").fill(name);
    await row.getByLabel("使用情况").fill("珠海退租自提");
    await row.getByLabel("金额（MOP）").fill("40");
  }
  const sent = seller.waitForResponse(r => r.url().endsWith("/api/move-batches") && r.request().method()==="POST");
  await btn(seller,"发布整批").click();
  const batch = await read(sent);
  const [lamp, chair] = batch.item_ids;
  assert.notEqual(lamp,chair);
  const get = (p,route) => read(p.request.get(base+"/api"+route));
  async function ready(p, item) {
    const {offer_id} = await read(post(p,"/items/"+item+"/inquiry"));
    const route = "/offers/"+offer_id;
    await read(post(p,route+"/price",{version:0,price_cents:3800}));
    await read(post(p,route+"/pickup",{version:1,batch_id:batch.batch_id,start,end}));
    const {version} = await get(p,route+"/conversation");
    const consent = {version,batch_id:batch.batch_id};
    assert.equal((await read(post(seller,route+"/move-agree",consent))).trade_id,0);
    return () => post(p,route+"/move-agree",consent);
  }
  const contenders = [await ready(buyer,lamp),await ready(other,lamp)];
  const replies = await Promise.all(contenders.map(submit=>submit()));
  assert.deepEqual(replies.map(r=>r.status()).sort(),[200,409]);
  const winner = replies[0].ok() ? buyer : other;
  const lampOrder = await read(replies.find(r=>r.ok()));
  const chairOrder = await read((await ready(winner===buyer ? other : buyer,chair))());
  assert.notEqual(lampOrder.trade_id,chairOrder.trade_id);
  await winner.goto(base);
  await btn(winner,"我的交易").click();
  await winner.getByRole("article").filter({hasText:"待认领台灯"}).getByRole("button",{name:"查看订单"}).waitFor();
  await winner.screenshot({path:path.join(out,"lamp-winner.png")});

  // Same authenticated HTTP routes used by web controls, with a real staff login.
  const item = await read(post(seller,"/items",{title:"硬盘 A-023",description:"成交时承诺 512 GB",
    city:"zhuhai",price_cents:4000,images:[await upload(seller,"case-a-listing.jpg")]}));
  const {offer_id} = await read(post(buyer,"/items/"+item.item_id+"/offers",{price_cents:3800}));
  const thread = "/offers/"+offer_id;
  await read(post(seller,thread+"/agree"));
  const {trade_id} = await read(post(buyer,thread+"/agree"));
  await read(post(buyer,"/trades/"+trade_id+"/complete"));
  const evidence = await upload(buyer,"case-a-capacity.mp4");
  await read(post(buyer,thread+"/attachments",{ref:evidence}));
  const c = await read(post(buyer,"/incidents",{trade_id,fact_key:"capacity",note:"实物仅 256 GB",media:[evidence]}));
  const route = "/incidents/"+c.case_id;
  assert.equal((await other.request.get(base+"/api/media/"+evidence+"/play")).status(),403);
  await staff.reload();
  await btn(staff,"接手并查看").click();
  const detail = staff.getByRole("region",{name:"案件核对"});
  await detail.getByText(/成交时承诺 512 GB/).first().waitFor();
  await detail.screenshot({path:path.join(out,"case-frozen-snapshot.png")});
  const claimed = await get(staff,route);
  const act = (p,action,version,fields) => read(post(p,route+"/actions",{action,version,...fields}));
  const response = await act(seller,"reply",claimed.version,{note:"复测同一硬盘，显示 256 GB"});
  const decision = await act(staff,"decide",response.version,{outcome:"ban_publish",target_id:22,
    duration_seconds:3600,basis:"与冻结规格不一致",note:"已核查双方陈述和录像",
    evidence_ids:[c.event_id,response.event_id]});
  const appeal = await act(seller,"appeal",decision.version,{note:"申请重新核对规格"});
  await act(staff,"review",appeal.version,{outcome:"revoke",basis:"已改正",note:"解除限制"});
  const delivered = {};
  for (const [name,p] of [["seller",seller],["buyer",buyer]]) {
    delivered[name] = (await get(p,"/case-notices")).notices.filter(n=>n.case_id===c.case_id).map(n=>n.kind);
    for (const kind of ["decide","review","release"]) assert(delivered[name].includes(kind));
  }
  await buyer.goto(base);
  await buyer.getByRole("button",{name:/^通知/}).click();
  await buyer.getByRole("dialog").getByText("案件 #"+c.case_id).first().waitFor();
  await buyer.screenshot({path:path.join(out,"case-notifications.png")});
  await fs.writeFile(path.join(out,"case-move.json"),JSON.stringify({
    batch, race:replies.map(r=>r.status()),lampOrder,chairOrder,trade_id,
    case_id:c.case_id,snapshot:claimed.terms.item.description,evidence_ref:evidence,delivered
  },null,2));
};
