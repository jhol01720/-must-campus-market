import { useEffect, useState } from "react";
import { api, ApiError, imageUrl } from "./api";

export type MediaInfo = {
  ref: string;
  kind: "image" | "video" | "missing";
  url: string;
};
export const mediaTypes = "image/jpeg,image/png,image/webp,video/mp4";
export const playUrl = (ref: string) => "/api/media/" + ref + "/play";

export async function uploadMedia(file: File, path = "/media") {
  const data = new FormData();
  data.append("file", file);
  const operation = crypto.randomUUID();
  const send = () =>
    api<MediaInfo>(path, {
      method: "POST",
      headers: { "X-Operation-Id": operation },
      body: data,
    });
  try {
    return await send();
  } catch (error) {
    if (!(error instanceof ApiError && error.uncertain)) throw error;
    try {
      return await api<MediaInfo>("/media-operations/" + operation);
    } catch (lookup) {
      if (!(lookup instanceof ApiError && lookup.status === 404)) throw lookup;
      return send();
    }
  }
}
export function discardMedia(ref: string) {
  // A draft discarded during navigation is retried by expiry cleanup.
  return api("/images/" + ref, { method: "DELETE" }).catch(() => {});
}

export function MediaPreview({
  mediaRef,
  alt,
  kind,
  caseId,
}: {
  mediaRef: string;
  alt: string;
  kind?: MediaInfo["kind"];
  caseId?: number;
}) {
  const context = caseId ? "?case_id=" + caseId : "";
  const [resolved, setResolved] = useState(kind);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    setFailed(false);
    setResolved(kind);
    if (!kind)
      void api<MediaInfo>("/media/" + mediaRef + "/info" + context)
        .then((v) => {
          if (active) setResolved(v.kind);
        })
        .catch(() => {});
    return () => {
      active = false;
    };
  }, [mediaRef, kind, context]);
  if (failed || resolved === "missing")
    return <span role="status">媒体文件暂时缺失</span>;
  if (resolved === "video")
    return (
      <video
        aria-label={alt}
        controls
        playsInline
        preload="metadata"
        poster={imageUrl(mediaRef) + context}
        src={playUrl(mediaRef) + context}
        onError={() => setFailed(true)}
      />
    );
  return (
    <img
      src={imageUrl(mediaRef) + context}
      alt={alt}
      onError={() => setFailed(true)}
    />
  );
}
