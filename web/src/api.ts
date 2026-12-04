import type {
  ChatResult, ChunkResult, CommitInfo, DiffImpactResult, ImpactResult, Job, Repo,
} from "./types";

export const API_BASE: string = import.meta.env.VITE_API_BASE ?? "http://127.0.0.1:8000";

export class ApiError extends Error {
  status: number;
  retryAfter?: number;

  constructor(status: number, message: string, retryAfter?: number) {
    super(message);
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

export function describeError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return "Invalid or missing API key.";
    if (error.status === 429) {
      return `Rate limit reached. Try again in ${error.retryAfter ?? "a few"} seconds.`;
    }
    return `${error.status}: ${error.message}`;
  }
  if (error instanceof TypeError) {
    return "Could not reach the API. Is the server running, and is this origin allowed by CORS?";
  }
  return error instanceof Error ? error.message : String(error);
}

export class Api {
  private base: string;
  private key: string;

  constructor(base: string, key: string) {
    this.base = base;
    this.key = key;
  }

  private async request<T>(path: string, method = "GET", body?: unknown): Promise<T> {
    const headers: Record<string, string> = { "X-API-Key": this.key };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const response = await fetch(this.base + path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!response.ok) {
      let detail = response.statusText;
      try {
        const data = await response.json();
        detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail ?? data);
      } catch {
        /* body was not JSON */
      }
      const retry = response.headers.get("Retry-After");
      throw new ApiError(response.status, detail, retry ? Number(retry) : undefined);
    }
    return (await response.json()) as T;
  }

  listRepos() {
    return this.request<Repo[]>("/v1/repos");
  }

  createRepo(remoteUrl: string, branch: string) {
    return this.request<{ repository_id: number; job_id: number }>("/v1/repos", "POST", {
      remote_url: remoteUrl,
      branch,
    });
  }

  job(jobId: number) {
    return this.request<Job>(`/v1/jobs/${jobId}`);
  }

  commits(repoId: number) {
    return this.request<CommitInfo[]>(`/v1/repos/${repoId}/commits`);
  }

  chat(repositoryId: number, commitSha: string, question: string) {
    return this.request<ChatResult>("/v1/chat", "POST", {
      repository_id: repositoryId,
      commit_sha: commitSha,
      question,
    });
  }

  impact(repositoryId: number, commitSha: string, symbol: string) {
    return this.request<ImpactResult>("/v1/impact", "POST", {
      repository_id: repositoryId,
      commit_sha: commitSha,
      symbol,
    });
  }

  impactDiff(repositoryId: number, commitSha: string, diff: string) {
    return this.request<DiffImpactResult>("/v1/impact/diff", "POST", {
      repository_id: repositoryId,
      commit_sha: commitSha,
      diff,
    });
  }

  chunk(chunkId: number) {
    return this.request<ChunkResult>(`/v1/chunks/${chunkId}`);
  }
}