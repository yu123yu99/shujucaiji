export function clampUnit(value) {
  return Math.max(0, Math.min(1.0, value));
}

export function getCanvasViewportPoint({
  x,
  y,
  canvasWidth,
  canvasHeight,
  zoom,
  panOffset
}) {
  const cx = canvasWidth / 2;
  const cy = canvasHeight / 2;
  return {
    x: (x - panOffset.x - cx) / zoom + cx,
    y: (y - panOffset.y - cy) / zoom + cy
  };
}

export function getImageFitTransform(canvas, image) {
  const imageWidth = image.naturalWidth || image.width;
  const imageHeight = image.naturalHeight || image.height;
  const scale = Math.min(canvas.width / imageWidth, canvas.height / imageHeight);

  return {
    scale,
    xOffset: (canvas.width - imageWidth * scale) / 2,
    yOffset: (canvas.height - imageHeight * scale) / 2,
    imageWidth,
    imageHeight,
    renderedWidth: imageWidth * scale,
    renderedHeight: imageHeight * scale
  };
}

export function normalizedToCanvasPoint(nx, ny, transform) {
  return {
    x: nx * transform.renderedWidth + transform.xOffset,
    y: ny * transform.renderedHeight + transform.yOffset
  };
}

export function canvasPointToNormalizedImagePoint(point, transform, options = {}) {
  const shouldClamp = options.clamp !== false;
  const nx = (point.x - transform.xOffset) / transform.renderedWidth;
  const ny = (point.y - transform.yOffset) / transform.renderedHeight;

  if (!shouldClamp) {
    return { x: nx, y: ny };
  }

  return {
    x: clampUnit(nx),
    y: clampUnit(ny)
  };
}

export function canvasRectToNormalizedBox(startPoint, endPoint, transform) {
  const x1 = Math.min(startPoint.x, endPoint.x);
  const y1 = Math.min(startPoint.y, endPoint.y);
  const x2 = Math.max(startPoint.x, endPoint.x);
  const y2 = Math.max(startPoint.y, endPoint.y);

  const ymin = Math.max(0, (y1 - transform.yOffset) / transform.renderedHeight);
  const xmin = Math.max(0, (x1 - transform.xOffset) / transform.renderedWidth);
  const ymax = Math.min(1.0, (y2 - transform.yOffset) / transform.renderedHeight);
  const xmax = Math.min(1.0, (x2 - transform.xOffset) / transform.renderedWidth);

  return [ymin, xmin, ymax, xmax];
}
