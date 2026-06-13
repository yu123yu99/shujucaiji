export function buildAnnotationStaticKey(bboxes) {
  return JSON.stringify((bboxes || []).map((bbox) => ({
    label: bbox.label || '',
    box: Array.isArray(bbox.box) ? bbox.box : [],
    polygon: Array.isArray(bbox.polygon) ? bbox.polygon : null,
    is_ai: Boolean(bbox.is_ai),
    confidence: bbox.confidence ?? null
  })));
}
