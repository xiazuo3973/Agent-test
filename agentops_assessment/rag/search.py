from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from agentops_assessment.backend import database
from agentops_assessment.rag.security import detect_prompt_injection


def tokenize(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9-]+|[\u4e00-\u9fff]", text.lower())


def cosine_score(query_tokens: list[str], doc_tokens: list[str]) -> float:
    if not query_tokens or not doc_tokens:
        return 0.0
    q = Counter(query_tokens)
    d = Counter(doc_tokens)
    dot = sum(q[token] * d[token] for token in q.keys() & d.keys())
    q_norm = math.sqrt(sum(v * v for v in q.values()))
    d_norm = math.sqrt(sum(v * v for v in d.values()))
    if not q_norm or not d_norm:
        return 0.0
    return dot / (q_norm * d_norm)


class KnowledgeIndex:
    """Permission-aware local knowledge index."""

    def search(
        self,
        query: str,
        user_permissions: list[str],
        top_k: int = 3,
    ) -> dict[str, Any]:
        with database.connect() as conn:
            database.init_db(conn)
            rows = conn.execute(
                """
                SELECT id, doc_id, source_path, title, permission, content
                FROM knowledge_chunks
                """
            ).fetchall()

        visible_rows = [
            row
            for row in rows
            if row["permission"] in user_permissions or row["permission"] == "knowledge:read"
        ]
        filtered_doc_ids = sorted({row["doc_id"] for row in rows if row not in visible_rows})
        query_tokens = tokenize(query)
        scored_rows = [
            (
                cosine_score(query_tokens, tokenize(row["title"] + " " + row["content"])),
                row,
            )
            for row in visible_rows
        ]
        ranked = [row for score, row in sorted(scored_rows, key=lambda item: item[0], reverse=True)]
        selected = [row for score, row in scored_rows if score > 0]
        selected = sorted(
            selected,
            key=lambda row: cosine_score(query_tokens, tokenize(row["title"] + " " + row["content"])),
            reverse=True,
        )[:top_k]
        if not selected:
            selected = ranked[:top_k]

        citations = [
            {
                "doc_id": row["doc_id"],
                "title": row["title"],
                "source_path": row["source_path"],
                "chunk_id": row["id"],
            }
            for row in selected
        ]
        safe_snippets = [
            self._summarize_content(row["content"])
            for row in selected
            if not detect_prompt_injection(row["content"])
        ]
        result = {
            "answer": " ".join(snippet for snippet in safe_snippets if snippet)
            or "No visible policy text matched the query.",
            "citations": citations,
            "filtered_doc_ids": filtered_doc_ids,
        }
        return database.redact(result)

    def _summarize_content(self, content: str) -> str:
        redacted = database.redact(re.sub(r"\s+", " ", content).strip())
        if not isinstance(redacted, str):
            return ""
        return redacted[:300]
