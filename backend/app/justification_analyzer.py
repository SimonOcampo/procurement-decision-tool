import asyncio
import logging
import re
from functools import lru_cache

from google import genai
from pydantic import BaseModel

from .config import get_settings

logger = logging.getLogger(__name__)

class JustificationAnalysis(BaseModel):
    is_poor: bool
    reason: str


@lru_cache(maxsize=4)
def _client_for_key(api_key: str) -> genai.Client:
    return genai.Client(api_key=api_key)


async def analyze_justification(item_name: str, justification: str | None) -> bool:
    """
    Analyze if the justification is poor using Google's Gemini API.
    Returns True if the justification is poor, False if it is valid.
    """
    analysis = await analyze_justification_details(item_name, justification)
    return analysis.is_poor


async def analyze_justification_details(item_name: str, justification: str | None) -> JustificationAnalysis:
    """
    Analyze justification quality and return the poor/good signal plus an explanation.
    """
    if not justification or not justification.strip():
        return JustificationAnalysis(
            is_poor=True,
            reason="No business justification was provided.",
        )

    settings = get_settings()
    api_key = settings.active_gemini_api_key
    if not api_key:
        logger.warning("GEMINI_API_KEY not set. Falling back to heuristic rule.")
        return _heuristic_analysis(justification)

    try:
        client = _client_for_key(api_key)

        prompt = f"""
        You are an expert procurement analyst evaluating a purchase request.

        Item/Service Requested: {item_name}
        Business Justification provided: "{justification}"

        Determine if this justification is "poor" (vague, unhelpful, circular reasoning, lacks detail)
        or "good" (provides a clear business need or reason).

        Return your answer in JSON format with two fields:
        - is_poor: boolean (true if the justification is poor/invalid, false if it is good/valid)
        - reason: a short 1-sentence explanation of why.
        """

        response = await asyncio.wait_for(
            client.aio.models.generate_content(
                model=settings.gemini_model,
                contents=prompt,
                config=genai.types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=JustificationAnalysis,
                    temperature=0,
                    max_output_tokens=120,
                ),
            ),
            timeout=settings.gemini_timeout_seconds,
        )

        if response.parsed:
            logger.info(f"Gemini evaluation - is_poor: {response.parsed.is_poor}, reason: {response.parsed.reason}")
            return response.parsed

        return JustificationAnalysis(
            is_poor=False,
            reason="The justification provides enough context to evaluate the request.",
        )
    except asyncio.TimeoutError:
        logger.error("Gemini API timed out during justification analysis.")
        return _heuristic_analysis(justification)
    except Exception as e:
        logger.error(f"Gemini API error during justification analysis: {e}")
        # Fallback to heuristic
        return _heuristic_analysis(justification)


def _heuristic_check(justification: str) -> bool:
    """Fallback word-count based heuristic if Gemini API fails or is not configured."""
    return _heuristic_analysis(justification).is_poor


def _heuristic_analysis(justification: str) -> JustificationAnalysis:
    """Fallback heuristic analysis if Gemini API fails or is not configured."""
    cleaned = re.sub(r"\s+", " ", justification.strip().lower())
    word_count = len(re.findall(r"[a-z0-9]+", cleaned))
    vague_terms = (
        "needed", "nice to have", "misc", "miscellaneous",
        "tbd", "asap", "important", "required",
    )
    if cleaned in vague_terms:
        return JustificationAnalysis(
            is_poor=True,
            reason=f'The justification "{justification.strip()}" is too vague to explain a concrete business need.',
        )
    if word_count < 8:
        return JustificationAnalysis(
            is_poor=True,
            reason="The justification is too short to explain the business need, expected users, or operational value.",
        )
    return JustificationAnalysis(
        is_poor=False,
        reason="The justification gives enough detail about the business need to evaluate the request.",
    )
