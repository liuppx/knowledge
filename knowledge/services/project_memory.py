from __future__ import annotations

import hashlib
import json
import re
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from knowledge.core.settings import get_settings
from knowledge.models import KnowledgeBase, LongTermMemory, MemoryIngestionEvent, UnitEmbeddingRecord
from knowledge.services.embedding import EmbeddingProvider, MockEmbeddingProvider, build_embedding_provider
from knowledge.utils.time import utc_now


MEMORY_TYPES = {"core", "episodic", "semantic", "procedural", "unclassified"}
PROJECT_MEMORY_EVENT_SOURCE = "project-memory"


class ProjectMemoryService:
    """Knowledge-owned Coding Memory with bounded lexical and embedding recall."""

    def __init__(self, embedding_provider: EmbeddingProvider | None = None) -> None:
        self._embedding_provider = embedding_provider

    def _embedding(self) -> EmbeddingProvider:
        if self._embedding_provider is None:
            self._embedding_provider = build_embedding_provider()
        return self._embedding_provider

    def write_turn(
        self,
        db: Session,
        *,
        wallet_address: str,
        kb_id: int,
        session_id: str,
        event_id: str,
        user_text: str,
        assistant_text: str,
        source: str,
        memory_type: str,
        applicability: dict,
        occurred_at=None,
    ) -> tuple[LongTermMemory, bool]:
        self._get_kb(db, wallet_address, kb_id)
        settings = get_settings()
        clean_user = self._prepare_text(user_text, settings.project_memory_max_content_chars)
        clean_assistant = self._prepare_text(assistant_text, settings.project_memory_max_content_chars)
        if not clean_user or not clean_assistant:
            raise ValueError("both user and assistant messages must contain meaningful text")
        if memory_type not in MEMORY_TYPES:
            raise ValueError("unsupported memory type")
        applicability = self._normalize_applicability(applicability)
        event_payload_hash = hashlib.sha256(json.dumps({
            "user_text": clean_user,
            "assistant_text": clean_assistant,
            "memory_type": memory_type,
            "applicability": applicability,
        }, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
        prior_event = db.scalar(
            select(MemoryIngestionEvent)
            .where(MemoryIngestionEvent.owner_wallet_address == wallet_address)
            .where(MemoryIngestionEvent.kb_id == kb_id)
            .where(MemoryIngestionEvent.session_id == session_id)
            .where(MemoryIngestionEvent.trace_id == event_id)
            .where(MemoryIngestionEvent.source == PROJECT_MEMORY_EVENT_SOURCE)
        )
        if prior_event is not None:
            if (prior_event.notes_json or {}).get("event_payload_hash") != event_payload_hash:
                raise ValueError("event_id was already used for different memory content")
            memory_id = (prior_event.notes_json or {}).get("project_memory_id")
            existing = db.get(LongTermMemory, memory_id) if memory_id else None
            if existing is not None and existing.status == "active":
                return existing, True
            raise ValueError("event_id has already been consumed")
        content = f"用户任务：{clean_user}\n已验证经验：{clean_assistant}"
        digest = hashlib.sha256(content.casefold().encode("utf-8")).hexdigest()
        existing = db.scalar(
            select(LongTermMemory)
            .where(LongTermMemory.kb_id == kb_id)
            .where(LongTermMemory.owner_wallet_address == wallet_address)
            .where(LongTermMemory.content_hash == digest)
            .where(LongTermMemory.status == "active")
            .order_by(LongTermMemory.updated_at.desc(), LongTermMemory.id.desc())
        )
        if existing is not None:
            existing.score = min(existing.score + 1, 100)
            existing.updated_at = utc_now()
            db.add(MemoryIngestionEvent(
                owner_wallet_address=wallet_address,
                session_id=session_id,
                kb_id=kb_id,
                source=PROJECT_MEMORY_EVENT_SOURCE,
                status="deduplicated",
                trace_id=event_id,
                query_preview=self._preview(clean_user, 240),
                answer_preview=self._preview(clean_assistant, 320),
                source_refs_json=[],
                short_term_created=0,
                long_term_created=0,
                notes_json={
                    "project_memory_id": existing.id,
                    "memory_type": memory_type,
                    "event_payload_hash": event_payload_hash,
                },
            ))
            db.commit()
            db.refresh(existing)
            return existing, True

        category = "preference" if memory_type == "core" else "engineering_experience"
        memory = LongTermMemory(
            owner_wallet_address=wallet_address,
            kb_id=kb_id,
            category=category,
            content=content,
            content_hash=digest,
            source=self._safe_source(source),
            memory_type=memory_type,
            applicability_json=applicability,
            score=75,
            status="active",
            created_at=occurred_at or utc_now(),
            updated_at=utc_now(),
        )
        db.add(memory)
        db.flush()
        self._upsert_embedding(db, memory, wallet_address)
        db.add(MemoryIngestionEvent(
            owner_wallet_address=wallet_address,
            session_id=session_id,
            kb_id=kb_id,
            source=PROJECT_MEMORY_EVENT_SOURCE,
            status="completed",
            trace_id=event_id,
            query_preview=self._preview(clean_user, 240),
            answer_preview=self._preview(clean_assistant, 320),
            source_refs_json=[],
            short_term_created=0,
            long_term_created=1,
            notes_json={
                "project_memory_id": memory.id,
                "memory_type": memory_type,
                "applicability": applicability,
                "event_payload_hash": event_payload_hash,
            },
        ))
        db.commit()
        db.refresh(memory)
        return memory, False

    def search(
        self,
        db: Session,
        *,
        wallet_address: str,
        kb_id: int,
        query: str,
        top_k: int,
        memory_types: list[str] | None = None,
        applicability: dict | None = None,
    ) -> tuple[list[tuple[LongTermMemory, float]], str]:
        self._get_kb(db, wallet_address, kb_id)
        cleaned_query = self._prepare_text(query, 8000)
        if not cleaned_query:
            return [], "hybrid"

        settings = get_settings()
        allowed_types = {item for item in memory_types or [] if item in MEMORY_TYPES}
        stmt = (
            select(LongTermMemory)
            .where(LongTermMemory.kb_id == kb_id)
            .where(LongTermMemory.owner_wallet_address == wallet_address)
            .where(LongTermMemory.status == "active")
            .order_by(LongTermMemory.updated_at.desc(), LongTermMemory.id.desc())
        )
        if allowed_types:
            stmt = stmt.where(LongTermMemory.memory_type.in_(allowed_types))
        memories = list(db.scalars(stmt).all())
        query_terms = self._terms(cleaned_query)
        expected_applicability = self._normalize_applicability(applicability or {})

        semantic_scores: dict[int, float] = {}
        strategy = "lexical"
        provider = self._embedding() if memories and settings.retrieval_hybrid_enabled else None
        if provider is not None and not isinstance(provider, MockEmbeddingProvider):
            try:
                query_vector = provider.embed_query(cleaned_query)
            except Exception:  # noqa: BLE001
                query_vector = None
            if query_vector is not None:
                rows = db.scalars(
                    select(UnitEmbeddingRecord)
                    .where(UnitEmbeddingRecord.kb_id == kb_id)
                    .where(UnitEmbeddingRecord.owner_wallet_address == wallet_address)
                    .where(UnitEmbeddingRecord.unit_kind == "memory")
                    .where(UnitEmbeddingRecord.embedding_model == settings.embedding_model)
                    .where(UnitEmbeddingRecord.index_status == "indexed")
                ).all()
                for row in rows:
                    if len(query_vector) != len(row.vector_json):
                        continue
                    semantic_scores[row.unit_id] = max(0.0, self._cosine(query_vector, row.vector_json))
                strategy = "hybrid" if semantic_scores else "lexical"

        now = utc_now()
        results: list[tuple[LongTermMemory, float]] = []
        for memory in memories:
            applicability_score = self._applicability_score(memory.applicability_json or {}, expected_applicability)
            if applicability_score <= 0:
                continue
            lexical_score = self._overlap(query_terms, self._terms(memory.content))
            semantic_score = semantic_scores.get(memory.id, 0.0)
            score = max(lexical_score, semantic_score)
            if score < settings.project_memory_default_min_score:
                continue
            age_days = max(0.0, (now - memory.updated_at).total_seconds() / 86400)
            recency = 1.0 / (1.0 + age_days / 30.0)
            rank = score * (0.85 + memory.score / 1000.0) * applicability_score * (0.9 + 0.1 * recency)
            results.append((memory, rank))

        results.sort(key=lambda item: (item[1], item[0].updated_at, item[0].id), reverse=True)
        hits = results[:top_k]
        for memory, _score in hits:
            memory.last_recalled_at = now
        if hits:
            db.commit()
        return hits, strategy

    def _upsert_embedding(self, db: Session, memory: LongTermMemory, wallet_address: str) -> None:
        settings = get_settings()
        if not settings.retrieval_hybrid_enabled:
            return
        provider = self._embedding()
        if isinstance(provider, MockEmbeddingProvider):
            return
        try:
            vector = provider.embed_query(memory.content)
        except Exception:  # noqa: BLE001
            # Postgres text remains authoritative when the optional embedding gateway fails.
            return
        existing = db.scalar(
            select(UnitEmbeddingRecord)
            .where(UnitEmbeddingRecord.unit_kind == "memory")
            .where(UnitEmbeddingRecord.unit_id == memory.id)
            .where(UnitEmbeddingRecord.embedding_model == settings.embedding_model)
        )
        if existing is None:
            db.add(UnitEmbeddingRecord(
                kb_id=memory.kb_id,
                owner_wallet_address=wallet_address,
                unit_kind="memory",
                unit_id=memory.id,
                text_hash=memory.content_hash,
                embedding_model=settings.embedding_model,
                index_status="indexed",
                vector_json=vector,
            ))
        else:
            existing.kb_id = memory.kb_id
            existing.owner_wallet_address = wallet_address
            existing.text_hash = memory.content_hash
            existing.index_status = "indexed"
            existing.vector_json = vector

    @staticmethod
    def _get_kb(db: Session, wallet_address: str, kb_id: int) -> KnowledgeBase:
        kb = db.get(KnowledgeBase, kb_id)
        if kb is None or kb.owner_wallet_address != wallet_address:
            raise LookupError("knowledge base not found")
        return kb

    @staticmethod
    def _normalize_applicability(value: dict) -> dict[str, Any]:
        allowed = {"repository", "language", "framework", "task_type", "tools", "workflow"}
        result = {}
        for key, item in value.items():
            if key not in allowed:
                continue
            if isinstance(item, str) and item.strip():
                result[key] = item.strip()[:200]
            elif isinstance(item, list):
                normalized = [str(part).strip()[:100] for part in item if str(part).strip()]
                if normalized:
                    result[key] = normalized[:20]
        return result

    @staticmethod
    def _applicability_score(stored: dict, expected: dict) -> float:
        if not expected:
            return 1.0
        compared = 0
        matched = 0
        for key, value in expected.items():
            if key not in stored:
                continue
            compared += 1
            stored_values = set(stored[key] if isinstance(stored[key], list) else [stored[key]])
            expected_values = set(value if isinstance(value, list) else [value])
            if stored_values & expected_values:
                matched += 1
            else:
                return 0.0
        return 1.0 if compared == 0 else 0.5 + 0.5 * matched / compared

    @staticmethod
    def _prepare_text(value: str, max_chars: int) -> str:
        text = str(value or "")
        if get_settings().project_memory_redact_secrets:
            text = ProjectMemoryService._redact(text)
        return text[:max_chars].strip()

    @staticmethod
    def _safe_source(value: str) -> str:
        normalized = re.sub(r"[^a-zA-Z0-9._:-]+", "-", str(value or "").strip())
        return normalized[:64] or "project-memory"

    @staticmethod
    def _preview(value: str, limit: int) -> str:
        normalized = " ".join(value.split())
        return normalized if len(normalized) <= limit else normalized[:limit - 1] + "…"

    @staticmethod
    def _redact(text: str) -> str:
        patterns = [
            (r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----", "[REDACTED:PRIVATE_KEY]"),
            (r"(?im)^\s*(?:authorization|proxy-authorization|cookie|set-cookie)\s*:\s*[^\r\n]+", "[REDACTED:CREDENTIAL]"),
            (r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}", "Bearer [REDACTED:CREDENTIAL]"),
            (r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b", "[REDACTED:TOKEN]"),
            (r"(?i)(https?://)[^/@:\s]+:[^/@\s]+@", r"\1[REDACTED:CREDENTIAL]@"),
            (r"(?i)\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password|passwd|secret)\s*[:=]\s*[^\s,;]+", "[REDACTED:CREDENTIAL]"),
            (r"\b(?:sk-[A-Za-z0-9_-]{16,}|sk_[A-Za-z0-9_-]{8,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[A-Z0-9]{16})\b", "[REDACTED:API_KEY]"),
            (r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", "[REDACTED:EMAIL]"),
        ]
        result = text
        for pattern, replacement in patterns:
            result = re.sub(pattern, replacement, result)
        return result

    @staticmethod
    def _terms(text: str) -> set[str]:
        terms = set(re.findall(r"[a-zA-Z0-9_+#.-]+", text.casefold()))
        compact = re.sub(r"\s+", "", text.casefold())
        terms.update(compact[index:index + 2] for index in range(max(0, len(compact) - 1)) if ord(compact[index]) > 127 or ord(compact[index + 1]) > 127)
        return terms

    @staticmethod
    def _overlap(query_terms: set[str], content_terms: set[str]) -> float:
        if not query_terms:
            return 0.0
        return len(query_terms & content_terms) / len(query_terms)

    @staticmethod
    def _cosine(left: list[float], right: list[float]) -> float:
        dot = sum(a * b for a, b in zip(left, right))
        left_norm = sum(a * a for a in left) ** 0.5 or 1.0
        right_norm = sum(b * b for b in right) ** 0.5 or 1.0
        return dot / (left_norm * right_norm)
