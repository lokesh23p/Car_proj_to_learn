"use client";

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";
import { useSessionStore, type UxPhase } from "@/store/sessionStore";
import { useSceneStore } from "@/store/sceneStore";
import { sendBridge } from "@/hooks/useBridge";
import { ChatMessage } from "./ChatMessage";
import { DiagnosisPanel } from "./DiagnosisPanel";
import { surfaceTokens } from "@/styles/tokens";
import {
  applyContextPrefix,
  firstLinePreview,
  latestUnseenAssistantMessage,
} from "./assistantDrawer";

const SCAN_STEPS = [
  "Connecting...",
  "Reading VIN...",
  "Scanning ECUs...",
  "Reading DTCs...",
  "Analyzing...",
];

function StatusDot({ status }: { status: string }) {
  const cls =
    status === "connected"
      ? "bg-brand-lime shadow-[0_0_6px_1px_rgba(0,229,255,0.35)]"
      : status === "connecting"
        ? "bg-brand-warning animate-pulse"
        : status === "error"
          ? "bg-brand-critical"
          : "bg-brand-muted";
  return <span className={`inline-block h-2 w-2 rounded-full ${cls}`} />;
}

function SendIcon({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2.5}>
      <path strokeLinecap="round" strokeLinejoin="round" d="M6 12 3.269 3.126A59.768 59.768 0 0 1 21.485 12 59.77 59.77 0 0 1 3.269 20.876L5.999 12zm0 0h7.5" />
    </svg>
  );
}

function ChevronUpIcon({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2.5}>
      <path strokeLinecap="round" strokeLinejoin="round" d="m18 15-6-6-6 6" />
    </svg>
  );
}

function CloseIcon({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2.5}>
      <path strokeLinecap="round" strokeLinejoin="round" d="M6 18 18 6M6 6l12 12" />
    </svg>
  );
}

function ChatBubbleIcon({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg className={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
      <path strokeLinecap="round" strokeLinejoin="round" d="M8.625 12a.375.375 0 1 1-.75 0 .375.375 0 0 1 .75 0zm3.75 0a.375.375 0 1 1-.75 0 .375.375 0 0 1 .75 0zm3.75 0a.375.375 0 1 1-.75 0 .375.375 0 0 1 .75 0z" />
      <path strokeLinecap="round" strokeLinejoin="round" d="M21 12c0 4.556-4.03 8.25-9 8.25a9.764 9.764 0 0 1-2.555-.337 5.972 5.972 0 0 1-4.035 1.057 4.48 4.48 0 0 0 .978-2.025c.09-.457-.133-.901-.467-1.226C3.93 16.178 3 14.189 3 12c0-4.556 4.03-8.25 9-8.25S21 7.444 21 12z" />
    </svg>
  );
}

function lastAssistantMessageId(messages: ReturnType<typeof useSessionStore.getState>["messages"]): string | null {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    if (messages[i].role === "assistant") return messages[i].id;
  }
  return null;
}

function TypingIndicator() {
  return (
    <div className="flex gap-2.5 px-3 py-1">
      <div className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-brand-accent text-[10px] font-bold text-black">
        AI
      </div>
      <div className="flex items-center gap-1 rounded-2xl rounded-bl-sm border border-brand-border bg-brand-surface/50 px-3.5 py-2.5">
        <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-brand-muted [animation-delay:-0.3s]" />
        <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-brand-muted [animation-delay:-0.15s]" />
        <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-brand-muted" />
      </div>
    </div>
  );
}

