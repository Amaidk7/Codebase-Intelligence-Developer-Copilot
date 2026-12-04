import { useCallback, useEffect, useMemo, useState } from "react";

import { API_BASE, Api, describeError } from "./api";
import ChatPanel from "./components/ChatPanel";
import DiffPanel from "./components/DiffPanel";
import ImpactPanel from "./components/ImpactPanel";
import ReposPanel from "./components/ReposPanel";
import type { CommitInfo, Repo } from "./types";

type Tab = "chat" | "impact" | "diff";
const KEY_NAME = "copilot_api_key";

export default function App() {
  const [apiKey, setApiKey] = useState(() => sessionStorage.getItem(KEY_NAME) ?? "");
  const [draftKey, setDraftKey] = useState("");
  const [repos, setRepos] = useState<Repo[]>([]);
  const [repoId, setRepoId] = useState<number | null>(null);
  const [commits, setCommits] = useState<CommitInfo[]>([]);
  const [sha, setSha] = useState("");
  const [tab, setTab] = useState<Tab>("chat");
  const [error, setError] = useState("");

  const api = useMemo(() => new Api(API_BASE, apiKey), [apiKey]);

  const loadRepos = useCallback(async () => {
    if (!apiKey) return;
    try {
      const list = await api.listRepos();
      setRepos(list);
      setError("");
      setRepoId((current) => current ?? (list.length > 0 ? list[0].id : null));
    } catch (e) {
      setError(describeError(e));
    }
  }, [api, apiKey]);

  const loadCommits = useCallback(async () => {
    if (repoId === null) return;
    try {
      const list = await api.commits(repoId);
      setCommits(list);
      const ready = list.filter((c) => c.status === "ready");
      setSha((current) => (ready.some((c) => c.commit_sha === current) ? current : ready[0]?.commit_sha ?? ""));
    } catch (e) {
      setError(describeError(e));
    }
  }, [api, repoId]);

  useEffect(() => {
    void loadRepos();
  }, [loadRepos]);

  useEffect(() => {
    void loadCommits();
  }, [loadCommits]);

  function saveKey() {
    sessionStorage.setItem(KEY_NAME, draftKey.trim());
    setApiKey(draftKey.trim());
    setDraftKey("");
  }

  function signOut() {
    sessionStorage.removeItem(KEY_NAME);
    setApiKey("");
    setRepos([]);
    setRepoId(null);
    setCommits([]);
    setSha("");
  }

  if (!apiKey) {
    return (
      <main className="container">
        <h1>Codebase Copilot</h1>
        <p className="muted">
          Paste the API key printed by <code>python -m app.cli create-user</code>. It is kept in this tab's
          session storage only and sent as the <code>X-API-Key</code> header to {API_BASE}.
        </p>
        <div className="row">
          <input type="password" value={draftKey} placeholder="cp_..." onChange={(e) => setDraftKey(e.target.value)} />
          <button type="button" disabled={draftKey.trim() === ""} onClick={saveKey}>Continue</button>
        </div>
      </main>
    );
  }

  return (
    <main className="container">
      <header className="top">
        <h1>Codebase Copilot</h1>
        <button type="button" onClick={signOut}>Forget key</button>
      </header>
      {error && <p className="error">{error}</p>}
      <ReposPanel
        api={api}
        repos={repos}
        selectedId={repoId}
        commits={commits}
        sha={sha}
        onSelectRepo={setRepoId}
        onSelectSha={setSha}
        onChanged={() => {
          void loadRepos();
          void loadCommits();
        }}
      />
      <nav className="tabs">
        {(["chat", "impact", "diff"] as Tab[]).map((name) => (
          <button key={name} type="button" className={tab === name ? "tab active" : "tab"} onClick={() => setTab(name)}>
            {name === "chat" ? "Questions" : name === "impact" ? "Symbol impact" : "Diff impact"}
          </button>
        ))}
      </nav>
      {repoId === null || sha === "" ? (
        <p className="muted">Select a repository that has a finished index (or add one above).</p>
      ) : tab === "chat" ? (
        <ChatPanel api={api} repoId={repoId} sha={sha} />
      ) : tab === "impact" ? (
        <ImpactPanel api={api} repoId={repoId} sha={sha} />
      ) : (
        <DiffPanel api={api} repoId={repoId} sha={sha} />
      )}
    </main>
  );
}