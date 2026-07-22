"""RAG-тести не тягнуть реальну embedding-модель (fastembed завантажує ваги з мережі) —
_embed монкіпатчиться на детерміновану фейкову функцію, chromadb сам працює по-справжньому
(persistent client на тимчасовій БД з conftest, embeddings просто підмінені)."""

import hashlib

import pytest

from ha_analyzer.analysis import rag


def _fake_embed(texts: list[str]) -> list[list[float]]:
    """Дуже грубий детермінований 'embedding': однакові слова -> схожі вектори."""
    vectors = []
    for text in texts:
        words = set(text.lower().split())
        vec = [0.0] * 16
        for w in words:
            idx = int(hashlib.md5(w.encode()).hexdigest(), 16) % 16
            vec[idx] += 1.0
        vectors.append(vec)
    return vectors


@pytest.fixture(autouse=True)
def _patch_embed(monkeypatch):
    monkeypatch.setattr(rag, "_embed", _fake_embed)
    # ізолюємо chromadb-колекцію між тестами, як і БД
    rag._collection = None
    yield
    rag._collection = None


def test_search_returns_empty_when_nothing_indexed():
    assert rag.search_resolutions("щось") == []


def test_index_and_search_finds_similar_resolution():
    rag.index_resolution(
        incident_id=1,
        device_type_key="generator",
        problem_text="fuel_level критично низький",
        resolution_text="долили паливо",
    )

    results = rag.search_resolutions("fuel_level низький паливо")

    assert len(results) == 1
    assert results[0]["incident_id"] == 1
    assert results[0]["device_type_key"] == "generator"
    assert "долили паливо" in results[0]["document"]


def test_index_upserts_same_incident_id():
    rag.index_resolution(1, "generator", "проблема A", "вирішення 1")
    rag.index_resolution(1, "generator", "проблема A", "вирішення 2 (уточнено)")

    results = rag.search_resolutions("проблема A")

    assert len(results) == 1
    assert "вирішення 2" in results[0]["document"]


def test_search_filters_by_device_type_key():
    rag.index_resolution(1, "generator", "проблема генератора", "вирішення 1")
    rag.index_resolution(2, "compressor", "проблема компресора", "вирішення 2")

    results = rag.search_resolutions("проблема", device_type_key="compressor")

    assert len(results) == 1
    assert results[0]["incident_id"] == 2
