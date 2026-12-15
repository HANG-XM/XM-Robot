<script setup>
/** 统一线性图标：避免页面各自维护 SVG，保证尺寸、线宽与视觉语言一致。 */
defineProps({
  name: { type: String, required: true },
  size: { type: [Number, String], default: 18 },
});

const paths = {
  dashboard: ["M3 13h8V3H3v10Z", "M13 21h8V11h-8v10Z", "M3 21h8v-6H3v6Z", "M13 3v6h8V3h-8Z"],
  messages: ["M21 11.5a8.4 8.4 0 0 1-9 8.5 9.6 9.6 0 0 1-4-.9L3 21l1.9-5a8.5 8.5 0 1 1 16.1-4.5Z", "M8 11h.01M12 11h.01M16 11h.01"],
  audit: ["M9 3h6l1 3h3v15H5V6h3l1-3Z", "M9 12h6M9 16h6", "M9 6h6"],
  logs: ["M8 3h8l4 4v14H4V3h4Z", "M16 3v5h4", "M8 12h8M8 16h5"],
  plugins: ["M9 3v5M15 3v5M6 8h12v5a6 6 0 0 1-12 0V8Z", "M12 19v3"],
  active: ["m22 2-7 20-4-9-9-4 20-7Z", "M22 2 11 13"],
  settings: ["M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z", "M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1-2.8 2.8-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.6v.2h-4V21a1.7 1.7 0 0 0-1-1.6 1.7 1.7 0 0 0-1.9.3l-.1.1L4.2 17l.1-.1a1.7 1.7 0 0 0 .3-1.9A1.7 1.7 0 0 0 3 14H2.8v-4H3a1.7 1.7 0 0 0 1.6-1 1.7 1.7 0 0 0-.3-1.9L4.2 7 7 4.2l.1.1A1.7 1.7 0 0 0 9 4.6 1.7 1.7 0 0 0 10 3V2.8h4V3a1.7 1.7 0 0 0 1 1.6 1.7 1.7 0 0 0 1.9-.3l.1-.1L19.8 7l-.1.1a1.7 1.7 0 0 0-.3 1.9 1.7 1.7 0 0 0 1.6 1h.2v4H21a1.7 1.7 0 0 0-1.6 1Z"],
  about: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Z", "M12 11v6M12 7h.01"],
  chip: ["M8 8h8v8H8z", "M5 5h14v14H5z", "M9 1v4M15 1v4M9 19v4M15 19v4M1 9h4M1 15h4M19 9h4M19 15h4"],
  bolt: ["m13 2-9 12h7l-1 8 9-12h-7l1-8Z"],
  plane: ["M22 2 11 13", "m22 2-7 20-4-9-9-4 20-7Z"],
  refresh: ["M20 7v5h-5", "M4 17v-5h5", "M6.1 9a7 7 0 0 1 11.6-2.6L20 8", "M4 16l2.3 1.6A7 7 0 0 0 17.9 15"],
  search: ["M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16Z", "m21 21-4.3-4.3"],
  download: ["M12 3v12", "m7 10 5 5 5-5", "M5 21h14"],
  upload: ["M12 16V4", "m7 9 5-5 5 5", "M5 20h14"],
  plus: ["M12 5v14M5 12h14"],
  close: ["m6 6 12 12M18 6 6 18"],
  chevron: ["m9 18 6-6-6-6"],
  arrowUp: ["M12 19V5m-7 7 7-7 7 7"],
  arrowDown: ["M12 5v14m7-7-7 7-7-7"],
  check: ["m5 12 4 4L19 6"],
  alert: ["M12 9v4M12 17h.01", "M10.3 3.9 2.2 18a2 2 0 0 0 1.7 3h16.2a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"],
  external: ["M15 3h6v6", "M10 14 21 3", "M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"],
  folder: ["M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z"],
  image: ["M3 3h18v18H3z", "m3 16 5-5 4 4 3-3 6 6", "M8 8h.01"],
  file: ["M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8l-6-6Z", "M14 2v6h6"],
  sun: ["M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z", "M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"],
  moon: ["M21 12.8A9 9 0 1 1 11.2 3 7 7 0 0 0 21 12.8Z"],
  monitor: ["M3 3h18v13H3z", "M8 21h8M12 16v5"],
  filter: ["M4 5h16l-6 7v6l-4 2v-8L4 5Z"],
  clock: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Z", "M12 6v6l4 2"],
  shield: ["M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z", "m9 12 2 2 4-4"],
  command: ["m5 7 5 5-5 5M13 17h6"],
  grid: ["M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z"],
  list: ["M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"],
};
</script>

<template>
  <svg
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="1.8"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
  >
    <path v-for="(d, i) in paths[name] || paths.about" :key="i" :d="d" />
  </svg>
</template>
