export const WORKFLOW_TARGET_STORAGE_KEY = 'workflow_next_action_target';
export const WORKFLOW_TARGET_HIGHLIGHT_CLASS = 'workflow-target-highlight';

const HIGHLIGHT_DURATION_MS = 2200;
const RETRY_DELAY_MS = 240;

export function readWorkflowTarget(win = globalThis.window) {
  if (!win?.sessionStorage) {
    return null;
  }

  try {
    const raw = win.sessionStorage.getItem(WORKFLOW_TARGET_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') return null;
    return parsed;
  } catch {
    return null;
  }
}

export function clearWorkflowTarget(win = globalThis.window) {
  try {
    win?.sessionStorage?.removeItem(WORKFLOW_TARGET_STORAGE_KEY);
  } catch {
    // Ignore storage failures; section focusing is an enhancement.
  }
}

export function persistWorkflowTarget(action, win = globalThis.window) {
  if (!action?.target_section || !win?.sessionStorage) {
    return false;
  }

  try {
    win.sessionStorage.setItem(
      WORKFLOW_TARGET_STORAGE_KEY,
      JSON.stringify({
        key: action.key,
        target_tab: action.target_tab,
        target_section: action.target_section
      })
    );
    return true;
  } catch {
    return false;
  }
}

export function getWorkflowSectionSelector(targetSection) {
  const safeValue = String(targetSection || '')
    .replace(/\\/g, '\\\\')
    .replace(/"/g, '\\"');
  return `[data-workflow-section="${safeValue}"]`;
}

export function focusWorkflowTarget({
  currentTab,
  doc = globalThis.document,
  win = globalThis.window
} = {}) {
  const target = readWorkflowTarget(win);
  if (!target?.target_section || target.target_tab !== currentTab || !doc) {
    return false;
  }

  const element = doc.querySelector(getWorkflowSectionSelector(target.target_section));
  if (!element) {
    return false;
  }

  clearWorkflowTarget(win);
  element.scrollIntoView?.({ behavior: 'smooth', block: 'start', inline: 'nearest' });
  element.classList.add(WORKFLOW_TARGET_HIGHLIGHT_CLASS);

  win?.setTimeout?.(() => {
    element.classList.remove(WORKFLOW_TARGET_HIGHLIGHT_CLASS);
  }, HIGHLIGHT_DURATION_MS);

  return true;
}

export function focusWorkflowTargetWithRetry(options = {}) {
  const win = options.win || globalThis.window;
  if (focusWorkflowTarget(options)) {
    return undefined;
  }

  const timeoutId = win?.setTimeout?.(() => {
    focusWorkflowTarget(options);
  }, RETRY_DELAY_MS);

  return () => {
    if (timeoutId) {
      win.clearTimeout(timeoutId);
    }
  };
}
