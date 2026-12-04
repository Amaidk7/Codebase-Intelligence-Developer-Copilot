import { describe, expect, it } from "vitest";

import { splitAnswer } from "./citations";

const CITATIONS = [{ path: "a.py", start_line: 12, end_line: 20, chunk_id: 7 }];

describe("splitAnswer", () => {
  it("turns citations into clickable segments and keeps the text around them", () => {
    const segments = splitAnswer("See [a.py:L12-L20] for details.", CITATIONS);
    expect(segments).toEqual([
      { kind: "text", text: "See " },
      { kind: "cite", label: "[a.py:L12-L20]", path: "a.py", start: 12, end: 20, chunkId: 7 },
      { kind: "text", text: " for details." },
    ]);
  });

  it("marks a citation without a known chunk as not clickable", () => {
    const segments = splitAnswer("[b.py:L1-L2]", CITATIONS);
    expect(segments).toHaveLength(1);
    expect(segments[0]).toMatchObject({ kind: "cite", chunkId: null });
  });

  it("returns a single text segment when there are no citations", () => {
    expect(splitAnswer("plain answer", [])).toEqual([{ kind: "text", text: "plain answer" }]);
  });

  it("never treats markup in the answer as HTML", () => {
    const [segment] = splitAnswer("<img src=x onerror=alert(1)>", []);
    expect(segment).toEqual({ kind: "text", text: "<img src=x onerror=alert(1)>" });
  });
});