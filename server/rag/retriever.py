"""
Sovereign Local Knowledge Base & SOP Retriever
Performs 100% on-premise semantic & keyword retrieval over local refinery manuals,
ASME/OISD standards, and plant inspection SOPs.
Guarantees:
- Zero cloud calls, zero external vectors
- Transparent clause-level citations with exact file and paragraph headers
"""

import os
import re
import math
from typing import List, Dict, Any, Optional
from server.network_monitor import sovereign_monitor

KB_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data", "sop_knowledge_base"))

class LocalKnowledgeRetriever:
    def __init__(self, kb_dir: str = KB_DIR):
        self.kb_dir = kb_dir
        self.documents: List[Dict[str, Any]] = []
        self._load_knowledge_base()

    def _load_knowledge_base(self):
        """Reads local files and breaks them into coherent clauses/sections"""
        self.documents = []
        if not os.path.exists(self.kb_dir):
            return

        for fname in os.listdir(self.kb_dir):
            if fname.endswith((".txt", ".md", ".json")):
                fpath = os.path.join(self.kb_dir, fname)
                try:
                    with open(fpath, "r", encoding="utf-8") as f:
                        content = f.read()
                    
                    # Split into sections by Headers or blank lines
                    sections = re.split(r"\n(?=[A-Z][A-Za-z0-9\s\.\-]{3,40}:|\#{1,3}\s)", content)
                    for idx, sec in enumerate(sections):
                        sec_text = sec.strip()
                        if len(sec_text) > 40:
                            # Extract header title if present
                            lines = sec_text.splitlines()
                            title = lines[0].replace("#", "").strip()
                            self.documents.append({
                                "id": f"{fname}_{idx}",
                                "source_file": fname,
                                "section_title": title,
                                "content": sec_text,
                                "tokens": set(re.findall(r"\b[a-zA-Z0-9_\-\.]{2,}\b", sec_text.lower()))
                            })
                except Exception as e:
                    print(f"Error indexing {fname}: {e}")

        sovereign_monitor.record_activity(
            "KNOWLEDGE_BASE_INDEXED",
            f"Local SOP Knowledge Base: {len(self.documents)} clauses indexed strictly in memory."
        )

    def search(self, query: str, top_k: int = 3) -> List[Dict[str, Any]]:
        """
        Hybrid lexical & term-frequency similarity matching.
        100% on-device, no cloud API calls.
        """
        if not self.documents:
            self._load_knowledge_base()

        query_tokens = set(re.findall(r"\b[a-zA-Z0-9_\-\.]{2,}\b", query.lower()))
        if not query_tokens:
            return []

        scored_docs = []
        for doc in self.documents:
            doc_tokens = doc["tokens"]
            intersection = query_tokens.intersection(doc_tokens)
            if not intersection:
                continue

            # Jaccard + Overlap weight
            overlap_score = len(intersection) / len(query_tokens)
            doc_score = len(intersection) / math.sqrt(len(doc_tokens) + 1)
            total_score = (overlap_score * 0.6) + (doc_score * 0.4)

            scored_docs.append({
                "source_file": doc["source_file"],
                "section_title": doc["section_title"],
                "content": doc["content"],
                "score": round(total_score, 4),
                "matched_terms": list(intersection)
            })

        scored_docs.sort(key=lambda x: x["score"], reverse=True)
        results = scored_docs[:top_k]

        sovereign_monitor.record_activity(
            "LOCAL_RAG_SEARCH",
            f"Retrieved {len(results)} relevant clauses for query: '{query[:40]}...'"
        )

        return results

# Global singleton retriever
local_retriever = LocalKnowledgeRetriever()
