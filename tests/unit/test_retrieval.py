"""Fusion, BM25 and ranking metrics."""

import pytest

from app.evaluation import metrics as m
from app.retrieval.bm25_index import BM25Index, tokenize
from app.retrieval.fusion import reciprocal_rank_fusion
from app.retrieval.types import RetrievedChunk, SearchFilters
from app.services.dashboard_service import percentile


def chunk(key: str, text: str = "", doc: str = "d1", kind: str = "md", **values) -> RetrievedChunk:
    return RetrievedChunk(key, doc, f"{doc}.{kind}", kind, text or key, **values)


def test_rrf_adds_reciprocal_ranks():
    fused = reciprocal_rank_fusion([[chunk("a"), chunk("b")], [chunk("b"), chunk("c")]], k=60)
    assert [c.id for c in fused] == ["b", "a", "c"]
    assert fused[0].rrf_score == pytest.approx(1 / 62 + 1 / 61)
    assert fused[1].rrf_score == pytest.approx(1 / 61)


def test_rrf_keeps_the_details_of_both_lists_and_honours_the_limit():
    fused = reciprocal_rank_fusion(
        [[chunk("a", vector_rank=1)], [chunk("a", bm25_rank=3), chunk("b")]], limit=1
    )
    assert len(fused) == 1
    assert (fused[0].vector_rank, fused[0].bm25_rank) == (1, 3)
    assert reciprocal_rank_fusion([[], []]) == []


def test_tokenizer_keeps_identifiers_whole_and_in_parts():
    assert tokenize("Set max_connections for DB-1001") == [
        "set",
        "max_connections",
        "max",
        "connection",
        "db-1001",
        "db",
        "1001",
    ]


def test_bm25_finds_exact_codes_and_applies_filters():
    index = BM25Index()
    index.rebuild(
        [
            chunk("a", "error DB-1001 connection slots", "d1"),
            chunk("b", "error DB-1002 password", "d2", "pdf"),
            chunk("c", "unrelated text", "d3"),
        ]
    )
    assert index.search("DB-1002", limit=5)[0].id == "b"
    assert "c" not in {c.id for c in index.search("DB-1002", limit=5)}
    assert [c.id for c in index.search("error", limit=5, filters=SearchFilters(("d1",)))] == ["a"]
    only_pdf = SearchFilters(file_types=("pdf",))
    assert [c.id for c in index.search("error", limit=5, filters=only_pdf)] == ["b"]
    assert index.search("the of and", limit=5) == []


def test_bm25_follows_replacements_and_removals():
    index = BM25Index()
    assert index.search("anything", limit=3) == []
    index.replace_document("d1", [chunk("a", "old words")])
    index.replace_document("d1", [chunk("b", "new words")])
    assert index.search("old", limit=3) == []
    assert index.search("new", limit=3)[0].id == "b"
    index.remove_document("d1")
    assert len(index) == 0
    assert index.search("new", limit=3) == []


REFS = [m.Reference(document="a.md", section="Fix"), m.Reference(document="b.md")]


def test_ranking_metrics_on_a_hand_computed_example():
    passages = [("a.md", "Intro"), ("a.md", "Guide > Fix"), ("c.md", None), ("b.md", "Any")]
    flags = m.relevance_flags(passages, REFS)
    assert flags == [False, True, False, True]
    assert m.recall_at_k(passages, REFS, 2) == 0.5
    assert m.recall_at_k(passages, REFS, 4) == 1.0
    assert m.precision_at_k(flags, 4) == 0.5
    assert m.precision_at_k([True], 5) == 0.2
    assert m.reciprocal_rank(flags) == 0.5
    assert m.reciprocal_rank([False]) == 0
    expected = (0.63093 + 0.43068) / (1 + 0.63093)
    assert m.ndcg_at_k(flags, 2, 4) == pytest.approx(expected, abs=1e-4)
    assert m.ndcg_at_k([True, True], 2, 5) == 1


def test_fact_coverage_matches_whole_words_only():
    assert m.contains("Raise it to **15 minutes** [1].", "15 minutes")
    assert not m.contains("It takes 115 minutes", "15 minutes")
    assert not m.contains("port 91005", "9100")
    assert m.fact_coverage("limit 8 GB", [["8 GB", "8GB"], ["LRU"]]) == 0.5


def test_percentile_returns_a_measured_value():
    assert percentile([], 0.95) is None
    assert percentile([5, 1, 3], 0.95) == 5
    assert percentile(list(range(1, 101)), 0.95) == 95
