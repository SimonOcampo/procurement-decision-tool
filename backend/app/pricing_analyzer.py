from __future__ import annotations

import logging
import re
import urllib.parse
from statistics import median
from time import monotonic
from typing import Any

import httpx

from .config import get_settings

logger = logging.getLogger(__name__)

PriceAnalysis = dict[str, Any]

_CACHE: dict[str, tuple[float, PriceAnalysis]] = {}
_VALID_PROVIDERS = {"dummyjson", "serpapi"}
_SERPAPI_SOURCE = "serpapi_google_shopping"
_EXCLUDED_SERPAPI_TERMS = (
    "used",
    "refurbished",
    "renewed",
    "open box",
    "open-box",
    "pre-owned",
    "pre owned",
    "second hand",
)


async def analyze_price(item_name: str, unit_cost: float) -> str:
    """Return only the market-price signal for compatibility with existing callers."""
    analysis = await analyze_price_details(item_name, unit_cost)
    return str(analysis["signal"])


async def analyze_price_details(item_name: str, unit_cost: float) -> PriceAnalysis:
    """
    Validate pricing using the configured provider.

    DummyJSON remains the demo-safe default. SerpApi Google Shopping can be
    enabled with PRICING_PROVIDER=serpapi and SERPAPI_API_KEY, and falls back
    to DummyJSON whenever it cannot return comparable offers.
    """
    settings = get_settings()
    provider = _active_pricing_provider(settings)
    cache_key = f"{provider}|{item_name.strip().lower()}|{unit_cost:.2f}"
    cached = _CACHE.get(cache_key)
    now = monotonic()
    if cached and now - cached[0] < settings.pricing_cache_ttl_seconds:
        return cached[1]

    try:
        if provider == "serpapi":
            analysis = await _analyze_with_serpapi_or_fallback(item_name, unit_cost, settings)
        else:
            analysis = await _analyze_with_dummyjson(item_name, unit_cost, settings)
    except Exception as exc:
        logger.exception("Pricing lookup failed unexpectedly for '%s': %s", item_name, exc)
        analysis = _base_analysis(item_name, unit_cost)
        analysis["reason"] = "Pricing lookup failed, so market pricing could not be verified."

    _CACHE[cache_key] = (now, analysis)
    return analysis


async def _analyze_with_serpapi_or_fallback(
    item_name: str,
    unit_cost: float,
    settings: Any,
) -> PriceAnalysis:
    """Use SerpApi Google Shopping first when configured, then fall back to DummyJSON."""
    serpapi_analysis = await _analyze_with_serpapi(item_name, unit_cost, settings)
    if serpapi_analysis["signal"] != "unknown":
        return serpapi_analysis

    fallback_analysis = await _analyze_with_dummyjson(item_name, unit_cost, settings)
    if fallback_analysis["signal"] == "unknown":
        fallback_analysis["reason"] = (
            f"{serpapi_analysis['reason']} DummyJSON fallback also could not verify market pricing."
        )

    return fallback_analysis


async def _analyze_with_serpapi(item_name: str, unit_cost: float, settings: Any) -> PriceAnalysis:
    """Look up comparable offers through SerpApi Google Shopping."""
    analysis = _base_analysis(item_name, unit_cost)
    analysis["source"] = _SERPAPI_SOURCE

    api_key = _active_serpapi_api_key(settings)
    if api_key is None:
        analysis["reason"] = "SerpApi pricing lookup was skipped because SERPAPI_API_KEY is not configured."
        return analysis

    if not item_name.strip():
        analysis["reason"] = "SerpApi pricing lookup was skipped because the item name had no searchable terms."
        return analysis

    url = "https://serpapi.com/search"
    params = {
        "engine": "google_shopping",
        "q": item_name,
        "api_key": api_key,
        "gl": "us",
        "hl": "en",
        "device": "desktop",
    }

    try:
        response = await _get_json(url, params, settings)
        if response.get("error"):
            raise ValueError(str(response["error"]))

        offers = _valid_serpapi_offers(response.get("shopping_results", []))
        if not offers:
            analysis["reason"] = "SerpApi did not return comparable Google Shopping offers with usable prices."
            return analysis

        market_price = float(median(offer["price"] for offer in offers[:8]))
        matched_offer = min(offers, key=lambda offer: abs(offer["price"] - market_price))
        matched_name = str(matched_offer["title"])

        analysis.update(
            _comparison_payload(
                source=_SERPAPI_SOURCE,
                matched_name=matched_name,
                unit_cost=unit_cost,
                market_price=market_price,
                market_price_range=_market_price_range(offers[:8]),
                matched_items=offers[:5],
            )
        )
        logger.info("Found SerpApi Google Shopping median price for '%s': $%.2f", item_name, market_price)
        return analysis
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
        logger.warning("SerpApi pricing lookup failed for '%s': %s", item_name, exc)
        analysis["reason"] = "SerpApi pricing lookup failed, so DummyJSON fallback will be used."
        return analysis


