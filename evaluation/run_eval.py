import argparse
import json
import statistics
import time
from pathlib import Path

from sqlalchemy import text

from app.db import session_scope
from app.integrations.embeddings import get_embedder
from app.services.graph import expand_with_graph
from app.services.retrieval import (demote_tests, dense_search, keyword_search,
                                    reciprocal_rank_fusion, select_evidence,
                                    should_abstain, symbol_search)

KS = (5, 8, 12)
MODES = ["dense_only", "keyword_only", "hybrid_no_symbol", "hybrid",
         "hybrid_demote_tests", "pipeline_actual"]
SHORT = {"dense_only": "dense", "keyword_only": "kw", "hybrid_no_symbol": "h-nosym",
         "hybrid": "hybrid", "hybrid_demote_tests": "h-demote", "pipeline_actual": "pipeline"}


def matches(chunk_symbol: str | None, expected: str) -> bool:
    return bool(chunk_symbol) and (chunk_symbol == expected or chunk_symbol.endswith("." + expected))


def ranked_symbols(rows: list[dict]) -> list[str]:
    """Ranked chunks -> ranked distinct symbols (ek function ke do chunks ek hi gine jaate hain)."""
    seen: set[str] = set()
    out: list[str] = []
    for r in rows:
        sym = r.get("symbol")
        if sym and sym not in seen:
            seen.add(sym)
            out.append(sym)
    return out


def score(ranked: list[str], expected: list[str]) -> dict:
    result = {}
    for k in KS:
        top = ranked[:k]
        found = sum(1 for e in expected if any(matches(s, e) for s in top))
        result[f"recall@{k}"] = found / len(expected)
    rr = 0.0
    for i, sym in enumerate(ranked[:8], start=1):
        if any(matches(sym, e) for e in expected):
            rr = 1.0 / i
            break
    result["mrr@8"] = rr
    return result


def mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def label_exists(session, commit_id: int, expected: str) -> bool:
    n = session.execute(
        text("SELECT count(*) FROM code_chunks WHERE commit_id = :c AND "
             "(symbol = :e OR right(symbol, char_length(CAST(:e AS text)) + 1) = '.' || CAST(:e AS text))"),
        {"c": commit_id, "e": expected},
    ).scalar_one()
    return n > 0


