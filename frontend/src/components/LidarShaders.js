/**
 * LidarShaders.js
 * 激光雷达点云 3D 渲染顶点与片元着色器代码。
 * 从 LidarPoint3DViewer.jsx 中解耦，以满足 SOLID 的单一职责与模块化设计。
 */

export const VERTEX_SHADER_SOURCE = `
  attribute vec4 a_Position; // x, y, z, intensity
  uniform mat4 u_ViewMatrix;
  uniform float u_Zoom;
  uniform float u_Distance;
  uniform float u_Width;
  uniform float u_Height;
  varying float v_Depth;
  varying float v_Intensity;
  varying float v_HeightVal;
  void main() {
      // 先进行雷达世界坐标系的视角矩阵变换
      vec4 pos = u_ViewMatrix * vec4(a_Position.xyz, 1.0);
      float zDist = pos.z + u_Distance;
      v_Depth = pos.z;
      v_Intensity = a_Position.w;
      v_HeightVal = a_Position.z;

      if (zDist > 0.1) {
          float factor = u_Zoom / zDist;
          float xProj = pos.x * factor / (u_Width / 2.0);
          float yProj = -pos.y * factor / (u_Height / 2.0);
          gl_Position = vec4(xProj, yProj, -pos.z / 100.0, 1.0);
          // 粒子根据距离远近大小自适应
          gl_PointSize = max(1.5, (1.8 - pos.z * 0.15) * 4.2);
      } else {
          gl_Position = vec4(-2.0, -2.0, -2.0, 1.0);
          gl_PointSize = 0.0;
      }
  }
`;

export const FRAGMENT_SHADER_SOURCE = `
  precision mediump float;
  varying float v_Depth;
  varying float v_Intensity;
  varying float v_HeightVal;
  uniform int u_ColorMode; // 0: depth, 1: height
  void main() {
      // 霓虹冷光粒子发光效果：计算距离中心点的距离，边缘渐变透明，呈现光斑特效
      float distToCenter = length(gl_PointCoord - vec2(0.5));
      if (distToCenter > 0.5) discard;
      float alpha = (1.0 - distToCenter * 2.0) * 0.9;

      vec3 color;
      if (u_ColorMode == 0) {
          // 深度距离透视着色：HSL 变幻
          float dist = sqrt(v_Depth * v_Depth);
          float t = clamp((dist - 0.5) / 5.5, 0.0, 1.0);
          // 霓虹冷光蓝青色到紫罗兰色的梦幻过渡
          color = mix(vec3(0.0, 0.95, 1.0), vec3(0.68, 0.0, 1.0), t);
      } else {
          // 高度着色
          if (v_HeightVal > 0.0) {
              color = vec3(0.96, 0.26, 0.26); // 荧光橙红
          } else if (v_HeightVal > -0.8) {
              color = vec3(0.98, 0.8, 0.08); // 萤草黄
          } else if (v_HeightVal > -1.4) {
              color = vec3(0.13, 0.85, 0.35); // 莹绿色
          } else {
              color = vec3(0.0, 0.75, 0.95); // 冰河蓝
          }
      }
      gl_FragColor = vec4(color, alpha * v_Intensity);
  }
`;
