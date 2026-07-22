"""Локальна векторна база вирішень інцидентів: fastembed (ONNX, без PyTorch) для
embeddings + chromadb (persistent, без окремого сервера) для зберігання/пошуку.

Модель embeddings і chromadb-клієнт вантажаться ліниво (лише при першому реальному
виклику index_resolution/search_resolutions), щоб CLI-команди й тести, які RAG не
використовують, не тягнули важкі імпорти й завантаження моделі даремно.
"""

from typing import Any

from .. import config

_embedder = None
_collection = None


def _get_embedder():
    global _embedder
    if _embedder is None:
        from fastembed import TextEmbedding

        _embedder = TextEmbedding(model_name=config.EMBEDDING_MODEL_NAME)
    return _embedder


def _get_collection():
    global _collection
    if _collection is None:
        import chromadb

        client = chromadb.PersistentClient(path=config.CHROMA_DB_PATH)
        _collection = client.get_or_create_collection("resolutions")
    return _collection


def _embed(texts: list[str]) -> list[list[float]]:
    return [vec.tolist() for vec in _get_embedder().embed(texts)]


def index_resolution(incident_id: int, device_type_key: str, problem_text: str, resolution_text: str) -> None:
    """Індексує (або перезаписує, якщо incident_id вже індексований) вирішення інциденту."""
    document = f"Проблема: {problem_text}\nВирішення: {resolution_text}"
    embedding = _embed([document])[0]
    _get_collection().upsert(
        ids=[str(incident_id)],
        embeddings=[embedding],
        documents=[document],
        metadatas=[{"incident_id": incident_id, "device_type_key": device_type_key}],
    )


def search_resolutions(query: str, n_results: int = 5, device_type_key: str | None = None) -> list[dict[str, Any]]:
    collection = _get_collection()
    if collection.count() == 0:
        return []

    where = {"device_type_key": device_type_key} if device_type_key else None
    query_embedding = _embed([query])[0]
    result = collection.query(
        query_embeddings=[query_embedding],
        n_results=min(n_results, collection.count()),
        where=where,
    )

    ids = result["ids"][0] if result.get("ids") else []
    documents = result["documents"][0] if result.get("documents") else []
    distances = result["distances"][0] if result.get("distances") else []
    metadatas = result["metadatas"][0] if result.get("metadatas") else []

    return [
        {
            "incident_id": int(ids[i]),
            "document": documents[i],
            "distance": distances[i],
            "device_type_key": metadatas[i].get("device_type_key"),
        }
        for i in range(len(ids))
    ]
