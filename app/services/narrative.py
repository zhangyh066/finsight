import json
from dataclasses import dataclass

import httpx

from app.adapters.errors import AdapterError
from app.schemas import AtomicClaim, ClaimType, EvidenceItem
from app.services.claim_validation import ClaimValidator
from app.services.evidence_registry import EvidenceRegistry


@dataclass
class NarrativeResult:
    generator: str
    summary: str
    claims: list[AtomicClaim]
    fallback_reason: str | None = None


class DeterministicNarrativeGenerator:
    def generate(self, question: str, evidence: list[EvidenceItem], fallback_reason=None) -> NarrativeResult:
        return NarrativeResult(
            generator="deterministic_v1",
            summary=f"已登记 {len(evidence)} 条真实证据；结论只由内部规则与引用校验生成。",
            claims=[],
            fallback_reason=fallback_reason,
        )


class DeepSeekNarrativeGenerator:
    def __init__(
        self,
        enabled: bool = False,
        base_url: str = "https://api.deepseek.com",
        model: str = "deepseek-4.1-flash",
        api_key: str | None = None,
        timeout: float = 30,
        max_calls: int = 1,
        transport: httpx.BaseTransport | None = None,
    ):
        self.enabled = enabled
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self.max_calls = max_calls
        self.transport = transport
        self.calls = 0
        self.fallback = DeterministicNarrativeGenerator()

    def _fallback(self, question, evidence, reason):
        return self.fallback.generate(question, evidence, fallback_reason=reason)

    def generate(self, question: str, evidence: list[EvidenceItem]) -> NarrativeResult:
        if not self.enabled:
            return self._fallback(question, evidence, "external_llm_disabled")
        if not self.api_key or not self.base_url or not self.model:
            return self._fallback(question, evidence, "external_llm_not_configured")
        if self.calls >= self.max_calls:
            return self._fallback(question, evidence, "external_llm_budget_exceeded")
        registry = EvidenceRegistry(evidence)
        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "只根据给定证据生成候选来源陈述。输出 JSON："
                        "{\"claims\":[{\"subject\":\"...\",\"predicate\":\"...\","
                        "\"value\":\"精确原文片段\",\"evidence_id\":\"...\","
                        "\"quote_start\":0,\"quote_end\":1}]}。"
                        "不得生成财务值、新证据、情绪结论或原文之外的事实。"
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps({
                        "question": question,
                        "evidence": [
                            {"evidence_id": item.evidence_id, "text": item.text}
                            for item in evidence if item.text
                        ],
                    }, ensure_ascii=False),
                },
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0,
        }
        try:
            self.calls += 1
            with httpx.Client(
                timeout=self.timeout,
                transport=self.transport,
                trust_env=False,
                headers={"Authorization": f"Bearer {self.api_key}"},
            ) as client:
                response = client.post(f"{self.base_url}/chat/completions", json=payload)
                response.raise_for_status()
                body = response.json()
            content = body["choices"][0]["message"]["content"]
            if content.strip().startswith("```"):
                content = content.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
            candidates = json.loads(content)["claims"]
            if not isinstance(candidates, list) or len(candidates) > 10:
                raise ValueError("invalid_claim_count")
            claims = []
            validator = ClaimValidator(registry)
            for candidate in candidates:
                item = registry.require(candidate["evidence_id"])
                start = int(candidate["quote_start"])
                end = int(candidate["quote_end"])
                value = candidate["value"]
                if not isinstance(value, str) or not value:
                    raise ValueError("invalid_quote")
                if item.text is None or item.text[start:end] != value:
                    raise ValueError("quote_mismatch")
                claim = registry.create_claim(
                    claim_type=ClaimType.source_statement,
                    subject=str(candidate["subject"]),
                    company_id=item.company_id,
                    predicate=str(candidate["predicate"]),
                    value=value,
                    evidence_ids=[item.evidence_id],
                    quote_start=start,
                    quote_end=end,
                    limitations=["外部模型候选，仅保留通过原文与证据校验的来源陈述。"],
                )
                validated = validator.validate(claim)
                if validated.support_status.value != "supported":
                    raise ValueError("claim_not_supported")
                claims.append(validated)
        except (httpx.HTTPError, AdapterError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            return self._fallback(question, evidence, f"external_llm_validation_failed:{type(exc).__name__}")
        return NarrativeResult(
            generator=self.model,
            summary=f"已登记 {len(evidence)} 条真实证据；{len(claims)} 条候选来源陈述通过校验。",
            claims=claims,
        )


def narrative_from_settings(settings, transport=None) -> DeepSeekNarrativeGenerator:
    return DeepSeekNarrativeGenerator(
        enabled=settings.llm_enabled,
        base_url=settings.deepseek_base_url,
        model=settings.deepseek_model,
        api_key=settings.deepseek_api_key,
        timeout=settings.deepseek_timeout_seconds,
        max_calls=settings.deepseek_max_calls,
        transport=transport,
    )
