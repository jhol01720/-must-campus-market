const { chromium } = require("playwright-core");
const assert = require("node:assert/strict");
const { REAL_URL, TEST_URL, PLAYWRIGHT_BROWSER_PATH, MCM_AUTH_SHOTS } =
  process.env;
const btn = (page, name) => page.getByRole("button", { name, exact: true });
const input = (page, name) => page.getByLabel(name, { exact: true });
const open = async (page, url = TEST_URL) => {
  await page.goto(url);
  await btn(page, "登录逛逛").click();
  await btn(page, "密码登录").waitFor();
};
async function shot(p, name) {
  if (MCM_AUTH_SHOTS)
    await p.screenshot({
      path: MCM_AUTH_SHOTS + "/" + name + ".png",
      fullPage: true,
    });
  assert.ok(
    await p.evaluate(
      () =>
        document.documentElement.scrollWidth <= innerWidth &&
        [...document.querySelectorAll(".account-paper")].every(
          (el) => el.scrollWidth <= el.clientWidth + 1,
        ),
    ),
  );
}
async function passwords(page, label, value) {
  await input(page, label).fill(value);
  await input(page, "确认密码").fill(value);
}
async function code(page) {
  await btn(page, "获取验证码").click();
  const inbox = page.locator(".sample-code strong");
  await inbox.waitFor();
  const otp = await inbox.innerText();
  assert.match(otp, /^\d{6}$/);
  assert.ok(await page.getByRole("button", { name: /秒后重发/ }).isDisabled());
  return otp;
}
async function logout(page) {
  await btn(page, "账户菜单").click();
  await btn(page, "退出登录").click();
  await btn(page, "登录逛逛").waitFor();
}
(async () => {
  const browser = await chromium.launch(
    PLAYWRIGHT_BROWSER_PATH
      ? { executablePath: PLAYWRIGHT_BROWSER_PATH }
      : { channel: "msedge" },
  );
  try {
    const errors = [];
    const a = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const b = await browser.newPage({ viewport: { width: 375, height: 812 } });
    for (const p of [a, b]) {
      p.setDefaultTimeout(4500);
      p.on("pageerror", (e) => errors.push(e.message));
    }
    await open(a, REAL_URL);
    assert.equal(await a.getByText(/测试环境|绑定原账号|stuA/).count(), 0);
    await shot(a, "real");
    // Verify real-mode registration copy without contacting an email service.
    const registration = await browser.newPage({ viewport: { width: 375, height: 812 } });
    registration.setDefaultTimeout(5000);
    await registration.route("**/api/auth/challenges", route =>
      route.fulfill({ json: { challenge_id: "display-only" } }),
    );
    await open(registration, REAL_URL);
    await btn(registration, "注册账号").click();
    await input(registration, "学生邮箱").fill("example@student.must.edu.mo");
    await input(registration, "站内昵称").fill("copyCheck");
    await btn(registration, "获取验证码").click();
    await registration.getByText("已注册？请直接登录。新用户请查收邮件，也看看垃圾邮件。仅最新验证码有效，5 分钟内使用。", {exact:true}).waitFor();
    assert.equal(await registration.locator(".sample-code").count(), 0);
    await registration.close();
    await open(a);
    await btn(a, "stuA").click();
    await shot(a, "test-login");
    await btn(a, "确认登录").click();
    await btn(a, "账户菜单").waitFor();
    await open(b);
    await btn(b, "stuB").click();
    await btn(b, "确认登录").click();
    await btn(b, "账户菜单").waitFor();
    const call = async (p, path, payload) =>
      p.evaluate(
        async ({ path, payload }) => {
          const reply = await fetch("/api/" + path, {
            method: payload ? "POST" : "GET",
            headers: {
              "Content-Type": "application/json",
              "X-MCM-Client": "web",
              "X-Operation-Id": crypto.randomUUID(),
            },
            body: payload ? JSON.stringify(payload) : undefined,
          });
          if (!reply.ok)
            throw new Error(
              path + " " + reply.status + " " + (await reply.text()),
            );
          return reply.json();
        },
        { path, payload },
      );
    const seller = await call(a, "me");
    const product = (await call(b, "catalog")).items.find(
      (i) => i.seller_id === seller.user_id,
    );
    const offer = await call(b, "items/" + product.item_id + "/inquiry", {});
    const thread = "offers/" + offer.offer_id;
    await call(b, thread + "/messages", { text: "周五图书馆见可以吗？" });
    assert.equal(
      (await call(a, thread + "/conversation")).messages.at(-1).text,
      "周五图书馆见可以吗？",
    );
    await call(b, thread + "/agree-listed", { version: 0 });
    const trade = await call(a, thread + "/agree", { version: 1 });
    assert.ok(trade.trade_id > 0);
    await logout(b);
    await open(b);
    await btn(b, "注册账号").click();
    const email = "test.stuF@student.must.edu.mo";
    await input(b, "学生邮箱").fill(email);
    await input(b, "站内昵称").fill("stuF");
    const otp = await code(b);
    assert.equal(await b.getByText(/新用户请查收邮件/).count(), 0);
    await b.reload();
    await btn(b, "登录逛逛").click();
    assert.ok(await b.getByRole("button", { name: /秒后重发/ }).isDisabled());
    assert.equal(await input(b, "学生邮箱").inputValue(), email);
    await input(b, "邮箱验证码").fill(otp);
    await passwords(b, "设置密码", "TestingFirst");
    await input(b, "确认密码").fill("DoesNotMatch");
    await btn(b, "确认注册").click();
    await b.getByText(/两次.*不一致/).waitFor();
    await input(b, "确认密码").fill("TestingFirst");
    assert.equal(await b.getByText(/两次.*不一致/).count(), 0);
    await shot(b, "mobile-register");
    await btn(b, "确认注册").click();
    await btn(b, "账户菜单").click();
    await btn(b, "修改密码").click();
    await input(b, "当前密码").fill("TestingFirst");
    await passwords(b, "新密码", "TestingSecond");
    await btn(b, "保存密码").click();
    await b.getByText("密码已更新").waitFor();
    await btn(b, "退出登录").click();
    await open(b);
    await btn(b, "stuC").click();
    await input(b, "登录密码").fill("Typo-password");
    for (let n = 0; n < 5; n++) {
      const completed = b.waitForResponse(
        (r) =>
          r.url().endsWith("/auth/password") && r.request().method() === "POST",
      );
      await btn(b, "确认登录").click();
      assert.equal((await completed).status(), 401);
    }
    await b.getByText(/密码登录暂时受限/).waitFor();
    assert.ok(
      await b
        .getByRole("button", { name: /(02:00:00|01:59:\d\d) 后可用密码登录/ })
        .isDisabled(),
    );
    const limitButton = b.getByRole("button", {
      name: /(02:00:00|01:59:\d\d) 后可用密码登录/,
    });
    await limitButton.hover();
    const contrast = await limitButton.evaluate((el) => {
      const style = getComputedStyle(el);
      const light = (color) =>
        color
          .match(/\d+/g)
          .slice(0, 3)
          .reduce((y, n, i) => {
            const v = Number(n) / 255;
            return (
              y +
              [0.2126, 0.7152, 0.0722][i] *
                (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
            );
          }, 0);
      const [dark, bright] = [
        light(style.color),
        light(style.backgroundColor),
      ].sort((x, y) => x - y);
      return (bright + 0.05) / (dark + 0.05);
    });
    assert.ok(
      contrast >= 4.5,
      "Remaining password wait time should remain legible",
    );
    await shot(b, "mobile-password-limit");
    await btn(b, "忘记密码？").click();
    await input(b, "学生邮箱").fill("test.stuC@student.must.edu.mo");
    const reset = await code(b);
    await input(b, "邮箱验证码").fill(reset);
    await passwords(b, "新密码", "Recovered2026");
    await btn(b, "重置密码").click();
    await input(b, "登录密码").fill("Recovered2026");
    await btn(b, "确认登录").click();
    await logout(b);
    await open(b);
    await b.locator(".other-login summary").click();
    await btn(b, "验证码登录").click();
    await input(b, "学生邮箱").fill("test.stuE@student.must.edu.mo");
    const proof = await code(b);
    await input(b, "邮箱验证码").fill(proof);
    await btn(b, "确认登录").click();
    await btn(b, "账户菜单").waitFor();
    await logout(b);
    await b.goto(TEST_URL + "?portal=staff");
    await btn(b, "获取验证码").waitFor();
    assert.equal(
      await input(b, "管理员邮箱").inputValue(),
      "test.stuZ@student.must.edu.mo",
    );
    await code(b);
    await btn(b, "填入").click();
    await btn(b, "确认登录").click();
    await b.getByRole("heading", { name: "案件受理" }).waitFor();
    if (process.env.MCM_WAIT_RESEND) {
      const fresh = await browser.newPage({
        viewport: { width: 320, height: 768 },
      });
      await open(fresh);
      await fresh.locator(".other-login summary").click();
      await btn(fresh, "验证码登录").click();
      await input(fresh, "学生邮箱").fill("test.stuD@student.must.edu.mo");
      await code(fresh);
      await shot(fresh, "resend");
      await btn(fresh, "修改邮箱").click();
      await input(fresh, "学生邮箱").fill("test.stuB@student.must.edu.mo");
      assert.ok(await btn(fresh, "获取验证码").isEnabled());
      await input(fresh, "学生邮箱").fill("test.stuD@student.must.edu.mo");
      assert.ok(
        await fresh.getByRole("button", { name: /秒后重发/ }).isDisabled(),
      );
      await btn(fresh, "获取验证码").waitFor({ timeout: 65000 });
      const proof = await code(fresh);
      await input(fresh, "邮箱验证码").fill(proof);
      await btn(fresh, "确认登录").click();
      await btn(fresh, "账户菜单").waitFor();
      console.log(
        "PASS real 60-second resend, mailbox switch, 320px, new code accepted",
      );
    }
    assert.deepEqual(errors, []);
    console.log(
      "PASS real/test UI, 2 students + trade, registration, reload, change, five errors then reset, OTP, staff, 375px",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
