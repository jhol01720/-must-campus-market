const assert = require("node:assert/strict");
const path = require("node:path");
const asset = (name) =>
  path.resolve(__dirname, "../../tests/enhanced/fixtures", name);
const button = (p, name) => p.getByRole("button", { name, exact: true });

async function played(video) {
  await video.waitFor();
  return video.evaluate(async (el) => {
    await el.play();
    await new Promise((resolve, reject) => {
      if (el.currentTime > 0.05) return resolve();
      const timer = setTimeout(
        () => reject(new Error("Video did not advance")),
        5000,
      );
      el.addEventListener(
        "timeupdate",
        () => {
          clearTimeout(timer);
          resolve();
        },
        { once: true },
      );
    });
    const result = {
      seconds: el.duration,
      width: el.videoWidth,
      height: el.videoHeight,
      position: el.currentTime,
    };
    el.pause();
    return result;
  });
}

module.exports = async function verifyMedia(seller, buyer, outsider) {
  const clip = asset("ssd-256.mp4"),
    photo = asset("ssd-256.jpg");
  let vision = 0;
  seller.on("request", (req) => {
    if (
      req.method() === "POST" &&
      new URL(req.url()).pathname === "/api/vision"
    )
      vision++;
  });
  await button(seller, "发布闲置").click();
  await seller.getByLabel("添加商品媒体").setInputFiles(clip);
  await seller
    .getByRole("combobox", { name: "封面来源" })
    .selectOption("actual");
  await seller.locator(".manage-photos .publish-photos").waitFor();
  const draftPlayback = await played(seller.locator(".photo-tile video"));
  assert(draftPlayback.position > 0 && draftPlayback.width === 400);
  await seller.getByLabel("物品名称").fill("单视频容量演示");
  await seller.getByLabel("物品所在地").selectOption("zhuhai");
  await seller.getByLabel("你的价格（MOP）").fill("40");
  const published = seller.waitForResponse(
    (r) => r.url().endsWith("/api/items") && r.request().method() === "POST",
  );
  await button(seller, "发布这件物品").click();
  const response = await published;
  assert.equal(response.status(), 200);
  assert.equal(vision, 0);
  const first = await response.json();
  await buyer.reload();
  await buyer
    .getByRole("button", { name: /^单视频容量演示，.*查看详情$/ })
    .click();
  await button(buyer, "查看单视频容量演示的第1张大图").click();
  const publicPlayback = await played(buyer.locator(".market-lightbox video"));
  assert(publicPlayback.seconds === 2 && publicPlayback.position > 0);
  await button(buyer, "关闭大图").click();
  await button(seller, "发布闲置").click();
  await button(seller, "搬离出清").click();
  await seller.getByRole("heading",{name:"一次发布多件"}).waitFor();
  await seller.getByLabel("单独设置取件截止时间").check();
  await seller.getByLabel("最晚取件时间").fill("2030-06-03T18:00");
  await seller.getByLabel("时段 1 开始").fill("2030-06-03T14:00");
  await seller.getByLabel("时段 1 结束").fill("2030-06-03T18:00");
  const row = seller.getByRole("group", { name: "第 1 件物品" });
  await row.getByLabel("添加出清媒体").setInputFiles([photo, clip]);
  await row.getByLabel("封面来源").selectOption("illustration");
  await row.getByLabel("第 2 项来源").selectOption("actual");
  const movePlayback = await played(row.locator("video"));
  await row.getByRole("button", { name: "设为封面" }).click();
  await row.getByLabel("物品名称").fill("出清混传 SSD");
  await row.getByLabel("金额（MOP）").fill("30");
  const receipt = seller.waitForResponse(
    (r) =>
      r.url().endsWith("/api/move-batches") && r.request().method() === "POST",
  );
  await button(seller, "发布整批").click();
  const batch = await receipt;
  assert.equal(batch.status(), 200);
  const item = (await batch.json()).item_ids[0];
  const mixed = await (
    await buyer.request.get(process.env.MCM_BROWSER_URL + "/api/items/" + item)
  ).json();
  assert.equal(mixed.images.length, 2);
  const kinds = await Promise.all(
    mixed.images.map(
      async (ref) =>
        (
          await (
            await buyer.request.get(
              process.env.MCM_BROWSER_URL + "/api/media/" + ref + "/info",
            )
          ).json()
        ).kind,
    ),
  );
  assert.deepEqual(kinds, ["video", "image"]);
  assert.deepEqual(
    mixed.images.map((ref) => mixed.declarations[ref]),
    ["actual", "illustration"],
  );
  // This disposable campus database is owned by live_browser.py for the duration of the scenario.
  const fs = require("node:fs/promises"),
    base = process.env.MCM_BROWSER_URL + "/api";
  async function json(result) {
    assert(result.ok(), await result.text());
    return result.json();
  }
  const change = async (p, route, data = {}) =>
    json(
      await p.request.post(base + route, {
        data,
        headers: {
          "X-MCM-Client": "web",
          "X-Operation-Id": require("node:crypto").randomUUID(),
        },
      }),
    );
  async function putFile(p, file) {
    return (
      await json(
        await p.request.post(base + "/media", {
          headers: { "X-MCM-Client": "web" },
          multipart: {
            file: {
              name: path.basename(file),
              mimeType: "application/octet-stream",
              buffer: await fs.readFile(file),
            },
          },
        }),
      )
    ).ref;
  }
  const publicRefs = await Promise.all([
    putFile(seller, photo),
    putFile(seller, clip),
  ]);
  const row3 = await change(seller, "/items", {
    title: "缺失媒体核对",
    city: "zhuhai",
    price_cents: 1500,
    images: publicRefs,
  });
  const offer = await change(buyer, "/items/" + row3.item_id + "/offers", {
    price_cents: 1500,
  });
  await change(buyer, "/offers/" + offer.offer_id + "/agree");
  const trade = await change(seller, "/offers/" + offer.offer_id + "/agree");
  await change(buyer, "/trades/" + trade.trade_id + "/complete");
  const privateRefs = await Promise.all([
    putFile(buyer, photo),
    putFile(buyer, clip),
  ]);
  for (const ref of privateRefs)
    await change(buyer, "/offers/" + offer.offer_id + "/attachments", { ref });
  const privateStatus = {};
  for (const [index, ref] of privateRefs.entries()) {
    for (const variant of ["original", "poster", "play", "info", "checks"]) {
      const uri = base + "/media/" + ref + "/" + variant;
      const headers = variant === "play" ? { Range: "bytes=0-15" } : {};
      const denied = await outsider.request.get(uri, { headers });
      assert.equal(denied.status(), 403);
      const allowed = await seller.request.get(uri, { headers });
      assert.equal(allowed.status(), variant === "play" ? 206 : 200);
      privateStatus[(index ? "video" : "photo") + "/" + variant] = [
        allowed.status(),
        denied.status(),
      ];
    }
  }
  const incident = await change(buyer, "/incidents", {
    trade_id: trade.trade_id,
    fact_key: "condition",
    note: "照片与视频的原件核对",
    media: privateRefs,
  });
  for (const [i, ref] of [...publicRefs, ...privateRefs].entries()) {
    const file = path.join(
      process.env.MCM_MAIL_FIXTURE,
      "media",
      ref + (i % 2 ? ".mp4" : ".json"),
    );
    await fs.unlink(file);
  }
  await buyer.goto(process.env.MCM_BROWSER_URL);
  await button(buyer, "我的交易").click();
  await buyer
    .locator("article.row")
    .filter({ hasText: "缺失媒体核对" })
    .getByRole("button", { name: "查看订单" })
    .click();
  const absent = "媒体文件暂时缺失";
  const frozen = buyer
    .locator("details")
    .filter({ has: buyer.locator("summary", { hasText: "成交时的照片和视频" }) });
  await frozen.locator("summary").first().click();
  await frozen.getByText(absent, { exact: true }).nth(1).waitFor();
  await button(buyer, "联系交易对方").click();
  await buyer
    .getByRole("list", { name: "对话记录" })
    .getByText(absent, { exact: true })
    .nth(1)
    .waitFor();
  await button(buyer, "‹ 返回订单与取件").click();
  await button(buyer, "举报订单").click();
  await buyer
    .getByRole("button", {
      name: new RegExp("案件 #" + incident.case_id + " ·"),
    })
    .click();
  await buyer
    .locator(".incident-comparison")
    .getByText(absent, { exact: true })
    .nth(3)
    .waitFor();
  console.log("缺失占位已实测：订单 2、原私聊 2、案内成交及举证 4。");
  const result = {
    ordinary: {
      id: first.item_id,
      visionCalls: vision,
      draftPlayback,
      publicPlayback,
    },
    move: { item, coverOrder: kinds, movePlayback },
    placeholders: { order: 2, chat: 2, case: 4 },
    privateAttachmentResponses: privateStatus,
  };
  console.log(JSON.stringify(result, null, 2));
  if (process.env.MCM_MEDIA_EVIDENCE) {
    await fs.writeFile(
      process.env.MCM_MEDIA_EVIDENCE,
      JSON.stringify(result, null, 2) + "\n",
    );
  }
};
