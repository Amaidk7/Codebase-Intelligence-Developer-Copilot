import { useEffect, useState } from "react";

import { Api, describeError } from "../api";
import type { ChunkResult } from "../types";

interface Props {
  api: Api;
  chunkId: number;
  highlight: { start: number; end: number };
  onClose: () => void;
}

export default function CodeViewer({ api, chunkId, highlight, onClose }: Props) {
  const [chunk, setChunk] = useState<ChunkResult | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    setChunk(null);
    setError("");
    api
      .chunk(chunkId)
      .then((result) => {
        if (!cancelled) setChunk(result);
      })
      .catch((e) => {
        if (!cancelled) setError(describeError(e));
      });
    return () => {
      cancelled = true;
    };
  }, [api, chunkId]);

  return (
    <aside className="viewer">
      <div className="viewer-head">
        <strong>{chunk ? chunk.path : "Loading..."}</strong>
        <button type="button" onClick={onClose}>Close</button>
      </div>
      {error && <p className="error">{error}</p>}
      {chunk && (
        <>
          <p className="muted">
            {chunk.symbol ?? "(no symbol)"} · commit {chunk.commit_sha.slice(0, 8)} · highlighted L{highlight.start}-L{highlight.end}
          </p>
          <pre className="code">
            {chunk.text.split("\n").map((line, index) => {
              const number = chunk.start_line + index;
              const hot = number >= highlight.start && number <= highlight.end;
              return (
                <div key={number} className={hot ? "line hot" : "line"}>
                  <span className="lineno">{number}</span>
                  {line}
                </div>
              );
            })}
          </pre>
        </>
      )}
    </aside>
  );
}