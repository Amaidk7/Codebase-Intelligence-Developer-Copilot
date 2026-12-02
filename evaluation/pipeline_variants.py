import argparse
import json
from pathlib import Path

from sqlalchemy import text

from app.db import session_scope
from app.integrations.embeddings import get_embedder
from app.services.graph import expand_with_graph
from app.services.retrieval import (dense_search, keyword_search, reciprocal_rank_fusion,
                                    select_evidence, symbol_search)
from evaluation.run_eval import label_exists, matches, mean, ranked_symbols

# (limit, per_file, use_graph)
VARIANTS = [(8, 3, True), (8, 3, False), (8, 5, True), (12, 3, True), (12, 5, True), (12, 5, False)]
SETS = {"dev": "evaluation/golden_requests.json", "holdout": "evaluation/golden_holdout.json"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("commit_sha")
    ap.add_argument("--repo-id", type=int, default=1)
    args = ap.parse_args()

    embedder = get_embedder()
    embedder.warm_up()
    stats = {name: {v: {"recall": [], "chunks": [], "kb": []} for v in VARIANTS} for name in SETS}
    lost = {v: [] for v in VARIANTS}

    with session_scope() as s:
        commit_id = s.execute(
            text("SELECT id FROM repository_commits WHERE repository_id = :r "
                 "AND commit_sha = :c AND status = 'ready'"),
            {"r": args.repo_id, "c": args.commit_sha},
        ).scalar_one()

        for set_name, path in SETS.items():
            for item in json.loads(Path(path).read_text(encoding="utf-8")):
                if item["type"] == "unanswerable":
                    continue
                expected = [e for e in item["expected"] if label_exists(s, commit_id, e)]
                if not expected:
                    continue
                q = item["question"]
                qvec = embedder.embed([q])[0]
                hybrid = reciprocal_rank_fusion([symbol_search(s, commit_id, q),
                                                 dense_search(s, commit_id, qvec, 30),
                                                 keyword_search(s, commit_id, q, 30)])
                extra, _ = expand_with_graph(s, commit_id, hybrid[:15])
                for v in VARIANTS:
                    limit, per_file, use_graph = v
                    evidence = select_evidence(hybrid, extra if use_graph else [], limit=limit,
                                               per_file=per_file)
                    ranked = ranked_symbols(evidence)
                    found = [e for e in expected if any(matches(x, e) for x in ranked)]
                    stats[set_name][v]["recall"].append(len(found) / len(expected))
                    stats[set_name][v]["chunks"].append(len(evidence))
                    stats[set_name][v]["kb"].append(sum(len(c["chunk_text"]) for c in evidence) / 1024)
                    for e in expected:
                        if e not in found:
                            lost[v].append(f'{item["id"]}:{e}')

    print("Recall over ALL returned evidence chunks (answerable questions only)")
    print(f"{'limit/per_file/graph':<22}{'dev':>8}{'holdout':>9}{'chunks':>8}{'prompt KB':>11}")
    for v in VARIANTS:
        d, h = stats["dev"][v], stats["holdout"][v]
        chunks = mean(d["chunks"] + h["chunks"])
        kb = mean(d["kb"] + h["kb"])
        print(f"{str(v):<22}{mean(d['recall']):>8.3f}{mean(h['recall']):>9.3f}{chunks:>8.1f}{kb:>11.1f}")
    print("\nLost expected symbols for the baseline (8, 3, True):")
    for item in lost[(8, 3, True)]:
        print("  ", item)


if __name__ == "__main__":
    main()