import type { Citation } from "./types";

export type Segment =
  | { kind: "text"; text: string }
  | { kind: "cite"; label: string; path: string; start: number; end: number; chunkId: number | null };

const CITATION = /\[([^\[\]\s:]+):L(\d+)-L(\d+)\]/g;

/** Answer text ko plain text aur clickable citation segments me todta hai (HTML kabhi inject nahi hota). */
export function splitAnswer(answer: string, citations: Citation[]): Segment[] {
  const segments: Segment[] = [];
  let last = 0;
  for (const match of answer.matchAll(CITATION)) {
    const index = match.index ?? 0;
    if (index > last) segments.push({ kind: "text", text: answer.slice(last, index) });
    const [label, path, start, end] = match;
    const found = citations.find(
      (c) => c.path === path && c.start_line === Number(start) && c.end_line === Number(end),
    );
    segments.push({
      kind: "cite",
      label,
      path,
      start: Number(start),
      end: Number(end),
      chunkId: found?.chunk_id ?? null,
    });
    last = index + label.length;
  }
  if (last < answer.length) segments.push({ kind: "text", text: answer.slice(last) });
  return segments;
}