async def _analyze_with_dummyjson(item_name: str, unit_cost: float, settings: Any) -> PriceAnalysis:
    """Look up a comparable product through DummyJSON for demo-safe pricing data."""
    analysis = _base_analysis(item_name, unit_cost)
    analysis["source"] = "dummyjson"

    query = urllib.parse.quote_plus(item_name)
    url = f"https://dummyjson.com/products/search?q={query}"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
    }

    try:
        response = await _get_json(url, None, settings, headers=headers)
        products = response.get("products", [])
        matched_product = _first_product_with_price(products)

        if matched_product is None:
            analysis["reason"] = "No comparable product was found by the DummyJSON pricing lookup."
            return analysis

        market_price = _product_price(matched_product)
        matched_name = str(matched_product.get("title") or matched_product.get("name") or item_name)
        analysis.update(
            _comparison_payload(
                source="dummyjson",
                matched_name=matched_name,
                unit_cost=unit_cost,
                market_price=market_price,
                market_price_range=_single_price_range(market_price),
                matched_items=[
                    {
                        "title": matched_name,
                        "source": "DummyJSON",
                        "price": round(market_price, 2),
                    }
                ],
            )
        )
        logger.info("Found DummyJSON market price for '%s': $%.2f", item_name, market_price)
        return analysis
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
        logger.warning("DummyJSON pricing lookup failed for '%s': %s", item_name, exc)
        analysis["reason"] = "DummyJSON pricing lookup failed, so market pricing could not be verified."
        return analysis


