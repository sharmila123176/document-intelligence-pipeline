import json
import os
import logging
from typing import List, Dict, Any, Tuple
from ..config import settings
from .embeddings import cosine_similarity

logger = logging.getLogger(__name__)

class SimpleVectorStore:
    """
    A lightweight, JSON-persisted vector store for holding document chunks 
    and their embeddings, enabling fast cosine similarity searches.
    """
    def __init__(self, storage_path: str = None):
        if storage_path is None:
            storage_path = os.path.join(settings.UPLOAD_DIR, "vector_store.json")
        self.storage_path = storage_path
        self.records: Dict[str, List[Dict[str, Any]]] = {}
        self.load()

    def add_chunks(
        self,
        document_id: str,
        chunks: List[Dict[str, Any]],
        embeddings: List[List[float]],
        metadata: Dict[str, Any] = None
    ) -> None:
        """
        Store multiple text chunks and their embeddings for a document.
        `chunks` is a list of dicts: [{"chunk_index": idx, "text": "...", ...}]
        `embeddings` is a list of float lists corresponding to each chunk.
        """
        if len(chunks) != len(embeddings):
            raise ValueError("Chunks list and embeddings list must have the same length.")

        meta = metadata or {}
        document_records = []
        for idx, chunk in enumerate(chunks):
            document_records.append({
                "chunk_index": chunk.get("chunk_index", idx),
                "text": chunk.get("text", ""),
                "start_char": chunk.get("start_char", 0),
                "end_char": chunk.get("end_char", 0),
                "embedding": embeddings[idx],
                "metadata": meta
            })

        self.records[document_id] = document_records
        self.save()

    def delete_document(self, document_id: str) -> bool:
        """
        Deletes all chunks and embeddings associated with a document.
        """
        if document_id in self.records:
            del self.records[document_id]
            self.save()
            return True
        return False

    def similarity_search(
        self,
        query_embedding: List[float],
        k: int = 3,
        threshold: float = 0.0
    ) -> List[Dict[str, Any]]:
        """
        Compares query_embedding with all stored chunks, returning the top k 
        matches sorted by cosine similarity descending.
        """
        scored_chunks: List[Tuple[Dict[str, Any], float]] = []

        for doc_id, doc_chunks in self.records.items():
            for chunk in doc_chunks:
                chunk_emb = chunk.get("embedding", [])
                similarity = cosine_similarity(query_embedding, chunk_emb)
                if similarity >= threshold:
                    # Return a copy of the chunk without embedding to save memory/payload size
                    chunk_copy = {
                        "document_id": doc_id,
                        "chunk_index": chunk["chunk_index"],
                        "text": chunk["text"],
                        "start_char": chunk["start_char"],
                        "end_char": chunk["end_char"],
                        "metadata": chunk["metadata"],
                        "similarity": similarity
                    }
                    scored_chunks.append((chunk_copy, similarity))

        # Sort by similarity descending
        scored_chunks.sort(key=lambda x: x[1], reverse=True)

        return [item[0] for item in scored_chunks[:k]]

    def save(self) -> None:
        """
        Saves vector database records to a local JSON file.
        """
        try:
            with open(self.storage_path, "w", encoding="utf-8") as f:
                json.dump(self.records, f, indent=2)
            logger.info(f"Vector store saved successfully to {self.storage_path}")
        except Exception as e:
            logger.error(f"Failed to save vector store to disk: {e}")

    def load(self) -> None:
        """
        Loads database records from the local JSON file.
        """
        if not os.path.exists(self.storage_path):
            self.records = {}
            return
            
        try:
            with open(self.storage_path, "r", encoding="utf-8") as f:
                self.records = json.load(f)
            logger.info(f"Vector store loaded successfully with {len(self.records)} documents.")
        except Exception as e:
            logger.error(f"Failed to load vector store from disk: {e}. Starting fresh.")
            self.records = {}

    def clear(self) -> None:
        """
        Clears all records in the vector database and on disk.
        """
        self.records = {}
        if os.path.exists(self.storage_path):
            try:
                os.remove(self.storage_path)
            except Exception as e:
                logger.error(f"Failed to remove vector store file: {e}")
        self.save()
