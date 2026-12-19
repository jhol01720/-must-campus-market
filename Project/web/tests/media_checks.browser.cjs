const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const crypto = require("node:crypto");
const { execFileSync } = require("node:child_process");

const root = path.resolve(__dirname, "../..");
const out = process.env.MCM_CHECK_EVIDENCE;
const url = process.env.MCM_BROWSER_URL;
const file = (name) => path.join(root, name);
const signed = file("tests/results/media/source");
const btn = (p, name) => p.getByRole("button", { name, exact: true });
const checks = (p) => p.getByRole("region", { name: "媒体核查", exact: true });
const sha = (data) => crypto.createHash("sha256").update(data).digest("hex");

module.exports = async function mediaChecks(seller, buyer, outsider) {
  const evidence = [];
  for (const p of [seller, buyer, outsider]) p.setDefaultTimeout(14000);
  async function record(id, steps, expected, actual, p) {
    const image = id + ".png";
    await p.screenshot({ path: path.join(out, image) });
    evidence.push({ id, steps, expected, actual, screenshot: image });
    await fs.writeFile(
      path.join(out, "observations.json"),
      JSON.stringify(evidence, null, 2),
    );
    console.log("已记录", id);
  }
  async function start(files, choices, title) {
    await seller.goto(url);
    await btn(seller, "发布闲置").click();
    await seller.getByLabel("添加商品媒体").setInputFiles(files);
    for (let i = 0; i < choices.length; i++)
      await seller
        .getByLabel("第 " + (i + 1) + " 份媒体的卖家声明")
        .selectOption(choices[i]);
    await seller.getByLabel("物品名称").fill(title);
    await seller.getByLabel("物品所在地").selectOption("zhuhai");
    await seller.getByLabel("你的价格（MOP）").fill("30");
  }
  async function publish(title) {
    const waiting = seller.waitForResponse(
      (r) => r.url().endsWith("/api/items") && r.request().method() === "POST",
    );
    await btn(seller, "发布这件物品").click();
    const r = await waiting;
    assert.equal(r.status(), 200, await r.text());
    const item = await r.json();
    assert.equal(item.title, title);
    return item;
  }
  async function detail(p, title) {
    await p.goto(url);
    await p
      .getByRole("button", { name: new RegExp("^" + title + "，.*查看详情$") })
      .click();
  }
  async function conversation(p, title) {
    await p.goto(url);
    await btn(p, "我的交易").click();
    await p
      .locator("article")
      .filter({ hasText: title })
      .getByRole("button", { name: "进入对话", exact: true })
      .click();
    await p.getByText("查看照片、视频和补拍", { exact: true }).click();
  }
  async function hist(p, ref) {
    const r = await p.request.get(url + "/api/media/" + ref + "/checks");
    assert.equal(r.status(), 200, await r.text());
    return r.json();
  }
  let stage = "签名";
  try {
    const title = "课堂签名素材";
    await start(
      ["signed.jpg", "signed.mp4", "tampered.jpg"].map((n) =>
        path.join(signed, n),
      ),
      ["actual", "ai", "illustration"],
      title,
    );
    const item = await publish(title);
    await detail(buyer, title);
    const proof = checks(buyer);
    await proof
      .nth(0)
      .getByText(/在演示信任配置下验证通过/)
      .first()
      .waitFor();
    await proof
      .nth(1)
      .getByText(/在演示信任配置下验证通过/)
      .first()
      .waitFor();
    await proof
      .nth(2)
      .getByText(/签名或文件内容校验无效/)
      .first()
      .waitFor();
    const report = await hist(buyer, item.images[0]);
    const source = report.source.at(-1);
    assert(source.claims.some((s) => s.includes("编辑")));
    const original = await fs.readFile(path.join(signed, "signed.jpg"));
    const origBytes = await (
      await buyer.request.get(
        url + "/api/media/" + item.images[0] + "/original",
      )
    ).body();
    assert.equal(sha(original), sha(origBytes));
    assert.equal(source.sha256, sha(original));
    const derivative = await (
      await buyer.request.get(url + "/api/media/" + item.images[0] + "/play")
    ).body();
    assert.notEqual(sha(derivative), source.sha256);
    const displayFile = path.join(process.env.MCM_MAIL_FIXTURE, "display.jpg");
    await fs.writeFile(displayFile, derivative);
    const derivedResult = JSON.parse(
      execFileSync(
        process.env.MCM_TEST_PYTHON,
        [
          "-c",
          "import sys,json;from pathlib import Path;from gateway.provenance import verify_source;print(json.dumps(verify_source(Path(sys.argv[1]).read_bytes())))",
          displayFile,
        ],
        { cwd: root, encoding: "utf8" },
      ),
    );
    assert.equal(derivedResult.state, "absent");
    await buyer
      .getByRole("button", { name: "查看" + title + "的第1张大图" })
      .click();
    await buyer.locator(".market-lightbox img").first().waitFor();
    await btn(buyer, "关闭大图").click();
    await checks(buyer)
      .first()
      .getByText(/凭证声明/)
      .first()
      .waitFor();
    await record(
      "01-签名与篡改",
      "卖家混传签名图和视频及仍可解码的篡改副本；买家查看声明，打开派生大图后返回。",
      "图片、视频在演示配置下可信；展示副本不同，仍关联原件；篡改副本无效。",
      {
        source: source.state,
        claims: source.claims,
        sha256: source.sha256,
        derivative_sha256: sha(derivative),
        derivative_source: derivedResult.state,
        video: (await hist(buyer, item.images[1])).source.at(-1).state,
        tampered: (await hist(buyer, item.images[2])).source.at(-1).state,
        declaration: report.declaration,
      },
      buyer,
    );

    stage = "手机实拍与故障";
    const phoneTitle = "课堂实拍键盘";
    const wrapper = process.env.MCM_DETECTION_PYTHON;
    await fs.chmod(wrapper, 0o600);
    await start(
      file(".tools/detector/phone-keyboard.jpg"),
      ["actual"],
      phoneTitle,
    );
    const failed = checks(seller).first();
    await failed
      .getByText(/检测程序不可用/)
      .first()
      .waitFor({ timeout: 180000 });
    await record(
      "03a-检测程序不可用",
      "临时关闭检测程序执行权限，上传有效媒体。",
      "卖家看到具体失败原因并可手填。",
      { message: await failed.innerText() },
      seller,
    );
    await fs.chmod(wrapper, 0o700);
    await failed.getByText("核查记录与复查", { exact: true }).click();
    await btn(failed, "重试检测").click();
    await failed
      .getByText(/图像分数/)
      .first()
      .waitFor({ timeout: 180000 });
    const phone = await publish(phoneTitle);
    const tracked = (await hist(seller, phone.images[0])).detection;
    assert(tracked.some((r) => r.state === "failed"));
    assert(["negative", "positive"].includes(tracked.at(-1).state));
    await detail(buyer, phoneTitle);
    await checks(buyer)
      .getByText(/来源未知/)
      .first()
      .waitFor();
    await checks(buyer)
      .getByText(/本件实拍/)
      .waitFor();
    await record(
      "02-手机实拍",
      "买家打开已发布的无凭证 iPhone 键盘照片。",
      "显示卖家实拍声明和来源未知，仍可开聊。",
      {
        source: (await hist(buyer, phone.images[0])).source.at(-1).state,
        detection: tracked.at(-1).state,
        score: tracked.at(-1).score,
      },
      buyer,
    );
    await checks(buyer).getByText("核查记录与复查", { exact: true }).click();
    await record(
      "03b-同一媒体重试",
      "恢复检测程序执行权限，卖家点击重试；买家展开核查历史。",
      "失败和真实模型新结果均可查。",
      tracked.map(({ id, state, score, reason }) => ({
        id,
        state,
        score,
        reason,
      })),
      buyer,
    );
    await btn(buyer, "联系卖家").click();
    await buyer.getByText("查看照片、视频和补拍", { exact: true }).click();
    const question = "能拍一下键帽磨损的地方吗？";
    await buyer.getByLabel("希望卖家补拍什么").fill(question);
    const req = buyer.waitForResponse(
      (r) =>
        r.url().endsWith("/media-events") && r.request().method() === "POST",
    );
    await btn(buyer, "请求补拍").click();
    const submitted = await req;
    assert.equal(submitted.status(), 200, await submitted.text());
    const request = buyer
      .locator(".retake-record")
      .filter({ hasText: question });
    await request.waitFor();
    assert.doesNotMatch(await request.innerText(), /短码/);
    stage = "补拍";
    await conversation(seller, phoneTitle);
    const choice = seller.getByLabel("对应补拍请求");
    await choice
      .locator("option")
      .filter({ hasText: question })
      .waitFor({ state: "attached" });
    await choice.selectOption({ index: 1 });
    // The uploaded clip exercises the private video + poster + Range path.
    const reply = path.join(process.env.MCM_MAIL_FIXTURE, "response.mp4");
    execFileSync(process.env.MCM_TEST_PYTHON, [
      path.join(__dirname, "make_response_clip.py"),
      file(".tools/detector/phone-keyboard.jpg"),
      reply,
    ]);
    const caption = "这是键帽的近景。";
    await seller.getByLabel("补拍或来源说明").fill(caption);
    await seller.getByLabel("补拍照片或视频").setInputFiles(reply);
    const answer = seller.waitForResponse(
      (r) =>
        r.url().endsWith("/media-events") && r.request().method() === "POST",
    );
    await btn(seller, "提交补拍").click();
    const delivered = await answer;
    assert.equal(delivered.status(), 200, await delivered.text());
    await conversation(buyer, phoneTitle);
    const row = buyer.locator(".retake-record").filter({ hasText: caption });
    const video = row.locator("video");
    await video.waitFor();
    const src = await video.getAttribute("src");
    const attachment = src.split("/").at(-2);
    await video.evaluate(async (v) => {
      await v.play();
      v.pause();
    });
    assert.equal(
      (
        await buyer.request.get(url + src, { headers: { Range: "bytes=0-63" } })
      ).status(),
      206,
    );
    const denied = {};
    for (const variant of ["original", "poster", "play", "checks"]) {
      const r = await outsider.request.get(
        url + "/api/media/" + attachment + "/" + variant,
        { headers: { Range: "bytes=0-63" } },
      );
      denied[variant] = r.status();
      assert.equal(r.status(), 403);
    }
    await record(
      "04-重进查看补拍",
      "买家索取键帽特写；卖家在原会话提交课堂构造的短视频。买家重进播放，第三账号直读。",
      "原请求和回应可对照，买家 Range 206，第三人被拒。",
      {
        request: question,
        reply: caption,
        buyer_range: 206,
        outsider: denied,
      },
      buyer,
    );

    stage = "风险后发布";
    const riskTitle = "课堂杯子示意";
    await start(
      file(process.env.MCM_RISK_SAMPLE || "tests/enhanced/fixtures/mug.jpg"),
      ["illustration"],
      riskTitle,
    );
    const risk = checks(seller).first();
    await risk
      .getByText(/这张图片发现模型线索/)
      .first()
      .waitFor({ timeout: 180000 });
    await record(
      "A02-风险后仍可发布",
      "真实模型返回达阈值提示，卖家在发布页核对声明。",
      "卖家可继续点击发布。",
      { observed: await risk.innerText() },
      seller,
    );
    const published = await publish(riskTitle);
    await detail(buyer, riskTitle);
    const after = (await hist(buyer, published.images[0])).detection.at(-1);
    assert.equal(after.state, "positive");
    await record(
      "A02-买家查看风险商品",
      "卖家点击发布，买家在集市打开商品详情。",
      "有风险线索的商品正常刊登。",
      { item: published.item_id, score: after.score },
      buyer,
    );

    stage = "视频取样";
    const clipTitle = "课堂局部编辑台灯";
    await start(
      file(".tools/detector/samples/lamp-switch.mp4"),
      ["ai"],
      clipTitle,
    );
    const clipPanel = checks(seller).first();
    await clipPanel
      .getByRole("button", { name: /^5\.00 秒/ })
      .waitFor({ timeout: 180000 });
    const clipItem = await publish(clipTitle);
    await detail(buyer, clipTitle);
    const mainFrames = checks(buyer).first();
    await mainFrames.getByRole("button", { name: /^5\.00 秒/ }).click();
    await buyer.waitForFunction(
      () =>
        Math.abs(
          document.querySelector(".media-verification video")?.currentTime - 5,
        ) < 0.2,
    );
    const midpoint = (await hist(buyer, clipItem.images[0])).detection.at(-1);
    assert.equal(midpoint.state, "positive");
    const editFrame = midpoint.frames.find((f) => f.seconds === 5);
    assert(editFrame.score < 0.5);
    const cue = editFrame.signals.find((s) => s.kind === "transient");
    assert.deepEqual(cue.reference_seconds, [3, 7]);
    assert.equal(
      await mainFrames
        .getByRole("button", { name: /^5\.00 秒.*局部短暂变化/ })
        .count(),
      1,
    );
    await record(
      "A02-视频取样命中",
      "详情选择 5 秒线索并核对播放器位置。",
      "5 秒局部变化由 3、7 秒画面对照得出，单帧 UFD 分数低于阈值。",
      {
        strategy: midpoint.sampling,
        state: midpoint.state,
        frames: midpoint.frames,
        jump: 5,
      },
      buyer,
    );
    await detail(seller, clipTitle);
    const own = checks(seller).first();
    await own.getByText("核查记录与复查", { exact: true }).click();
    await btn(own, "对照取样（每段四分之一处）").click();
    await own
      .getByRole("button", { name: /^4\.50 秒/ })
      .waitFor({ timeout: 180000 });
    await detail(buyer, clipTitle);
    const contrast = (await hist(buyer, clipItem.images[0])).detection.at(-1);
    assert.equal(contrast.sampling.position, 0.25);
    assert(
      !contrast.frames.some((f) =>
        f.signals?.some((s) => s.kind === "transient"),
      ),
    );
    assert.equal(
      contrast.frames.filter((f) => f.seconds >= 4.8 && f.seconds < 5.2).length,
      0,
    );
    await checks(buyer)
      .getByRole("button", { name: /^4\.50 秒/ })
      .click();
    await buyer.waitForFunction(
      () =>
        Math.abs(
          document.querySelector(".media-verification video")?.currentTime -
            4.5,
        ) < 0.2,
    );
    await record(
      "A02-视频取样错过",
      "卖家对照取样，买家重开详情、跳到 4.5 秒。",
      "该次抽帧错过已知编辑区间，界面表述实际分析范围。",
      {
        strategy: contrast.sampling,
        state: contrast.state,
        frames: contrast.frames,
        jump: 4.5,
      },
      buyer,
    );
  } catch (error) {
    console.error("中断阶段", stage, error.message);
    for (const [who, p] of [
      ["seller", seller],
      ["buyer", buyer],
    ]) {
      await p.screenshot({ path: path.join(out, who + "-debug.png") });
      console.error(who, (await p.locator("body").innerText()).slice(-1400));
    }
    throw error;
  }
};
