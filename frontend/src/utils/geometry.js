/**
 * 多边形拓扑与自相交几何检测辅助函数库
 */

// 判断三点顺逆时针关系，用于自相交几何检测
export const ccw = (A, B, C) => {
  return (C.y - A.y) * (B.x - A.x) > (B.y - A.y) * (C.x - A.x);
};

// 判断线段 AB 和 CD 是否交叉相交
export const intersect = (A, B, C, D) => {
  if (
    (A.x === C.x && A.y === C.y) || 
    (A.x === D.x && A.y === D.y) ||
    (B.x === C.x && B.y === C.y) || 
    (B.x === D.x && B.y === D.y)
  ) {
    return false;
  }
  return ccw(A, C, D) !== ccw(B, C, D) && ccw(A, B, C) !== ccw(A, B, D);
};

// 检测多边形中是否有任意两条边自相交
export const checkSelfIntersection = (pts) => {
  const len = pts.length;
  if (len < 4) return false;
  
  const edges = [];
  for (let i = 0; i < len; i++) {
    edges.push({ A: pts[i], B: pts[(i + 1) % len] });
  }
  
  for (let i = 0; i < edges.length; i++) {
    for (let j = i + 1; j < edges.length; j++) {
      if (intersect(edges[i].A, edges[i].B, edges[j].A, edges[j].B)) {
        return true;
      }
    }
  }
  return false;
};
