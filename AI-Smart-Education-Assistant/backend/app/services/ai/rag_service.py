import asyncio
from typing import List, Dict, Optional
from app.db.chromadb import chroma_db
from app.core.config import settings
from langchain_google_genai import GoogleGenerativeAIEmbeddings
import logging

logger = logging.getLogger(__name__)

class RAGService:
    def __init__(self):
        self.embeddings = GoogleGenerativeAIEmbeddings(
            model="models/gemini-embedding-001",
            google_api_key=settings.GEMINI_API_KEY,
            transport="rest"
        )
        self.collection_name = "edumind_vectors"

    def get_or_create_collection(self):
        return chroma_db.get_or_create_collection(name=self.collection_name)

    def store_documents(self, chunks: List[Dict]):
        """
        Store or update a list of chunks in ChromaDB.
        """
        if not chunks:
            return
            
        collection = self.get_or_create_collection()
        documents = [chunk["content"] for chunk in chunks]
        metadatas = [chunk["metadata"] for chunk in chunks]
        ids = [f"{m.get('document_id', 'doc')}_{m.get('chunk_number', i)}" for i, m in enumerate(metadatas)]
        
        try:
            embedded_docs = self.embeddings.embed_documents(documents)
            collection.upsert(
                documents=documents,
                embeddings=embedded_docs,
                metadatas=metadatas,
                ids=ids
            )
            logger.info(f"Stored {len(chunks)} chunks in ChromaDB")
        except Exception as e:
            logger.error(f"Error storing in ChromaDB: {str(e)}")
            raise RuntimeError(f"Embedding generation or storage failed: {str(e)}")

    async def store_documents_async(self, chunks: List[Dict]):
        await asyncio.to_thread(self.store_documents, chunks)

    def delete_document_vectors(self, document_id: str, user_id: str) -> None:
        try:
            collection = self.get_or_create_collection()
            collection.delete(
                where={
                    "$and": [
                        {"user_id": str(user_id)},
                        {"document_id": str(document_id)},
                    ]
                }
            )
            logger.info(f"Deleted ChromaDB vectors for document {document_id}")
        except Exception as e:
            logger.warning(f"Failed deleting ChromaDB vectors for document {document_id}: {e}")

    async def delete_document_vectors_async(self, document_id: str, user_id: str) -> None:
        await asyncio.to_thread(self.delete_document_vectors, document_id, user_id)

    def similarity_search(self, query: str, user_id: str, top_k: int = 5, document_ids: Optional[List[str]] = None) -> List[Dict]:
        """
        Perform vector similarity search in ChromaDB scoped to user_id and optional document_ids,
        falling back to direct collection fetch only if vector query returns empty or fails.
        """
        collection = self.get_or_create_collection()

        where_clause: Dict = {"user_id": str(user_id)}
        clean_doc_ids = [str(d) for d in (document_ids or []) if d]
        if len(clean_doc_ids) == 1:
            where_clause = {
                "$and": [
                    {"user_id": str(user_id)},
                    {"document_id": clean_doc_ids[0]}
                ]
            }
        elif len(clean_doc_ids) > 1:
            where_clause = {
                "$and": [
                    {"user_id": str(user_id)},
                    {"document_id": {"$in": clean_doc_ids}}
                ]
            }

        try:
            query_embedding = self.embeddings.embed_query(query)
            results = collection.query(
                query_embeddings=[query_embedding],
                n_results=top_k,
                where=where_clause
            )
            
            formatted_results = []
            if results and results.get("documents") and results["documents"][0]:
                docs = results["documents"][0]
                metas = (results.get("metadatas") or [[]])[0] or [{}] * len(docs)
                distances = (results.get("distances") or [[]])[0] or [0.0] * len(docs)
                
                for doc, meta, dist in zip(docs, metas, distances):
                    if doc and len(doc.strip()) > 0:
                        formatted_results.append({
                            "content": doc,
                            "metadata": meta or {},
                            "score": dist
                        })
                    
            if formatted_results:
                return formatted_results

            # Fallback 1: Direct get for requested document_ids if query returned nothing
            if clean_doc_ids:
                get_results = collection.get(where=where_clause, limit=top_k)
                if get_results and get_results.get("documents"):
                    docs = get_results["documents"]
                    metas = get_results.get("metadatas") or [{}] * len(docs)
                    for doc, meta in zip(docs, metas):
                        if doc and len(doc.strip()) > 0:
                            formatted_results.append({
                                "content": doc,
                                "metadata": meta or {"document_id": clean_doc_ids[0]},
                                "score": 0.0
                            })
                    if formatted_results:
                        return formatted_results

            # Fallback 2: User-wide semantic search if no document_ids were specified
            if not clean_doc_ids:
                results_fallback = collection.query(
                    query_embeddings=[query_embedding],
                    n_results=top_k,
                    where={"user_id": str(user_id)}
                )
                if results_fallback and results_fallback.get("documents") and results_fallback["documents"][0]:
                    docs = results_fallback["documents"][0]
                    metas = (results_fallback.get("metadatas") or [[]])[0] or [{}] * len(docs)
                    distances = (results_fallback.get("distances") or [[]])[0] or [0.0] * len(docs)
                    for doc, meta, dist in zip(docs, metas, distances):
                        if doc and len(doc.strip()) > 0:
                            formatted_results.append({
                                "content": doc,
                                "metadata": meta or {},
                                "score": dist
                            })
                    if formatted_results:
                        return formatted_results
        except Exception as e:
            logger.error(f"Error in similarity search: {str(e)}")
            if clean_doc_ids:
                try:
                    get_results = collection.get(where=where_clause, limit=top_k)
                    if get_results and get_results.get("documents"):
                        docs = get_results["documents"]
                        metas = get_results.get("metadatas") or [{}] * len(docs)
                        return [
                            {"content": doc, "metadata": meta or {"document_id": clean_doc_ids[0]}, "score": 0.0}
                            for doc, meta in zip(docs, metas)
                            if doc and len(doc.strip()) > 0
                        ]
                except Exception as ex_get:
                    logger.warning(f"Direct collection fallback failed: {ex_get}")

        return []

    async def similarity_search_async(self, query: str, user_id: str, top_k: int = 5, document_ids: Optional[List[str]] = None) -> List[Dict]:
        return await asyncio.to_thread(self.similarity_search, query, user_id, top_k, document_ids)

rag_service = RAGService()
