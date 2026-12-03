export function formatDate(value: string | null): string {
  if (!value) return "时间未知";
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value));
}

export function formatNumber(value: number): string {
  return new Intl.NumberFormat("zh-CN").format(value);
}

export const statusLabels: Record<string, string> = {
  available: "可用",
  partial: "部分可用",
  missing: "缺失",
  error: "错误",
  needs_input: "需要补充",
  confirmed: "已复核",
  needs_review: "待核查",
  rejected: "已拒绝",
  candidate: "候选",
  collected: "已采集",
  completed: "已完成",
  auto: "有把握",
  hint: "建议核对",
  abstain: "拒答",
  unlabeled: "未标注",
  reviewed: "已评审",
  adjudicated: "已终审",
  stale: "已过期",
  insufficient: "数据不足",
};

export function statusLabel(status: string): string {
  return statusLabels[status] ?? status;
}

export function formatConfidence(value: number | null): string {
  return value === null ? "未提供" : `${(value * 100).toFixed(1)}%`;
}
