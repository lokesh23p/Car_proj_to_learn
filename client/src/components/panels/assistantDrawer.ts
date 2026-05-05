import type { ChatMessage } from "@/store/sessionStore";

export function contextPrefix(label: string): string {
  return `Re: ${label.trim()} — `;
}

export function applyContextPrefix(input: string, label: string): string {
  const nextPrefix = contextPrefix(label);
  const previousPrefix = input.match(/^Re: .+? — /)?.[0] ?? "";
  if (previousPrefix) {
    return `${nextPrefix}${input.slice(previousPrefix.length)}`;
  }
  return `${nextPrefix}${input}`;
}

export function firstLinePreview(text: string): string {
  return text.split(/\r?\n/, 1)[0]?.trim() ?? "";
}

export function latestUnseenAssistantMessage(
  messages: ChatMessage[],
  seenMessageId: string | null,
): ChatMessage | null {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const message = messages[i];
    if (message.role !== "assistant") continue;
    if (message.id === seenMessageId) return null;
    return message;
  }
  return null;
}
