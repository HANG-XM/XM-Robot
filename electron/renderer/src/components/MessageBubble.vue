<script setup>
import { computed, ref } from "vue";
import { openCtxMenu } from "./ctxMenu";

const props = defineProps({
  msg: { type: Object, required: true },
});

// 方向决定对齐：in = 收到的（左），out = 机器人发出的（右）。
// 老数据 / 回填接口缺 direction 时按 in 处理。
const isOut = computed(() => props.msg.direction === "out");
const isC2c = computed(() => props.msg.message_scene === "c2c");
// 黑名单命中：后端照常入库（blocked=1）但没处理——不进总线、不匹配命令。
// 老数据没有这个字段（undefined）、API 给 false，两种都当「正常消息」。
const isBlocked = computed(() => props.msg.blocked === true || props.msg.blocked === 1);
const sceneText = computed(() => (isOut.value ? "发出" : isC2c.value ? "单聊" : "群聊"));
const nickname = computed(() => {
  if (isOut.value) return "机器人";
  return props.msg.author?.username || props.msg.user_openid?.slice(0, 8) || "未知";
});
const timeText = computed(() =>
  new Date(props.msg.timestamp * 1000).toLocaleTimeString("zh-CN")
);

// ---------- 附件 ----------
// 平台把图片/文件放在 attachments 里，正文 content 往往是空串。
// 实时流从 WS payload 拿 media（MessageEvent.to_payload 带它），
// 历史检索从 /api/messages 拿（0.3.22 起 messages 表才有 media 列）。
const media = computed(() => (Array.isArray(props.msg.media) ? props.msg.media : []));

/** 图片判定顺序：MIME → 有无宽高 → 扩展名（平台对同一张图给的信息并不齐）。 */
const IMAGE_EXT = /\.(png|jpe?g|gif|webp|bmp)$/i;
function isImage(m) {
  if (String(m.content_type || "").startsWith("image/")) return true;
  if (m.width && m.height) return true;
  return IMAGE_EXT.test(String(m.filename || ""));
}

const images = computed(() => media.value.filter(isImage));
const files = computed(() => media.value.filter((m) => !isImage(m)));

// 加载失败的缩略图单独记，避免一张挂了留下一个破图标
const broken = ref(new Set());
function onImgError(i) {
  broken.value = new Set([...broken.value, i]);
}