async def _get_json(
    url: str,
    params: dict[str, str] | None,
    settings: Any,
    *,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Return JSON from a pricing API using the configured strict timeout."""
    timeout = httpx.Timeout(
        settings.pricing_lookup_timeout_seconds,
        connect=min(settings.pricing_lookup_timeout_seconds, 0.8),
    )
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.get(url, params=params, headers=headers)
        response.raise_for_status()
        data = response.json()

    if not isinstance(data, dict):
        raise ValueError("Pricing provider returned a non-object JSON payload.")
    return data


def _comparison_payload(
    *,
    source: str,
    matched_name: str,
    unit_cost: float,
    market_price: float,
    market_price_range: dict[str, float | int] | None = None,
    matched_items: list[dict[str, Any]] | None = None,
) -> PriceAnalysis:
    """Return the shared pricing comparison payload for a matched product."""
    percent_difference = ((unit_cost - market_price) / market_price) * 100 if market_price > 0 else None
    signal = "above" if unit_cost > (market_price * 1.20) else "good"

    return {
        "signal": signal,
        "source": source,
        "matched_item_name": matched_name,
        "market_price": round(market_price, 2),
        "market_price_range": market_price_range,
        "matched_items": matched_items or [],
        "percent_difference": round(percent_difference, 2) if percent_difference is not None else None,
        "reason": _pricing_reason(signal, unit_cost, market_price, percent_difference, matched_name),
    }


def _base_analysis(item_name: str, unit_cost: float) -> PriceAnalysis:
    """Return the default pricing analysis payload."""
    return {
        "signal": "unknown",
        "requested_item_name": item_name,
        "requested_unit_cost": round(unit_cost, 2),
        "source": None,
        "matched_item_name": None,
        "market_price": None,
        "market_price_range": None,
        "matched_items": [],
        "percent_difference": None,
        "reason": "Market pricing could not be verified.",
    }


def _valid_serpapi_offers(results: Any) -> list[dict[str, Any]]:
    """Return clean Google Shopping offers with positive one-time prices."""
    if not isinstance(results, list):
        return []

    offers: list[dict[str, Any]] = []
    for result in results:
        if not isinstance(result, dict) or _is_excluded_serpapi_result(result):
            continue

        price = result.get("extracted_price")
        try:
            numeric_price = float(price)
        except (TypeError, ValueError):
            continue

        if numeric_price <= 0:
            continue

        title = str(result.get("title") or "").strip()
        if not title:
            continue

        source = str(result.get("source") or "Unknown seller").strip()
        offers.append(
            {
                "title": title,
                "source": source,
                "price": round(numeric_price, 2),
            }
        )

    return offers


def _is_excluded_serpapi_result(result: dict[str, Any]) -> bool:
    """Return whether a Shopping result is not comparable to a new one-time purchase."""
    searchable_parts = [
        result.get("title"),
        result.get("second_hand_condition"),
        result.get("tag"),
        result.get("snippet"),
    ]
    extensions = result.get("extensions")
    if isinstance(extensions, list):
        searchable_parts.extend(extensions)

    normalized = _normalize_text(" ".join(str(part) for part in searchable_parts if part))
    if any(term in normalized for term in _EXCLUDED_SERPAPI_TERMS):
        return True

    return isinstance(result.get("installment"), dict) and result.get("extracted_price") is None


def _market_price_range(offers: list[dict[str, Any]]) -> dict[str, float | int] | None:
    """Return low, median, high, and sample size for accepted offers."""
    prices = sorted(float(offer["price"]) for offer in offers if float(offer["price"]) > 0)
    if not prices:
        return None

    return {
        "low": round(prices[0], 2),
        "median": round(float(median(prices)), 2),
        "high": round(prices[-1], 2),
        "sample_size": len(prices),
    }


def _single_price_range(price: float) -> dict[str, float | int]:
    """Return a range payload for providers that expose one comparable price."""
    rounded_price = round(price, 2)
    return {
        "low": rounded_price,
        "median": rounded_price,
        "high": rounded_price,
        "sample_size": 1,
    }


def _first_product_with_price(products: Any) -> dict[str, Any] | None:
    """Return the first provider result with a positive numeric price."""
    if not isinstance(products, list):
        return None

    for product in products:
        if not isinstance(product, dict):
            continue

        price = _product_price(product)
        if price > 0:
            return product

    return None


def _product_price(product: dict[str, Any]) -> float:
    """Return the sale price when present, otherwise the regular/list price."""
    for field_name in ("salePrice", "price", "regularPrice"):
        value = product.get(field_name)
        if value is None:
            continue

        try:
            price = float(value)
        except (TypeError, ValueError):
            continue

        if price > 0:
            return price

    return 0.0


def _active_pricing_provider(settings: Any) -> str:
    """Return a supported provider name from settings."""
    provider = getattr(settings, "active_pricing_provider", None)
    if provider is None:
        provider = getattr(settings, "pricing_provider", "dummyjson")

    provider = str(provider).strip().lower()
    if provider in _VALID_PROVIDERS:
        return provider
    return "dummyjson"


def _active_serpapi_api_key(settings: Any) -> str | None:
    """Return a usable SerpApi key from settings."""
    api_key = getattr(settings, "active_serpapi_api_key", None)
    if api_key is None:
        api_key = getattr(settings, "serpapi_api_key", None)

    if api_key is None:
        return None

    key = str(api_key).strip()
    if not key or key == "your-serpapi-api-key":
        return None

    return key


def _normalize_text(value: str) -> str:
    """Normalize text for case-insensitive comparisons."""
    return re.sub(r"\s+", " ", value.strip().lower())


def _pricing_reason(
    signal: str,
    unit_cost: float,
    market_price: float,
    percent_difference: float | None,
    matched_name: str,
) -> str:
    """Build a concise explanation of the pricing comparison."""
    if percent_difference is None:
        return "Pricing was compared to a matched market item."

    direction = "above" if percent_difference >= 0 else "below"
    percent = abs(percent_difference)
    return (
        f"The requested unit price ${unit_cost:,.2f} is {percent:.1f}% {direction} "
        f"the matched market price ${market_price:,.2f} for {matched_name}."
    )
