"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";
import { useSessionStore } from "@/store/sessionStore";
import { useSceneStore } from "@/store/sceneStore";
import { sendBridge } from "@/hooks/useBridge";
import { ChatMessage } from "./ChatMessage";
import { DiagnosisPanel } from "./DiagnosisPanel";

// Ordered list of scan steps shown in the progress indicator
const SCAN_STEPS = [
  "Connecting...",
  "Reading VIN...",
  "Scanning ECUs...",
  "Reading DTCs...",
  "Analyzing...",
];

/** Animated status dot reflecting the WebSocket connection state */
function StatusDot({ status }: { status: string }) {
  const cls =
    status === "connected"
      ? "bg-brand-lime shadow-[0_0_6px_2px_rgba(57,255,20,0.4)]"
      : status === "connecting"
        ? "bg-brand-warning animate-pulse"
        : status === "error"
          ? "bg-brand-critical"
          : "bg-brand-muted";
  return <span className={`inline-block h-2 w-2 rounded-full ${cls}`} />;
}

/** Auto-growing textarea capped at 5 rows */
function AutoTextarea({
  value,
  onChange,
  onSend,
  disabled,
}: {
  value: string;
  onChange: (v: string) => void;
  onSend: () => void;
  disabled: boolean;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);

  // Grow/shrink on value change
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    const lineH = 20; // px per line
    const maxH = lineH * 5 + 20; // 5 rows + padding
    el.style.height = `${Math.min(el.scrollHeight, maxH)}px`;
  }, [value]);

  const handleKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      onSend();
    }
  };

  return (
    <textarea
      ref={ref}
      rows={1}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      onKeyDown={handleKey}
      disabled={disabled}
      placeholder={disabled ? "Connecting to backend..." : "Ask about this vehicle..."}
      className="w-full resize-none rounded-xl border border-brand-border bg-brand-surface/60 px-3.5 py-2.5 text-sm text-brand-text placeholder-brand-muted outline-none transition-colors focus:border-brand-accent/60 focus:ring-1 focus:ring-brand-accent/20 disabled:cursor-not-allowed disabled:opacity-50"
    />
  );
}

