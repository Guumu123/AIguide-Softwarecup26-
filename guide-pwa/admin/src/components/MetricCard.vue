<script setup lang="ts">
import type { Kpi } from "../types";

defineProps<{ item: Kpi }>();
</script>

<template>
  <article class="metric-card">
    <div class="metric-label">{{ item.label }}</div>
    <div class="metric-value">
      {{ item.value }}<small>{{ item.unit }}</small>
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
