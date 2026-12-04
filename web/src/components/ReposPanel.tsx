import { useState } from "react";

import { Api, describeError } from "../api";
import type { CommitInfo, Repo } from "../types";

interface Props {
  api: Api;
  repos: Repo[];
  selectedId: number | null;
  commits: CommitInfo[];
  sha: string;
  onSelectRepo: (id: number) => void;
  onSelectSha: (sha: string) => void;
  onChanged: () => void;
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export default function ReposPanel(props: Props) {
  const { api, repos, selectedId, commits, sha, onSelectRepo, onSelectSha, onChanged } = props;
  const [url, setUrl] = useState("https://github.com/");
  const [branch, setBranch] = useState("main");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);

  async function addRepo() {
    setBusy(true);
    setStatus("Registering...");
    try {
      const created = await api.createRepo(url.trim(), branch.trim() || "main");
      onSelectRepo(created.repository_id);
      for (;;) {
        const job = await api.job(created.job_id);
        setStatus(`${job.status}: ${job.stage} (${job.progress}%)`);
        if (job.status === "succeeded") break;
        if (job.status === "failed") {
          setStatus(`Indexing failed: ${job.errors.join("; ") || "unknown error"}`);
          break;
        }
        await sleep(3000);
      }
    } catch (e) {
      setStatus(describeError(e));
    } finally {
      setBusy(false);
      onChanged();
    }
  }

  return (
    <section className="card">
      <div className="row">
        <label>
          Repository
          <select value={selectedId ?? ""} onChange={(e) => onSelectRepo(Number(e.target.value))}>
            <option value="" disabled>Select...</option>
            {repos.map((repo) => (
              <option key={repo.id} value={repo.id}>
                #{repo.id} {repo.remote_url.replace("https://github.com/", "")} ({repo.default_branch})
              </option>
            ))}
          </select>
        </label>
        <label>
          Indexed commit
          <select value={sha} onChange={(e) => onSelectSha(e.target.value)}>
            {commits.filter((c) => c.status === "ready").map((c) => (
              <option key={c.commit_sha} value={c.commit_sha}>{c.commit_sha.slice(0, 12)}</option>
            ))}
          </select>
        </label>
      </div>
      <details>
        <summary>Add a repository (public https URL)</summary>
        <div className="row">
          <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://github.com/owner/repo" />
          <input value={branch} onChange={(e) => setBranch(e.target.value)} placeholder="branch" style={{ maxWidth: 140 }} />
          <button type="button" disabled={busy} onClick={addRepo}>Index</button>
        </div>
        {status && <p className="muted">{status}</p>}
      </details>
    </section>
  );
}