export function ChatPanel() {
  const messages = useSessionStore((s) => s.messages);
  const diagnoses = useSessionStore((s) => s.diagnoses);
  const assistantMode = useSessionStore((s) => s.assistantMode);
  const setAssistantMode = useSessionStore((s) => s.setAssistantMode);
  const connectionStatus = useSessionStore((s) => s.connectionStatus);
  const scanProgress = useSessionStore((s) => s.scanProgress);
  const setScanProgress = useSessionStore((s) => s.setScanProgress);
  const addMessage = useSessionStore((s) => s.addMessage);
  const sessionId = useSessionStore((s) => s.sessionId);

  const selectedPartUid = useSceneStore((s) => s.selectedPartUid);
  const partRegistry = useSceneStore((s) => s.partRegistry);
  const selectPart = useSceneStore((s) => s.selectPart);

  const [input, setInput] = useState("");
  const [scanning, setScanning] = useState(false);
  const [scanStepIdx, setScanStepIdx] = useState(0);

  const listRef = useRef<HTMLDivElement>(null);
  const isConnected = connectionStatus === "connected";

  const selectedPart = selectedPartUid
    ? partRegistry.get(selectedPartUid)
    : null;

  useEffect(() => {
    if (assistantMode !== "chat") return;
    const el = listRef.current;
    if (!el) return;
    el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  }, [assistantMode, messages]);

  useEffect(() => {
    if (!scanning) return;
    if (scanStepIdx >= SCAN_STEPS.length) {
      setScanning(false);
      setScanProgress(null);
      setScanStepIdx(0);
      return;
    }
    setScanProgress(SCAN_STEPS[scanStepIdx]);
    const t = setTimeout(() => setScanStepIdx((i) => i + 1), 1200);
    return () => clearTimeout(t);
  }, [scanning, scanStepIdx, setScanProgress]);

  useEffect(() => {
    if (scanProgress && !scanning) {
      setScanning(false);
      setScanStepIdx(0);
    }
  }, [scanProgress, scanning]);

  const handleSend = useCallback(() => {
    const text = input.trim();
    if (!text || !isConnected) return;
    setInput("");

    addMessage({
      id: `m-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      role: "user",
      text,
      timestamp: Date.now(),
    });

    sendBridge("user_message", {
      text,
      session_id: sessionId,
      ...(selectedPartUid ? { selected_part_uid: selectedPartUid } : {}),
    }).catch((err) => console.warn("[chat] send failed:", err));
  }, [input, isConnected, sessionId, selectedPartUid, addMessage]);

  const handleScan = useCallback(() => {
    if (!isConnected || scanning) return;
    setScanning(true);
    setScanStepIdx(0);

    sendBridge("scan_request", {
      scan_type: "full",
      simulator: true,
      session_id: sessionId,
    }).catch((err) => console.warn("[chat] scan failed:", err));
  }, [isConnected, scanning, sessionId]);

  return (
    <div className="flex h-full flex-col border-l border-brand-border bg-brand-black">
      <div className="flex items-center justify-between border-b border-brand-border px-4 py-3">
        <div className="flex items-center gap-2.5">
          <StatusDot status={connectionStatus} />
          <span className="text-sm font-semibold tracking-tight text-brand-text">
            AutoDiag Assistant
          </span>
        </div>
        <button
          onClick={handleScan}
          disabled={!isConnected || scanning}
          className="flex items-center gap-1.5 rounded-lg border border-brand-border bg-brand-surface px-3 py-1.5 text-xs font-medium text-brand-text transition-colors hover:border-brand-accent/50 hover:bg-[#001a1a] hover:text-brand-accent disabled:cursor-not-allowed disabled:opacity-40"
        >
          {scanning ? (
            <>
              <span className="h-1.5 w-1.5 animate-ping rounded-full bg-brand-accent" />
              {scanProgress ?? "Scanning..."}
            </>
          ) : (
            <>
              <svg
                className="h-3.5 w-3.5"
                fill="none"
                viewBox="0 0 24 24"
                stroke="currentColor"
                strokeWidth={2}
              >
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  d="M9 3H5a2 2 0 00-2 2v4m6-6h10a2 2 0 012 2v4M9 3v18m0 0h10a2 2 0 002-2V9M9 21H5a2 2 0 01-2-2V9m0 0h18"
                />
              </svg>
              Scan Vehicle
            </>
          )}
        </button>
      </div>

      <div className="flex border-b border-brand-border px-3 pt-2">
        <button
          onClick={() => setAssistantMode("chat")}
          className={`flex-1 rounded-t-lg px-3 py-2 text-xs font-semibold transition-colors ${
            assistantMode === "chat"
              ? "bg-brand-surface text-brand-text"
              : "text-brand-muted hover:bg-brand-surface/60 hover:text-brand-text"
          }`}
        >
          Chat
        </button>
        <button
          onClick={() => setAssistantMode("diagnoses")}
          className={`flex flex-1 items-center justify-center gap-1.5 rounded-t-lg px-3 py-2 text-xs font-semibold transition-colors ${
            assistantMode === "diagnoses"
              ? "bg-brand-surface text-brand-text"
              : "text-brand-muted hover:bg-brand-surface/60 hover:text-brand-text"
          }`}
        >
          <span>Diagnoses</span>
          {diagnoses.length > 0 && (
            <span className="rounded-full bg-brand-accent/20 px-1.5 py-0.5 text-[10px] font-bold text-brand-accent">
              {diagnoses.length}
            </span>
          )}
        </button>
      </div>

      {assistantMode === "chat" ? (
        <>
          <div
            ref={listRef}
            className="flex flex-1 flex-col gap-0.5 overflow-y-auto py-2 scrollbar-thin scrollbar-track-transparent scrollbar-thumb-brand-border"
          >
            {messages.length === 0 && (
              <div className="flex flex-1 flex-col items-center justify-center gap-2 text-center text-brand-muted">
                <svg
                  className="h-8 w-8 opacity-40"
                  fill="none"
                  viewBox="0 0 24 24"
                  stroke="currentColor"
                  strokeWidth={1.5}
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    d="M8.625 12a.375.375 0 11-.75 0 .375.375 0 01.75 0zm0 0H8.25m4.125 0a.375.375 0 11-.75 0 .375.375 0 01.75 0zm0 0H12m4.125 0a.375.375 0 11-.75 0 .375.375 0 01.75 0zm0 0h-.375M21 12c0 4.556-4.03 8.25-9 8.25a9.764 9.764 0 01-2.555-.337A5.972 5.972 0 015.41 20.97a5.969 5.969 0 01-.474-.065 4.48 4.48 0 00.978-2.025c.09-.457-.133-.901-.467-1.226C3.93 16.178 3 14.189 3 12c0-4.556 4.03-8.25 9-8.25s9 3.694 9 8.25z"
                  />
                </svg>
                <p className="text-sm">
                  Scan the vehicle or ask a diagnostic question
                </p>
              </div>
            )}

            {messages.map((msg) => (
              <ChatMessage key={msg.id} message={msg} />
            ))}
          </div>

          <div className="border-t border-brand-border px-3 pb-3 pt-2">
            {selectedPart && (
              <div className="mb-2 flex items-center gap-1.5 rounded-lg border border-brand-accent/30 bg-[#001a1a] px-2.5 py-1.5">
                <svg
                  className="h-3 w-3 shrink-0 text-brand-accent"
                  fill="none"
                  viewBox="0 0 24 24"
                  stroke="currentColor"
                  strokeWidth={2}
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    d="M9.594 3.94c.09-.542.56-.94 1.11-.94h2.593c.55 0 1.02.398 1.11.94l.213 1.281c.063.374.313.686.645.87.074.04.147.083.22.127.325.196.72.257 1.075.124l1.217-.456a1.125 1.125 0 011.37.49l1.296 2.247a1.125 1.125 0 01-.26 1.431l-1.003.827c-.293.241-.438.613-.43.992a7.723 7.723 0 010 .255c-.008.378.137.75.43.991l1.004.827c.424.35.534.955.26 1.43l-1.298 2.247a1.125 1.125 0 01-1.369.491l-1.217-.456c-.355-.133-.75-.072-1.076.124a6.47 6.47 0 01-.22.128c-.331.183-.581.495-.644.869l-.213 1.281c-.09.543-.56.94-1.11.94h-2.594c-.55 0-1.019-.398-1.11-.94l-.213-1.28c-.062-.374-.312-.686-.644-.87a6.52 6.52 0 01-.22-.127c-.325-.196-.72-.257-1.076-.124l-1.217.456a1.125 1.125 0 01-1.369-.49l-1.297-2.247a1.125 1.125 0 01.26-1.431l1.004-.827c.292-.24.437-.613.43-.991a6.932 6.932 0 010-.255c.007-.38-.138-.751-.43-.992l-1.004-.827a1.125 1.125 0 01-.26-1.43l1.297-2.247a1.125 1.125 0 011.37-.491l1.216.456c.356.133.751.072 1.076-.124.072-.044.146-.086.22-.128.332-.183.582-.495.644-.869l.214-1.28z"
                  />
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    d="M15 12a3 3 0 11-6 0 3 3 0 016 0z"
                  />
                </svg>
                <span className="flex-1 text-[11px] text-brand-accent">
                  Asking about:{" "}
                  <span className="font-semibold">{selectedPart.displayName}</span>
                </span>
                <button
                  onClick={() => selectPart(null)}
                  className="text-brand-muted transition-colors hover:text-brand-accent"
                  aria-label="Clear selected part"
                >
                  <svg
                    className="h-3 w-3"
                    fill="none"
                    viewBox="0 0 24 24"
                    stroke="currentColor"
                    strokeWidth={2.5}
                  >
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      d="M6 18L18 6M6 6l12 12"
                    />
                  </svg>
                </button>
              </div>
            )}

            <div className="flex items-end gap-2">
              <AutoTextarea
                value={input}
                onChange={setInput}
                onSend={handleSend}
                disabled={!isConnected}
              />
              <button
                onClick={handleSend}
                disabled={!isConnected || !input.trim()}
                aria-label="Send message"
                className="mb-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-brand-accent font-semibold text-black transition-colors hover:bg-brand-accent/90 disabled:cursor-not-allowed disabled:opacity-40"
              >
                <svg
                  className="h-4 w-4 translate-x-0.5"
                  fill="none"
                  viewBox="0 0 24 24"
                  stroke="currentColor"
                  strokeWidth={2.5}
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    d="M6 12L3.269 3.126A59.768 59.768 0 0121.485 12 59.77 0 013.269 20.876L5.999 12zm0 0h7.5"
                  />
                </svg>
              </button>
            </div>
            <p className="mt-1.5 text-[10px] text-brand-muted">
              Enter to send · Shift+Enter for newline
            </p>
          </div>
        </>
      ) : (
        <div className="min-h-0 flex-1">
          <DiagnosisPanel />
        </div>
      )}
    </div>
  );
}