def get_commit_id(session, repo_id: int, sha: str) -> int:
    return session.execute(
        text("SELECT id FROM repository_commits WHERE repository_id = :r "
             "AND commit_sha = :c AND status = 'ready'"),
        {"r": repo_id, "c": sha},
    ).scalar_one()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("commit_sha")
    ap.add_argument("--repo-id", type=int, default=1)
    ap.add_argument("--golden", default="evaluation/golden_requests.json")
    ap.add_argument("--check-labels", action="store_true",
                    help="Sirf labels index me hain ya nahi, ye check karo (retrieval result nahi dikhta)")
    args = ap.parse_args()

    golden = json.loads(Path(args.golden).read_text(encoding="utf-8"))

    if args.check_labels:
        with session_scope() as s:
            commit_id = get_commit_id(s, args.repo_id, args.commit_sha)
            missing = [f'{it["id"]}: {e}' for it in golden for e in it["expected"]
                       if not label_exists(s, commit_id, e)]
        print(f"Labels missing from index: {len(missing)}")
        for m in missing:
            print("  ", m)
        return

    embedder = get_embedder()
    embedder.warm_up()

    per_mode: dict[str, list[dict]] = {m: [] for m in MODES}
    by_type: dict[str, dict[str, list[float]]] = {}
    latencies: list[float] = []
    unanswerable_rows, false_abstain, answerable_count = [], [], 0
    answerable_signals: list[dict] = []
    missing_labels: list[str] = []
    misses: list[str] = []
    skipped = 0

    with session_scope() as s:
        commit_id = get_commit_id(s, args.repo_id, args.commit_sha)

        for item in golden:
            q, qtype = item["question"], item["type"]
            started = time.perf_counter()
            qvec = embedder.embed([q])[0]
            dense = dense_search(s, commit_id, qvec, 30)
            sparse = keyword_search(s, commit_id, q, 30)
            sym = symbol_search(s, commit_id, q)
            hybrid_nosym = reciprocal_rank_fusion([dense, sparse])
            hybrid = reciprocal_rank_fusion([sym, dense, sparse])
            demoted = demote_tests(hybrid, q)
            extra, _ctx = expand_with_graph(s, commit_id, hybrid[:15])
            pipeline = select_evidence(hybrid, extra)  # bilkul wahi jo workflow karta hai
            latencies.append((time.perf_counter() - started) * 1000)

            signals = {"best_dense": max((r["dense_sim"] for r in dense), default=0.0),
                       "has_keyword": bool(sparse), "has_symbol": bool(sym)}
            abstain = should_abstain(hybrid, signals)

            if qtype == "unanswerable":
                unanswerable_rows.append((item["id"], abstain, signals))
                continue

            answerable_count += 1
            answerable_signals.append(signals)
            if abstain:
                false_abstain.append(item["id"])

            expected = []
            for e in item["expected"]:
                if label_exists(s, commit_id, e):
                    expected.append(e)
                else:
                    missing_labels.append(f'{item["id"]}: {e}')
            if not expected:
                skipped += 1
                continue

            runs = {"dense_only": dense, "keyword_only": sparse, "hybrid_no_symbol": hybrid_nosym,
                    "hybrid": hybrid, "hybrid_demote_tests": demoted, "pipeline_actual": pipeline}
            for mode, rows in runs.items():
                ranked = ranked_symbols(rows)
                sc = score(ranked, expected)
                per_mode[mode].append(sc)
                by_type.setdefault(qtype, {}).setdefault(mode, []).append(sc["recall@12"])
                if mode == "pipeline_actual" and sc["recall@12"] < 1.0:
                    lost = [e for e in expected if not any(matches(x, e) for x in ranked[:12])]
                    misses.append(f'{item["id"]} "{q}" -> not in evidence: {lost}')

    n_scored = len(per_mode["hybrid"])
    print(f"\nScored questions: {n_scored} (skipped: {skipped}, answerable: {answerable_count})")
    print(f"{'mode':<22}{'R@5':>8}{'R@8':>8}{'R@12':>8}{'MRR@8':>9}")
    summary = {}
    for mode in MODES:
        rows = per_mode[mode]
        vals = {k: mean([r[k] for r in rows]) for k in ("recall@5", "recall@8", "recall@12", "mrr@8")}
        summary[mode] = vals
        print(f"{mode:<22}{vals['recall@5']:>8.3f}{vals['recall@8']:>8.3f}"
              f"{vals['recall@12']:>8.3f}{vals['mrr@8']:>9.3f}")
    print("(pipeline_actual = jo evidence LLM ko milta hai: max 12 chunks, to uska R@12 hi asli number hai)")

    print("\nRecall@12 by question type")
    print(f"{'type':<20}" + "".join(f"{SHORT[m]:>10}" for m in MODES))
    for qtype, modes in by_type.items():
        n = len(modes[MODES[0]])
        print(f"{qtype + f' (n={n})':<20}" + "".join(f"{mean(modes[m]):>10.2f}" for m in MODES))

    print("\nAbstention")
    done = sum(1 for _, a, _ in unanswerable_rows if a)
    print(f"  unanswerable correctly abstained: {done}/{len(unanswerable_rows)}")
    print(f"  answerable wrongly abstained: {len(false_abstain)}/{answerable_count} {false_abstain}")
    for qid, a, sig in unanswerable_rows:
        if not a:
            print(f"  NOT abstained {qid}: best_dense={sig['best_dense']:.2f}, "
                  f"has_keyword={sig['has_keyword']}, has_symbol={sig['has_symbol']}")

    p50 = statistics.median(latencies)
    p95 = sorted(latencies)[max(int(len(latencies) * 0.95) - 1, 0)]
    print(f"\nRetrieval latency (embed+search+graph): p50={p50:.0f} ms, p95={p95:.0f} ms")

    if missing_labels:
        print("\nLabels NOT found in the index (excluded from scoring):")
        for m in missing_labels:
            print("  ", m)
    if misses:
        print("\nMisses (pipeline_actual):")
        for m in misses:
            print("  ", m)

    out_path = Path(f"evaluation/results_{Path(args.golden).stem}.json")
    out_path.write_text(
        json.dumps({"commit_sha": args.commit_sha, "scored": n_scored, "summary": summary,
                    "abstained_unanswerable": f"{done}/{len(unanswerable_rows)}",
                    "wrongly_abstained_answerable": f"{len(false_abstain)}/{answerable_count}",
                    "latency_ms": {"p50": p50, "p95": p95}}, indent=2), encoding="utf-8")
    print(f"\nSaved {out_path}")


if __name__ == "__main__":
    main()