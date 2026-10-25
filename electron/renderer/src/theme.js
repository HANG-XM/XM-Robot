/**
 * 视觉 token 与 naive-ui 主题定制（深浅两套）
 *
 * 设计取向：可爱（cute / soft）。「可爱」由五件事构成，**刻意不依赖特殊字体**
 * （用户机器上不一定装了圆体，依赖它会静默退化成默认字体）：
 *
 *   1. 低饱和暖调主色（藕粉紫）—— 不用粉红，因为粉红会和 error/warning 语义色撞车
 *   2. 大圆角（卡片 16 / 控件 10 / 标签 999）
 *   3. 柔和多层阴影，替代生硬的边框
 *   4. 大留白 + 宽间距
 *   5. 轻快的过渡曲线（ease-out，不是 linear）
 *
 * ⚠️ 这里出现的每一个 token 名都必须是 naive-ui 真实存在的 —— 未知键会被**静默忽略**
 *    （不报错、只是样式不生效）。改动本文件后请重新核对 token 名。
 */

// 主色：藕粉紫
const BRAND = {
  light: {
    color: "#8b7fd4",
    hover: "#9d93dd",
    pressed: "#7568c4",
  },
  dark: {
    color: "#a89ee8",
    hover: "#b8b0ee",
    pressed: "#958ae0",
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
  borderRadius: "10px",
  borderRadiusSmall: "7px",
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
    // 页面底色带一点暖紫，比纯白更像"纸"
    bodyColor: "#faf9fd",
    cardColor: "#ffffff",
    // 柔和阴影：短距离 + 大模糊 + 低透明度
    boxShadow1: "0 1px 3px rgba(107, 98, 156, 0.06)",
    boxShadow2: "0 4px 14px rgba(107, 98, 156, 0.10)",
    boxShadow3: "0 8px 28px rgba(107, 98, 156, 0.14)",
    borderColor: "#ebe8f5",
    dividerColor: "#f0edf8",
    hoverColor: "#f5f2fc",
    textColor1: "#2f2b3d",
    textColor2: "#4a4459",
    textColor3: "#8a839c",
    // 语义色跟着暖调走一点：默认的绿/橙/红在米紫底上偏"冷硬"
    successColor: "#1f9e63",
    successColorHover: "#25b673",
    warningColor: "#e0932a",
    warningColorHover: "#f0a43a",
    errorColor: "#cf4a63",
    errorColorHover: "#e05a73",
  },
  Card: {
    borderRadius: "16px",
    paddingSmall: "16px 18px",
    paddingMedium: "18px 20px",
    paddingLarge: "22px 24px",
    titleFontSizeMedium: "15px",
    boxShadow: "0 4px 14px rgba(107, 98, 156, 0.10)",
  },
  Input: {
    borderRadius: "10px",
    boxShadowFocus: "0 0 0 2px rgba(139, 127, 212, 0.25)",
  },
  InternalSelection: {
    boxShadowFocus: "0 0 0 2px rgba(139, 127, 212, 0.25)",
  },
  DataTable: { borderRadius: "12px" },
  Dialog: { borderRadius: "16px" },
  Layout: {
    color: "#faf9fd",
    siderColor: "#ffffff",
    siderBorderColor: "transparent",
  },
  Menu: {
    borderRadius: "10px",
    itemHeight: "42px",
    itemColorActive: "rgba(139, 127, 212, 0.12)",
    itemColorActiveHover: "rgba(139, 127, 212, 0.18)",
    itemColorHover: "rgba(139, 127, 212, 0.07)",
    itemTextColorActive: BRAND.light.pressed,
    itemTextColorActiveHover: BRAND.light.pressed,
    itemIconColorActive: BRAND.light.pressed,
    itemTextColor: "#4a4459",
  },
  Button: {
    borderRadiusMedium: "10px",
    borderRadiusSmall: "8px",
    borderRadiusLarge: "12px",
    fontWeight: "500",
    fontWeightStrong: "600",
  },
  Tag: { borderRadius: "999px", heightSmall: "22px" },
  Progress: { railHeight: "8px" },
  Alert: { borderRadius: "12px" },
};

