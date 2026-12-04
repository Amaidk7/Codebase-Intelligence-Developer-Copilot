export interface Repo {
  id: number;
  remote_url: string;
  default_branch: string;
  created_at: string;
}

export interface CommitInfo {
  commit_sha: string;
  status: string;
  indexed_at: string | null;
  embedding_model: string | null;
}

export interface Job {
  id: number;
  repository_id: number;
  status: string;
  stage: string;
  progress: number;
  errors: string[];
}

export interface Citation {
  path: string;
  start_line: number;
  end_line: number;
  chunk_id: number | null;
}

export interface ChatResult {
  answer: string;
  citations: Citation[];
  trace_id: number;
  intent: string | null;
  commit_sha: string;
  citations_valid: boolean;
  abstained: boolean;
  latency_ms: number;
}

export interface ChunkResult {
  id: number;
  path: string;
  symbol: string | null;
  start_line: number;
  end_line: number;
  commit_sha: string;
  text: string;
}

export interface ImpactItem {
  symbol: string;
  relation: string;
  confidence: number;
  location: string;
}

export interface ImpactResult {
  found: boolean;
  query?: string;
  symbols?: { qualified_name: string; kind: string; path: string; start_line: number; end_line: number }[];
  direct_callers?: ImpactItem[];
  inferred_callers?: ImpactItem[];
  tests?: ImpactItem[];
  imported_by?: ImpactItem[];
  callees?: ImpactItem[];
  limitations: string[];
}

export interface DiffSymbolImpact {
  symbol: string;
  kind: string;
  path: string;
  lines: string;
  direct_callers: ImpactItem[];
  inferred_callers: ImpactItem[];
  tests: ImpactItem[];
  imported_by: ImpactItem[];
  no_known_tests: boolean;
}

export interface DiffImpactResult {
  found: boolean;
  changed_symbols: { qualified_name: string; kind: string; path: string; start_line: number; end_line: number }[];
  impact: DiffSymbolImpact[];
  suggested_tests: ImpactItem[];
  risk_areas_changed_with_users_but_no_known_tests: string[];
  new_files: string[];
  unindexed_files: string[];
  truncated: boolean;
  limitations: string[];
}