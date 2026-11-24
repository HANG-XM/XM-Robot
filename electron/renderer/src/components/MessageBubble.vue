<script setup>
import { computed, onUnmounted, reactive, ref } from "vue";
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
  const a = props.msg.author || {};
  // 群昵称（官方 20261116 下发 member_nickname）优先，其次 username，最后 openid 截断
  return a.member_nickname || a.username || props.msg.user_openid?.slice(0, 8) || "未知";
});
// 头像 URL：官方字段名未在公告里写死，两个候选都试（后端整存 author dict，
// 新字段自动带出）；没有或加载失败都退回「无头像」的原样式，不占位。
const avatarUrl = computed(() => {
  if (isOut.value) return "";
  const a = props.msg.author || {};
  return a.avatar_url || a.avatar || "";
});
const avatarBroken = ref(false);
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
// 语音单独走一条渲染分支：它的 content_type 是 'voice'、扩展名伪装成 .amr，
// 被当成普通文件只会得到一个「打开后一片安静」的按钮。
const voices = computed(() =>
  media.value.filter((m) => String(m.content_type || "") === "voice")
);
const files = computed(() =>
  media.value.filter((m) => !isImage(m) && String(m.content_type || "") !== "voice")
);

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

// ---------- 语音 ----------
/**
 * QQ 语音是 SILK v3 编码（扩展名伪装成 .amr），浏览器没有解码器。
 * 点击时才请主进程解码（wasm 在主进程跑），拿回 WAV 用 <audio> 播。
 *
 * 刻意不自动解码：消息流一次可能渲染上千条，每条都跑一次 wasm 会把界面拖死；
 * 而且绝大多数语音根本没人点。
 */
const voiceState = reactive({});

/** 模板里高频访问，包一层避免每处都写 voiceState[m.url] || {}。 */
function vState(m) {
  return voiceState[m.url] || {};
}

function fmtDuration(ms) {
  const s = Math.max(0, Number(ms) || 0) / 1000;
  return `${s.toFixed(1)} 秒`;
}

/** contextBridge 传回来的可能是 Uint8Array，也可能退化成普通对象，都兜住。 */
function toBytes(v) {
  if (!v) return null;
  if (v instanceof Uint8Array) return v;
  if (v instanceof ArrayBuffer) return new Uint8Array(v);
  if (v.buffer instanceof ArrayBuffer) return new Uint8Array(v.buffer);
  if (typeof v === "object") {
    const arr = Object.values(v);
    return arr.length ? new Uint8Array(arr) : null;
  }
  return null;
}

async function playVoice(m) {
  const url = m.url;
  if (!url) return;
  const cur = voiceState[url];
  if (cur && (cur.loading || cur.wavUrl)) return; // 解码中 / 已就绪：交给 <audio> 自己控制

  const api = window.qqbot;
  if (!api || typeof api.decodeVoice !== "function") {
    voiceState[url] = { error: "当前版本不支持语音解码" };
    return;
  }

  voiceState[url] = { loading: true };
  let r = null;
  try {
    r = await api.decodeVoice({ url });
  } catch (err) {
    r = { ok: false, error: String(err) };
  }
  if (!r || !r.ok) {
    voiceState[url] = { error: (r && r.error) || "解码失败" };
    return;
  }

  const bytes = toBytes(r.wav);
  if (!bytes) {
    voiceState[url] = { error: "解码结果为空" };
    return;
  }
  const blob = new Blob([bytes], { type: "audio/wav" });
  voiceState[url] = {
    wavUrl: URL.createObjectURL(blob),
    durationText: fmtDuration(r.durationMs),
  };
}

// 消息被裁掉 / 切页时回收 Blob URL：一条语音约 100KB，积少成多会一直占着内存
onUnmounted(() => {
  for (const s of Object.values(voiceState)) {
    if (s && s.wavUrl) URL.revokeObjectURL(s.wavUrl);
  }
});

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
        <img
          v-if="avatarUrl && !avatarBroken"
          class="avatar"
          :src="avatarUrl"
          alt=""
          loading="lazy"
          @error="avatarBroken = true"
        />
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

      <div v-for="(m, i) in voices" :key="`voice-${i}`" class="voice-row">
        <button
          v-if="!vState(m).wavUrl && !vState(m).error"
          class="voice-btn"
          :disabled="!!vState(m).loading"
          :title="m.filename || 'QQ 语音'"
          @click="playVoice(m)"
        >
          {{ vState(m).loading ? "解码中…" : "▶ 播放语音" }}
        </button>
        <audio
          v-else-if="vState(m).wavUrl"
          class="voice-audio"
          :src="vState(m).wavUrl"
          controls
          autoplay
        />
        <template v-else>
          <!-- 不给下载链接：原始字节是 SILK，下到本地一样播不了，
               给了等于让用户再踩一次「下载后打不开」的坑 -->
          <span class="voice-error" :title="vState(m).error">语音无法解码</span>
        </template>
        <span v-if="vState(m).durationText" class="voice-dur">{{ vState(m).durationText }}</span>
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
/* 发送者头像：没有 URL 或加载失败时不渲染（v-if），不占位不变形 */
.avatar {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  object-fit: cover;
  flex: none;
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
/* 语音：SILK 必须在主进程解码，点击前只是一个按钮，点完原地长成播放条 */
.voice-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  margin-bottom: 4px;
  border-radius: 8px;
  background: var(--brand-soft);
  max-width: 320px;
}
.voice-btn {
  flex: none;
  padding: 4px 12px;
  border: none;
  border-radius: 6px;
  background: var(--brand);
  color: #fff;
  font-size: 13px;
  cursor: pointer;
}
.voice-btn:disabled { opacity: 0.6; cursor: default; }
.voice-audio { height: 32px; max-width: 100%; min-width: 200px; }
.voice-dur { flex: none; color: var(--muted); font-size: 12px; }
.voice-error { color: var(--muted); font-size: 12px; }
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