/** 深色主题 —— 不是简单反相：底色用带紫的深灰（不是纯黑），避免 OLED 上刺眼 */
export const darkOverrides = {
  common: {
    ...SHARED,
    primaryColor: BRAND.dark.color,
    primaryColorHover: BRAND.dark.hover,
    primaryColorPressed: BRAND.dark.pressed,
    primaryColorSuppl: BRAND.dark.color,
    bodyColor: "#1c1a26",
    cardColor: "#26232f",
    boxShadow1: "0 1px 3px rgba(0, 0, 0, 0.28)",
    boxShadow2: "0 4px 14px rgba(0, 0, 0, 0.34)",
    boxShadow3: "0 8px 28px rgba(0, 0, 0, 0.42)",
    borderColor: "#37334a",
    dividerColor: "#302c40",
    hoverColor: "#2e2a3c",
    textColor1: "#f2f0f7",
    textColor2: "#cfcadb",
    textColor3: "#8a839c",
    // 深色下要提亮：同一组色值放到 #1c1a26 上会发闷
    successColor: "#4fd08a",
    successColorHover: "#63dd9c",
    warningColor: "#f0b251",
    warningColorHover: "#f7c26c",
    errorColor: "#f0788c",
    errorColorHover: "#f78ea0",
  },
  Card: {
    borderRadius: "16px",
    paddingSmall: "16px 18px",
    paddingMedium: "18px 20px",
    paddingLarge: "22px 24px",
    titleFontSizeMedium: "15px",
    boxShadow: "0 4px 14px rgba(0, 0, 0, 0.34)",
  },
  Input: {
    borderRadius: "10px",
    boxShadowFocus: "0 0 0 2px rgba(168, 158, 232, 0.30)",
  },
  InternalSelection: {
    boxShadowFocus: "0 0 0 2px rgba(168, 158, 232, 0.30)",
  },
  DataTable: { borderRadius: "12px" },
  Dialog: { borderRadius: "16px" },
  Layout: {
    color: "#1c1a26",
    siderColor: "#231f2e",
    siderBorderColor: "transparent",
  },
  Menu: {
    borderRadius: "10px",
    itemHeight: "42px",
    itemColorActive: "rgba(168, 158, 232, 0.18)",
    itemColorActiveHover: "rgba(168, 158, 232, 0.26)",
    itemColorHover: "rgba(168, 158, 232, 0.10)",
    itemTextColorActive: BRAND.dark.hover,
    itemTextColorActiveHover: BRAND.dark.hover,
    itemIconColorActive: BRAND.dark.hover,
    itemTextColor: "#cfcadb",
  },
  Button: {
    borderRadiusMedium: "10px",
    borderRadiusSmall: "8px",
    borderRadiusLarge: "12px",
    fontWeight: "500",
    fontWeightStrong: "600",
  },
  Tag: { borderRadius: "999px", heightSmall: "22px" },
  Progress: { railHeight: "8px" },
  Alert: { borderRadius: "12px" },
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
    "--brand-soft": isDark ? "rgba(168, 158, 232, 0.18)" : "rgba(139, 127, 212, 0.12)",
    "--success": s.success,
    "--warning": s.warning,
    "--error": s.error,
    "--success-soft": isDark ? "rgba(79, 208, 138, 0.14)" : "rgba(31, 158, 99, 0.10)",
    "--error-soft": isDark ? "rgba(240, 120, 140, 0.10)" : "rgba(207, 74, 99, 0.07)",
    "--muted": "#8a839c",
    "--muted-2": isDark ? "#7d7691" : "#9c95ad",
    "--text-1": isDark ? "#f2f0f7" : "#2f2b3d",
    "--text-2": isDark ? "#cfcadb" : "#4a4459",
    "--surface": isDark ? "#26232f" : "#ffffff",
    "--surface-soft": isDark ? "rgba(255, 255, 255, 0.06)" : "rgba(107, 98, 156, 0.05)",
    // 阴影/动效 token：与 themeOverrides.common.boxShadow1~3 同值，供 scoped 样式使用
    "--shadow-1": isDark ? "0 1px 3px rgba(0, 0, 0, 0.28)" : "0 1px 3px rgba(107, 98, 156, 0.06)",
    "--shadow-2": isDark ? "0 4px 14px rgba(0, 0, 0, 0.34)" : "0 4px 14px rgba(107, 98, 156, 0.10)",
    "--shadow-3": isDark ? "0 8px 28px rgba(0, 0, 0, 0.42)" : "0 8px 28px rgba(107, 98, 156, 0.14)",
    "--shadow-brand": isDark ? "0 4px 12px rgba(168, 158, 232, 0.25)" : "0 4px 12px rgba(139, 127, 212, 0.35)",
    "--focus-ring": isDark ? "0 0 0 2px rgba(168, 158, 232, 0.30)" : "0 0 0 2px rgba(139, 127, 212, 0.25)",
    "--ease-out": "cubic-bezier(0.16, 1, 0.3, 1)",
    // 消息气泡底色：主色的两档透明度变体（发出更浓、收到更淡）
    "--bubble-out": isDark ? "rgba(168, 158, 232, 0.22)" : "rgba(139, 127, 212, 0.16)",
    "--bubble-in": isDark ? "rgba(168, 158, 232, 0.10)" : "rgba(139, 127, 212, 0.07)",
  };
}

/** 取某一套的 themeOverrides */
export function overridesFor(isDark) {
  return isDark ? darkOverrides : lightOverrides;
}
