const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const url = process.env.MCM_BROWSER_URL;
const dir = process.env.MCM_CASE_EVIDENCE;
const fixture = (name) =>
  path.resolve(__dirname, "../../tests/enhanced/fixtures", name);
const btn = (p, name) => p.getByRole("button", { name, exact: true });
const photo = fixture("case-a-overview.jpg"),
  video = fixture("case-a-capacity.mp4");

async function publish(seller, title, description, asset = photo) {
  await btn(seller, "发布闲置").click();
  await seller.getByLabel("添加商品媒体").setInputFiles(asset);
  await seller.getByLabel("封面来源").selectOption("actual");
  await seller.getByLabel("物品名称").fill(title);
  await seller.getByLabel("使用情况").fill(description);
  await seller.getByLabel("物品所在地").selectOption("zhuhai");
  await seller.getByLabel("你的价格（MOP）").fill("38");
  const response = seller.waitForResponse(
    (r) =>
      r.request().method() === "POST" &&
      /\/api\/items(?:\/media)?$/.test(new URL(r.url()).pathname),
  );
  await btn(seller, "发布这件物品").click();
  return await response;
}
const { randomUUID, createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
async function post(p, route, data, key = randomUUID()) {
  return p.request.post(url + "/api" + route, {
    data,
    headers: { "X-MCM-Client": "web", "X-Operation-Id": key },
  });
}
async function json(response) {
  assert.ok(
    response.ok(),
    response.url() +
      " " +
      response.status() +
      " " +
      (response.ok() ? "" : await response.text()),
  );
  return response.json();
}
async function upload(p, name) {
  const reply = await p.request.post(url + "/api/media", {
    headers: { "X-MCM-Client": "web", "X-Operation-Id": randomUUID() },
    multipart: {
      file: {
        name: path.basename(name),
        mimeType: "application/octet-stream",
        buffer: await fs.readFile(name),
      },
    },
  });
  return (await json(reply)).ref;
}
async function itemPage(p, title) {
  await p.goto(url);
  await p.getByRole("button", {name:new RegExp("^"+title+"，.*查看详情$")}).click();
}
async function selectOrder(p, title, buyer) {
  await p.goto(url);
  await btn(p, "我的交易").click();
  await p
    .locator("article.row")
    .filter({ has: p.getByText(title, {exact:true}) })
    .getByRole("button", {
      name: "查看订单",
      exact: true,
    })
    .click();
}
async function clickWrite(p, label, ending) {
  const [response] = await Promise.all([
    p.waitForResponse(r => r.request().method() === "POST" &&
      new URL(r.url()).pathname.endsWith(ending)),
    btn(p, label).click(),
  ]);
  return json(response);
}
async function claim(p, id) {
  await p.goto(url + "/?portal=staff");
  await p.getByRole("heading", {name:"案件受理"}).waitFor();
  const row = p
    .locator("article.transaction")
    .filter({ hasText: "争议案件 #" + id });
  await row.getByRole("button", { name: /接手并查看|查看案件/ }).click();
  await p
    .locator(".incident-detail")
    .getByRole("heading", { name: new RegExp("案件 #" + id) })
    .waitFor();
}
async function shot(p, name) {
  await p.screenshot({ path: path.join(dir, name + ".png") });
}
async function privateOrder(seller, visitor) {
  const ref = await upload(seller, fixture("book.jpg"));
  const listing = await json(
    await post(seller, "/items", {
      title: "另单教材",
      city: "zhuhai",
      description: "另一笔订单",
      price_cents: 1500,
      images: [ref],
    }),
  );
  const o = await json(
    await post(visitor, "/items/" + listing.item_id + "/offers", {
      price_cents: 1500,
    }),
  );
  for (const actor of [seller, visitor])
    await json(await post(actor, "/offers/" + o.offer_id + "/agree", {}));
  const thread = await json(
    await visitor.request.get(
      url + "/api/offers/" + o.offer_id + "/conversation",
    ),
  );
  const privateRef = await upload(visitor, fixture("book.jpg"));
  await json(
    await post(visitor, "/offers/" + o.offer_id + "/attachments", {
      ref: privateRef,
    }),
  );
  return { ref: privateRef, trade: thread.trade_id };
}
function stats(id) {
  assert.ok(Number.isSafeInteger(id));
  const sql =
    "SELECT i.id AS case_id, (SELECT count(*) FROM incident j WHERE j.item=i.item AND j.fact=i.fact) AS cases," +
    "(SELECT count(*) FROM incident_source s WHERE s.case_id=i.id) AS sources," +
    "(SELECT count(*) FROM incident_media m JOIN incident_event e ON e.id=m.event_id WHERE e.case_id=i.id) AS media," +
    "(SELECT count(*) FROM incident_event e WHERE e.case_id=i.id AND e.kind='evidence') AS supplements," +
    "(SELECT count(*) FROM incident_notice n JOIN incident_event e ON e.id=n.event_id WHERE e.case_id=i.id) AS notices," +
    "(SELECT count(*) FROM incident WHERE target=i.seller AND effect IN (2,3,4) AND (until_at=0 OR until_at>unixepoch())) AS active_limits FROM incident i WHERE i.id=" +
    id;
  return JSON.parse(
    execFileSync(
      "sqlite3",
      [
        "-readonly",
        "-json",
        path.join(process.env.MCM_MAIL_FIXTURE, "campus.sqlite3"),
        sql,
      ],
      { encoding: "utf8" },
    ),
  )[0];
}
module.exports = async function (seller, buyer, staff, visitor) {
  for (const page of [seller, buyer, staff, visitor])
    page.setDefaultTimeout(10000);
  const result = {};
  try {
    await visitor.getByRole("button", { name: /^通知/ }).click();
    await visitor.getByRole("dialog").getByRole("heading", { name: "待处理" }).waitFor();
    await visitor.keyboard.press("Escape");
    const title = "移动硬盘 A-023";
    const listed = await json(
      await publish(
        seller,
        title,
        "承诺容量 512 GB，外壳有 A-023 标记。",
        fixture("case-a-listing.jpg"),
      ),
    );
    result.item = listed.item_id;
    const other = await privateOrder(seller, visitor);
    const bTitle = "杯子成色争议";
    await btn(seller, "校园集市首页").click();
    const publicItem = await json(
      await publish(seller, bTitle, "卖家展示了杯子外观。", fixture("mug.jpg")),
    );
    await itemPage(buyer, title);
    await btn(buyer, "联系卖家").click();
    await buyer.locator("details.terms-disclosure > summary").click();
    await btn(buyer,"查看完整约定").click();
    await btn(buyer, "编辑成交约定").click();
    await buyer.getByLabel("承诺规格与功能").fill("A-023，承诺 512 GB");
    await buyer.getByLabel("已披露瑕疵").fill("右上角划痕和黄色三角标");
    await clickWrite(buyer, "保存成交约定", "/promise");
    await btn(buyer, "按 MOP 38 确认").click();
    await buyer.locator(".role-states > div").filter({hasText:"买家"}).getByText("已确认",{exact:true}).waitFor();
    await btn(seller, "我的交易").click();
    await seller
      .locator("article.row")
      .filter({ hasText: title })
      .getByRole("button", { name: "进入对话" })
      .click();
    await btn(seller, "确认 MOP 38").click();
    await buyer.getByText("双方已成交，待交接").waitFor();
    await btn(buyer, "已收到物品，确认完成").click();
    await selectOrder(buyer, title, true);
    await buyer.locator("details > summary").filter({hasText:"成交约定 · 第"}).click();
    await buyer
      .getByRole("dialog")
      .getByText(/承诺容量 512 GB/)
      .waitFor();
    await shot(buyer, "01-frozen-512");
    let note =
      "硬盘外壳 A-023，连接后读取 256 GB，与成交时承诺的 512 GB 不符。";
    await btn(buyer,"联系交易对方").click();
    for (const f of [photo, video]) {
      await buyer.getByLabel("添加聊天附件").setInputFiles(f);
      await clickWrite(buyer, "发送附件", "/attachments");
    }
    await btn(buyer,"‹ 返回订单与取件").click();
    await btn(buyer,"举报订单").click();
    await buyer.getByLabel("具体情况").fill(note);
    await buyer.locator(".report-evidence > summary").click();
    await buyer.getByLabel("简单说说发生了什么（选填）").fill("容量与承诺不符");
    await buyer.getByRole("checkbox", { name: /照片 1/ }).check();
    await buyer.getByRole("checkbox", { name: /视频 2/ }).check();
    const filed = await clickWrite(buyer, "提交举报", "/incidents");
    result.caseA = filed.case_id;
    const route = "/incidents/" + filed.case_id,
      actions = route + "/actions";
    await buyer.getByRole("heading", { name: /排队待受理/ }).waitFor();
    const original = await json(await buyer.request.get(url + "/api" + route));
    assert.equal(original.state, "queued");
    assert.equal(original.events[0].media.length, 2);
    assert.ok(original.terms);
    result.tradeA = original.trade_id;
    result.frozen = {
      description: original.terms.item.description,
      price_cents: original.terms.price_cents,
      version: original.terms.version ?? original.terms.agreement?.version,
      promised_specs: original.terms.agreement.promised_specs,
      disclosed_defects: original.terms.agreement.defects,
      ordered_media_count: original.terms.item.images.length,
    };
    assert.equal(result.frozen.promised_specs, "A-023，承诺 512 GB");
    assert.equal(result.frozen.ordered_media_count, 1);
    result.copied_urls = {};
    const outsiderPage = await visitor.context().newPage();
    for (const [index, ref] of original.events[0].media.entries()) {
      const denials = {};
      for (const variant of ["original", "poster", "play"]) {
        const res = await outsiderPage.goto(
          url + "/api/media/" + ref + "/" + variant,
        );
        denials[variant] = res.status();
        assert.equal(res.status(), 403);
      }
      denials.thumbnail = (
        await outsiderPage.goto(url + "/api/images/" + ref)
      ).status();
      denials.range = (
        await visitor.request.get(url + "/api/media/" + ref + "/play", {
          headers: { Range: "bytes=0-15" },
        })
      ).status();
      assert.equal(denials.thumbnail, 403);
      assert.equal(denials.range, 403);
      result.copied_urls[index === 0 ? "photo" : "video"] = denials;
    }
    await shot(outsiderPage, "02-unrelated-account-denied");
    await outsiderPage.close();
    await selectOrder(seller, title, false);
    await btn(seller,"举报订单").click();
    await seller
      .getByRole("button", {
        name: new RegExp("案件 #" + filed.case_id + " ·"),
      })
      .click();
    await seller
      .locator(".incident-events")
      .getByText(note, { exact: true })
      .waitFor();
    await seller
      .getByLabel("陈述与回应")
      .fill("确认 A-023 是本单设备，包装写着 512 GB，请核对实物。");
    await clickWrite(seller, "回应争议", "/actions");
    await claim(staff, filed.case_id);
    const desk = staff.locator(".incident-detail");
    await desk
      .getByText(/确认 A-023 是本单设备/)
      .first()
      .waitFor();
    await desk
      .getByText(/承诺容量 512 GB/)
      .first()
      .waitFor();
    await desk
      .locator('[aria-label="案件核对"]')
      .screenshot({ path: path.join(dir, "03-assigned-comparison.png") });
    const clip = original.events[0].media[1];
    const permitted = await staff.request.get(
      url + "/api/media/" + clip + "/play?case_id=" + filed.case_id,
      { headers: { Range: "bytes=0-63" } },
    );
    assert.equal(permitted.status(), 206);
    const player = await staff.context().newPage();
    await player.goto(
      url + "/api/media/" + clip + "/play?case_id=" + filed.case_id,
    );
    await player.locator("video").evaluate(async (v) => {
      v.muted = true;
      await v.play();
    });
    await player.waitForFunction(
      () => document.querySelector("video")?.currentTime > 2,
    );
    result.playback = await player
      .locator("video")
      .evaluate((v) => ({ duration_s: v.duration, observed_s: v.currentTime }));
    await shot(player, "03b-case-video-playing");
    await player.close();
    const forbidden = await staff.request.get(
      url + "/api/media/" + other.ref + "/play?case_id=" + filed.case_id,
    );
    result.staff_other_trade = {
      trade: other.trade,
      status: forbidden.status(),
    };
    assert.equal(forbidden.status(), 403);
    await desk.getByLabel("案件操作").selectOption("request_evidence");
    await desk
      .getByLabel("陈述与回应")
      .fill("请卖家确认是否愿意改正容量说明。");
    await clickWrite(staff, "要求补证", "/actions");
    await btn(seller, "刷新案件记录").click();
    await seller.getByText("等待卖家补证").waitFor();
    await seller
      .getByLabel("陈述与回应")
      .fill("已复核容量为 256 GB，愿意改正。");
    await clickWrite(seller, "回应争议", "/actions");
    // Open the decision form half an hour before submission without a wall-clock wait.
    await staff.clock.setFixedTime(new Date(Date.now() - 30 * 60 * 1000));
    await btn(staff, "刷新案件记录").click();
    await desk
      .getByText("已复核容量为 256 GB，愿意改正。", { exact: true })
      .first()
      .waitFor();
    await desk.getByLabel("案件操作").selectOption("decide");
    await desk.getByLabel("处理范围").selectOption("ban_publish");
    await staff.clock.setFixedTime(new Date());
    await desk.getByLabel("有效时长（小时）").fill("1");
    await desk
      .getByLabel("处理理由")
      .fill(
        "同一设备的照片、容量视频与卖家回复互相印证，暂停新发布并限期改正。",
      );
    await desk
      .getByLabel("规则依据")
      .fill("刊登容量应与实物一致，完成改正可申诉复查。");
    await desk.getByRole("checkbox", { name: /硬盘外壳 A-023/ }).check();
    await clickWrite(staff, "作出决定", "/actions");
    await desk.getByRole("heading", { name: /已作决定/ }).waitFor();
    const recordedDecision = (await json(await staff.request.get(url + "/api" + route))).events.find(e => e.kind === "decide");
    assert.equal(recordedDecision.until - recordedDecision.created, 3600, "打开表单 30 分钟后仍应生效整整 1 小时");
    await seller.goto(url);
    const denied = await publish(seller, "限发期间的尝试", "测试限发");
    result.blocked = denied.status();
    assert.equal(denied.status(), 403);
    const deniedBody = await denied.json();
    assert.equal(deniedBody.publication_limit.case_id, filed.case_id);
    await seller.getByText(/暂时不能新发布，截至/).waitFor();
    await shot(seller, "04-publish-denied");
    // This earlier reserved trade remains usable during the account-level posting suspension.
    const oldOrder=await json(await post(visitor,"/trades/"+other.trade+"/complete",{}));
    assert.equal(oldOrder.state,3);
    result.other_order_completed_during_limit=other.trade;
    await selectOrder(seller, title, false);
    await btn(seller,"联系交易对方").click();
    const correction = "已把 A-023 的交接说明更正为 256 GB，附上外壳标记供复查。";
    await seller.getByLabel("消息", {exact: true}).fill(correction);
    await clickWrite(seller, "发送", "/messages");
    await selectOrder(buyer, title, true);
    await btn(buyer,"联系交易对方").click();
    await btn(buyer, "举报与联系设置").click();
    await clickWrite(buyer, "屏蔽对方", "/contact");
    await seller.waitForFunction(() => document.querySelector('[aria-label="添加聊天附件"]')?.disabled === true);
    await btn(seller,"‹ 返回订单与取件").click();
    await btn(seller,"举报订单").click();
    await seller.getByRole("button", { name: /案件 #.*已作决定/ }).click();
    await seller.getByLabel("案件操作").selectOption("appeal");
    await seller
      .getByLabel("陈述与回应")
      .fill("已核对照片和容量画面，确认改正说明，请复查限发范围。");
    const freshPhoto = seller.locator(".incident-form input[type=file]");
    assert.equal(await freshPhoto.count(), 1, "被屏蔽者仍能直接向案件提交新举证");
    await freshPhoto.setInputFiles(fixture("case-a-listing.jpg"));
    await btn(seller, "引用原对话文字").click();
    await seller.getByRole("checkbox", {name: new RegExp(correction)}).check();
    const appealForm = seller.locator(".incident-form");
    await appealForm.getByRole("button", { name: "移除 case-a-listing.jpg" }).waitFor();
    const originalViewport = seller.viewportSize();
    await seller.setViewportSize({ width: originalViewport.width, height: 1200 });
    await appealForm.screenshot({ path: path.join(dir, "04b-blocked-case-evidence.png") });
    await seller.setViewportSize(originalViewport);
    await clickWrite(seller, "提出申诉", "/actions");
    await btn(staff, "刷新案件记录").click();
    await desk.getByRole("heading", { name: /申诉中/ }).waitFor();
    await desk.getByLabel("案件操作").selectOption("review");
    await desk.getByLabel("处理范围").selectOption("revoke");
    await desk
      .getByLabel("处理理由")
      .fill("已核对更正说明及同件反证，撤销新发布限制，保留原决定。");
    await desk.getByLabel("规则依据").fill("纠正后复查限制范围");
    await clickWrite(staff, "复查申诉", "/actions");
    await desk.getByText("单人复核", { exact: true }).waitFor();
    await shot(staff, "05-review-and-release");
    await seller.goto(url);
    const resumed = await json(
      await publish(
        seller,
        "复查后重新发布",
        "实际新发布成功",
        fixture("book.jpg"),
      ),
    );
    result.restored_item = resumed.item_id;
    await shot(seller, "06-new-publication");
    const exports = await json(
      await buyer.request.get(url + "/api" + route + "/export"),
    );
    assert.equal(exports.state, "reviewed");
    assert.equal(exports.events.filter((e) => e.kind === "decide").length, 1);
    const decided = exports.events.find(e => e.kind === "decide");
    const appeal = exports.events.find(e => e.kind === "appeal");
    const review = exports.events.find(e => e.kind === "review");
    assert.equal(decided.outcome, "ban_publish");
    assert.ok(decided.until > decided.created && decided.evidence_ids.length > 0);
    assert.equal(appeal.messages[0].text, correction);
    assert.equal(appeal.media.length, 1);
    assert.ok(!original.events[0].media.includes(appeal.media[0]));
    assert.ok(!exports.conversation.some(m => m.media === appeal.media[0]));
    if (!await btn(buyer, "解除屏蔽").isVisible()) await btn(buyer, "举报与联系设置").click();
    await btn(buyer, "解除屏蔽").click();
    await btn(buyer, "屏蔽对方").waitFor();
    result.blocked_contact_appeal = { new_case_files: 1, new_file_in_chat: false, contact_unblocked: true };
    assert.equal(review.outcome, "revoke");
    result.decision_history = {
      outcome: decided.outcome, target: "seller", reason: decided.note, rule: decided.basis,
      effective_at: decided.created, until: decided.until, cited_events: decided.evidence_ids.length,
      effective_seconds: decided.until - decided.created,
      new_appeal_photos: appeal.media.length, new_appeal_messages: appeal.messages.length,
      review: review.outcome, single_reviewer: review.single_review,
      release_events: exports.events.filter(e => e.kind === "release").length,
    };
    const countsBefore = await json(
      await buyer.request.get(url + "/api/case-notices"),
    );
    const notices = countsBefore.notices.filter(
      (n) => n.case_id === filed.case_id,
    );
    assert.ok(notices.some((n) => n.kind === "review"));
    result.buyer_notices = notices.map((n) => n.kind);
    const revision=notices.find(n=>n.kind==="review");
    const recipients={22:"test100",23:"test200"};
    for(const [uid,name] of Object.entries(recipients)){
      const key=createHash("sha256").update(revision.event_id+"/"+uid).digest("hex");
      const expected=name+"@student.must.edu.mo <"+key+"@campus-market.local>";
      await buyer.waitForTimeout(100);
      const until=Date.now()+5500;
      let lines=[];
      while(Date.now()<until){
        lines=(await fs.readFile(path.join(process.env.MCM_MAIL_FIXTURE,"case-mail.txt"),"utf8")).split("\n");
        if(lines.includes(expected))break;
        await new Promise(resolve=>setTimeout(resolve,150));
      }
      assert.equal(lines.filter(x=>x===expected).length,1);
    }
    await buyer.goto(url);await buyer.getByLabel("账户菜单", {exact:true}).click();await btn(buyer,"退出登录").click();await btn(buyer,"登录逛逛").click();
    await fs.writeFile(path.join(process.env.MCM_MAIL_FIXTURE,"auth-offset"),"61");
    await buyer.getByLabel("学生邮箱").fill("test200@student.must.edu.mo");
    await buyer.locator(".other-login summary").click();
    await btn(buyer,"验证码登录").click();
    await btn(buyer,"获取验证码").click();await buyer.locator("#auth-code:enabled").waitFor();
    await buyer.getByLabel("邮箱验证码").fill(await fs.readFile(path.join(process.env.MCM_MAIL_FIXTURE,"test200.txt"),"utf8"));
    await btn(buyer,"确认登录").click();await buyer.getByLabel("账户菜单",{exact:true}).waitFor();
    await buyer.getByRole("button",{name:/^通知/}).click();
    const reviewRow = buyer.getByRole("article")
      .filter({has:buyer.getByText("案件 #"+filed.case_id,{exact:true})})
      .filter({has:buyer.getByRole("heading",{name:"复查结果",exact:true})});
    const unread = buyer.locator(".grouped-list").filter({has:buyer.getByRole("heading",{name:"待处理",exact:true})});
    const handled = buyer.locator(".grouped-list").filter({has:buyer.getByRole("heading",{name:"已处理",exact:true})});
    await unread.locator("article").and(reviewRow).getByRole("button",{name:"标记已处理"}).click();
    await handled.locator("article").and(reviewRow).waitFor();
    assert((await json(await buyer.request.get(url+"/api/case-notices"))).notices.find(n=>n.event_id===revision.event_id).read_at);
    result.review_delivery={buyer:"sent_once",seller:"sent_once",buyer_read_after_new_login:true};
    await shot(buyer,"06b-relogin-notices");await buyer.keyboard.press("Escape");
    // Public-source case on another item. Replay the browser's original operation and payload.
    const label = "杯子成色不好";
    async function report(p, reason) {
      await itemPage(p, bTitle);
      await p.locator("details.report-options > summary").click();
      await p.getByLabel("具体情况").fill(reason);
      await p.locator(".report-evidence > summary").click();
      await p.getByLabel("简单说说发生了什么（选填）").fill(label);
      const wait = p.waitForResponse(
        (r) =>
          r.request().method() === "POST" && r.url().endsWith("/api/incidents"),
      );
      await btn(p, "提交举报").click();
      const response = await wait;
      const receipt = await json(response);
      return {
        receipt,
        data: response.request().postDataJSON(),
        key: response.request().headers()["x-operation-id"],
      };
    }
    const first = await report(buyer, "个人觉得外观不好，无法提供核验依据。");
    const retry = await json(
      await post(buyer, "/incidents", first.data, first.key),
    );
    assert.deepEqual(retry, first.receipt);
    const cupOffer = await json(await post(buyer, "/items/" + publicItem.item_id + "/offers", {price_cents:3800}));
    for (const actor of [buyer, seller])
      await json(await post(actor, "/offers/" + cupOffer.offer_id + "/agree", {}));
    const reservedCup = await json(await visitor.request.get(url + "/api/items/" + publicItem.item_id));
    assert.equal(reservedCup.state, 2);
    const second = await report(visitor, "我也觉得样子一般，没有核实实物。");
    assert.equal(second.receipt.case_id, retry.case_id);
    result.caseB = retry.case_id;
    await claim(staff, retry.case_id);
    await desk.getByText(/2 个独立来源/).waitFor();
    const targets = desk.getByLabel("处理或通知对象");
    await desk.getByLabel("案件操作").selectOption("notify");
    await targets.selectOption("23");
    await desk.getByLabel("陈述与回应").fill("请在本案查看受理进展。");
    await clickWrite(staff, "发送案件通知", "/actions");
    await desk.getByLabel("案件操作").selectOption("request_evidence");
    await targets.selectOption("25");
    await desk.getByLabel("陈述与回应").fill("请说明是否见过实物。");
    await desk.locator(".incident-form").screenshot({path:path.join(dir, "06c-request-report-source.png")});
    await clickWrite(staff, "要求补证", "/actions");
    await btn(visitor, "刷新案件记录").click();
    await visitor.locator(".incident-events").getByText("请说明是否见过实物。", {exact:true}).waitFor();
    await visitor.getByLabel("案件操作").selectOption("evidence");
    await visitor
      .getByLabel("陈述与回应")
      .fill("补充说明，意见只来自刊登照片，未见实物。");
    await clickWrite(visitor, "补充证据", "/actions");
    await btn(staff, "刷新案件记录").click();
    await desk.getByText("补充说明，意见只来自刊登照片，未见实物。", {exact:true}).first().waitFor();
    const cupCase = await json(await staff.request.get(url + "/api/incidents/" + result.caseB));
    const recipientsOf = kind => cupCase.events.find(e => e.kind === kind).delivery.map(row => row.recipient);
    assert.deepEqual(recipientsOf("request_evidence"), [25]);
    assert.deepEqual(recipientsOf("notify"), [23]);
    result.public_report_contact = {item_state_at_second_report:"reserved", notice_to:["A"], evidence_request_to:["T"]};
    await desk.getByLabel("案件操作").selectOption("decide");
    assert.deepEqual(await targets.locator("option").evaluateAll(options => options.map(o => o.value)), ["22"]);
    await desk.getByLabel("处理范围").selectOption("none");
    await desk
      .getByLabel("处理理由")
      .fill("两份陈述属主观外观评价，补充材料仍无法证明刊登失实。");
    await desk.getByLabel("规则依据").fill("人数和重复陈述不能构成处罚依据。");
    await clickWrite(staff, "作出决定", "/actions");
    await desk
      .getByText("证据不足，维持现状", { exact: true })
      .first()
      .waitFor();
    await shot(staff, "07-repeated-reports");
    result.public_report = stats(retry.case_id);
    assert.equal(result.public_report.cases, 1);
    assert.equal(result.public_report.sources, 2);
    assert.equal(result.public_report.media, 0);
    assert.equal(result.public_report.supplements, 1);
    assert.equal(result.public_report.notices, 8);
    assert.equal(result.public_report.active_limits, 0);
    result.same_report_receipt_replayed = true;
    await seller.goto(url);
    result.after_reports_item = (
      await json(
        await publish(
          seller,
          "重复举报后仍可发布",
          "独立新商品",
          fixture("lamp.jpg"),
        ),
      )
    ).item_id;
    assert.equal(original.item_id, listed.item_id);
    assert.notEqual(publicItem.item_id, listed.item_id);
    console.log("两宗案件实测", JSON.stringify(result));
    await fs.writeFile(
      path.join(dir, "cases.json"),
      JSON.stringify(result, null, 2) + "\n",
    );
  } catch (error) {
    for (const [name, p] of Object.entries({ seller, buyer, staff, visitor }))
      await shot(p, "debug-" + name).catch(() => {});
    throw error;
  }
};
