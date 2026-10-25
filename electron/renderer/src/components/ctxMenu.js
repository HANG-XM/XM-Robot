/**
 * 消息流右键菜单的共享状态（0.3.12 起）。
 *
 * 之前每个气泡组件各自往 window 上挂 click/blur 捕获监听来「点空白收起自己的
 * 菜单」——1000 条气泡 = 2000 个全局监听器，每次点击全部空跑一遍。现在菜单
 * 状态上提到模块级：任何时刻最多一个菜单开着，监听由 Messages 页面挂一份即可。
 *
 * 气泡组件只调 openCtxMenu()；关闭由页面级监听 / 菜单项选择触发。
 */

import { reactive } from "vue";

export const ctxMenu = reactive({
  show: false,
  x: 0,
  y: 0,
  /** 当前开菜单的消息对象；null = 没有菜单开着 */
  msg: null,
});

/** 每条消息可复制的项（打开菜单那一刻按消息生成）。 */
export function ctxItemsFor(msg) {
  const items = [{ key: "content", label: "复制消息内容", value: msg.content || "" }];
  if (msg.user_openid) items.push({ key: "user", label: "复制用户 openid", value: msg.user_openid });
  if (msg.group_openid) items.push({ key: "group", label: "复制群 openid", value: msg.group_openid });
  if (msg.msg_id) items.push({ key: "msgid", label: "复制 msg_id", value: msg.msg_id });
  return items;
}

/** 气泡右键的唯一入口：记下「哪个菜单开着」+ 坐标。不碰 window。 */
export function openCtxMenu(e, msg) {
  ctxMenu.show = true;
  ctxMenu.x = e.clientX;
  ctxMenu.y = e.clientY;
  ctxMenu.msg = msg;
}

export function closeCtxMenu() {
  ctxMenu.show = false;
  ctxMenu.msg = null;
}
