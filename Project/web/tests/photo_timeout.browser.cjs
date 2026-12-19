const assert = require("node:assert/strict");
const path = require("node:path");

module.exports = async function photoTimeout(seller, buyer) {
  await seller.getByRole("button", {name: "发布闲置", exact: true}).click();
  const job = seller.waitForResponse(async res => {
    if (!new URL(res.url()).pathname.startsWith("/api/vision/") || res.request().method() !== "GET") return false;
    return (await res.json()).status === "failed";
  }, {timeout: 100000});
  const assist = seller.getByRole("checkbox", {name:"看图生成名称和简介"});
  assert.equal(await assist.isChecked(), false);
  await assist.check();
  const start = Date.now();
  await seller.getByLabel("添加商品媒体").setInputFiles(
    path.resolve(__dirname, "../../tests/enhanced/fixtures/lamp.jpg"));
  const result = await (await job).json();
  const elapsed = (Date.now() - start) / 1000;
  assert.ok(elapsed >= 89 && elapsed < 103, String(elapsed));
  assert.equal(result.error, "这次没能生成简介，可以重试或自己填。");
  await seller.getByText("暂时没能生成，可以手填。").waitFor();
  const title = "手填台灯";
  await seller.getByLabel("封面来源").selectOption("illustration");
  await seller.getByLabel("物品名称").fill(title);
  await seller.getByLabel("使用情况").fill("照片可见灯罩，开关未测试");
  await seller.getByLabel("你的价格（MOP）").fill("19");
  await seller.getByLabel("物品所在地").selectOption("zhuhai");
  const saved = seller.waitForResponse(r => r.url().endsWith("/api/items") && r.request().method() === "POST");
  await seller.getByRole("button", {name: "发布这件物品", exact: true}).click();
  const reply = await saved;
  assert.ok(reply.ok(), String(reply.status()));
  await buyer.reload();
  await buyer.getByRole("button", {name: new RegExp(title + "，")}).waitFor();
  console.log(JSON.stringify({scenario:"photo-timeout", elapsed, message:result.error, published:await reply.json(), buyerSaw:title}));
};
