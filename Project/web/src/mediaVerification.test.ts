import { expect, it } from "vitest";
import { declarationPayload, describeCheck, studentSourceNotice } from "./mediaCheckLabels";

it("keeps each explicit declaration with its media after reordering", () => {
  const choices = {
    lamp: "actual" as const,
    drawing: "illustration" as const,
    removed: "ai" as const,
  };
  expect(declarationPayload(["drawing", "lamp"], choices)).toEqual({
    drawing: "illustration",
    lamp: "actual",
  });
  expect(() => declarationPayload(["other"], choices)).toThrow("第 1 张照片或视频选择来源");
});
it("separates an unsigned file, failed verification and a sampled video result", () => {
  expect(describeCheck("source", { state: "absent" }, false)).toContain(
    "来源未知",
  );
  expect(
    describeCheck("source", { state: "failed", reason: "工具超时" }, false),
  ).toContain("工具超时");
  expect(describeCheck("detection", { state: "negative" }, true)).toContain(
    "抽取",
  );
  expect(describeCheck("source", { state: "untrusted" }, false)).toContain(
    "未受信",
  );
});

it("attributes a positive with low model scores to the actual pixel evidence", () => {
  const cue = {
    kind: "transient" as const,
    box: [0.6, 0.5, 0.7, 0.7],
    reference_seconds: [3, 7],
  };
  expect(
    describeCheck(
      "detection",
      {
        state: "positive",
        frames: [{ seconds: 5, score: 0.001, signals: [cue] }],
      },
      true,
    ),
  ).toContain("局部短暂变化");
  const copy = {
    kind: "copy" as const,
    box: [0.1, 0.2, 0.3, 0.4],
    reference_box: [0.4, 0.5, 0.6, 0.7],
  };
  expect(
    describeCheck(
      "detection",
      { state: "positive", score: 0.001, signals: [copy] },
      false,
    ),
  ).toContain("相似纹理");
  expect(
    describeCheck("detection", { state: "positive", score: 0.91 }, false),
  ).toContain("模型线索");
});

it("identifies a diffusion-model-only result and records positive video votes", () => {
  expect(
    describeCheck(
      "detection",
      { state: "positive", score: 0.01, diffusion_score: 0.99 },
      false,
    ),
  ).toContain("生成模型");
  expect(
    describeCheck("detection", { state: "positive", diffusion_votes: 2 }, true),
  ).toContain("2 个时点");
});

it("reports a signed generation declaration even when the pixel test missed it", () => {
  const claims = ["由训练模型生成（trainedAlgorithmicMedia）"];
  const negative = { state:"negative", score:0.002 };
  expect(studentSourceNotice({state:"trusted",claims},negative)).toBe("原件凭证标有 AI 生成内容。");
  expect(studentSourceNotice({state:"trusted",demo_trust:true,claims})).toContain("演示凭证");
  expect(studentSourceNotice({state:"untrusted",claims})).toContain("签发方尚未核实");
  expect(studentSourceNotice({state:"invalid",claims})).toBe("原件凭证校验未通过。");
  expect(studentSourceNotice({state:"trusted",claims:["含模型生成的合成内容（compositeWithTrainedAlgorithmicMedia）"]})).toContain("AI 生成");
});
it("does not turn missing evidence, a crop or a detector result into proof of authorship", () => {
  expect(studentSourceNotice({state:"absent"},{state:"negative"})).toBe("");
  expect(studentSourceNotice({state:"trusted",claims:["裁切（c2pa.cropped）"]})).toBe("");
  const notice = studentSourceNotice({state:"failed"},{state:"positive",score:0.95});
  expect(notice).toContain("可能含有 AI 生成或编辑的内容");
  expect(notice).toContain("仅供参考");
  expect(notice).not.toMatch(/假图|造假|确认实拍/);
  expect(studentSourceNotice({state:"failed"},{state:"positive",score:0.01})).toContain("局部细节");
});
