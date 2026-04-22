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
      ? "bg-green-400 shadow-[0_0_6px_2px_rgba(74,222,128,0.5)]"
      : status === "connecting"
        ? "bg-yellow-400 animate-pulse"
        : status === "error"
          ? "bg-red-400"
          : "bg-neutral-600";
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
      placeholder={disabled ? "Connecting to backend…" : "Ask about this vehicle…"}
      className="w-full resize-none rounded-xl border border-neutral-700 bg-neutral-800/60 px-3.5 py-2.5 text-sm text-neutral-100 placeholder-neutral-500 outline-none transition-colors focus:border-blue-600/60 focus:ring-1 focus:ring-blue-600/20 disabled:cursor-not-allowed disabled:opacity-50"
    />
  );
}

export function ChatPanel() {
  const messages = useSessionStore((s) => s.messages);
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

  // Resolve selected part display name
  const selectedPart = selectedPartUid
    ? partRegistry.get(selectedPartUid)
    : null;

  // Auto-scroll to bottom on new messages
  useEffect(() => {
    const el = listRef.current;
    if (!el) return;
    el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  }, [messages]);

  // Drive the scan step animation locally (backend sends scan_progress events
  // when real hardware is connected; in simulator mode we animate client-side)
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

  // Clear local animation when backend sends its own progress updates
  useEffect(() => {
    if (scanProgress && !scanning) {
      // Backend-driven progress; ensure local animation is stopped
      setScanning(false);
      setScanStepIdx(0);
    }
  }, [scanProgress, scanning]);

  const handleSend = useCallback(() => {
    const text = input.trim();
    if (!text || !isConnected) return;
    setInput("");

    // Append user message optimistically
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
    <div className="flex h-full flex-col border-l border-neutral-800 bg-neutral-950">
      {/* ── Header ─────────────────────────────────────────────────────────── */}
      <div className="flex items-center justify-between border-b border-neutral-800 px-4 py-3">
        <div className="flex items-center gap-2.5">
          <StatusDot status={connectionStatus} />
          <span className="text-sm font-semibold tracking-tight text-neutral-100">
            AutoDiag Assistant
          </span>
        </div>
        <button
          onClick={handleScan}
          disabled={!isConnected || scanning}
          className="flex items-center gap-1.5 rounded-lg border border-neutral-700 bg-neutral-800 px-3 py-1.5 text-xs font-medium text-neutral-200 transition-colors hover:border-blue-600/50 hover:bg-blue-900/30 hover:text-blue-300 disabled:cursor-not-allowed disabled:opacity-40"
        >
          {scanning ? (
            <>
              <span className="h-1.5 w-1.5 animate-ping rounded-full bg-blue-400" />
              {scanProgress ?? "Scanning…"}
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

      {/* ── Message list ────────────────────────────────────────────────────── */}
      <div
        ref={listRef}
        className="flex flex-1 flex-col gap-0.5 overflow-y-auto py-2 scrollbar-thin scrollbar-track-transparent scrollbar-thumb-neutral-800"
      >
        {messages.length === 0 && (
          <div className="flex flex-1 flex-col items-center justify-center gap-2 text-center text-neutral-600">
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

      {/* ── Input area ──────────────────────────────────────────────────────── */}
      <div className="border-t border-neutral-800 px-3 pb-3 pt-2">
        {/* Selected part context chip */}
        {selectedPart && (
          <div className="mb-2 flex items-center gap-1.5 rounded-lg border border-blue-700/30 bg-blue-950/30 px-2.5 py-1.5">
            <svg
              className="h-3 w-3 shrink-0 text-blue-400"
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
            <span className="flex-1 text-[11px] text-blue-300">
              Asking about:{" "}
              <span className="font-semibold">{selectedPart.displayName}</span>
            </span>
            <button
              onClick={() => selectPart(null)}
              className="text-blue-500 transition-colors hover:text-blue-300"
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
            className="mb-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-blue-600 text-white transition-colors hover:bg-blue-500 disabled:cursor-not-allowed disabled:opacity-40"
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
                d="M6 12L3.269 3.126A59.768 59.768 0 0121.485 12 59.77 59.77 0 013.269 20.876L5.999 12zm0 0h7.5"
              />
            </svg>
          </button>
        </div>
        <p className="mt-1.5 text-[10px] text-neutral-600">
          Enter to send · Shift+Enter for newline
        </p>
      </div>
    </div>
  );
}
