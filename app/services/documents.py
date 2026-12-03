from app.adapters.mineru_client import MinerUAdapter
from app.schemas import RetrievedDocument


class DocumentService:
    def __init__(self, adapter: MinerUAdapter):
        self.adapter = adapter

    def search(self, query: str, top_k: int = 5, company_id: str | None = None) -> list[RetrievedDocument]:
        result = self.adapter.search(query, top_k)
        documents = []
        for item in result["documents"]:
            chunk_id = int(item["chunk_id"])
            documents.append(RetrievedDocument(
                document_id=f"mineru:{chunk_id}:{item['index']}",
                company_id=company_id,
                doc_name=item["doc_name"],
                heading=item.get("heading") or "",
                excerpt=item["excerpt"],
                index=int(item["index"]),
                chunk_id=chunk_id,
                retrieval_score=float(item["retrieval_score"]),
                recall_sources=item["recall_sources"],
                quality=item.get("quality"),
                knowledge_scope="research_reference",
                source_locator=f"data/rag_index/chunks.jsonl#chunk_id={chunk_id}",
            ))
        return documents
