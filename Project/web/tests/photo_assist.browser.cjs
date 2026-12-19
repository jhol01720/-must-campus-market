const assert = require("node:assert/strict");
const { chromium } = require("playwright-core");

async function run() {
  const { TEST_URL, PLAYWRIGHT_BROWSER_PATH, MCM_UX_SHOTS, MCM_REAL_VISION } =
    process.env;
  const real = MCM_REAL_VISION === "1";
  const browser = await chromium.launch(
    PLAYWRIGHT_BROWSER_PATH
      ? { executablePath: PLAYWRIGHT_BROWSER_PATH }
      : { channel: "msedge" },
  );
  try {
    const page = await browser.newPage({
      viewport: { width: 375, height: 812 },
    });
    const button = (name) =>
      page.getByRole("button", { name, exact: true }).first();
    const toggle = page.getByRole("checkbox", { name: "看图生成名称和简介" });
    const title = page.getByLabel("物品名称", { exact: true });
    const description = page.getByLabel("使用情况", { exact: true });
    const price = page.getByLabel("你的价格（MOP）");
    const shot = async (id) => {
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
      if (MCM_UX_SHOTS)
        await page.screenshot({
          path: MCM_UX_SHOTS + "/assist-" + id + ".png",
          fullPage: true,
        });
    };
    let starts = 0;
    page.setDefaultTimeout(8000);
    page.on("request", (r) => {
      if (new URL(r.url()).pathname === "/api/vision" && r.method() === "POST")
        starts++;
    });
    if (!real)
      await page.route("**/api/health", async (route) => {
        const response = await route.fetch();
        await route.fulfill({
          response,
          json: { ...(await response.json()), vision_configured: true },
        });
      });
    await page.goto(TEST_URL);
    for (const name of ["登录逛逛", "stuD", "确认登录"])
      await button(name).click();
    await button("账户菜单").waitFor();
    await button("发布闲置").click();
    assert.equal(await toggle.isChecked(), false);
    await button("使用台灯实物照").click();
    await page.getByLabel("封面来源").waitFor();
    await price.fill("38");
    await shot("off");
    assert.equal(starts, 0);
    assert.equal(await title.inputValue(), "");
    assert.equal(await description.inputValue(), "");
    if (real) {
      await toggle.check();
      await page
        .getByText(/已填写，发布前请核对|暂时没能生成/)
        .waitFor({ timeout: 102000 });
      assert.ok((await title.inputValue()).trim());
      assert.ok((await description.inputValue()).trim());
      assert.equal(starts, 1);
      assert.equal(await price.inputValue(), "38");
      console.log(
        "Local model produced",
        await title.inputValue(),
        await description.inputValue(),
      );
      await shot("local");
      await toggle.uncheck();
      assert.ok((await description.inputValue()).trim());
    }

    let job, unlock;
    const paused = new Promise((resolve) => {
      unlock = resolve;
    });
    await page.route("**/api/vision", (route) => {
      job = route.request().postDataJSON();
      return route.fulfill({ json: { job_id: String(starts) } });
    });
    let hold = true;
    await page.route("**/api/vision/*", async (route) => {
      if (route.request().method() === "DELETE")
        return route.fulfill({ json: { ok: true } });
      const ticket = job;
      if (hold) await paused;
      return route.fulfill({
        json: {
          ...ticket,
          status: "done",
          result: { title: "生成名称", description: "生成简介" },
        },
      });
    });
    const waiting = page.waitForRequest(
      (r) => r.url().includes("/api/vision/") && r.method() === "GET",
    );
    await toggle.check();
    await waiting;
    await title.fill("我的台灯");
    const previous = await description.inputValue();
    const cancelled = page.waitForRequest(
      (r) => r.url().includes("/api/vision/") && r.method() === "DELETE",
    );
    await toggle.uncheck();
    await cancelled;
    const late = page.waitForResponse(
      (r) => r.url().includes("/api/vision/") && r.request().method() === "GET",
    );
    hold = false;
    unlock();
    await late;
    await page.evaluate(
      () =>
        new Promise((done) =>
          requestAnimationFrame(() => requestAnimationFrame(done)),
        ),
    );
    assert.equal(await description.inputValue(), previous);
    await toggle.check();
    await page.getByText("已填写，发布前请核对。").waitFor();
    assert.equal(await title.inputValue(), "我的台灯");
    assert.equal(await description.inputValue(), "生成简介");
    assert.equal(await price.inputValue(), "38");
    await page.getByLabel("物品所在地").selectOption("zhuhai");
    await button("发布这件物品").click();
    await page
      .getByRole("heading", { name: "我的发布", exact: true })
      .waitFor();
    await button("编辑商品").click();
    assert.equal(await toggle.count(), 0);
    assert.equal(await title.inputValue(), "我的台灯");
    await button("‹ 返回我的发布").click();
    await button("发布闲置").click();
    assert.equal(await toggle.isChecked(), false);
    const calls = starts;
    await toggle.check();
    assert.equal(starts, calls);
    await button("使用教材实物照").click();
    await page.getByText("已填写，发布前请核对。").waitFor();
    assert.equal(starts, calls + 1);
    await button("‹ 返回我的发布").click();
    await button("发布闲置").click();
    assert.equal(await toggle.isChecked(), false);
    console.log(
      "PASS off by default, late responses, manual title, price, edit, next item, cancel",
    );
  } finally {
    await browser.close();
  }
}
run().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
