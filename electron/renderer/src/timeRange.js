/**
 * 时间区间判定的唯一实现。
 *
 * 日志与消息两处都要用，所以放在这里而不是各写一份 —— 两份判断一旦出现分歧，
 * 用户看到的形式是「同一个时间段，日志筛得出来、消息筛不出来」，且不会报错。
 */

/**
 * 判断一个时间点是否落在区间内。
 *
 * @param {number} ms 时间点（epoch 毫秒）
 * @param {[number|null, number|null]|null} range 区间；任一端为 null 表示该侧不限
 * @returns {boolean} true = 保留
 *
 * 解析失败得到 NaN 时会一路返回 true（保留）：宁可多显示一条，
 * 也不要在筛选时把解析不出来的记录**静默丢掉**。
 */
export function inTimeRange(ms, range) {
  if (!range) return true;
  const [start, end] = range;
  if (start != null && ms < start) return false;
  if (end != null && ms > end) return false;
  return true;
}

/**
 * 日志的 "YYYY-MM-DD HH:MM:SS" -> epoch 毫秒。
 *
 * 必须把空格换成 T：`new Date("2026-10-17 15:28:03")` 不是标准格式，
 * Chromium 能解析但别依赖。带 T、不带时区的写法按**本地时间**解释，
 * 与用户在日志里看到的时间一致。
 */
export function logTimeToMs(time) {
  return new Date(String(time).replace(" ", "T")).getTime();
}

/** 消息的 timestamp 是 Unix 秒（已用真实库核过），转毫秒。 */
export function msgTimeToMs(timestamp) {
  return Number(timestamp) * 1000;
}