function AssistantInputStrip({
  input,
  onInputChange,
  onSend,
  onExpand,
  onFocus,
  isConnected,
  preview,
  showNotification,
}: {
  input: string;
  onInputChange: (value: string) => void;
  onSend: () => void;
  onExpand: () => void;
  onFocus: () => void;
  isConnected: boolean;
  preview: string | null;
  showNotification: boolean;
}) {
  const placeholder = preview || (isConnected ? "Ask about this vehicle..." : "Connecting to backend...");

  const handleKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter") {
      e.preventDefault();
      onSend();
    }
  };

  return (
    <div
      className="sticky bottom-0 z-20 flex h-[52px] shrink-0 items-center gap-2 border-t px-3"
      style={{
        backgroundColor: surfaceTokens.raised,
        borderColor: surfaceTokens.elevated,
      }}
    >
      <button
        type="button"
        onClick={onExpand}
        className="relative flex h-9 w-9 shrink-0 items-center justify-center rounded-sm text-brand-muted transition-colors hover:bg-brand-surface hover:text-brand-text"
        aria-label="Open assistant history"
        title="Open assistant history"
      >
        <ChatBubbleIcon />
        {showNotification && (
            <span className="absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-brand-accent shadow-[0_0_8px_rgba(0,229,255,0.55)]" />
        )}
      </button>

      <input
        type="text"
        value={input}
        onChange={(e) => onInputChange(e.target.value)}
        onFocus={onFocus}
        onKeyDown={handleKey}
        disabled={!isConnected}
        placeholder={placeholder}
        className="min-w-0 flex-1 rounded-sm border border-brand-border bg-brand-surface/70 px-3 py-2 text-sm text-brand-text placeholder-brand-muted outline-none transition-colors focus:border-brand-accent/60 focus:ring-1 focus:ring-brand-accent/20 disabled:cursor-not-allowed disabled:opacity-50"
      />

      <button
        type="button"
        onClick={onSend}
        disabled={!isConnected || !input.trim()}
        aria-label="Send message"
        title="Send message"
        className="flex h-9 w-9 shrink-0 items-center justify-center rounded-sm bg-brand-accent text-black transition-colors hover:bg-brand-accent/90 disabled:cursor-not-allowed disabled:opacity-40"
      >
        <SendIcon className="h-4 w-4 translate-x-0.5" />
      </button>

      <button
        type="button"
        onClick={onExpand}
        className="flex h-9 w-9 shrink-0 items-center justify-center rounded-sm text-brand-muted transition-colors hover:bg-brand-surface hover:text-brand-text"
        aria-label="Expand assistant"
        title="Expand assistant"
      >
        <ChevronUpIcon />
      </button>
    </div>
  );
}

