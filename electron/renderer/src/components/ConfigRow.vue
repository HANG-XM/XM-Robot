<script setup>
import { computed } from "vue";
import { NInput, NInputNumber, NSelect, NSwitch } from "naive-ui";

// 配置表单的单行控件（0.3.31）：按字段 spec 渲染对应控件并双向绑定到 model[k]。
// group 平铺与 subgroup 两列网格共用这一份行标记。
const props = defineProps({
  field: { type: Object, required: true },
  model: { type: Object, required: true },
  k: { type: String, required: true },
  // 该键的 toml 默认值文本（作 placeholder）；undefined = 不显示
  defaultText: { type: String, default: "" },
  // 小组两列网格里的紧凑模式：控件撑满列宽（平铺时保持原固定宽度）
  compact: { type: Boolean, default: false },
});

const options = computed(() =>
  (props.field.options || []).map((o) => ({ label: String(o), value: o }))
);
const numWidth = computed(() => (props.compact ? { width: "100%" } : { width: "220px" }));
const selWidth = computed(() => (props.compact ? { width: "100%" } : { width: "320px" }));
</script>

<template>
  <div class="cfg-row">
    <div class="cfg-head">
      <span class="cfg-title">{{ field.title || k }}</span>
      <code class="cfg-key">{{ k }}</code>
      <slot name="chip" />
    </div>
    <n-switch
      v-if="field.type === 'bool'"
      v-model:value="model[k]"
      size="small"
    />
    <n-input-number
      v-else-if="field.type === 'int'"
      v-model:value="model[k]"
      :min="field.min"
      :max="field.max"
      :style="numWidth"
    />
    <n-input-number
      v-else-if="field.type === 'float'"
      v-model:value="model[k]"
      :min="field.min"
      :max="field.max"
      :step="0.1"
      :style="numWidth"
    />
    <n-select
      v-else-if="field.type === 'select'"
      v-model:value="model[k]"
      :options="options"
      :style="selWidth"
    />
    <n-input
      v-else-if="field.type === 'text'"
      v-model:value="model[k]"
      type="textarea"
      :rows="3"
      :placeholder="defaultText"
    />
    <n-input
      v-else
      v-model:value="model[k]"
      :placeholder="defaultText"
    />
    <div v-if="field.description" class="cfg-desc">
      {{ field.description }}
    </div>
  </div>
</template>