function formatSize(n) {
  if (!n || n < 0) return "";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

/**
 * 附件一律交给系统浏览器打开（原图 / 视频播放 / 文件下载）。
 *
 * 不在应用内开窗口的原因有两个：内嵌窗口对 mp4、amr 这些格式没有播放器；
 * 打包后页面是 file://，应用内请求会带上 `Referer: file://`，QQ 的多媒体
 * 服务见到这个头直接 400（图片裂图、点开也是 400 页）。
 * 开发模式（vite 开发服务器）没有 preload 时才退回 window.open。
 */
function openMedia(url) {
  if (!url) return;
  const api = window.qqbot;
  if (api && typeof api.openExternal === "function") {
    api.openExternal(url);
    return;
  }
  window.open(url, "_blank", "noopener");
}

// content 为空的媒体类消息给个占位文案：7=富媒体，8=图文卡片。
// （8 正常情况下 sender 会记成「[图文卡片] 标题」，这里只是兜底老数据/异常路径）
const emptyLabel = computed(() => {
  if (props.msg.message_type === 7) return "[媒体消息]";
  if (props.msg.message_type === 8) return "[图文卡片]";
  return "";
});

// ---------- 右键菜单 ----------
// 菜单状态与渲染在共享层（ctxMenu.js / CtxMenu.vue）：任何时刻最多一个菜单
// 开着，页面级只挂一个「点空白收菜单」监听。气泡只负责打开，不碰 window。
function onContextMenu(e) {
  openCtxMenu(e, props.msg);
}
</script>

<template>
  <div class="bubble-row" :class="{ out: isOut, blocked: isBlocked }" @contextmenu.prevent="onContextMenu">
    <div class="bubble" :class="{ out: isOut, blocked: isBlocked }">
      <div class="meta">
        <span class="nick">{{ nickname }}</span>
        <span class="scene">{{ sceneText }}</span>
        <span v-if="isBlocked" class="blocked-tag" title="此人/本群在黑名单里，消息只记录不处理">已拉黑 · 未处理</span>
        <span class="time">{{ timeText }}</span>
      </div>

      <div v-if="images.length" class="media-grid">
        <template v-for="(m, i) in images" :key="`img-${i}`">
          <a
            v-if="m.url && !broken.has(i)"
            :href="m.url"
            class="thumb-link"
            :title="m.filename || '点击用系统浏览器查看原图'"
            @click.prevent="openMedia(m.url)"
          >
            <img :src="m.url" class="thumb" loading="lazy" @error="onImgError(i)" />
          </a>
          <!-- 没有 url：主动消息发出的图（平台只给 file_info，不是可访问地址），
               不是加载失败 —— 两者文案必须分开，否则用户会以为图挂了 -->
          <div v-else-if="!m.url" class="thumb-broken" :title="m.filename || ''">已发送 · 无预览</div>
          <div v-else class="thumb-broken">图片加载失败</div>
        </template>
      </div>

      <div v-for="(m, i) in files" :key="`file-${i}`" class="file-row">
        <span class="file-name">{{ m.filename || "未命名文件" }}</span>
        <span v-if="m.size" class="file-size">{{ formatSize(m.size) }}</span>
        <a
          v-if="m.url"
          :href="m.url"
          class="file-open"
          title="用系统浏览器打开 / 下载"
          @click.prevent="openMedia(m.url)"
          >打开</a
        >
      </div>

      <div v-if="msg.content" class="content">{{ msg.content }}</div>
      <div v-else-if="!media.length" class="content">{{ emptyLabel }}</div>
    </div>
  </div>
</template>

<style scoped>
.bubble-row { display: flex; margin: 10px 0; }
.bubble-row.out { justify-content: flex-end; }
/* 12px 圆角 + 收尾角不等大：发出者左下 4px、接收者右下 4px（聊天软件惯例） */
.bubble {
  max-width: 70%;
  padding: 8px 12px;
  border-radius: 12px;
  border-bottom-right-radius: 4px;
  background: var(--bubble-in);
}
.bubble.out {
  background: var(--bubble-out);
  border-bottom-left-radius: 4px;
  border-bottom-right-radius: 12px;
}
/* 黑名单消息：只记录、不处理。虚线边 + 正文压暗表示「看见了但故意不理」，
   刻意不用红色 —— 红是「出错」，这里一切正常，只是被策略拦下。
   压暗只作用正文：整块 opacity 会把虚线边一起压淡，反而看不出边框。 */
.bubble.blocked {
  background: transparent;
  border: 1px dashed var(--warning);
}
.bubble.blocked .content {
  color: var(--text-2);
  opacity: 0.8;
}
.blocked-tag {
  padding: 0 8px;
  border-radius: 999px;
  background: var(--warning-soft);
  color: var(--warning);
  font-size: 11px;
  line-height: 18px;
  font-weight: 600;
  white-space: nowrap;
}
.meta {
  font-size: 12px;
  color: var(--muted);
  margin-bottom: 4px;
  display: flex;
  align-items: center;
  gap: 8px;
}
.scene {
  padding: 0 8px;
  border-radius: 999px;
  background: var(--brand-soft);
  font-size: 11px;
  line-height: 18px;
}
.content { white-space: pre-wrap; word-break: break-all; font-size: 14px; line-height: 1.55; }

/* 附件：缩略图定高裁切，点开看原图 */
.media-grid { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 4px; }
.thumb-link { display: block; line-height: 0; }
.thumb {
  width: 140px;
  height: 140px;
  object-fit: cover;
  border-radius: 8px;
  background: var(--brand-soft);
  cursor: zoom-in;
}
.thumb-broken {
  width: 140px;
  height: 56px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 8px;
  background: var(--brand-soft);
  color: var(--muted);
  font-size: 12px;
}
.file-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  margin-bottom: 4px;
  border-radius: 8px;
  background: var(--brand-soft);
  font-size: 13px;
  max-width: 320px;
}
.file-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.file-size { color: var(--muted); font-size: 12px; flex: none; }
.file-open { flex: none; font-size: 12px; }
</style>
