export const declarationLabels = {
  actual: "本件实拍",
  illustration: "参考图",
  ai: "AI 生成或编辑",
};
export type Declaration = keyof typeof declarationLabels;
export type Choices = Record<string, Declaration>;
export function declarationPayload(refs: string[], choices: Choices): Choices {
  return Object.fromEntries(
    refs.map((ref, index) => {
      if (!choices[ref])
        throw new Error("请为第 " + (index + 1) + " 张照片或视频选择来源");
      return [ref, choices[ref]];
    }),
  );
}
export type LocalSignal = {
  kind: "copy" | "transient";
  box: number[];
  reference_box?: number[];
  reference_seconds?: number[];
};
type ModelViews = { center: number; whole: number };

export function signalLocation(signal: LocalSignal) {
  function box(coords: number[]) {
    const [x1, y1, x2, y2] = coords.map((value) => Math.round(100 * value));
    return `横向 ${x1}–${x2}%、纵向 ${y1}–${y2}%`;
  }
  if (signal.kind === "copy" && signal.reference_box)
    return `两处相似纹理（${box(signal.box)} 与 ${box(signal.reference_box)}），重复图案也可能匹配`;
  const times = signal.reference_seconds
    ?.map((t) => t.toFixed(2) + " 秒")
    .join("、");
  return `局部短暂变化（${box(signal.box)}），与 ${times} 的画面对照。物体移动也可能产生这种变化`;
}

export type Check = {
  state: string;
  reason?: string;
  id?: number;
  created?: number;
  elapsed_ms?: number;
  sha256?: string;
  claims?: string[];
  score?: number;
  diffusion_score?: number;
  diffusion_votes?: number;
  views?: ModelViews;
  signals?: LocalSignal[];
  frames?: {
    seconds: number | null;
    score: number | null;
    diffusion_score?: number;
    reason?: string;
    views?: ModelViews;
    signals?: LocalSignal[];
  }[];
  tool?: string;
  demo_trust?: boolean;
  trust_sha256?: string;
  signer?: string;
  model?: { pipeline?: string };
  sampling?: { position: number };
};
export function describeCheck(
  kind: "source" | "detection",
  r: Check | undefined,
  video: boolean,
) {
  if (!r) return "尚无核查记录";
  if (r.state === "pending") return "待核查";
  if (r.state === "running") return "正在核查";
  if (r.state === "failed" || r.state === "unknown")
    return r.reason || "本次未能得到结果";
  if (kind === "source")
    return (
      (
        {
          trusted: r.demo_trust
            ? "在演示信任配置下验证通过"
            : "在当前信任配置下验证通过",
          untrusted: "签名有效，签发者未受信",
          invalid: "签名或文件内容校验无效",
          absent: "来源未知 · 原件未发现凭证",
        } as Record<string, string>
      )[r.state] || "凭证状态未知"
    );
  if (r.state === "positive") {
    const clues = [];
    if ((r.score ?? 0) >= 0.5 || r.frames?.some((f) => (f.score ?? 0) >= 0.5))
      clues.push(video ? "抽取的画面发现模型线索" : "这张图片发现模型线索");
    if ((r.diffusion_score ?? 0) >= 0.95) clues.push("生成模型（Swin）达阈值");
    if ((r.diffusion_votes ?? 0) >= 2)
      clues.push(`生成模型（Swin）在 ${r.diffusion_votes} 个时点达阈值`);
    if (r.signals?.some((s) => s.kind === "copy"))
      clues.push("图内两处相似纹理");
    if (r.frames?.some((f) => f.signals?.some((s) => s.kind === "transient")))
      clues.push("抽取的画面出现局部短暂变化");
    return clues.length
      ? clues.join(" · ")
      : video
        ? "抽取的画面发现模型线索"
        : "这张图片发现模型线索";
  }
  return video ? "本次抽取的画面未见达阈值线索" : "这张图片未见达阈值线索";
}

// A signature describes the file. Even a valid camera claim cannot identify the seller.
export function studentSourceNotice(source?: Check, detection?: Check) {
  const signed = source?.state === "trusted" || source?.state === "untrusted";
  const generated = signed && source.claims?.some(claim =>
    claim === "由训练模型生成（trainedAlgorithmicMedia）" ||
    claim === "含模型生成的合成内容（compositeWithTrainedAlgorithmicMedia）"
  );
  if (generated) {
    if (source.state === "untrusted") return "凭证标有 AI 生成内容，签发方尚未核实。";
    return source.demo_trust ? "演示凭证标有 AI 生成内容。" : "原件凭证标有 AI 生成内容。";
  }
  if (source?.state === "invalid") return "原件凭证校验未通过。";
  if (detection?.state === "positive") {
    const model = (detection.score ?? 0)>=0.5 || (detection.diffusion_score ?? 0)>=0.95 ||
      (detection.diffusion_votes ?? 0)>=2 || detection.frames?.some(f=>(f.score??0)>=0.5);
    return model ? "画面可能含有 AI 生成或编辑的内容，检测结果仅供参考。" : "画面有局部细节需要核对。";
  }
  return "";
}
