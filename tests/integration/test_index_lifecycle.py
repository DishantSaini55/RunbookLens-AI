"""Real ChromaDB and SQLite on disk: persistence, deletion and synchronisation."""

import pytest

from app.core.errors import (
    CorruptDocumentError,
    DuplicateDocumentError,
    NotFoundError,
    UnsupportedFileError,
)
from app.database.models import IngestionJob
from conftest import CACHE, POOL
from fakes import HashEmbedder


def indexed_ids(container, document_id):
    """Chunk ids per store. All three must always agree."""
    return (
        container.vector_store.document_chunk_ids(document_id),
        {chunk.id for chunk in container.ingestion.chunks(document_id)},
        {key for key, (c, _) in container.bm25._entries.items() if c.document_id == document_id},
    )


def test_upload_fills_all_stores_and_keeps_citation_metadata(container):
    receipt = container.ingestion.upload("database.md", POOL)
    assert (receipt.document.status, receipt.job.status, receipt.job.progress) == (
        "indexed",
        "completed",
        100,
    )
    vectors, rows, keywords = indexed_ids(container, receipt.document.id)
    assert vectors == rows == keywords
    assert len(rows) == receipt.document.chunk_count == 2
    hit = container.retriever.semantic("connection pool exhaustion", 1)[0]
    assert hit.document_name == "database.md"
    assert hit.section == "Database Runbook > Pool exhaustion"
    assert hit.embedding_model == "test/hash-embedder"
    assert hit.uploaded_at


def test_data_survives_a_restart(make_container):
    first = make_container()
    document = first.ingestion.upload("database.md", POOL).document
    first.close()
    second = make_container()
    assert second.vector_store.count() == 2
    assert second.retriever.semantic("pool exhaustion", 1)[0].document_id == document.id
    assert second.retriever.keyword("DB-1001", 1)[0].document_id == document.id


def test_duplicate_content_is_rejected_whatever_its_name(library):
    with pytest.raises(DuplicateDocumentError, match=r"database\.md"):
        library.ingestion.upload("copy.txt", POOL)
    assert library.vector_store.count() == 3


def test_delete_removes_vectors_keywords_rows_and_file(library):
    target = next(i for i, name in library.ingestion.catalog() if name == "database.md")
    stored = library.settings.upload_dir / library.ingestion.get(target).stored_name
    assert stored.exists()
    library.ingestion.delete(target)
    assert indexed_ids(library, target) == (set(), set(), set())
    assert not stored.exists()
    assert library.retriever.keyword("DB-1001", 5) == []
    assert all(c.document_id != target for c in library.retriever.semantic("pool exhaustion", 9))
    with pytest.raises(NotFoundError):
        library.ingestion.get(target)
    assert library.ingestion.upload("database.md", POOL).document.id == target


def test_reindex_reuses_unchanged_vectors(library):
    target = library.ingestion.catalog()[0][0]
    before = library.embedder.embedded
    job = library.ingestion.reindex(target)
    assert (job.status, job.embedded_chunks) == ("completed", 0)
    assert job.reused_chunks == library.ingestion.get(target).chunk_count
    assert library.embedder.embedded == before


def test_reindex_with_new_chunk_size_replaces_stale_vectors(container):
    document = container.ingestion.upload(
        "long.txt", b"Restart the database service. " * 60
    ).document
    old = container.vector_store.document_chunk_ids(document.id)
    container.settings_service.update({"chunk_size": 300, "chunk_overlap": 50})
    container.ingestion.reindex(document.id)
    vectors, rows, keywords = indexed_ids(container, document.id)
    assert vectors == rows == keywords
    assert len(vectors) > len(old)
    assert not vectors & old


def test_new_embedding_model_uses_its_own_collection(make_container):
    first = make_container()
    document = first.ingestion.upload("database.md", POOL).document
    first.close()
    second = make_container(embedder=HashEmbedder("test/other-model", size=64))
    assert second.vector_store.count() == 0
    second.ingestion.reindex(document.id)
    assert second.vector_store.count() == 2
    assert len(second.vector_store.list_collections()) == 2
    second.ingestion.delete(document.id)
    assert all(item["vectors"] == 0 for item in second.vector_store.list_collections())


def test_filters_limit_both_retrievers(library):
    from app.retrieval.types import SearchFilters

    target = next(i for i, name in library.ingestion.catalog() if name == "cache.md")
    only = SearchFilters(document_ids=(target,))
    for strategy in ("vector", "hybrid", "hybrid_rerank"):
        result = library.retriever.retrieve(
            "pool memory limit", strategy=strategy, params=library.runtime(), filters=only
        )
        assert {chunk.document_id for chunk in result.chunks} == {target}
        assert "semantic" in result.timings_ms


def test_failed_file_is_reported_and_can_be_uploaded_again(container):
    receipt = container.ingestion.upload("broken.pdf", b"%PDF-1.4 broken")
    assert (receipt.document.status, receipt.job.status) == ("failed", "failed")
    assert "damaged" in receipt.document.error
    assert container.vector_store.count() == 0
    assert container.ingestion.upload("broken.pdf", b"%PDF-1.4 broken").job.status == "failed"
    with pytest.raises(UnsupportedFileError):
        container.ingestion.upload("x.exe", b"data")
    with pytest.raises(CorruptDocumentError):
        container.ingestion.upload("x.txt", b"")


def test_start_repairs_what_a_crash_left_behind(make_container):
    first = make_container()
    document = first.ingestion.upload("database.md", POOL).document
    vector = first.embedder.embed_query("x")
    orphan = first.ingestion.chunks(document.id)[0]
    orphan.id, orphan.document_id = "ghost-1", "doc_ghost"
    stale = first.ingestion.chunks(document.id)[0]
    stale.id = "stale-1"
    first.vector_store.upsert([orphan, stale], [vector, vector])
    with first.db.session() as session:
        session.add(IngestionJob(document_id=document.id, document_name="x", status="running"))
    first.close()
    second = make_container()
    assert second.vector_store.count() == 2
    assert second.ingestion.list_jobs(active_only=True) == []
    assert second.ingestion.get(document.id).status == "indexed"


def test_search_covers_names_and_text_and_escapes_wildcards(library):
    def names(**kwargs):
        items, total = library.ingestion.list(limit=10, offset=0, **kwargs)
        assert total == len(items)
        return {document.name for document in items}

    assert names(search="CACHE") == {"cache.md"}
    assert names(search="Vault secret") == {"database.md"}
    assert names(search="%") == set()
    assert names(file_type="pdf") == set()
    assert names() == {"cache.md", "database.md"}


def test_same_text_in_two_formats_stays_separate(container):
    container.ingestion.upload("cache.md", CACHE)
    container.ingestion.upload("cache.txt", CACHE + b"\nMore.")
    assert len(container.ingestion.catalog()) == 2
