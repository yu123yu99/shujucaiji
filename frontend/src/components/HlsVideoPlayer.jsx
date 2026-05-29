import React, { useEffect, useRef } from 'react';
import Hls from 'hls.js';

/**
 * 符合 SOLID 单一职责原则的高性能自适应 HLS 流媒体播放器组件
 * 当 Hls 支持时使用 hls.js 解码分片，在不支持或加载失败时优雅降级到 MP4 原始流
 */
export default function HlsVideoPlayer({ src, hlsSrc, className = '', ...props }) {
  const videoRef = useRef(null);

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;

    let hls = null;

    // 优先尝试 HLS 分片点播
    if (hlsSrc && Hls.isSupported()) {
      hls = new Hls({
        maxMaxBufferLength: 10,
        enableWorker: true,
        lowLatencyMode: true
      });
      hls.loadSource(hlsSrc);
      hls.attachMedia(video);
      hls.on(Hls.Events.ERROR, (event, data) => {
        if (data.fatal) {
          switch (data.type) {
            case Hls.ErrorTypes.NETWORK_ERROR:
              console.warn('HLS 网络错误，尝试重新加载...');
              hls.startLoad();
              break;
            case Hls.ErrorTypes.MEDIA_ERROR:
              console.warn('HLS 媒体解析错误，尝试恢复...');
              hls.recoverMediaError();
              break;
            default:
              console.error('HLS 致命错误，降级回普通 MP4 视频流');
              hls.destroy();
              video.src = src;
              break;
          }
        }
      });
    } else if (video.canPlayType('application/vnd.apple.mpegurl')) {
      // 针对部分原生支持 M3U8 的移动端浏览器或 Safari
      video.src = hlsSrc || src;
    } else {
      // 降级回 MP4
      video.src = src;
    }

    return () => {
      if (hls) {
        hls.destroy();
      }
    };
  }, [src, hlsSrc]);

  return (
    <video
      ref={videoRef}
      controls
      className={className}
      style={{ width: '100%', height: '100%', objectFit: 'contain' }}
      {...props}
    />
  );
}
