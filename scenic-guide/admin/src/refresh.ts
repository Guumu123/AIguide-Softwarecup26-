// 管理台刷新通道：让每个功能页响应右上角的刷新按钮，并记住上次刷新时间。
//
// 每个模块单独记一份状态：切换页面再切回来，看到的仍是该页面自己的上次刷新时间；
// 刷新只重新拉数据，不重置页面上的筛选条件与已填表单。
import { onMounted, reactive, watch } from "vue";

export type RefreshState = {
  /** 刷新计数：自增一次就触发当前页面重新拉一遍数据。 */
  token: number;
  /** 上次数据加载完成的时间戳（毫秒）；null 表示还没有加载过。 */
  at: number | null;
  /** 是否正在加载数据，用于刷新按钮的 loading 状态。 */
  pending: boolean;
};

const states = reactive<Record<string, RefreshState>>({});

/** 取某个功能页的刷新状态，按模块分别保存。 */
export function pageRefreshState(key: string): RefreshState {
  if (!states[key]) {
    states[key] = { token: 0, at: null, pending: false };
  }
  return states[key];
}

/** 手动触发一次刷新：只加计数，由页面自己监听并重新取数。 */
export function triggerRefresh(key: string): void {
  pageRefreshState(key).token += 1;
}

/** 标记某页刚刚完成一次数据加载，用于展示「上次刷新」。 */
export function markRefreshed(key: string): void {
  pageRefreshState(key).at = Date.now();
}

/** 把时间戳格式化成 HH:MM:SS。 */
export function formatRefreshTime(at: number | null): string {
  if (!at) return "尚未刷新";
  const date = new Date(at);
  const pad = (value: number) => String(value).padStart(2, "0");
  return [
    pad(date.getHours()),
    pad(date.getMinutes()),
    pad(date.getSeconds())
  ].join(":");
}

/**
 * 把页面的取数函数接入刷新通道。
 *
 * 首次进入页面时取一次数并登记时间；之后每次刷新计数变化都重新取数。
 */
export function usePageRefresh(
  moduleKey: () => string,
  load: () => Promise<unknown> | unknown
): void {
  let ready = false;

  const run = async () => {
    const state = pageRefreshState(moduleKey());
    state.pending = true;
    try {
      await load();
      // 只有真正取到数据才更新时间，取数失败时保留上一次的时间。
      state.at = Date.now();
    } finally {
      state.pending = false;
    }
  };

  // 页面自己的 load 已经把错误写进页面提示，这里不再向上抛。
  const safeRun = () => {
    void run().catch(() => undefined);
  };

  onMounted(() => {
    ready = true;
    safeRun();
  });

  // 刷新计数变化：用户点了右上角的刷新按钮。
  watch(
    () => pageRefreshState(moduleKey()).token,
    () => {
      if (!ready) return;
      safeRun();
    }
  );

  // 页面 key 变化：同一组件被多个功能页共用时（例如对话管理与路线效果共用辅助分析页），
  // 换页后重新取数，并把时间登记到新页面上。
  watch(
    () => moduleKey(),
    () => {
      if (!ready) return;
      safeRun();
    }
  );
}
