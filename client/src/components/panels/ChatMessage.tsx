"use client";

import { useEffect, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { ChatMessage as ChatMessageType } from "@/store/sessionStore";
import { sendBridge } from "@/hooks/useBridge";
import { useSessionStore } from "@/store/sessionStore";
import { CorrectionModal } from "./CorrectionModal";

interface Props {
  message: ChatMessageType;
}

/** Confidence badge — only shown on assistant messages with a confidence value */
function ConfidenceBadge({ value }: { value: number }) {
  const pct = Math.round(value * 100);
  const color =
    value >= 0.85
      ? "bg-green-900/60 text-green-300 border-green-700/40"
      : value >= 0.65
        ? "bg-yellow-900/60 text-yellow-300 border-yellow-700/40"
        : "bg-red-900/60 text-red-300 border-red-700/40";
  return (
    <span
      className={`inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-medium ${color}`}
    >
      {pct}% confident
    </span>
  );
}

/** Inline citation chip with hover tooltip */
function CitationChip({ index, source }: { index: number; source: string }) {
  const [hovered, setHovered] = useState(false);
  return (
    <span className="relative inline-block">
      <button
        onMouseEnter={() => setHovered(true)}
        onMouseLeave={() => setHovered(false)}
        className="ml-0.5 inline-flex h-4 w-4 items-center justify-center rounded-full bg-blue-700/50 text-[9px] font-bold text-blue-200 hover:bg-blue-600/60"
      >
        {index + 1}
      </button>
      {hovered && (
        <span className="absolute bottom-5 left-1/2 z-50 w-56 -translate-x-1/2 rounded border border-neutral-700 bg-neutral-900 px-2 py-1.5 text-[11px] text-neutral-300 shadow-lg">
          {source}
        </span>
      )}
    </span>
  );
}

/** Thumbs up / down feedback buttons for assistant messages */
function FeedbackButtons({ messageId, diagnosisId }: { messageId: string; diagnosisId?: string }) {
  const [voted, setVoted] = useState<"up" | "down" | null>(null);
  const [showModal, setShowModal] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [weightUpdate, setWeightUpdate] = useState<string | null>(null);

  const sessionId = useSessionStore((s) => s.sessionId);
  const diagnosis = useSessionStore((s) =>
    diagnosisId ? s.diagnoses.find((d) => d.id === diagnosisId) : undefined,
  );

  // Clear weight update message after 6 seconds
  useEffect(() => {
    if (!weightUpdate) return;
    const t = setTimeout(() => setWeightUpdate(null), 6000);
    return () => clearTimeout(t);
  }, [weightUpdate]);

  const voteUp = async () => {
    if (voted || submitting) return;
    setSubmitting(true);
    try {
      const resp = await sendBridge("feedback", {
        diagnosis_id: diagnosisId ?? messageId,
        rating: 5,
        session_id: sessionId,
      });
      const wu = (resp.result as Record<string, unknown> | undefined)
        ?.weight_update as Record<string, unknown> | undefined;
      if (wu?.old_weight != null && wu?.new_weight != null) {
        const partLabel = String(wu.part_uid ?? "").split(".").pop() ?? String(wu.part_uid ?? "");
        setWeightUpdate(
          `Confidence ${wu.dtc_code} → ${partLabel}: ${Number(wu.old_weight).toFixed(2)} → ${Number(wu.new_weight).toFixed(2)}`,
        );
      }
    } catch {
      // fire-and-forget on network error
    }
    setSubmitting(false);
    setVoted("up");
  };

  const voteDown = () => {
    if (voted || submitting) return;
    // If we have a linked diagnosis with alternatives, open the correction modal.
    // Otherwise fall back to a plain negative vote.
    if (diagnosisId && diagnosis) {
      setShowModal(true);
    } else {
      setVoted("down");
      sendBridge("feedback", {
        diagnosis_id: diagnosisId ?? messageId,
        rating: 1,
        session_id: sessionId,
      }).catch(() => {});
    }
  };

  return (
    <>
      <div className="mt-1.5 flex items-center gap-1.5">
        <button
          onClick={voteUp}
          disabled={voted !== null || submitting}
          title="Helpful"
          className={`rounded p-1 text-sm transition-colors ${
            voted === "up"
              ? "bg-green-800/50 text-green-300"
              : "text-neutral-500 hover:bg-neutral-800 hover:text-neutral-300 disabled:cursor-default disabled:opacity-40"
          }`}
        >
          &#128077;
        </button>
        <button
          onClick={voteDown}
          disabled={voted !== null || submitting}
          title="Not helpful"
          className={`rounded p-1 text-sm transition-colors ${
            voted === "down"
              ? "bg-red-900/50 text-red-300"
              : "text-neutral-500 hover:bg-neutral-800 hover:text-neutral-300 disabled:cursor-default disabled:opacity-40"
          }`}
        >
          &#128078;
        </button>

        {/* Status text */}
        {submitting && (
          <span className="animate-pulse text-[11px] text-blue-400">Learning…</span>
        )}
        {!submitting && voted === "up" && !weightUpdate && (
          <span className="text-[11px] text-neutral-500">Thanks for the feedback!</span>
        )}
        {!submitting && voted === "down" && (
          <span className="text-[11px] text-neutral-500">We&apos;ll improve this.</span>
        )}
        {weightUpdate && (
          <span className="text-[11px] text-green-400">{weightUpdate}</span>
        )}
      </div>

      {/* Correction modal — rendered outside the button row */}
      {showModal && diagnosis && (
        <CorrectionModal
          diagnosis={diagnosis}
          onClose={() => {
            setShowModal(false);
            setVoted("down");
          }}
          onSubmit={(resp) => {
            const wu = (resp as Record<string, unknown>).weight_update as
              | Record<string, unknown>
              | undefined;
            if (wu?.correct_weight != null) {
              const partLabel = String(wu.correct_part_uid ?? "")
                .split(".")
                .pop() ?? "";
              setWeightUpdate(
                `${wu.dtc_code} → ${partLabel} confidence: ${Number(wu.correct_weight).toFixed(2)}`,
              );
            }
          }}
        />
      )}
    </>
  );
}

export function ChatMessage({ message }: Props) {
  const [showTimestamp, setShowTimestamp] = useState(false);

  const ts = new Date(message.timestamp).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });

  // ── System message ─────────────────────────────────────────────────────────
  if (message.role === "system") {
    return (
      <div className="my-1 flex items-center gap-2 px-3">
        <div className="h-px flex-1 bg-neutral-800" />
        <span className="text-center text-[11px] italic text-neutral-500">
          {message.text}
        </span>
        <div className="h-px flex-1 bg-neutral-800" />
      </div>
    );
  }

  // ── User message ───────────────────────────────────────────────────────────
  if (message.role === "user") {
    return (
      <div
        className="flex justify-end px-3 py-1"
        onMouseEnter={() => setShowTimestamp(true)}
        onMouseLeave={() => setShowTimestamp(false)}
      >
        <div className="flex max-w-[80%] flex-col items-end gap-0.5">
          {showTimestamp && (
            <span className="text-[10px] text-neutral-600">{ts}</span>
          )}
          <div className="rounded-2xl rounded-br-sm bg-blue-700/30 px-3.5 py-2 text-sm text-neutral-100 ring-1 ring-blue-600/20">
            {message.text}
          </div>
        </div>
      </div>
    );
  }

  // ── Assistant message ──────────────────────────────────────────────────────
  return (
    <div
      className="flex gap-2.5 px-3 py-1"
      onMouseEnter={() => setShowTimestamp(true)}
      onMouseLeave={() => setShowTimestamp(false)}
    >
      {/* Avatar */}
      <div className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-blue-600 to-violet-600 text-[10px] font-bold text-white">
        AI
      </div>

      <div className="flex min-w-0 flex-1 flex-col gap-1">
        {/* Header row: timestamp + confidence */}
        <div className="flex items-center gap-2">
          {showTimestamp && (
            <span className="text-[10px] text-neutral-600">{ts}</span>
          )}
          {message.confidence !== undefined && (
            <ConfidenceBadge value={message.confidence} />
          )}
        </div>

        {/* Markdown body */}
        <div className="prose prose-sm prose-invert max-w-none text-sm text-neutral-200 [&_code]:rounded [&_code]:bg-neutral-800 [&_code]:px-1 [&_code]:py-0.5 [&_code]:text-[12px] [&_pre]:overflow-x-auto [&_pre]:rounded-md [&_pre]:bg-neutral-800 [&_pre]:p-3 [&_ul]:pl-4 [&_ol]:pl-4">
          <ReactMarkdown remarkPlugins={[remarkGfm]}>
            {message.text}
          </ReactMarkdown>
        </div>

        {/* Inline citations */}
        {message.citations && message.citations.length > 0 && (
          <div className="flex flex-wrap items-center gap-1 text-[11px] text-neutral-500">
            <span>Sources:</span>
            {message.citations.map((src, i) => (
              <CitationChip key={i} index={i} source={src} />
            ))}
          </div>
        )}

        {/* Feedback */}
        <FeedbackButtons
          messageId={message.id}
          diagnosisId={message.diagnosisId}
        />
      </div>
    </div>
  );
}
