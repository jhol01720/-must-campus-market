import { useEffect, useState } from "react";
import Lightbox from "yet-another-react-lightbox";
import Zoom from "yet-another-react-lightbox/plugins/zoom";
import Thumbnails from "yet-another-react-lightbox/plugins/thumbnails";
import "yet-another-react-lightbox/styles.css";
import "yet-another-react-lightbox/plugins/thumbnails.css";
import Video from "yet-another-react-lightbox/plugins/video";
import type { Slide } from "yet-another-react-lightbox";
import { playUrl } from "./MediaPreview";
import type { MediaInfo } from "./MediaPreview";
import { api, imageUrl } from "./api";

// Reuse the MIT lightbox's keyboard, touch, zoom, focus and thumbnail behavior.
// Only our existing local image references and Chinese labels are adapted here.
export default function PhotoViewer({
  images,
  title,
  index,
  onClose,
}: {
  images: string[];
  title: string;
  index: number;
  onClose: () => void;
}) {
  const [videos,setVideos] = useState<string[]>([]);
  useEffect(()=>{
    let active=true;
    void Promise.all(images.map(async ref=>{
      try {return (await api<MediaInfo>("/media/"+ref+"/info")).kind==="video" ? ref : "";}
      catch {return "";}
    })).then(result=>{if(active) setVideos(result.filter(Boolean));});
    return ()=>{active=false;};
  },[images]);
  const slides:Slide[] = images.map((ref,i)=> videos.includes(ref) ?
    {type:"video",poster:imageUrl(ref),controls:true,playsInline:true,sources:[{src:playUrl(ref),type:"video/mp4"}]} :
    {src:imageUrl(ref),alt:title+"，第 "+(i+1)+" 份媒体"});
  return (
    <Lightbox
      open
      close={onClose}
      index={index}
      slides={slides}
      plugins={images.length > 1 ? [Zoom, Thumbnails, Video] : [Zoom, Video]}
      className="market-lightbox"
      carousel={{ finite: true }}
      controller={{ closeOnBackdropClick: true, aria: true }}
      zoom={{ maxZoomPixelRatio: 3 }}
      thumbnails={{ width: 72, height: 56, borderRadius: 6, gap: 12 }}
      render={
        images.length === 1
          ? { buttonPrev: () => null, buttonNext: () => null }
          : undefined
      }
      labels={{
        Lightbox: "商品大图",
        "Photo gallery": "商品照片",
        Close: "关闭大图",
        Next: "下一张",
        Previous: "上一张",
        "Zoom in": "放大",
        "Zoom out": "缩小",
        Slide: "照片",
        Carousel: "相册",
        "{index} of {total}": "第 {index} 张，共 {total} 张",
        Thumbnails: "照片缩略图",
      }}
    />
  );
}
