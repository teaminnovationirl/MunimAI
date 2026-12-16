"""LLM gateway with mock, record, replay, budget cap, repair retry, and llm_calls logging."""

from __future__ import annotations

import uuid
from datetime import datetime, time, timedelta

from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clock import IST, clock
from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.models.ops import LlmCall
from app.llm.base import LLMProvider, LLMResult, Part
from app.llm.cassette import (
    compute_cassette_key,
    compute_input_hash,
    load_cassette,
    save_cassette,
)
from app.llm.providers.gemini import GeminiProvider
from app.llm.providers.mock import MockLLMProvider

logger = get_logger(__name__)


class LLMGatewayError(RuntimeError):
    """Raised when an LLM call fails (e.g., replay cassette miss)."""


class LLMGateway:
    """Centralized gateway enforcing cassette replay, budget caps, schema validation, and logging."""

    def __init__(self, live_provider: LLMProvider | None = None) -> None:
        self._mock = MockLLMProvider()
        self._live = live_provider

    def _live_provider(self) -> LLMProvider | None:
        """Build the configured live provider lazily (None when no provider/key is set)."""
        if self._live is not None:
            return self._live
        settings = get_settings()
        if settings.llm_provider == "gemini" and settings.llm_api_key:
            self._live = GeminiProvider(
                api_key=settings.llm_api_key,
                model_vision=settings.llm_model_vision,
                model_text=settings.llm_model_text,
                max_retries=settings.llm_max_retries,
            )
        elif settings.llm_provider not in ("", "mock"):
            logger.warning("llm_live_provider_unavailable", provider=settings.llm_provider)
        return self._live

    def _daily_spend_paise(self, db: Session) -> int:
        now_ist = clock.now_ist(session=db)
        start_ist = datetime.combine(now_ist.date(), time(0, 0), tzinfo=IST)
        end_ist = start_ist + timedelta(days=1)
        total = db.scalar(
            select(func.coalesce(func.sum(LlmCall.est_cost_paise), 0)).where(
                LlmCall.created_at >= start_ist,
                LlmCall.created_at < end_ist,
            )
        )
        return int(total or 0)

    def _log_call(
        self,
        db: Session | None,
        *,
        business_id: uuid.UUID | None,
        purpose: str,
        provider: str,
        model: str,
        prompt_version: str,
        mode: str,
        input_hash: str,
        result: LLMResult,
    ) -> None:
        if db is None:
            return
        db.add(
            LlmCall(
                business_id=business_id,
                purpose=purpose,
                provider=provider,
                model=model,
                prompt_version=prompt_version,
                mode=mode,
                input_sha256=input_hash,
                latency_ms=result.latency_ms,
                tokens_in=result.tokens_in,
                tokens_out=result.tokens_out,
                est_cost_paise=result.est_cost_paise,
                status=result.status,
                error=result.error,
            )
        )
        db.flush()

    def _load_prompt(self, purpose: str, prompt_version: str) -> str:
        prompt_path = get_settings().resolve_path(
            f"backend/app/llm/prompts/{purpose}.{prompt_version}.md"
        )
        if prompt_path.is_file():
            return prompt_path.read_text(encoding="utf-8")
        return f"Purpose: {purpose} ({prompt_version})"

    def generate_json[T: BaseModel](
        self,
        db: Session | None,
        *,
        business_id: uuid.UUID | None,
        purpose: str,
        prompt_version: str,
        parts: list[Part],
        schema: type[T],
    ) -> tuple[T, LLMResult]:
        settings = get_settings()
        mode = settings.llm_mode
        system_prompt = self._load_prompt(purpose, prompt_version)
        input_hash = compute_input_hash(parts)
        cassette_dir = settings.resolve_path(settings.llm_cassette_dir)

        provider_name = settings.llm_provider or "mock"
        model_name = (
            settings.llm_model_vision if purpose == "extract_invoice" else settings.llm_model_text
        ) or "mock-v1"
        c_key = compute_cassette_key(
            provider=provider_name,
            model=model_name,
            prompt_version=prompt_version,
            purpose=purpose,
            input_hash=input_hash,
        )

        if mode in ("replay", "replay_then_live"):
            cached = load_cassette(cassette_dir, c_key)
            if cached is not None:
                parsed = schema.model_validate(cached["parsed"])
                res = LLMResult(
                    parsed=parsed,
                    text=cached.get("text"),
                    provider=cached.get("provider", provider_name),
                    model=cached.get("model", model_name),
                    tokens_in=int(cached.get("tokens_in", 0)),
                    tokens_out=int(cached.get("tokens_out", 0)),
                    est_cost_paise=0,
                    latency_ms=1,
                    status="CACHE_HIT",
                )
                self._log_call(
                    db,
                    business_id=business_id,
                    purpose=purpose,
                    provider=res.provider,
                    model=res.model,
                    prompt_version=prompt_version,
                    mode=mode,
                    input_hash=input_hash,
                    result=res,
                )
                return parsed, res
            if mode == "replay":
                raise LLMGatewayError(f"Cassette miss in replay mode for {purpose}:{c_key[:12]}")

        live = None if mode == "mock" else self._live_provider()
        use_mock = (
            live is None
            or purpose not in settings.llm_live_purpose_set
            # Seeded demo bills keep their golden extraction so the scripted demo never drifts.
            or self._mock.has_fixture(purpose, parts)
        )
        if (
            not use_mock
            and db is not None
            and self._daily_spend_paise(db) >= settings.llm_daily_budget_paise
        ):
            logger.warning(
                "llm_daily_budget_exceeded", budget_paise=settings.llm_daily_budget_paise
            )
            use_mock = True

        provider = self._mock if use_mock or live is None else live

        res = provider.generate_json(
            purpose=purpose,
            prompt_version=prompt_version,
            system=system_prompt,
            parts=parts,
            schema=schema,
            timeout_s=settings.llm_timeout_s,
        )
        try:
            parsed_obj = (
                res.parsed if isinstance(res.parsed, schema) else schema.model_validate(res.parsed)
            )
        except ValidationError as exc:
            # One repair retry with validation error context
            repair_parts = [
                *parts,
                Part(kind="text", text=f"Validation errors: {exc}"),
            ]
            res = provider.generate_json(
                purpose=purpose,
                prompt_version=prompt_version,
                system=system_prompt,
                parts=repair_parts,
                schema=schema,
                timeout_s=settings.llm_timeout_s,
            )
            parsed_obj = (
                res.parsed if isinstance(res.parsed, schema) else schema.model_validate(res.parsed)
            )

        if mode == "record":
            save_cassette(
                cassette_dir,
                c_key,
                {
                    "purpose": purpose,
                    "prompt_version": prompt_version,
                    "provider": res.provider,
                    "model": res.model,
                    "parsed": parsed_obj.model_dump(mode="json"),
                    "text": res.text,
                    "tokens_in": res.tokens_in,
                    "tokens_out": res.tokens_out,
                },
            )

        self._log_call(
            db,
            business_id=business_id,
            purpose=purpose,
            provider=res.provider,
            model=res.model,
            prompt_version=prompt_version,
            mode=mode,
            input_hash=input_hash,
            result=res,
        )
        return parsed_obj, res


llm_gateway = LLMGateway()
