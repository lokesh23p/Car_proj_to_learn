export interface CriticalAlertView {
  id: string;
  pid: string;
  sensorName: string;
  value: number;
  unit: string;
  limit: number;
  band?: string;
  timestamp: number;
}

export interface VisibleCriticalAlerts {
  visible: CriticalAlertView[];
  moreCount: number;
}

const MAX_VISIBLE_ALERTS = 3;

function formatNumber(value: number): string {
  if (Number.isInteger(value)) return String(value);
  return value.toFixed(1).replace(/\.0$/, "");
}

export function criticalAlertText(alert: CriticalAlertView): string {
  return `${alert.sensorName.toUpperCase()} is ${formatNumber(alert.value)}${alert.unit} — exceeds critical threshold of ${formatNumber(alert.limit)}${alert.unit}`;
}

export function criticalAlertRecommendation(alert: CriticalAlertView): string {
  const haystack = `${alert.pid} ${alert.sensorName}`.toLowerCase();
  if (haystack.includes("oil_press") || haystack.includes("oil press")) {
    return "Stop engine immediately — critical oil pressure loss";
  }
  if (haystack.includes("coolant")) {
    return "Stop engine immediately and allow to cool";
  }
  if (haystack.includes("maf") || haystack.includes("mass_air") || haystack.includes("mass air") || haystack.includes("iat") || haystack.includes("intake_air") || haystack.includes("intake air")) {
    return "Inspect air filter and intake system";
  }
  if (haystack.includes("battery") || haystack.includes("voltage")) {
    return "Reduce electrical load and inspect charging system";
  }
  if (haystack.includes("rpm")) {
    return "Ease throttle and inspect engine control response";
  }
  if (haystack.includes("fuel")) {
    return "Stop load demand and inspect fuel delivery";
  }
  if (haystack.includes("temp")) {
    return "Monitor temperature and reduce system load";
  }
  return "Stop operation and inspect the affected system";
}

export function visibleCriticalAlerts(
  alerts: CriticalAlertView[],
  dismissedIds: Set<string>,
  expanded = false,
): VisibleCriticalAlerts {
  const active = alerts
    .filter((alert) => !dismissedIds.has(alert.id))
    .sort((a, b) => b.timestamp - a.timestamp);

  if (expanded) return { visible: active, moreCount: 0 };

  return {
    visible: active.slice(0, MAX_VISIBLE_ALERTS),
    moreCount: Math.max(0, active.length - MAX_VISIBLE_ALERTS),
  };
}

export function shouldBlockWorkflowNext(
  isWorkflowActive: boolean,
  visibleAlerts: CriticalAlertView[],
): boolean {
  return isWorkflowActive && visibleAlerts.length > 0;
}
