/**
 * 视觉 token 与 naive-ui 主题定制（深浅两套）
 *
 * 设计取向：克制、工具感（专业桌面软件），避免「模板感」：
 *   - 中低饱和钢蓝主色（不做高饱和撞色，不用紫色/粉色系）
 *   - 中等圆角（卡片 12 / 控件 8 / 标签 999）
 *   - 轻阴影、不发光；层次靠底色与阴影弱对比
 *   - 紧凑密度：小内边距、小字号层级、紧凑行高
 *   - 过渡用 ease-out，短时长
 *
 * ⚠️ 这里出现的每一个 token 名都必须是 naive-ui 真实存在的 —— 未知键会被**静默忽略**
 *    （不报错、只是样式不生效）。改动本文件后请重新核对 token 名。
 */

// 主色：钢蓝（desaturated steel blue）
const BRAND = {
  light: {
    color: "#4580c0",
    hover: "#5b92cf",
    pressed: "#376ba3",
  },
  dark: {
    color: "#5f9ad4",
    hover: "#7aaddf",
    pressed: "#528bc4",
  },
};

/**
 * 语义色。组件里需要用到「在线绿 / 警告橙 / 错误红」的地方（StatusCard 的数值、
 * SideBar 的状态胶囊、LogView 的级别色）无法读 naive-ui token，
 * 所以这里单独导出一份给 CSS 变量用 —— **值必须与下面 common 里的语义色保持一致**，
 * 否则界面会出现两种红。
 */
const SEMANTIC = {
  light: { success: "#1f9e63", warning: "#e0932a", error: "#cf4a63" },
  dark: { success: "#4fd08a", warning: "#f0b251", error: "#f0788c" },
};

// 深浅共用：字体栈、圆角、动效曲线
const SHARED = {
  fontFamily:
    '"Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Hiragino Sans GB", system-ui, sans-serif',
  fontFamilyMono: 'Consolas, "Cascadia Mono", "Courier New", monospace',
  borderRadius: "8px",
  borderRadiusSmall: "6px",
  cubicBezierEaseInOut: "cubic-bezier(0.4, 0, 0.2, 1)",
  cubicBezierEaseOut: "cubic-bezier(0.16, 1, 0.3, 1)",
};

/** 浅色主题 */
export const lightOverrides = {
  common: {
    ...SHARED,
    primaryColor: BRAND.light.color,
    primaryColorHover: BRAND.light.hover,
    primaryColorPressed: BRAND.light.pressed,
    primaryColorSuppl: BRAND.light.color,
    // 中性冷白底，不掺彩色倾向
    bodyColor: "#f6f7f9",
    cardColor: "#ffffff",
    // 轻阴影：短距离 + 低透明度，不发光
    boxShadow1: "0 1px 2px rgba(30, 45, 70, 0.05)",
    boxShadow2: "0 2px 8px rgba(30, 45, 70, 0.08)",
    boxShadow3: "0 6px 20px rgba(30, 45, 70, 0.12)",
    borderColor: "#e6e9ef",
    dividerColor: "#edf0f4",
    hoverColor: "#f2f5f8",
    textColor1: "#252a33",
    textColor2: "#4b5563",
    textColor3: "#8a94a1",
    // 语义色保持现状
    successColor: "#1f9e63",
    successColorHover: "#25b673",
    warningColor: "#e0932a",
    warningColorHover: "#f0a43a",
    errorColor: "#cf4a63",
    errorColorHover: "#e05a73",
  },
  Card: {
    borderRadius: "12px",
    paddingSmall: "12px 14px",
    paddingMedium: "16px 18px",
    paddingLarge: "20px 22px",
    titleFontSizeMedium: "14px",
    boxShadow: "0 2px 8px rgba(30, 45, 70, 0.08)",
  },
  Input: {
    borderRadius: "8px",
    boxShadowFocus: "0 0 0 2px rgba(69, 128, 192, 0.20)",
  },
  InternalSelection: {
    boxShadowFocus: "0 0 0 2px rgba(69, 128, 192, 0.20)",
  },
  DataTable: { borderRadius: "10px" },
  Dialog: { borderRadius: "14px" },
  Layout: {
    color: "#f6f7f9",
    siderColor: "#ffffff",
    siderBorderColor: "transparent",
  },
  Menu: {
    borderRadius: "8px",
    itemHeight: "36px",
    itemColorActive: "rgba(69, 128, 192, 0.10)",
    itemColorActiveHover: "rgba(69, 128, 192, 0.15)",
    itemColorHover: "rgba(69, 128, 192, 0.06)",
    itemTextColorActive: BRAND.light.pressed,
    itemTextColorActiveHover: BRAND.light.pressed,
    itemIconColorActive: BRAND.light.pressed,
    itemTextColor: "#4b5563",
  },
  Button: {
    borderRadiusMedium: "8px",
    borderRadiusSmall: "6px",
    borderRadiusLarge: "10px",
    fontWeight: "500",
    fontWeightStrong: "600",
  },
  Tag: { borderRadius: "999px", heightSmall: "22px" },
  Progress: { railHeight: "8px" },
  Alert: { borderRadius: "10px" },
};

