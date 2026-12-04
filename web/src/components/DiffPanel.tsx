import { useState } from "react";

import { Api, describeError } from "../api";
import type { DiffImpactResult } from "../types";
import { Limitations, Section } from "./ImpactSection";

interface Props {
  api: Api;
  repoId: number;
  sha: string;
}

export default function DiffPanel({ api, repoId, sha }: Props) {
  const [diff, setDiff] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<DiffImpactResult | null>(null);

  async function run() {
    setBusy(true);
    setError("");
    try {
      setResult(await api.impactDiff(repoId, sha, diff));
    } catch (e) {
      setError(describeError(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section>
      <p className="muted">
        Paste a unified diff made <strong>against the indexed commit</strong> (<code>git diff</code> in a clone checked
        out at {sha.slice(0, 8)}).
      </p>
      <textarea rows={8} value={diff} placeholder="diff --git a/..." onChange={(e) => setDiff(e.target.value)} />
      <button type="button" disabled={busy || diff.trim() === ""} onClick={run}>
        {busy ? "Working..." : "Analyze diff"}
      </button>
      {error && <p className="error">{error}</p>}
      {result && !result.found && <p className="muted">No indexed symbols were changed by this diff.</p>}
      {result && result.risk_areas_changed_with_users_but_no_known_tests.length > 0 && (
        <div className="note warn-note">
          <strong>Changed symbols that have callers but no known tests</strong>
          <ul>
            {result.risk_areas_changed_with_users_but_no_known_tests.map((name) => <li key={name}><code>{name}</code></li>)}
          </ul>
        </div>
      )}
      {result?.impact.map((entry) => (
        <div className="card" key={entry.symbol}>
          <p>
            <code>{entry.symbol}</code> <span className="muted">{entry.path}:{entry.lines}</span>
          </p>
          <Section title="Direct callers" items={entry.direct_callers} />
          <Section title="Inferred callers" items={entry.inferred_callers} />
          <Section title="Tests" items={entry.tests} />
          <Section title="Imported by" items={entry.imported_by} />
        </div>
      ))}
      {result && result.suggested_tests.length > 0 && <Section title="Suggested tests" items={result.suggested_tests} />}
      {result && result.new_files.length > 0 && <p className="muted">New files (nothing indexed to compare): {result.new_files.join(", ")}</p>}
      {result && result.unindexed_files.length > 0 && <p className="muted">Not indexed: {result.unindexed_files.join(", ")}</p>}
      {result?.truncated && <p className="muted">Only the first 25 changed symbols were analyzed.</p>}
      {result && <Limitations items={result.limitations} />}
    </section>
  );
}