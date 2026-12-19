const { chromium } = require("playwright-core");
(async () => {
  const browser = await chromium.launch(
    process.env.PLAYWRIGHT_BROWSER_PATH
      ? { executablePath: process.env.PLAYWRIGHT_BROWSER_PATH }
      : { channel: "msedge" },
  );
  const button = (page, name) =>
    page.getByRole("button", { name, exact: true }).first();
  try {
    const login = async (name) => {
      const p = await browser.newPage({
        viewport: { width: 375, height: 812 },
      });
      p.setDefaultTimeout(12000);
      await p.goto(process.env.DEMO);
      for (const n of ["登录逛逛", name, "确认登录"])
        await button(p, n).click();
      await button(p, "账户菜单").waitFor();
      return p;
    };
    const seller = await login("stuD"),
      buyer = await login("stuE");
    await button(seller, "发布闲置").click();
    await seller
      .getByLabel("添加商品媒体")
      .setInputFiles(".tools/detector/sdxl.png");
    await seller.getByLabel("封面来源").selectOption("actual");
    await seller.getByLabel("物品名称", { exact: true }).fill("核查用样本");
    await seller.getByLabel("你的价格（MOP）").fill("39");
    await seller.getByLabel("物品所在地").selectOption("zhuhai");
    const pending = seller.waitForResponse(
      (r) => r.url().endsWith("/api/items") && r.request().method() === "POST",
    );
    await button(seller, "发布这件物品").click();
    const response = await pending;
    const listing = await response.json();
    console.log("published", response.status(), listing.title);
    const assert = require("node:assert/strict");
    assert.ok(
      response.ok(),
      "review the release policy if this sample is now rejected",
    );
    const history = async () =>
      await (
        await buyer.request.get(
          process.env.DEMO + "api/media/" + listing.images[0] + "/checks",
          { headers: { "X-MCM-Client": "web" } },
        )
      ).json();
    const before = await history();
    console.log(
      before.declaration,
      before.source?.at(-1)?.state,
      before.detection?.at(-1)?.state,
    );
    await buyer.reload();
    await buyer.getByRole("button", { name: /^核查用样本，/ }).click();
    const view = buyer.locator(".student-check").first();
    await view.waitFor();
    let result;
    for (let n = 0; n < 180; n++) {
      result = await history();
      if (
        result.detection?.length &&
        !["pending", "running"].includes(result.detection.at(-1).state)
      )
        break;
      await buyer.waitForTimeout(1000);
    }
    await buyer.waitForTimeout(1800);
    console.log(
      result.declaration,
      result.source?.at(-1)?.state,
      result.detection?.at(-1)?.state,
      result.detection?.at(-1)?.score,
      await view.innerText(),
    );
    assert.equal(result.declaration, "actual");
    assert.equal(result.source?.at(-1)?.state, "absent");
    assert.ok(
      ["negative", "positive"].includes(result.detection?.at(-1)?.state),
    );
    assert.match(await view.innerText(), /卖家自述 · 本件实拍/);
    const warning = "AI 检测能力有限，见面时请核对实物和成色。";
    assert.equal(await buyer.getByText(warning, {exact: true}).count(), 1);
    assert.doesNotMatch(await view.innerText(), /短码|手写/);
    await button(buyer, "联系卖家").click();
    await buyer.getByText("查看照片、视频和补拍", { exact: true }).click();
    const note = "想看看背面的划痕，能拍张近照吗？";
    await buyer.getByLabel("希望卖家补拍什么").fill(note);
    await button(buyer, "请求补拍").click();
    await buyer.locator(".retake-record").getByText(note).waitFor();
    await button(seller, "我的交易").click();
    await button(seller, "进入对话").click();
    await seller.getByText("查看照片、视频和补拍", { exact: true }).click();
    await seller.locator(".retake-record").getByText(note).waitFor();
    await seller.getByLabel("对应补拍请求").selectOption({ index: 1 });
    const answer = "这是补拍流程的测试照片。";
    await seller.getByLabel("补拍或来源说明").fill(answer);
    await seller.getByLabel("补拍照片或视频").setInputFiles("tests/enhanced/fixtures/lamp.jpg");
    const submitted = seller.waitForResponse(
      (r) => r.url().endsWith("/media-events") && r.request().method() === "POST",
    );
    await button(seller, "提交补拍").click();
    const reply = await submitted;
    assert.equal(reply.status(), 200);
    assert.equal("code" in (await reply.json()), false);
    const sentPhoto = buyer.locator(".retake-record").filter({ hasText: answer })
      .getByAltText("卖家补拍材料");
    await sentPhoto.waitFor();
    assert.ok(await sentPhoto.evaluate(async img => {
      await img.decode();
      return img.naturalWidth > 0;
    }));
    for (const p of [buyer, seller]) {
      assert.doesNotMatch(await p.locator(".media-conversation").innerText(), /短码|手写|同框/);
    }
    console.log("one in-person reminder, ordinary photo request and reply, no code");
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
