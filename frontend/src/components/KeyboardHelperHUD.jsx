import { ChevronDown, Keyboard } from 'lucide-react';

const SHORTCUTS = [
  { keys: ['Space'], label: '保存标注' },
  { keys: ['Tab'], label: '切换类别' },
  { keys: ['A', '←'], label: '上一张' },
  { keys: ['D', '→'], label: '下一张' },
  { keys: ['Ctrl', 'Z'], label: '撤销顶点' }
];

export default function KeyboardHelperHUD({
  showKeyboardHelp,
  setShowKeyboardHelp,
  taskType
}) {
  const shortcuts = taskType === 'segmentation'
    ? [...SHORTCUTS, { keys: ['Enter'], label: '闭合多边形' }]
    : SHORTCUTS;

  return (
    <section className={`keyboard-help-panel ${showKeyboardHelp ? 'is-open' : ''}`}>
      <button
        type="button"
        className="keyboard-help-toggle"
        onClick={() => setShowKeyboardHelp((current) => !current)}
        aria-expanded={showKeyboardHelp}
        aria-controls="labeler-keyboard-shortcuts"
      >
        <span>
          <Keyboard size={15} aria-hidden="true" />
          快捷键
        </span>
        <ChevronDown size={15} aria-hidden="true" />
      </button>

      {showKeyboardHelp && (
        <div id="labeler-keyboard-shortcuts" className="keyboard-help-content">
          {shortcuts.map(({ keys, label }) => (
            <div className="keyboard-hud-row" key={`${keys.join('-')}-${label}`}>
              <span className="keyboard-help-keys">
                {keys.map((key) => <kbd key={key}>{key}</kbd>)}
              </span>
              <span>{label}</span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
