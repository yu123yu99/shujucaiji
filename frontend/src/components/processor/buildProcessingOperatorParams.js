const parseInteger = (value) => parseInt(value, 10);

const PROCESSING_OPERATOR_PARAM_BUILDERS = {
  mean_filter: ({ kernelSize }) => ({
    kernel_size: parseInteger(kernelSize)
  }),
  median_filter: ({ kernelSize }) => ({
    kernel_size: parseInteger(kernelSize)
  }),
  gaussian_blur: ({ kernelSize, gaussianSigma }) => ({
    kernel_size: parseInteger(kernelSize),
    sigma: parseFloat(gaussianSigma)
  }),
  binarization: ({ binarizationThreshold, binarizationType }) => ({
    threshold: parseInteger(binarizationThreshold),
    binarization_type: binarizationType
  }),
  canny_edge: ({ cannyThreshold1, cannyThreshold2 }) => ({
    threshold1: parseFloat(cannyThreshold1),
    threshold2: parseFloat(cannyThreshold2)
  }),
  resize: ({ resizeWidth, resizeHeight }) => ({
    width: parseInteger(resizeWidth),
    height: parseInteger(resizeHeight)
  }),
  dehazing: ({ dehazingOmega }) => ({
    omega: parseFloat(dehazingOmega)
  }),
  grabcut: ({ grabcutIterCount }) => ({
    iter_count: parseInteger(grabcutIterCount)
  }),
  polygon_segmentation: ({ polygonEpsilonRatio, polygonMinArea }) => ({
    epsilon_ratio: parseFloat(polygonEpsilonRatio),
    min_area: parseFloat(polygonMinArea)
  }),
  blur_detection: ({ blurThreshold, cleanerMarkOnly }) => ({
    threshold: parseFloat(blurThreshold),
    mark_only: cleanerMarkOnly
  }),
  duplicate_detection: ({ dupThreshold, cleanerMarkOnly }) => ({
    threshold: parseInteger(dupThreshold),
    mark_only: cleanerMarkOnly
  }),
  histogram_matching: ({ histRefPath }) => ({
    reference_path: histRefPath
  }),
  super_resolution: ({ srScale, srSharpen }) => ({
    scale: parseFloat(srScale),
    sharpen: srSharpen
  }),
  reflection_removal: ({ reflectionThreshold, reflectionRadius }) => ({
    threshold: parseInteger(reflectionThreshold),
    inpaint_radius: parseInteger(reflectionRadius)
  }),
  perspective_transform: ({ perspectiveSrcPoints, perspectiveWidth, perspectiveHeight }) => {
    try {
      return {
        src_points: JSON.parse(perspectiveSrcPoints),
        width: parseInteger(perspectiveWidth),
        height: parseInteger(perspectiveHeight)
      };
    } catch {
      return {
        error: '透视校正顶点解析失败，必须为合法的 JSON 二维坐标数组！'
      };
    }
  },
  hough_circles: ({
    houghDp,
    houghMinDist,
    houghParam1,
    houghParam2,
    houghMinRadius,
    houghMaxRadius,
    houghMode
  }) => ({
    dp: parseFloat(houghDp),
    min_dist: parseFloat(houghMinDist),
    param1: parseFloat(houghParam1),
    param2: parseFloat(houghParam2),
    min_radius: parseInteger(houghMinRadius),
    max_radius: parseInteger(houghMaxRadius),
    mode: houghMode
  }),
  ocr_enhance: ({ ocrClipLimit, ocrGridSize, ocrSharpenStrength }) => ({
    clip_limit: parseFloat(ocrClipLimit),
    tile_grid_size: parseInteger(ocrGridSize),
    sharpen_strength: parseFloat(ocrSharpenStrength)
  })
};

export function buildProcessingOperatorParams(activeOperator, values) {
  const builder = PROCESSING_OPERATOR_PARAM_BUILDERS[activeOperator];
  if (!builder) {
    return { params: {} };
  }

  const result = builder(values);
  if (result?.error) {
    return result;
  }

  return { params: result ?? {} };
}

