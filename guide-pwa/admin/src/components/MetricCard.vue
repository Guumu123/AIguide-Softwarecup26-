<script setup lang="ts">
import { computed } from "vue";
import type { Kpi } from "../types";

const props = defineProps<{ item: Kpi }>();
const displayValue = computed(() =>
  typeof props.item.value === "number"
    ? props.item.value.toLocaleString("zh-CN", {
        maximumFractionDigits: 2
      })
    : props.item.value
);
</script>

<template>
  <article class="metric-card">
    <div class="metric-label">{{ item.label }}</div>
    <div class="metric-value">
      {{ displayValue }}<small>{{ item.unit }}</small>
    </div>
    <div :class="['metric-delta', item.delta >= 0 ? 'up' : 'down']">
      <template v-if="item.delta_label">
        <span>{{ item.delta_label }}</span>
      </template>
      <template v-else>
        {{ item.delta >= 0 ? "↑" : "↓" }} {{ Math.abs(item.delta) }}%
        <span>较昨日</span>
      </template>
    </div>
  </article>
</template>
