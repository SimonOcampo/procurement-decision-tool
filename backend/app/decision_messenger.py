from __future__ import annotations

import asyncio
import logging
import re
from functools import lru_cache

from google import genai
from pydantic import BaseModel, Field

from .config import get_settings


logger = logging.getLogger(__name__)

SCORING_CRITERIA = (
    "Budgeted +2; revenue generating +3; cost saving +2; high cost -2; "
    "above CPI increase -2; poor justification -3; above market price -2; "
    "good market price +2. Decision mapping: score >= 3 approve; "
    "score 0 to 2 review; score < 0 reject."
)


class DecisionMessage(BaseModel):
    message: str = Field(..., min_length=1, max_length=700)


@lru_cache(maxsize=4)
def _client_for_key(api_key: str) -> genai.Client:
    return genai.Client(api_key=api_key)


async def draft_decision_message(
    *,
    decision: str,
    score: int,
    item_name: str,
    reasoning_notes: list[str],
    score_breakdown: list[dict[str, int | str]],
    pricing_analysis: dict,
    justification_analysis: dict,
    fallback_message: str,
) -> str:
    """Ask Gemini to turn locked decision facts into a short paragraph."""
    settings = get_settings()
    api_key = settings.active_gemini_api_key
    if not api_key:
        return fallback_message

    prompt = _build_prompt(
        decision,
        score,
        item_name,
        reasoning_notes,
        score_breakdown,
        pricing_analysis,
        justification_analysis,
    )

    try:
        client = _client_for_key(api_key)
        response = await asyncio.wait_for(
            client.aio.models.generate_content(
                model=settings.gemini_model,
                contents=prompt,
                config=genai.types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=DecisionMessage,
                    temperature=0.15,
                    max_output_tokens=150,
                ),
            ),
            timeout=settings.gemini_message_timeout_seconds,
        )
    except asyncio.TimeoutError:
        logger.warning("Gemini API timed out while drafting the decision message.")
        return fallback_message
    except Exception as exc:
        logger.warning("Gemini API failed while drafting the decision message: %s", exc)
        return fallback_message

    if not response.parsed:
        return fallback_message

    message = _clean_message(response.parsed.message)
    if not message:
        return fallback_message

    return _remove_redundant_outcome(message, decision, score) or fallback_message


def _build_prompt(
    decision: str,
    score: int,
    item_name: str,
    reasoning_notes: list[str],
    score_breakdown: list[dict[str, int | str]],
    pricing_analysis: dict,
    justification_analysis: dict,
) -> str:
    notes = "\n".join(f"- {note}" for note in reasoning_notes if note)
    scored_factors = "\n".join(
        f"- {entry['factor']}: {int(entry['points']):+d}"
        for entry in score_breakdown
        if "factor" in entry and "points" in entry
    )

    return f"""
You are writing the final user-facing procurement decision message.

The final decision and score are locked, but they are already shown elsewhere in the UI:
- Final decision: {decision}
- Score: {score}
- Item/service: {item_name}

Use only these scoring criteria:
{SCORING_CRITERIA}

Applied score factors:
{scored_factors or "- None"}

Rule and audit notes:
{notes or "- None"}

Pricing evidence:
{pricing_analysis}

Justification evidence:
{justification_analysis}

Write one regular short paragraph, 35 to 75 words. Do not repeat the final decision, final score, or score bands. Explain the main reason in plain language, refer to the actual item/service, and use concrete evidence when available, such as market price, requested price, percent difference, or why the justification was poor. Do not add bullets, headings, recommendations, or new facts.
Return JSON with a single field named message.
""".strip()


def _clean_message(message: str) -> str:
    cleaned = re.sub(r"\s+", " ", message).strip()
    return cleaned[:700].rstrip()


def _remove_redundant_outcome(message: str, decision: str, score: int) -> str:
    """Remove generic decision/score sentences because the UI already displays them."""
    decision_pattern = re.escape(decision)
    score_pattern = re.escape(str(score))
    sentences = re.split(r"(?<=[.!?])\s+", message)
    filtered = [
        sentence
        for sentence in sentences
        if not re.search(rf"\b(final\s+)?score\s*(?:of|:|is)?\s*{score_pattern}\b", sentence, re.IGNORECASE)
        and not re.search(
            rf"\b(final\s+)?decision\b.*\b{decision_pattern}\b",
            sentence,
            re.IGNORECASE,
        )
    ]
    return " ".join(sentence.strip() for sentence in filtered if sentence.strip())
