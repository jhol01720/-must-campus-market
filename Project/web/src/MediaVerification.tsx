import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { playUrl } from "./MediaPreview";
import {
  declarationLabels,
  describeCheck,
  signalLocation,
  studentSourceNotice,
} from "./mediaCheckLabels";
import type { Check, Declaration } from "./mediaCheckLabels";

export function DeclarationField({
  index,
  value,
  onChange,
  disabled,
}: {
  index: number;
  value?: Declaration;
  onChange: (v: Declaration) => void;
  disabled?: boolean;
}) {
  return (
    <label className="field">
      {index===0?"封面":"第 "+(index+1)+" 项"}来源
      <select
        value={value || ""}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value as Declaration)}
      >
        <option value="" disabled>
          请选择来源
        </option>
        {Object.entries(declarationLabels).map(([key, label]) => (
          <option key={key} value={key}>
            {label}
          </option>
        ))}
      </select>
    </label>
  );
}

type History = {
  classroom_photo?: boolean;
  actual_conflict?: boolean;
  source_run: number | null;
  detection_run: number | null;
  kind: string;
  original_available: boolean;
  declaration?: Declaration;
  source: Check[];
  detection: Check[];
};
export type FrozenCheck = {
  declaration?: Declaration;
  source_run: number | null;
  detection_run: number | null;
};
export function MediaVerification({
  mediaRef,
  owner = false,
  editing = false,
  selection,
  staff = false,
  caseId,
  frozen,
}: {
  mediaRef: string;
  owner?: boolean;
  editing?: boolean;
  selection?: Declaration;
  staff?: boolean;
  caseId?: number;
  frozen?: FrozenCheck;
}) {
  const [data, setData] = useState<History | null>(null);
  const [error, setError] = useState("");
  const [revision, refresh] = useState(0);
  const [seeking, setSeeking] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const video = useRef<HTMLVideoElement>(null);
  const keys = useRef({
    source: crypto.randomUUID(),
    detection: crypto.randomUUID(),
    quarter: crypto.randomUUID(),
  });
  const base = "/media/" + mediaRef + "/checks";
  const context = caseId ? "?case_id=" + caseId : "";
  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const v = await api<History>(base + context);
        if (!active) return;
        setData(v);
        setError("");
        if (
          !frozen &&
          [...v.source, ...v.detection].some((r) =>
            ["pending", "running"].includes(r.state),
          )
        )
          timer = setTimeout(load, 1300);
      } catch (e) {
        if (active) setError(e instanceof Error ? e.message : "读取失败");
      }
    }
    void load();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [base, context, revision, frozen]);
  async function retry(kind: "source" | "detection", quarter = false) {
    setBusy(true);
    try {
      await api(base + "/retry", {
        method: "POST",
        headers: { "X-Operation-Id": keys.current[quarter ? "quarter" : kind] },
        body: JSON.stringify({
          kind,
          sample_position: quarter ? "quarter" : "midpoint",
        }),
      });
      keys.current[quarter ? "quarter" : kind] = crypto.randomUUID();
      refresh((n) => n + 1);
    } catch (e) {
      setError(e instanceof Error ? e.message : "还没收到检查结果，请稍后再查看。");
    } finally {
      setBusy(false);
    }
  }
  const source = frozen
    ? data?.source.find((r) => r.id === frozen.source_run)
    : (data?.source.find((r) => r.id === data?.source_run) ??
      data?.source.at(-1));
  const detection = frozen
    ? data?.detection.find((r) => r.id === frozen.detection_run)
    : (data?.detection.find((r) => r.id === data?.detection_run) ??
      data?.detection.at(-1));
  const declared = frozen ? frozen.declaration : data?.declaration;
  const isVideo = data?.kind === "video";
  const jump = (seconds: number) => {
    setSeeking(seconds);
    if (video.current) video.current.currentTime = seconds;
  };
  if (!staff) {
    const actual=(editing ? selection : declared)==="actual";
    const sample=!!data?.classroom_photo;
    const conflict=!!data?.actual_conflict && !frozen && actual;
    const concern=conflict ? "原件凭证标有 AI 生成内容。" : sample && actual ? "这张照片来自测试样品。" : studentSourceNotice(source,detection);
    const checking=!frozen && [source,detection].some(r=>r && ["pending","running"].includes(r.state));
    const verified=source?.state==="trusted" && !source.demo_trust;
    const title=sample && declared==="illustration" ? "实物参考照 · 测试样品" :
      declared ? "卖家自述 · "+declarationLabels[declared] : "卖家未标注来源";
    const next=owner && conflict ? "请改选「AI 生成或编辑」，或换成本件实拍。" :
      owner ? (sample?"请选「参考图」。":"请核对来源，必要时换图。") :
      frozen ? "请结合交接记录核对。" : "";
    const detail=actual ? (verified?"文件凭证有效，无法确认拍摄者。":"无法确认是卖家本人拍摄。") :
      verified?"文件凭证有效，仍请核对实物。":"暂时无法核实来源。";
    return <section className="media-verification student-check" data-concern={!!concern} aria-label="照片或视频来源">
      {!editing && <strong>{data || frozen ? title : error ? "暂时无法查看来源" : "正在查看来源…"}</strong>}
      {concern && (!editing || actual) ?
        <p>{concern}{actual || !owner ? next : ""}</p> :
        !editing && (owner || frozen || checking) && (data || frozen) &&
          <p>{checking ? "正在核查来源" : detail}</p>}
      {error && <button type="button" className="small-link" onClick={()=>refresh(n=>n+1)}>重新查看来源</button>}
      {data && !editing && (owner || !!detection?.frames?.length || !!detection?.signals?.length) &&
        <details><summary>{owner?"查看与复查":"查看细节"}</summary>
          <p>{verified?"文件凭证有效。":"当前没有可验证的来源凭证。"}核查结果仅供参考，请以实物为准。</p>
          {detection?.signals?.map((cue,i)=><p key={i}>{signalLocation(cue)}</p>)}
          {detection?.frames?.map((frame,i)=>typeof frame.seconds==="number" &&
            <button type="button" key={i} onClick={()=>jump(frame.seconds!)}>查看 {frame.seconds.toFixed(1)} 秒</button>)}
          {seeking!==null && <video controls ref={video} src={playUrl(mediaRef)+context}
            onLoadedMetadata={()=>{if(video.current)video.current.currentTime=seeking;}}/>}
          {owner && !frozen && data.original_available && <>
            <button type="button" disabled={busy} onClick={()=>void retry("source")}>重新核实来源</button>
            <button type="button" disabled={busy} onClick={()=>void retry("detection")}>重新检查画面</button>
            {isVideo && <button type="button" disabled={busy} onClick={()=>void retry("detection",true)}>换一组画面检查</button>}
          </>}
        </details>}
    </section>;
  }
  return (
    <section
      className="media-verification"
      aria-label={frozen ? "成交时媒体核查" : "媒体核查"}
    >
      {error && (
        <p role="alert">
          {error}{" "}
          <button type="button" onClick={() => refresh((n) => n + 1)}>
            刷新核查记录
          </button>
        </p>
      )}
      {data && (
        <>
          {!editing && (
            <p>
              <strong>卖家声明</strong>　
              {declared ? declarationLabels[declared] : "卖家当时未填写"}
            </p>
          )}
          <p>
            <strong>原件凭证</strong>　
            {!data.original_available && "缺少原件，当前无法复核。"}
            {describeCheck("source", source, isVideo)}
          </p>
          {!!source?.claims?.length && (
            <p>凭证声明　{source.claims.join("、")}</p>
          )}
          <p>
            <strong>检测线索</strong>　
            {frozen && !frozen.detection_run
              ? "成交时待检测或尚无记录"
              : describeCheck("detection", detection, isVideo)}
          </p>
          {!frozen &&
            (["source", "detection"] as const).map((k) => {
              const last = data[k].at(-1);
              return last &&
                ["pending", "running"].includes(last.state) &&
                data[(k + "_run") as "source_run" | "detection_run"] ? (
                <p key={k} role="status">
                  {k === "source" ? "原件复核" : "检测复核"} #{last.id} ·{" "}
                  {describeCheck(k, last, isVideo)}
                </p>
              ) : null;
            })}
          {typeof detection?.score === "number" && (
            <p>
              UFD 图像分数 {detection.score.toFixed(3)} · 提示阈值 0.5 ·{" "}
              {detection.views
                ? `中央 ${detection.views.center.toFixed(3)}，全画面 ${detection.views.whole.toFixed(3)}`
                : "读取中央 224 × 224 像素"}
            </p>
          )}
          {typeof detection?.diffusion_score === "number" && (
            <p>
              生成模型（Swin）分数 {detection.diffusion_score.toFixed(3)} ·
              提示阈值 0.95
            </p>
          )}
          {detection?.signals?.map((cue, i) => (
            <p key={i}>{signalLocation(cue)}</p>
          ))}
          {isVideo && !!detection?.frames?.length && (
            <div>
              <span>
                六段取样 ·{" "}
                {detection.sampling?.position === 0.25
                  ? "每段四分之一处"
                  : "每段中点"}{" "}
                ·{" "}
                {detection.frames.some((f) => f.views)
                  ? "模型查看中央和全画面，相邻取样对照局部变化"
                  : "每帧读取中央 224 × 224 像素"}
                ，以下为实际分析位置
              </span>
              {typeof detection.diffusion_votes === "number" && (
                <p>
                  生成模型（Swin）在 {detection.diffusion_votes} 个时点达到
                  0.95。至少两个不同时点达到阈值才提示这条线索。
                </p>
              )}
              {detection.frames.map((f, i) =>
                typeof f.seconds === "number" ? (
                  <button
                    type="button"
                    key={i}
                    onClick={() => jump(f.seconds!)}
                  >
                    {f.seconds.toFixed(2)} 秒 ·{" "}
                    {typeof f.score === "number"
                      ? f.score.toFixed(3)
                      : "无结果"}
                    {f.signals
                      ?.map((cue) => " · " + signalLocation(cue))
                      .join("")}
                  </button>
                ) : (
                  <span key={i}>第 {i + 1} 段缺样</span>
                ),
              )}
              {seeking !== null && (
                <video
                  controls
                  ref={video}
                  src={playUrl(mediaRef) + context}
                  onLoadedMetadata={() => {
                    if (video.current) video.current.currentTime = seeking;
                  }}
                />
              )}
            </div>
          )}
          <details>
            <summary>{frozen ? "当时的核查记录" : "核查记录与复查"}</summary>
            {(["source", "detection"] as const).map((kind) => (
              <div key={kind}>
                {(frozen
                  ? data[kind].filter(
                      (r) =>
                        r.id === frozen[(kind + "_run") as keyof FrozenCheck],
                    )
                  : data[kind]
                ).map((r) => (
                  <p key={r.id}>
                    #{r.id}　
                    {r.created
                      ? new Date(r.created * 1000).toLocaleString()
                      : ""}
                    　{describeCheck(kind, r, isVideo)}
                    {kind === "detection" &&
                      r.model &&
                      " · " + (r.model.pipeline ?? "UFD v1")}
                    {typeof r.score === "number" &&
                      " · 分数 " + r.score.toFixed(4)}
                    {!!r.frames?.length &&
                      " · " +
                        r.frames
                          .map((f) =>
                            typeof f.seconds === "number"
                              ? f.seconds.toFixed(2) +
                                " 秒 (" +
                                (typeof f.score === "number"
                                  ? f.score.toFixed(4)
                                  : "未知") +
                                ")"
                              : "缺样",
                          )
                          .join("、")}
                    {r.claims?.length ? " · " + r.claims.join("、") : ""}
                    {typeof r.elapsed_ms === "number"
                      ? " · " + Math.round(r.elapsed_ms) + " ms"
                      : ""}
                  </p>
                ))}
                {!frozen && owner && data.original_available && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void retry(kind)}
                  >
                    {kind === "source" ? "重新校验原件" : "重试检测"}
                  </button>
                )}
              </div>
            ))}
            {owner && !frozen && isVideo && (
              <button
                type="button"
                disabled={busy}
                onClick={() => void retry("detection", true)}
              >
                对照取样（每段四分之一处）
              </button>
            )}
            {source?.tool && <p>验签工具　{source.tool}</p>}
            {source?.signer && <p>签发者　{source.signer}</p>}
            {source?.trust_sha256 && (
              <p className="hash">信任配置摘要　{source.trust_sha256}</p>
            )}
            {source?.sha256 && (
              <p className="hash">原件 SHA-256　{source.sha256}</p>
            )}
          </details>
        </>
      )}
    </section>
  );
}
