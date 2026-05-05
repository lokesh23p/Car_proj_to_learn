import test from "node:test";
import assert from "node:assert/strict";

import { orderChangedPartUids } from "./explodedSequencing";

test("orders changed parts by the prerequisite chain order first", () => {
  const ordered = orderChangedPartUids(
    ["target", "cover", "unrelated", "pulley"],
    ["cover", "pulley", "target"],
  );

  assert.deepEqual(ordered, ["cover", "pulley", "target", "unrelated"]);
});

test("preserves changed order when no chain order is available", () => {
  const ordered = orderChangedPartUids(["a", "b", "c"], []);

  assert.deepEqual(ordered, ["a", "b", "c"]);
});
