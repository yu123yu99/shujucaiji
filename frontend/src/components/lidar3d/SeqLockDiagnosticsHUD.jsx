export function SeqLockDiagnosticsHUD({ shmDiag }) {
  if (!shmDiag) return null;
  return (
    <div style={{
      marginTop: '12px',
      padding: '12px 15px',
      background: 'rgba(5, 7, 12, 0.95)',
      border: '1.5px solid rgba(16, 185, 129, 0.25)',
      borderRadius: '10px',
      boxShadow: '0 0 15px rgba(16, 185, 129, 0.08)'
    }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '11px', color: 'var(--accent-color)', letterSpacing: '0.5px', fontWeight: 'bold', borderBottom: '1px solid rgba(255,255,255,0.06)', paddingBottom: '5px', marginBottom: '8px', fontFamily: 'Orbitron, monospace' }}>
        <span>⚡ SEQLOCK CONCURRENT ENGINE HUD | 顺序锁排重诊断</span>
        <span style={{
          display: 'inline-block',
          width: '6px',
          height: '6px',
          borderRadius: '50%',
          backgroundColor: shmDiag.is_writing ? '#f59e0b' : 'var(--accent-color)',
          boxShadow: shmDiag.is_writing ? '0 0 8px #f59e0b' : '0 0 8px var(--accent-color)',
          transition: 'all 0.3s'
        }}></span>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '10px', fontSize: '10px', color: 'rgba(255,255,255,0.7)', fontFamily: 'monospace' }}>
        <div>
          <span style={{ color: 'rgba(255,255,255,0.4)' }}>共享区记录数: </span>
          <span style={{ color: '#fff', fontWeight: 'bold' }}>{shmDiag.total_count}</span> / {shmDiag.max_records}
        </div>
        <div>
          <span style={{ color: 'rgba(255,255,255,0.4)' }}>当前版本 Slot: </span>
          <span style={{ color: '#8db7e8', fontWeight: 'bold' }}>v{shmDiag.seq_version}</span>
        </div>
        <div>
          <span style={{ color: 'rgba(255,255,255,0.4)' }}>活跃 Workers: </span>
          <span style={{ color: '#d9b86c', fontWeight: 'bold' }}>{shmDiag.active_workers} 进程</span>
        </div>
        <div>
          <span style={{ color: 'rgba(255,255,255,0.4)' }}>冲突碰撞几率: </span>
          <span style={{ color: shmDiag.conflict_rate_estimate > 1.0 ? '#ef4444' : '#fff' }}>{shmDiag.conflict_rate_estimate}%</span>
        </div>
      </div>

      {/* 共享 Ring Buffer 负荷条 */}
      <div style={{ marginTop: '8px' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '9px', color: 'rgba(255,255,255,0.4)', marginBottom: '3px' }}>
          <span>共享 Ring Buffer 容量负荷率</span>
          <span style={{ color: 'var(--accent-color)', fontWeight: 'bold' }}>{shmDiag.utilization_rate}%</span>
        </div>
        <div style={{ width: '100%', height: '4px', background: 'rgba(255,255,255,0.05)', borderRadius: '2px', overflow: 'hidden' }}>
          <div style={{ width: `${shmDiag.utilization_rate}%`, height: '100%', background: 'linear-gradient(90deg, var(--accent-color), #8db7e8)', borderRadius: '2px', transition: 'width 0.5s ease-out' }}></div>
        </div>
      </div>
    </div>
  );
}
