import { useState } from "react";

import { Api, describeError } from "../api";
import type { ChatResult } from "../types";
import AnswerText from "./AnswerText";
import CodeViewer from "./CodeViewer";

interface Props {
  api: Api;
  repoId: number;
  sha: string;
}

export default function ChatPanel({ api, repoId, sha }: Props) {
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<ChatResult | null>(null);
  const [viewer, setViewer] = useState<{ chunkId: number; start: number; end: number } | null>(null);

  async function ask() {
    if (question.trim().length < 3) return;
    setBusy(true);
    setError("");
    setViewer(null);
    try {
      setResult(await api.chat(repoId, sha, question.trim()));
    } catch (e) {
      setError(describeError(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="split">
      <section>
        <textarea
          rows={3}
          value={question}
          placeholder="Ask about this repository, e.g. Where is resolve_redirects defined?"
          onChange={(e) => setQuestion(e.target.value)}
        />
        <button type="button" disabled={busy || question.trim().length < 3} onClick={ask}>
          {busy ? "Thinking..." : "Ask"}
        </button>
        {error && <p className="error">{error}</p>}
        {result && (
          <div className="card">
            <div className="badges">
              <span className="badge">intent: {result.intent ?? "n/a"}</span>
              <span className={result.citations_valid ? "badge ok" : "badge warn"}>
                citations {result.citations_valid ? "verified" : "NOT verified"}
              </span>
              {result.abstained && <span className="badge warn">abstained</span>}
              <span className="badge">{result.latency_ms} ms</span>
              <span className="badge">commit {result.commit_sha.slice(0, 8)}</span>
            </div>
            <AnswerText
              answer={result.answer}
              citations={result.citations}
              onOpen={(chunkId, start, end) => setViewer({ chunkId, start, end })}
            />
            <p className="muted">
              Verified citations only mean the line range lies inside retrieved code. They do not prove the
              sentence next to them is correct.
            </p>
          </div>
        )}
      </section>
      {viewer && (
        <CodeViewer
          api={api}
          chunkId={viewer.chunkId}
          highlight={{ start: viewer.start, end: viewer.end }}
          onClose={() => setViewer(null)}
        />
      )}
    </div>
  );
}