export function ChatPanel() {
  const messages = useSessionStore((s) => s.messages);
  const diagnoses = useSessionStore((s) => s.diagnoses);
  const setDiagnoses = useSessionStore((s) => s.setDiagnoses);
  const resetAnalysisUx = useSessionStore((s) => s.resetAnalysisUx);
  const uxPhase = useSessionStore((s) => s.uxPhase);
  const aiAnalysisSessionActive = useSessionStore((s) => s.aiAnalysisSessionActive);
  const connectionStatus = useSessionStore((s) => s.connectionStatus);
  const scanProgress = useSessionStore((s) => s.scanProgress);
  const setScanProgress = useSessionStore((s) => s.setScanProgress);
  const addMessage = useSessionStore((s) => s.addMessage);
  const sessionId = useSessionStore((s) => s.sessionId);

  const reasoningRightRail = uxPhase === "ai_analysis" && aiAnalysisSessionActive;

  const selectedPartUid = useSceneStore((s) => s.selectedPartUid);
  const partRegistry = useSceneStore((s) => s.partRegistry);

  const [input, setInput] = useState("");
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [scanStepIdx, setScanStepIdx] = useState(0);
  const [seenAssistantId, setSeenAssistantId] = useState(() => lastAssistantMessageId(messages));
  const [isAwaitingReply, setIsAwaitingReply] = useState(false);
  const listRef = useRef<HTMLDivElement>(null);
  const previousSelectedPartUid = useRef<string | null>(null);
  const prevUxPhaseRef = useRef<UxPhase | null>(null);
  const lastMessageCountRef = useRef(messages.length);

  const isConnected = connectionStatus === "connected";
  const selectedPart = selectedPartUid ? partRegistry.get(selectedPartUid) : null;
  const unseenAssistant = useMemo(
    () => latestUnseenAssistantMessage(messages, seenAssistantId),
    [messages, seenAssistantId],
  );
  const preview = unseenAssistant ? firstLinePreview(unseenAssistant.text) : null;

  const openDrawer = useCallback(() => {
    setDrawerOpen(true);
    const latestId = lastAssistantMessageId(useSessionStore.getState().messages);
    if (latestId) setSeenAssistantId(latestId);
  }, []);

  const closeDrawer = useCallback(() => {
    setDrawerOpen(false);
    const latestId = lastAssistantMessageId(useSessionStore.getState().messages);
    if (latestId) setSeenAssistantId(latestId);
  }, []);

  const injectContext = useCallback((label: string) => {
    setInput((current) => applyContextPrefix(current, label));
  }, []);

  useEffect(() => {
    if (!drawerOpen) return;
    const el = listRef.current;
    if (!el) return;
    el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  }, [drawerOpen, messages, isAwaitingReply]);

  useEffect(() => {
    if (!drawerOpen) return;
    if (!selectedPartUid || selectedPartUid === previousSelectedPartUid.current) return;
    previousSelectedPartUid.current = selectedPartUid;
    const part = partRegistry.get(selectedPartUid);
    injectContext(part?.displayName ?? selectedPartUid.split(".").pop() ?? selectedPartUid);
  }, [drawerOpen, injectContext, partRegistry, selectedPartUid]);

  useEffect(() => {
    if (!drawerOpen) return;
    const latestId = lastAssistantMessageId(messages);
    if (latestId) setSeenAssistantId(latestId);
  }, [drawerOpen, messages]);

  useEffect(() => {
    const prev = prevUxPhaseRef.current;
    if (prev !== "ai_analysis" && uxPhase === "ai_analysis") openDrawer();
    prevUxPhaseRef.current = uxPhase;
  }, [openDrawer, uxPhase]);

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

  useEffect(() => {
    if (messages.length > lastMessageCountRef.current) {
      const last = messages[messages.length - 1];
      if (last?.role === "assistant") setIsAwaitingReply(false);
    }
    lastMessageCountRef.current = messages.length;
  }, [messages]);

  useEffect(() => {
    if (connectionStatus !== "connected") setIsAwaitingReply(false);
  }, [connectionStatus]);

  const handleSend = useCallback(() => {
    const text = input.trim();
    if (!text || !isConnected) return;
    setInput("");
    openDrawer();

    addMessage({
      id: `m-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      role: "user",
      text,
      timestamp: Date.now(),
    });
    setIsAwaitingReply(true);

    sendBridge("user_message", {
      text,
      session_id: sessionId,
      ...(selectedPartUid ? { selected_part_uid: selectedPartUid } : {}),
    }).catch((err) => console.warn("[chat] send failed:", err));
  }, [addMessage, input, isConnected, openDrawer, selectedPartUid, sessionId]);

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
    <div
      className="enterprise-card relative flex h-full min-h-0 flex-col overflow-hidden border-l"
      style={{
        backgroundColor: surfaceTokens.raised,
        borderColor: surfaceTokens.elevated,
      }}
    >
      <div className="flex h-14 shrink-0 items-center justify-between border-b border-brand-border px-4">
        <div className="flex min-w-0 items-center gap-2.5">
          <StatusDot status={connectionStatus} />
          <span className="panel-heading text-sm">Diagnoses</span>
          <span className="rounded-full bg-brand-accent/20 px-1.5 py-0.5 text-[10px] font-bold text-brand-accent">
            {diagnoses.length}
          </span>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {diagnoses.length > 0 && (
            <button
              type="button"
              onClick={() => {
                setDiagnoses([]);
                resetAnalysisUx();
              }}
              className="btn-enterprise px-2 py-1 text-xs"
            >
              Clear
            </button>
          )}
          <button
            type="button"
            onClick={handleScan}
            disabled={!isConnected || scanning}
            className="btn-enterprise flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-brand-text"
          >
            {scanning ? (
              <>
                <span className="h-1.5 w-1.5 animate-ping rounded-full bg-brand-accent" />
                {scanProgress ?? "Scanning..."}
              </>
            ) : (
              "Scan Vehicle"
            )}
          </button>
        </div>
      </div>

      <div
        className={`min-h-0 flex-1 overflow-hidden transition-[filter] duration-300 ${
          drawerOpen && !reasoningRightRail ? "blur-[1.5px]" : ""
        }`}
      >
        <DiagnosisPanel
          showHeader={false}
          onDiagnosisContext={drawerOpen ? (diagnosis) => injectContext(diagnosis.summary) : undefined}
          onRequestAssistantOpen={openDrawer}
        />
      </div>

      {!drawerOpen && (
        <AssistantInputStrip
          input={input}
          onInputChange={setInput}
          onSend={handleSend}
          onExpand={openDrawer}
          onFocus={openDrawer}
          isConnected={isConnected}
          preview={preview}
          showNotification={Boolean(unseenAssistant)}
        />
      )}

      <div
        className={
          reasoningRightRail
            ? `fixed top-12 bottom-11 right-0 z-[44] enterprise-card flex min-h-0 w-[min(440px,42vw)] flex-col border-l shadow-2xl backdrop-blur-xl transition-transform duration-300 ease-out ${
                drawerOpen ? "translate-x-0" : "translate-x-full pointer-events-none"
              }`
            : `absolute bottom-0 left-0 right-0 z-30 enterprise-card flex min-h-[300px] flex-col border-t shadow-2xl transition-transform duration-300 ease-out ${
                drawerOpen ? "visible translate-y-0" : "invisible translate-y-full pointer-events-none"
              }`
        }
        style={{
          borderColor: surfaceTokens.elevated,
          ...(reasoningRightRail
            ? {
                height: "calc(100vh - 3rem - 2.75rem)",
                backgroundColor: `${surfaceTokens.overlay}F2`,
              }
            : {
                height: "60%",
                backgroundColor: `${surfaceTokens.overlay}E6`,
                backdropFilter: "blur(18px)",
              }),
        }}
        aria-hidden={!drawerOpen}
      >
        <div className="flex h-11 shrink-0 items-center justify-between border-b border-brand-border px-3">
          <div className="flex min-w-0 items-center gap-2">
            <ChatBubbleIcon className="h-4 w-4 text-brand-accent" />
            <span className="truncate text-xs font-semibold uppercase tracking-wide text-brand-muted">
              {reasoningRightRail ? "Agent reasoning" : "AutoDiag Assistant"}
            </span>
          </div>
          <button
            type="button"
            onClick={closeDrawer}
            className="flex h-8 w-8 items-center justify-center rounded-sm text-brand-muted transition-colors hover:bg-brand-surface hover:text-brand-text"
            aria-label="Collapse assistant"
            title="Collapse assistant"
          >
            <CloseIcon />
          </button>
        </div>

        <div
          ref={listRef}
          className="min-h-0 flex-1 overflow-y-auto py-2 scrollbar-thin scrollbar-track-transparent scrollbar-thumb-brand-border"
        >
          {messages.length === 0 ? (
            <div className="flex h-full flex-col items-center justify-center gap-2 px-5 text-center text-brand-muted">
              <ChatBubbleIcon className="h-8 w-8 opacity-40" />
              <p className="text-sm">Scan the vehicle or ask a diagnostic question</p>
            </div>
          ) : (
            <>
              {messages.map((msg) => <ChatMessage key={msg.id} message={msg} />)}
              {isAwaitingReply && <TypingIndicator />}
            </>
          )}
        </div>

        {selectedPart && (
          <div className="mx-3 mb-2 flex items-center gap-1.5 rounded-sm border border-brand-accent/30 bg-[#001a1a] px-2.5 py-1.5">
            <span className="text-[11px] text-brand-accent">
              Context: <span className="font-semibold">{selectedPart.displayName}</span>
            </span>
          </div>
        )}

        <AssistantInputStrip
          input={input}
          onInputChange={setInput}
          onSend={handleSend}
          onExpand={openDrawer}
          onFocus={openDrawer}
          isConnected={isConnected}
          preview={null}
          showNotification={false}
        />
      </div>
    </div>
  );
}
