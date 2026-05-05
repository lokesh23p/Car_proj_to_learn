import { statusTokens } from "../../styles/tokens.ts";

export type DiagnosisSeverity = "critical" | "high" | "medium" | "low";

export interface DiagnosisSeverityDisplay {
  label: "Critical" | "Warning" | "Info";
  color: string;
}

export type DiagnosisEvidenceView =
  | {
      type: "dtc";
      text: string;
      code: string;
      severity: DiagnosisSeverity | null;
    }
  | {
      type: "sensor" | "text";
      text: string;
    };

export function diagnosisSeverityDisplay(severity: DiagnosisSeverity): DiagnosisSeverityDisplay {
  if (severity === "critical") {
    return { label: "Critical", color: statusTokens.critical };
  }
  if (severity === "low") {
    return { label: "Info", color: statusTokens.info };
  }
  return { label: "Warning", color: statusTokens.warning };
}

export function diagnosisEvidenceView(evidence: string): DiagnosisEvidenceView {
  const text = evidence.trim();
  const dtcMatch = text.match(/\b([PCBU][0-9A-F]{4})\b/i);
  if (dtcMatch) {
    const severityMatch = text.match(/\[(critical|high|medium|low)\]/i);
    return {
      type: "dtc",
      text,
      code: dtcMatch[1].toUpperCase(),
      severity: severityMatch ? (severityMatch[1].toLowerCase() as DiagnosisSeverity) : null,
    };
  }

  if (/^[\w.\-/ ]+\s*=\s*[-+]?\d+(?:\.\d+)?\s*[A-Za-z%/]+/.test(text)) {
    return { type: "sensor", text };
  }

  return { type: "text", text };
}

export function visibleDiagnosisEvidence(
  evidence: string[],
  expanded: boolean,
  limit = 3,
): { items: string[]; hiddenCount: number } {
  if (expanded || evidence.length <= limit) {
    return { items: evidence, hiddenCount: 0 };
  }
  return {
    items: evidence.slice(0, limit),
    hiddenCount: evidence.length - limit,
  };
}
