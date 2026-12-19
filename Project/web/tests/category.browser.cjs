const assert = require("node:assert/strict");
const path = require("node:path");

const button = (view, name) => view.getByRole("button", { name, exact: true });
const areas = [
  ["zhuhai", "珠海"],
  ["macau_campus", "澳门校内"],
  ["macau_offcampus", "澳门校外"],
];

module.exports = async function verifyCategory(seller, buyer) {
  const output = process.env.MCM_CATEGORY_EVIDENCE;
  const ids = [];
  for (const [city, label, category, price] of [
    ...areas.map(([code, label]) => [code, label, "book", "40"]),
    ["zhuhai", "珠海", "electric", "20"],
    ["zhuhai", "珠海", "book", "41"],
    ["zhuhai", "珠海", "", "30"],
  ]) {
    const title = label + "网络编程教材";
    await button(seller, "发布闲置").click();
    await seller.getByLabel("添加商品媒体").setInputFiles(
      path.resolve(__dirname, "../../tests/enhanced/fixtures/book.jpg"),
    );
    await seller.getByLabel("封面来源").selectOption("illustration");
    await seller.getByLabel("物品名称").fill(title);
    await seller.getByLabel("使用情况").fill("第三版，封面有使用痕迹。");
    await seller.getByLabel("物品所在地").selectOption(city);
    await seller.getByLabel("你的价格（MOP）").fill(price);
    await seller.getByLabel("品类", { exact: true }).selectOption(category);
    if (!ids.length && output)
      await seller.screenshot({ path: path.join(output, "category-publish.png") });
    const posted = seller.waitForResponse(r =>
      r.url().endsWith("/api/items") && r.request().method() === "POST");
    await button(seller, "发布这件物品").click();
    const response = await posted;
    assert.equal(response.status(), 200, await response.text());
    const item = await response.json();
    assert.equal(item.category ?? "", category);
    ids.push(item.item_id);
    await button(seller, "发布这件物品").waitFor({ state: "detached" });
  }

  await buyer.goto(process.env.MCM_BROWSER_URL);
  const filters = buyer.getByRole("complementary", { name: "商品筛选" });
  const search = filters.getByLabel("搜索物品");
  const budget = filters.getByLabel("最高价格");
  const category = filters.getByLabel("品类", { exact: true });
  const moreFilters = filters.locator(".extra-filters summary");
  await search.fill("教材");
  await moreFilters.click();
  await budget.fill("40");
  await category.selectOption("book");
  const cards = buyer.locator(".product-grid .good");
  async function checkSettings() {
    assert.equal(await search.inputValue(), "教材");
    assert.equal(await budget.inputValue(), "40");
    assert.equal(await category.inputValue(), "book");
  }
  for (const [, label] of areas) {
    await button(filters, label).click();
    const card = cards.getByRole("button", {
      name: label + "网络编程教材，MOP 40，可交易，查看详情",
    });
    await card.waitFor();
    await buyer.waitForFunction(() => document.querySelectorAll(".product-grid .good").length === 1);
    await checkSettings();
    await card.click();
    await buyer.getByRole("dialog").getByText("品类 · 教材文具", { exact: true }).waitFor();
    await buyer.keyboard.press("Escape");
  }
  await buyer.reload();
  if (!await budget.isVisible()) await moreFilters.click();
  await checkSettings();
  assert.equal(await button(filters, "澳门校外").getAttribute("aria-pressed"), "true");
  await cards.getByRole("button", { name: "澳门校外网络编程教材，MOP 40，可交易，查看详情" }).waitFor();
  assert.equal(await cards.count(), 1);
  if (output) await buyer.screenshot({ path: path.join(output, "category-reload.png") });
  await category.selectOption("electric");
  await buyer.getByRole("heading", { name: /暂时没有找到/ }).waitFor();
  assert.equal(await cards.count(), 0);
  if (output) await buyer.screenshot({ path: path.join(output, "category-empty.png") });
  console.log(JSON.stringify({ published: ids, regions: areas.map(([city]) => city),
    search: "教材", max_price: 4000, category: "book", matching_count_per_region: [1, 1, 1],
    reloaded_region: "macau_offcampus", empty_count: 0 }));
};
