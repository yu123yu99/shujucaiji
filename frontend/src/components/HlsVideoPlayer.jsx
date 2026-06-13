import { useState, useEffect, useRef, useCallback } from 'react';
import Hls from 'hls.js';
import { AlertCircle, RefreshCw } from 'lucide-react';

/**
 * 符合 SOLID 单一职责原则的高性能自适应 HLS 流媒体播放器组件
 * 当 Hls 支持时使用 hls.js 解码分片，在不支持或加载失败时优雅降级到 MP4 原始流
 * 新增了精细的错误捕捉状态机以及 UI 自愈重试引导。
 */
export default function HlsVideoPlayer({ src, hlsSrc, className = '', ...props }) {
  const videoRef = useRef(null);
  const [hasError, setHasError] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [retryCount, setRetryCount] = useState(0);

  const initPlayer = useCallback(() => {
    const video = videoRef.current;
    if (!video) return;

    setHasError(false);
    setErrorMsg('');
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
              setErrorMsg('HLS 分片流加载失败，已尝试自动降级到 MP4 备用链路');
              hls.destroy();
              video.src = src;
              break;
          }
        }
      });
    } else if (video.canPlayType('application/vnd.apple.mpegurl')) {
      video.src = hlsSrc || src;
    } else {
      video.src = src;
    }

    const handleVideoError = () => {
      setHasError(true);
      setErrorMsg('多媒体流加载失败。可能由于视频分片仍在合并组装中或网络通道阻塞。');
    };

    video.addEventListener('error', handleVideoError);

    return () => {
      if (hls) {
        hls.destroy();
      }
      video.removeEventListener('error', handleVideoError);
    };
  }, [hlsSrc, src]);

  useEffect(() => {
    return initPlayer();
  }, [initPlayer, retryCount]);

  const handleRetry = () => {
    setRetryCount(prev => prev + 1);
  };

  return (
    <div style={{ position: 'relative', width: '100%', height: '100%', overflow: 'hidden' }}>
      <video
        ref={videoRef}
        controls
        className={className}
        style={{ width: '100%', height: '100%', objectFit: 'contain', display: 'block' }}
        {...props}
      />
      {hasError && (
        <div 
          style={{ 
            position: 'absolute',
            inset: 0,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            textAlign: 'center',
            padding: '20px',
            background: 'rgba(2, 3, 5, 0.92)', 
            backdropFilter: 'blur(8px)',
            WebkitBackdropFilter: 'blur(8px)',
            zIndex: 10,
            color: 'var(--text-primary)'
          }}
        >
          <AlertCircle size={32} color="var(--danger)" style={{ marginBottom: '10px' }} />
          <p style={{ fontSize: '13px', maxWidth: '320px', lineHeight: 1.5, margin: '8px 0 16px', color: 'var(--text-secondary)' }}>
            {errorMsg}
          </p>
          <button
            type="button"
            onClick={handleRetry}
            className="btn-primary"
            style={{ padding: '6px 14px', fontSize: '12px' }}
          >
            <RefreshCw size={12} style={{ marginRight: '6px' }} />
            重建播放上下文 (重试)
          </button>
        </div>
      )}
    </div>
  );
}