/** 深色主题 —— 带蓝的深灰底，不是纯黑 */
export const darkOverrides = {
  common: {
    ...SHARED,
    primaryColor: BRAND.dark.color,
    primaryColorHover: BRAND.dark.hover,
    primaryColorPressed: BRAND.dark.pressed,
    primaryColorSuppl: BRAND.dark.color,
    bodyColor: "#1a1d23",
    cardColor: "#23272e",
    boxShadow1: "0 1px 2px rgba(0, 0, 0, 0.25)",
    boxShadow2: "0 2px 8px rgba(0, 0, 0, 0.30)",
    boxShadow3: "0 6px 20px rgba(0, 0, 0, 0.38)",
    borderColor: "#333943",
    dividerColor: "#2c313a",
    hoverColor: "#2a2f37",
    textColor1: "#eef1f5",
    textColor2: "#ccd3dc",
    textColor3: "#8a94a1",
    // 深色下要提亮：同一组色值放到深底上会发闷
    successColor: "#4fd08a",
    successColorHover: "#63dd9c",
    warningColor: "#f0b251",
    warningColorHover: "#f7c26c",
    errorColor: "#f0788c",
    errorColorHover: "#f78ea0",
  },
  Card: {
    borderRadius: "12px",
    paddingSmall: "12px 14px",
    paddingMedium: "16px 18px",
    paddingLarge: "20px 22px",
    titleFontSizeMedium: "14px",
    boxShadow: "0 2px 8px rgba(0, 0, 0, 0.30)",
  },
  Input: {
    borderRadius: "8px",
    boxShadowFocus: "0 0 0 2px rgba(95, 154, 212, 0.25)",
  },
  InternalSelection: {
    boxShadowFocus: "0 0 0 2px rgba(95, 154, 212, 0.25)",
  },
  DataTable: { borderRadius: "10px" },
  Dialog: { borderRadius: "14px" },
  Layout: {
    color: "#1a1d23",
    siderColor: "#20242b",
    siderBorderColor: "transparent",
  },
  Menu: {
    borderRadius: "8px",
    itemHeight: "36px",
    itemColorActive: "rgba(95, 154, 212, 0.16)",
    itemColorActiveHover: "rgba(95, 154, 212, 0.22)",
    itemColorHover: "rgba(95, 154, 212, 0.08)",
    itemTextColorActive: BRAND.dark.hover,
    itemTextColorActiveHover: BRAND.dark.hover,
    itemIconColorActive: BRAND.dark.hover,
    itemTextColor: "#ccd3dc",
  },
  Button: {
    borderRadiusMedium: "8px",
    borderRadiusSmall: "6px",
    borderRadiusLarge: "10px",
    fontWeight: "500",
    fontWeightStrong: "600",
  },
  Tag: { borderRadius: "999px", heightSmall: "22px" },
  Progress: { railHeight: "8px" },
  Alert: { borderRadius: "10px" },
};

/** 主色值，供 CSS 变量使用（SVG 描边等无法走 naive-ui token 的地方） */
export const brandColor = BRAND;

/** 语义色值，供 CSS 变量使用 —— 与 common.successColor / warningColor / errorColor 同值 */
export const semanticColor = SEMANTIC;

/**
 * 一次给出「该写进 :root 的全部 CSS 变量」。
 * App.vue 只调这一个函数，避免变量名散落在两个文件里各写一遍。
 */
export function cssVarsFor(isDark) {
  const b = isDark ? BRAND.dark : BRAND.light;
  const s = isDark ? SEMANTIC.dark : SEMANTIC.light;
  return {
    "--brand": b.color,
    "--brand-hover": b.hover,
    "--brand-soft": isDark ? "rgba(95, 154, 212, 0.16)" : "rgba(69, 128, 192, 0.10)",
    "--success": s.success,
    "--warning": s.warning,
    "--error": s.error,
    "--success-soft": isDark ? "rgba(79, 208, 138, 0.14)" : "rgba(31, 158, 99, 0.10)",
    "--warning-soft": isDark ? "rgba(240, 178, 81, 0.12)" : "rgba(224, 147, 42, 0.10)",
    "--error-soft": isDark ? "rgba(240, 120, 140, 0.10)" : "rgba(207, 74, 99, 0.07)",
    "--border": isDark ? "#333943" : "#e6e9ef",
    "--muted": "#8a94a1",
    "--muted-2": isDark ? "#77808d" : "#9aa3b0",
    "--text-1": isDark ? "#eef1f5" : "#252a33",
    "--text-2": isDark ? "#ccd3dc" : "#4b5563",
    "--surface": isDark ? "#23272e" : "#ffffff",
    "--surface-soft": isDark ? "rgba(255, 255, 255, 0.06)" : "rgba(30, 45, 70, 0.05)",
    // 阴影/动效 token：与 themeOverrides.common.boxShadow1~3 同值，供 scoped 样式使用
    "--shadow-1": isDark ? "0 1px 2px rgba(0, 0, 0, 0.25)" : "0 1px 2px rgba(30, 45, 70, 0.05)",
    "--shadow-2": isDark ? "0 2px 8px rgba(0, 0, 0, 0.30)" : "0 2px 8px rgba(30, 45, 70, 0.08)",
    "--shadow-3": isDark ? "0 6px 20px rgba(0, 0, 0, 0.38)" : "0 6px 20px rgba(30, 45, 70, 0.12)",
    "--focus-ring": isDark ? "0 0 0 2px rgba(95, 154, 212, 0.25)" : "0 0 0 2px rgba(69, 128, 192, 0.20)",
    "--ease-out": "cubic-bezier(0.16, 1, 0.3, 1)",
    // 消息气泡底色：发出=主色浅底，收到=中性灰底（聊天软件惯例）
    "--bubble-out": isDark ? "rgba(95, 154, 212, 0.20)" : "rgba(69, 128, 192, 0.14)",
    "--bubble-in": isDark ? "rgba(255, 255, 255, 0.07)" : "rgba(30, 45, 70, 0.05)",
  };
}

/** 取某一套的 themeOverrides */
export function overridesFor(isDark) {
  return isDark ? darkOverrides : lightOverrides;
}
