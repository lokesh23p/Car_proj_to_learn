"use client";

import { useCallback, useEffect, useRef } from "react";
import { useSceneStore, type HighlightSeverity } from "@/store/sceneStore";
import { useSessionStore } from "@/store/sessionStore";
import { useTelemetryStore } from "@/store/telemetryStore";

const WS_URL = process.env.NEXT_PUBLIC_WS_URL ?? "ws://localhost:8765/ws";
const INITIAL_BACKOFF_MS = 500;
const MAX_BACKOFF_MS = 30_000;
const REQUEST_TIMEOUT_MS = 30_000;

interface JsonRpcRequest {
  jsonrpc: "2.0";
  method: string;
  params: Record<string, unknown>;
  id: number;
}

export interface JsonRpcResponse {
  jsonrpc: "2.0";
  result?: Record<string, unknown>;
  error?: { code: number; message: string; data?: unknown };
  id: number | string | null;
}

// Module-level singleton — there is exactly one bridge socket per browser tab.
let socket: WebSocket | null = null;
let idCounter = 0;
const pending = new Map<number, (resp: JsonRpcResponse) => void>();

function nextId(): number {
  idCounter += 1;
  return idCounter;
}

/**
 * Send a JSON-RPC 2.0 request over the active bridge socket.
 * Resolves with the matching response or rejects on timeout / disconnect.
 */
export function sendBridge(
  method: string,
  params: Record<string, unknown> = {},
): Promise<JsonRpcResponse> {
  return new Promise((resolve, reject) => {
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      reject(new Error("[bridge] not connected"));
      return;
    }
    const id = nextId();
    pending.set(id, resolve);
    const req: JsonRpcRequest = { jsonrpc: "2.0", method, params, id };
    socket.send(JSON.stringify(req));
    setTimeout(() => {
      if (pending.has(id)) {
        pending.delete(id);
        reject(new Error(`[bridge] request ${id} (${method}) timed out`));
      }
    }, REQUEST_TIMEOUT_MS);
  });
}

/**
 * useBridge — owns the WebSocket lifecycle for the bridge.
 * Mount once near the root of the tree (BridgeProvider). Multiple mounts
 * are safe but wasteful; the singleton socket lives at module scope.
 */
export function useBridge(): void {
  const setStatus = useSessionStore((s) => s.setConnectionStatus);
  const addMessage = useSessionStore((s) => s.addMessage);
  const addDiagnosis = useSessionStore((s) => s.addDiagnosis);
  const queueCommand = useSceneStore((s) => s.queueCommand);
  const setPid = useTelemetryStore((s) => s.setPid);
  const addAnomaly = useTelemetryStore((s) => s.addAnomaly);

  const backoffRef = useRef(INITIAL_BACKOFF_MS);
  const reconnectTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const handleIncoming = useCallback(
    (raw: string) => {
      let data: Record<string, unknown>;
      try {
        data = JSON.parse(raw);
      } catch (e) {
        console.error("[bridge] failed to parse frame", e);
        return;
      }

      // Branch 1 — JSON-RPC response to one of our requests.
      if (typeof data.id === "number" && pending.has(data.id)) {
        const resolver = pending.get(data.id)!;
        pending.delete(data.id);
        resolver(data as unknown as JsonRpcResponse);
        return;
      }

      // Branch 2 — server-pushed BE→Client method call.
      const method = data.method as string | undefined;
      const params = (data.params ?? {}) as Record<string, unknown>;
      if (!method) return;

      switch (method) {
        case "highlight_parts": {
          const partUids = (params.part_uids as string[]) ?? [];
          const severity = (params.severity as HighlightSeverity) ?? "info";
          const pulseSpeed = (params.pulse_speed as number) ?? 1.0;
          queueCommand({
            method: "highlight_parts",
            params: { part_uids: partUids, severity, pulse_speed: pulseSpeed },
          });
          break;
        }
        case "focus_part": {
          queueCommand({
            method: "focus_part",
            params: {
              part_uid: (params.part_uid as string) ?? "",
              zoom_level: (params.zoom_level as number) ?? 1.0,
              animate: (params.animate as boolean) ?? true,
            },
          });
          break;
        }
        case "explode_to_part": {
          queueCommand({
            method: "explode_to_part",
            params: {
              target_part_uid: (params.target_part_uid as string) ?? "",
              up_to_step: (params.up_to_step as number) ?? 0,
            },
          });
          break;
        }
        case "clear_highlights": {
          queueCommand({ method: "clear_highlights", params: {} });
          break;
        }
        case "ai_response": {
          addMessage({
            id: `m-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
            role: "assistant",
            text: String(params.text ?? ""),
            timestamp: Date.now(),
            confidence:
              typeof params.confidence === "number" ? params.confidence : undefined,
            citations: Array.isArray(params.citations)
              ? (params.citations as string[])
              : undefined,
          });
          if (Array.isArray(params.diagnoses)) {
            for (const d of params.diagnoses as unknown[]) {
              addDiagnosis(d as Parameters<typeof addDiagnosis>[0]);
            }
          }
          break;
        }
        case "sensor_update": {
          if (params.pid) setPid(params as unknown as Parameters<typeof setPid>[0]);
          break;
        }
        case "anomaly_detected": {
          addAnomaly(params as unknown as Parameters<typeof addAnomaly>[0]);
          break;
        }
        default:
          console.warn("[bridge] unknown server method", method, params);
      }
    },
    [queueCommand, addMessage, addDiagnosis, setPid, addAnomaly],
  );

  useEffect(() => {
    let cancelled = false;

    const connect = () => {
      if (cancelled) return;
      setStatus("connecting");
      let ws: WebSocket;
      try {
        ws = new WebSocket(WS_URL);
      } catch (e) {
        console.error("[bridge] WebSocket constructor threw", e);
        scheduleReconnect();
        return;
      }
      socket = ws;

      ws.onopen = () => {
        if (cancelled) {
          ws.close();
          return;
        }
        backoffRef.current = INITIAL_BACKOFF_MS;
        setStatus("connected");
        console.info("[bridge] connected", WS_URL);
      };

      ws.onmessage = (ev) => handleIncoming(ev.data as string);

      ws.onerror = () => {
        setStatus("error");
      };

      ws.onclose = () => {
        if (socket === ws) socket = null;
        setStatus("disconnected");
        scheduleReconnect();
      };
    };

    const scheduleReconnect = () => {
      if (cancelled) return;
      const base = backoffRef.current;
      const jitter = Math.random() * 250;
      const delay = Math.min(base + jitter, MAX_BACKOFF_MS);
      console.info(`[bridge] reconnecting in ${Math.round(delay)}ms`);
      reconnectTimer.current = setTimeout(connect, delay);
      backoffRef.current = Math.min(base * 2, MAX_BACKOFF_MS);
    };

    connect();

    return () => {
      cancelled = true;
      if (reconnectTimer.current) clearTimeout(reconnectTimer.current);
      if (socket) {
        socket.close();
        socket = null;
      }
    };
  }, [setStatus, handleIncoming]);
}
