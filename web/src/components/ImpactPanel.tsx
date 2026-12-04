import { useState } from "react";

import { Api, describeError } from "../api";
import type { ImpactResult } from "../types";
import { Limitations, Section } from "./ImpactSection";

interface Props {
  api: Api;
  repoId: number;
  sha: string;
}

export default function ImpactPanel({ api, repoId, sha }: Props) {
  const [symbol, setSymbol] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<ImpactResult | null>(null);

  async function run() {
    setBusy(true);
    setError("");
    try {
      setResult(await api.impact(repoId, sha, symbol.trim()));
    } catch (e) {
      setError(describeError(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section>
      <div className="row">
        <input
          value={symbol}
          placeholder="Function, method or class name, e.g. resolve_redirects"
          onChange={(e) => setSymbol(e.target.value)}
        />
        <button type="button" disabled={busy || symbol.trim() === ""} onClick={run}>
          {busy ? "Working..." : "Analyze impact"}
        </button>
      </div>
      {error && <p className="error">{error}</p>}
      {result && !result.found && <p className="muted">No symbol named "{result.query}" in this commit.</p>}
      {result && result.found && (
        <div className="card">
          {result.symbols?.map((s) => (
            <p key={s.qualified_name}>
              <code>{s.qualified_name}</code> <span className="muted">{s.path}:L{s.start_line}-L{s.end_line}</span>
            </p>
          ))}
          <Section title="Direct callers" items={result.direct_callers} />
          <Section title="Inferred callers (matched by name only)" items={result.inferred_callers} />
          <Section title="Tests" items={result.tests} />
          <Section title="Imported by" items={result.imported_by} />
          <Section title="Callees" items={result.callees} />
        </div>
      )}
      {result && <Limitations items={result.limitations} />}
    </section>
  );
}