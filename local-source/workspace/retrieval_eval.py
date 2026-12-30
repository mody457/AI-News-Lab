"""AI News Lab 04: compare semantic retrieval with title-aware reranking.

Place alongside news_tools.py in workspace/. Uses the embedding model already
installed on the learner's machine. No extra model or API key is required.

This is an experiment, not a production quality certification.
"""
from pathlib import Path
import argparse
import json
from news_tools import NewsTools, MODEL_NAME

# Small, manually labelled benchmark. Each expected ID refers to an existing
# source record in the synthetic archive, not a model-generated answer.
CASES = [
    ("museum_ar", "ملاحظات زوار المتحف", "PDF-056"),
    ("museum_en", "museum visitor feedback", "PDF-056"),
    ("solar_ar", "مراقبة الطاقة الشمسية فوق الأسطح", "PDF-067"),
    ("transport_ar", "جدول مواعيد الحافلات الجديد", "PDF-058"),
    ("research_ar", "معرض الملصقات البحثية", "SQL-042"),
    ("invoices_ar", "معالجة الفواتير آلياً", "SQL-038"),
    ("archive_ar", "مساعد البحث في الوثائق والأرشيف", "WORD-092"),
    ("glossary_ar", "قاموس ثنائي اللغة في غرفة الأخبار", "SQL-010"),
    ("audio_en", "newsroom speech to text transcription", "SQL-037"),
    ("weather_en", "space weather research", "WORD-095"),
    ("robotics_en", "school robotics exhibition", "SQL-029"),
    ("water_en", "monitoring water consumption in Abu Dhabi", "SQL-031"),
    ("small_business_en", "mentoring small businesses in Abu Dhabi", "WORD-083"),
    ("heritage_ar", "رقمنة التاريخ الشفهي", "WORD-099"),
    ("cycling_en", "survey accessibility of bicycle routes", "SQL-019"),
    ("satellite_ar", "اختبار مستشعر القمر الصناعي", "WORD-089"),
]
CANDIDATE_LIMIT = 20
TITLE_WEIGHT = 0.70


def prepare_benchmark():
    tools = NewsTools(24)
    try:
        # Apply permissions before embedding any text.
        records = [tools._format(row) for row in tools._authorized_rows()]
    finally:
        tools.close()
    source_map = {}
    for index, article in enumerate(records):
        for source in article["sources"]:
            source_map[source["record_id"]] = index
    cases = [(name, query, source, source_map[source])
             for name, query, source in CASES]
    assert len(records) == 66
    assert all(records[idx]["status"] == "Published" for _, _, _, idx in cases)
    return records, cases


def rank(scores):
    return sorted(range(len(scores)), key=lambda i: (-float(scores[i]), i))


def rerank(full_scores, title_scores):
    # The first stage retrieves candidates using the existing search model.
    candidates = rank(full_scores)[:CANDIDATE_LIMIT]
    # The second stage boosts the more specific titles instead of the
    # repeated generic wording in the article bodies.
    return sorted(candidates, key=lambda i: (
        -(TITLE_WEIGHT * float(title_scores[i])
          + (1 - TITLE_WEIGHT) * float(full_scores[i])), i
    ))


def rank_of(order, expected):
    return order.index(expected) + 1 if expected in order else None


def metrics(ranks):
    # Every case has one labelled relevant article.
    total = len(ranks)
    return {
        "hit_at_1": sum(r == 1 for r in ranks) / total,
        "recall_at_5": sum(r is not None and r <= 5 for r in ranks) / total,
        "mrr_at_5": sum(1 / r for r in ranks if r is not None and r <= 5) / total,
    }


def evaluate(records, cases):
    from sentence_transformers import SentenceTransformer
    model = SentenceTransformer(MODEL_NAME, device="cpu")
    print("Encoding authorized articles and test queries...")
    doc_vectors = model.encode(
        ["passage: " + a["title"] + "\n" + a["content"] for a in records],
        normalize_embeddings=True, show_progress_bar=True
    )
    title_vectors = model.encode(
        ["passage: " + a["title"] for a in records],
        normalize_embeddings=True, show_progress_bar=True
    )
    query_vectors = model.encode(
        ["query: " + q for _, q, _, _ in cases],
        normalize_embeddings=True, show_progress_bar=True
    )
    results = []
    for (name, query, source, expected), vector in zip(cases, query_vectors):
        full = doc_vectors @ vector
        title = title_vectors @ vector
        baseline_order = rank(full)
        reranked_order = rerank(full, title)
        item = {
            "case": name,
            "query": query,
            "expected_source": source,
            "expected_title": records[expected]["title"],
            "baseline_rank": rank_of(baseline_order, expected),
            "reranked_rank": rank_of(reranked_order, expected),
            "baseline_top_source": records[baseline_order[0]]["sources"][0]["record_id"],
            "reranked_top_source": records[reranked_order[0]]["sources"][0]["record_id"],
        }
        results.append(item)
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true",
                        help="Validate the benchmark and permission filter without downloading a model")
    args = parser.parse_args()
    records, cases = prepare_benchmark()
    print(f"Benchmark: {len(cases)} queries over {len(records)} authorized records.")
    if args.check:
        assert rerank([0.9, 0.8], [0.1, 0.95]) == [1, 0]
        assert metrics([1, 2, None])["recall_at_5"] == 2/3
        print("Benchmark labels, authorization and ranking math: PASSED")
        return

    results = evaluate(records, cases)
    base = metrics([r["baseline_rank"] for r in results])
    improved = metrics([r["reranked_rank"] for r in results])

    print("\n=== RETRIEVAL EVALUATION ===")
    print(f"{'Test':22} {'Baseline':>9} {'Reranked':>9}")
    for row in results:
        print(f"{row['case']:22} {str(row['baseline_rank']):>9} {str(row['reranked_rank']):>9}")
    print("\nMetric                Baseline   Reranked")
    for metric in base:
        print(f"{metric:20} {base[metric]:9.1%}  {improved[metric]:9.1%}")

    report = {
        "method": "title-aware reranking experiment",
        "employee_id": 24,
        "candidate_limit": CANDIDATE_LIMIT,
        "title_weight": TITLE_WEIGHT,
        "model": MODEL_NAME,
        "baseline": base,
        "reranked": improved,
        "cases": results,
        "limitations": [
            "Small synthetic benchmark; not proof of production quality.",
            "Ranking metrics ignore the similarity cutoff to isolate ordering quality.",
            "Reranking can only rearrange the initial top candidates."
        ]
    }
    path = Path(__file__).resolve().parent / "output" / "retrieval_eval.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Report: workspace/output/retrieval_eval.json")


if __name__ == "__main__":
    main()
