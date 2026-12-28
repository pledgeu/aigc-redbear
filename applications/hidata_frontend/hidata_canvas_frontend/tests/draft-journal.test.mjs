import test from "node:test";
import assert from "node:assert/strict";
import {
  readCanvasDraft,
  readDraftJournal,
  acknowledgeDraftJournal,
} from "../src/features/canvas/model/draft-journal.ts";
function storage() {
  const values = new Map();
  return {
    get length() {
      return values.size;
    },
    key: (index) => [...values.keys()][index] ?? null,
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
    removeItem: (key) => values.delete(key),
  };
}
const draft = (title, userId = 1, savedAt = 1, cloudSynced = false) =>
  JSON.stringify({
    title,
    userId,
    savedAt,
    cloudSynced,
    nodes: [{ id: "n" }],
    workflowId: "c",
  });
test("a clean second tab cannot hide an offline first tab's independent draft", () => {
  const s = storage();
  s.setItem("c.pending.a", draft("offline", 1, 1));
  s.setItem("c", draft("clean", 1, 2, true));
  assert.equal(readCanvasDraft(s, "c", 1).title, "offline");
});
test("damaged primary recovers pending bytes without deleting either editor", () => {
  const s = storage();
  s.setItem("c", "broken");
  s.setItem("c.pending.a", draft("first", 1, 1));
  s.setItem("c.pending.b", draft("second", 1, 2));
  assert.equal(readCanvasDraft(s, "c", 1).title, "second");
  assert.equal(readDraftJournal(s, "c", 1).length, 2);
  assert.equal(s.getItem("c"), "broken");
});
test("acknowledgement removes only the exact unchanged editor copy", () => {
  const s = storage(),
    old = draft("old");
  s.setItem("c.pending.a", old);
  s.setItem("c.pending.b", draft("other"));
  s.setItem("c.pending.a", draft("edited", 1, 2));
  acknowledgeDraftJournal(s, [["c.pending.a", old]]);
  assert.ok(s.getItem("c.pending.a"));
  acknowledgeDraftJournal(s, [["c.pending.b", s.getItem("c.pending.b")]]);
  assert.equal(s.getItem("c.pending.b"), null);
});
test("cross-owner journal and primary never restore", () => {
  const s = storage();
  s.setItem("c", draft("other", 2));
  s.setItem("c.pending.other", draft("other", 2));
  assert.equal(readCanvasDraft(s, "c", 1), null);
});
test("mismatched canvas identity cannot restore even under an expected storage key", () => {
  const s = storage();
  s.setItem("c", draft("wrong"));
  s.setItem("c.pending.a", draft("wrong"));
  assert.equal(readCanvasDraft(s, "c", 1, "different-canvas"), null);
});
test("a consumed old editor snapshot is CAS-acked before subsequent clean reload", () => {
  const s = storage(),
    old = draft("restored", 1, 1);
  s.setItem("c.pending.old", old);
  assert.equal(readCanvasDraft(s, "c", 1, "c").title, "restored");
  s.setItem("c", draft("updated-and-saved", 1, 2, true));
  acknowledgeDraftJournal(s, [["c.pending.old", old]]);
  assert.equal(readCanvasDraft(s, "c", 1, "c").title, "updated-and-saved");
});

test("route-less refresh restores the owned saved workflow pointer while explicit routes stay isolated", () => {
  const s = storage();
  const nodes = [{id: 'director', data: {directorStudioSource: true, directorStudio: {version: 1}}}, {id: 'video'}];
  s.setItem('latest', JSON.stringify({userId: 1, workflowId: 'cloud-scene', nodes, cloudSynced: true}));
  assert.deepEqual(readCanvasDraft(s, 'latest', 1, '')?.nodes, nodes);
  assert.equal(readCanvasDraft(s, 'latest', 2, ''), null);
  assert.equal(readCanvasDraft(s, 'latest', 1, 'different-scene'), null);
});
