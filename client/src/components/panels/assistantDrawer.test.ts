import test from "node:test";
import assert from "node:assert/strict";

import {
  applyContextPrefix,
  firstLinePreview,
  latestUnseenAssistantMessage,
} from "./assistantDrawer.ts";
import type { ChatMessage } from "../../store/sessionStore.ts";

test("applyContextPrefix scopes an empty input to the selected context", () => {
  assert.equal(applyContextPrefix("", "Oil Pump"), "Re: Oil Pump — ");
});

test("applyContextPrefix replaces an existing context while preserving the user question", () => {
  assert.equal(
    applyContextPrefix("Re: Oil Pump — why is pressure low?", "Oil Pressure Diagnosis"),
    "Re: Oil Pressure Diagnosis — why is pressure low?",
  );
});

test("firstLinePreview trims assistant previews to the first line", () => {
  assert.equal(firstLinePreview("Check oil pressure first.\nThen inspect wiring."), "Check oil pressure first.");
});

test("latestUnseenAssistantMessage returns the newest unseen assistant message", () => {
  const messages: ChatMessage[] = [
    { id: "u1", role: "user", text: "scan", timestamp: 1 },
    { id: "a1", role: "assistant", text: "First", timestamp: 2 },
    { id: "s1", role: "system", text: "Done", timestamp: 3 },
    { id: "a2", role: "assistant", text: "Second", timestamp: 4 },
  ];

  assert.equal(latestUnseenAssistantMessage(messages, "a1")?.id, "a2");
  assert.equal(latestUnseenAssistantMessage(messages, "a2"), null);
});
