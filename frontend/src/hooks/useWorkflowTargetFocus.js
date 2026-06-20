import { useEffect } from 'react';
import { focusWorkflowTargetWithRetry } from '../utils/workflowTargets';

export function useWorkflowTargetFocus(currentTab, refreshKey = '') {
  useEffect(() => {
    if (typeof window === 'undefined' || typeof document === 'undefined') {
      return undefined;
    }

    let cleanupRetry;
    const frameId = window.requestAnimationFrame(() => {
      cleanupRetry = focusWorkflowTargetWithRetry({
        currentTab,
        doc: document,
        win: window
      });
    });

    return () => {
      window.cancelAnimationFrame(frameId);
      if (cleanupRetry) {
        cleanupRetry();
      }
    };
  }, [currentTab, refreshKey]);
}
