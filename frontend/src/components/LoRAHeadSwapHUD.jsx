import { useState, useEffect } from 'react';
import { apiService } from '../services/api';
import {
  DEFAULT_ADAPTER_NAME,
  DEFAULT_ADAPTER_PATH,
  DEFAULT_HOT_SWAP_MODEL_KEY,
  DEFAULT_HOT_SWAP_TASK_TYPE
} from '../config/modelAdapters';

/**
 * 在轨秒级 LoRA / 分类头热插拔部署诊断大盘 HUD
 * 遵循 SOLID 原则，完全解耦。支持类别映射重组、在轨秒级 LoRA/分类头挂载。
 */
export default function LoRAHeadSwapHUD({ showToast }) {
  const [isExpanded, setIsExpanded] = useState(false);
  const [loading, setLoading] = useState(false);
  const [adapterName, setAdapterName] = useState(DEFAULT_ADAPTER_NAME);
  const [adapterPath, setAdapterPath] = useState(DEFAULT_ADAPTER_PATH);
  const [classRows, setClassRows] = useState([]);
  const [activeAdapter, setActiveAdapter] = useState(null);

  // 1. 获取当前系统注册的类别映射字典
  const loadClassMap = async () => {
    try {
      setLoading(true);
      // 默认获取目标检测的分类列表
      const classes = await apiService.getDatasetClasses(DEFAULT_HOT_SWAP_TASK_TYPE);
      if (classes && classes.classes) {
        setClassRows(classes.classes.map((cls, idx) => ({ name: cls, id: idx })));
      } else {
        setClassRows([]);
      }
    } catch (e) {
      setClassRows([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (isExpanded) {
      loadClassMap();
    }
  }, [isExpanded]);

  // 2. 发起在轨 LoRA 热部署秒级插拔
  const handleHotSwap = async () => {
    try {
      setLoading(true);
      showToast("🛰️ 正在请求计算底座进行 LoRA/PEFT 适配头秒级在线插拔...", "info");

      const res = await apiService.hotSwapModel(DEFAULT_HOT_SWAP_MODEL_KEY, adapterName, adapterPath);
      if (res && res.status === 'success') {
        showToast(`✓ 在轨热部署成功！LoRA 适配器 '${adapterName}' 已挂载上线。`, "success");
        setActiveAdapter(adapterName);
      }
    } catch (err) {
      showToast(`LoRA 适配器热插拔失败: ${err.message}`, "error");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div
      style={{
        marginTop: '15px',
        backgroundColor: 'rgba(6, 10, 18, 0.75)',
        border: '1.5px solid rgba(217, 184, 108, 0.25)',
        borderRadius: '12px',
        padding: '12px 15px',
        color: '#fff',
        boxShadow: '0 8px 32px 0 rgba(0, 0, 0, 0.4), 0 0 15px 0 rgba(217, 184, 108, 0.08)',
        backdropFilter: 'blur(10px)',
        fontFamily: '"Outfit", "Inter", sans-serif'
      }}
    >
      {/* 折叠栏头部 */}
      <div
        onClick={() => setIsExpanded(p => !p)}
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          cursor: 'pointer',
          userSelect: 'none',
          fontFamily: 'Orbitron, monospace'
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <span style={{
            display: 'inline-block',
            width: '6px',
            height: '6px',
            borderRadius: '50%',
            backgroundColor: '#d9b86c',
            boxShadow: '0 0 8px #d9b86c'
          }}></span>
          <span style={{ fontSize: '11px', fontWeight: 'bold', color: '#d9b86c', letterSpacing: '0.6px' }}>
            🛸 实时 LoRA 适配器热插拔与分类器重映射大盘
          </span>
        </div>
        <button
          type="button"
          style={{
            background: 'rgba(217, 184, 108, 0.08)',
            border: '1px solid rgba(217, 184, 108, 0.3)',
            color: '#d9b86c',
            borderRadius: '4px',
            fontSize: '9px',
            cursor: 'pointer',
            padding: '2px 6px',
            fontWeight: 'bold',
            fontFamily: 'monospace'
          }}
        >
          {isExpanded ? '[-] 折叠' : '[+] 展开'}
        </button>
      </div>

      {isExpanded && (
        <div style={{ marginTop: '12px', display: 'flex', flexDirection: 'column', gap: '12px' }}>
          <div style={{ fontSize: '9px', color: 'rgba(255,255,255,0.45)', lineHeight: '1.3', background: 'rgba(255,255,255,0.01)', padding: '5px 8px', borderRadius: '4px', border: '1px solid rgba(255,255,255,0.03)' }}>
            💡 <b>在轨热插拔大盘</b>：支持在系统不中断不重启的极端工况下，瞬间对主干感知网络挂载 LoRA 权重或重构最后一层分类器，以动态增量自适应全新传感器输入类别。
          </div>

          <div style={{ display: 'flex', gap: '15px', width: '100%', minHeight: '130px' }}>

            {/* 左侧：适配器配置与热插拔发起 */}
            <div style={{ flex: '1.1', display: 'flex', flexDirection: 'column', gap: '6px', borderRight: '1px solid rgba(255,255,255,0.08)', paddingRight: '15px' }}>
              <div style={{ fontSize: '10px', color: '#d9b86c', fontWeight: 'bold', fontFamily: 'Orbitron' }}>
                🌀 适配器部署配置
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px', fontSize: '9px' }}>
                <div className="flex-column gap-3">
                  <span style={{ color: 'rgba(255,255,255,0.5)' }}>LoRA 名称:</span>
                  <input
                    type="text"
                    value={adapterName}
                    onChange={(e) => setAdapterName(e.target.value)}
                    style={{ width: '100%', padding: '3px 5px', background: '#090d16', border: '1px solid rgba(255,255,255,0.15)', color: '#fff', borderRadius: '4px', fontFamily: 'monospace' }}
                  />
                </div>
                <div className="flex-column gap-3">
                  <span style={{ color: 'rgba(255,255,255,0.5)' }}>适配器物理路径:</span>
                  <input
                    type="text"
                    value={adapterPath}
                    onChange={(e) => setAdapterPath(e.target.value)}
                    style={{ width: '100%', padding: '3px 5px', background: '#090d16', border: '1px solid rgba(255,255,255,0.15)', color: '#fff', borderRadius: '4px', fontFamily: 'monospace' }}
                  />
                </div>
              </div>

              <button
                onClick={handleHotSwap}
                disabled={loading}
                style={{
                  width: '100%',
                  marginTop: '10px',
                  padding: '6px',
                  borderRadius: '6px',
                  border: '1px solid rgba(217, 184, 108, 0.4)',
                  background: loading ? 'rgba(255,255,255,0.05)' : 'rgba(217, 184, 108, 0.12)',
                  color: '#e9d5ff',
                  fontSize: '9px',
                  fontWeight: 'bold',
                  cursor: loading ? 'not-allowed' : 'pointer',
                  fontFamily: 'Orbitron, monospace'
                }}
              >
                {loading ? '正在部署...' : '🛰️ 启动在轨 LoRA 热替换'}
              </button>
            </div>

            {/* 右侧：活跃类别映射诊断 */}
            <div style={{ flex: '1', display: 'flex', flexDirection: 'column', gap: '6px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: '10px', color: '#d9b86c', fontWeight: 'bold', fontFamily: 'Orbitron' }}>🏷️ 活跃分类器头部映射</span>
                {activeAdapter && (
                  <span style={{
                    fontSize: '8px',
                    fontWeight: 'bold',
                    padding: '1px 5px',
                    borderRadius: '8px',
                    background: 'rgba(16, 185, 129, 0.15)',
                    color: '#34d399',
                    border: '1px solid rgba(16, 185, 129, 0.3)'
                  }}>
                    已激活: {activeAdapter}
                  </span>
                )}
              </div>

              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px', overflowY: 'auto', maxHeight: '90px', padding: '5px 0' }}>
                {classRows.length === 0 && (
                  <span style={{ color: 'rgba(255,255,255,0.45)', fontSize: '10px', fontFamily: 'monospace' }}>
                    暂无真实类别映射
                  </span>
                )}
                {classRows.map((row) => (
                  <div
                    key={row.id}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: '5px',
                      backgroundColor: 'rgba(255,255,255,0.02)',
                      border: '1px solid rgba(255,255,255,0.05)',
                      borderRadius: '4px',
                      padding: '3px 8px',
                      fontSize: '9px',
                      fontFamily: 'monospace'
                    }}
                  >
                    <span style={{ color: '#5eead4', fontWeight: 'bold' }}>{row.name}</span>
                    <span style={{ color: 'rgba(255,255,255,0.3)' }}>→</span>
                    <span style={{ color: '#d9b86c' }}>Slot_{row.id}</span>
                  </div>
                ))}
              </div>
            </div>

          </div>

        </div>
      )}
    </div>
  );
}
