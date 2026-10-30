/**
 * 正序 / 逆序偏好的本地记忆。
 *
 * 消息流和日志各自独立记（`scope` 区分）—— 一处是聊天记录习惯（旧在前），
 * 一处是终端习惯（旧在上），不该被对方的选择带着走。
 *
 * 存 localStorage 而不是后端配置：这是纯界面偏好，换台机器看不出来也不影响
 * 任何功能，没必要进 config.toml 让用户手改。
 */

const KEY_PREFIX = "xm.order.";

/**
 * 读取记忆的顺序。
 * @param {string} scope 页面标识（"messages" / "logs"）
 * @param {"asc"|"desc"} fallback 没记过时的默认值
 * @returns {"asc"|"desc"}
 */
export function loadOrder(scope, fallback = "asc") {
  try {
    const value = localStorage.getItem(KEY_PREFIX + scope);
    return value === "asc" || value === "desc" ? value : fallback;
  } catch {
    // 存储被禁用（隐私模式 / 策略限制）：退回默认值，不能让页面打不开
    return fallback;
  }
}

/**
 * 记住顺序。写失败只当没记住，不影响本次展示。
 * @param {string} scope 页面标识
 * @param {"asc"|"desc"} value
 */
export function saveOrder(scope, value) {
  if (value !== "asc" && value !== "desc") return;
  try {
    localStorage.setItem(KEY_PREFIX + scope, value);
  } catch {
    /* 忽略：这次切换的顺序照常生效 */
  }
}
