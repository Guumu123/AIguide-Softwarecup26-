<script setup lang="ts">
import * as echarts from "echarts";
import type { EChartsOption } from "echarts";
import { onBeforeUnmount, onMounted, ref, watch } from "vue";

const props = defineProps<{
  option: EChartsOption;
  height?: string;
}>();

const host = ref<HTMLDivElement>();
let chart: echarts.ECharts | null = null;
let observer: ResizeObserver | null = null;

function render() {
  if (!host.value) return;
  chart ??= echarts.init(host.value);
  chart.setOption(props.option, true);
}

onMounted(() => {
  render();
  if (host.value) {
    observer = new ResizeObserver(() => chart?.resize());
    observer.observe(host.value);
  }
});

watch(() => props.option, render, { deep: true });

onBeforeUnmount(() => {
  observer?.disconnect();
  chart?.dispose();
  chart = null;
});
</script>

<template>
  <div ref="host" class="echart" :style="{ height: height || '280px' }" />
</template>
