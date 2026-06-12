export function queryAnimationTargets(scopeRef, selector) {
  const root = scopeRef?.current;
  if (!root || typeof root.querySelectorAll !== 'function') {
    return [];
  }

  return Array.from(root.querySelectorAll(selector));
}
