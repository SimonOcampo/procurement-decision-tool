from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx

from app import pricing_analyzer
from app.pricing_analyzer import analyze_price, analyze_price_details


class _Response:
    def __init__(self, payload: dict, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code < 400:
            return

        request = httpx.Request("GET", "https://example.test")
        response = httpx.Response(self.status_code, request=request)
        raise httpx.HTTPStatusError("Pricing provider failed.", request=request, response=response)

    def json(self) -> dict:
        return self._payload


def _settings(provider: str = "dummyjson", serpapi_api_key: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        pricing_provider=provider,
        serpapi_api_key=serpapi_api_key,
        pricing_lookup_timeout_seconds=1.5,
        pricing_cache_ttl_seconds=3600,
    )


class PricingAnalyzerTests(unittest.TestCase):
    def setUp(self) -> None:
        pricing_analyzer._CACHE.clear()

    def _run(self, awaitable):
        return asyncio.run(awaitable)

    def test_dummyjson_provider_returns_pricing_signal(self) -> None:
        response = _Response({"products": [{"title": "Demo Laptop", "price": 1000.0}]})

        with (
            patch("app.pricing_analyzer.get_settings", return_value=_settings()),
            patch("httpx.AsyncClient.get", new=AsyncMock(return_value=response)) as get_mock,
        ):
            analysis = self._run(analyze_price_details("laptop", 1100.0))
            signal = self._run(analyze_price("laptop", 1100.0))

        self.assertEqual(analysis["signal"], "good")
        self.assertEqual(signal, "good")
        self.assertEqual(analysis["source"], "dummyjson")
        self.assertEqual(analysis["matched_item_name"], "Demo Laptop")
        self.assertEqual(analysis["market_price"], 1000.0)
        self.assertEqual(
            analysis["market_price_range"],
            {"low": 1000.0, "median": 1000.0, "high": 1000.0, "sample_size": 1},
        )
        self.assertEqual(get_mock.await_count, 1)

    def test_serpapi_provider_returns_median_shopping_price(self) -> None:
        response = _Response(
            {
                "shopping_results": [
                    {"title": "Dell Latitude Laptop", "source": "Dell", "extracted_price": 1000.0},
                    {"title": "Dell Latitude Laptop", "source": "CDW", "extracted_price": 1200.0},
                    {"title": "Dell Latitude Laptop", "source": "Amazon", "extracted_price": 1400.0},
                ]
            }
        )

        with (
            patch("app.pricing_analyzer.get_settings", return_value=_settings("serpapi", "test-key")),
            patch("httpx.AsyncClient.get", new=AsyncMock(return_value=response)) as get_mock,
        ):
            analysis = self._run(analyze_price_details("Dell laptop", 1500.0))

        self.assertEqual(analysis["signal"], "above")
        self.assertEqual(analysis["source"], "serpapi_google_shopping")
        self.assertEqual(analysis["matched_item_name"], "Dell Latitude Laptop")
        self.assertEqual(analysis["market_price"], 1200.0)
        self.assertEqual(
            analysis["market_price_range"],
            {"low": 1000.0, "median": 1200.0, "high": 1400.0, "sample_size": 3},
        )
        self.assertEqual(len(analysis["matched_items"]), 3)
        self.assertEqual(get_mock.await_args.args[0], "https://serpapi.com/search")
        self.assertEqual(get_mock.await_args.kwargs["params"]["engine"], "google_shopping")
        self.assertEqual(get_mock.await_args.kwargs["params"]["q"], "Dell laptop")

    def test_serpapi_filters_invalid_and_used_offers(self) -> None:
        response = _Response(
            {
                "shopping_results": [
                    {"title": "Dell Laptop Refurbished", "source": "Seller A", "extracted_price": 300.0},
                    {"title": "Dell Laptop Open Box", "source": "Seller B", "extracted_price": 400.0},
                    {"title": "Dell Laptop", "source": "Seller C", "extracted_price": None},
                    {"title": "Dell Laptop New", "source": "Seller D", "extracted_price": 1000.0},
                    {"title": "Dell Laptop New", "source": "Seller E", "extracted_price": 1100.0},
                ]
            }
        )

        with (
            patch("app.pricing_analyzer.get_settings", return_value=_settings("serpapi", "test-key")),
            patch("httpx.AsyncClient.get", new=AsyncMock(return_value=response)),
        ):
            analysis = self._run(analyze_price_details("Dell laptop", 1050.0))

        self.assertEqual(analysis["signal"], "good")
        self.assertEqual(analysis["market_price"], 1050.0)
        self.assertEqual(
            analysis["market_price_range"],
            {"low": 1000.0, "median": 1050.0, "high": 1100.0, "sample_size": 2},
        )
        self.assertEqual([item["source"] for item in analysis["matched_items"]], ["Seller D", "Seller E"])

    def test_missing_serpapi_key_falls_back_to_dummyjson(self) -> None:
        response = _Response({"products": [{"title": "Fallback Laptop", "price": 900.0}]})

        with (
            patch("app.pricing_analyzer.get_settings", return_value=_settings("serpapi", None)),
            patch("httpx.AsyncClient.get", new=AsyncMock(return_value=response)) as get_mock,
        ):
            analysis = self._run(analyze_price_details("laptop", 1000.0))

        self.assertEqual(analysis["signal"], "good")
        self.assertEqual(analysis["source"], "dummyjson")
        self.assertEqual(analysis["matched_item_name"], "Fallback Laptop")
        self.assertEqual(get_mock.await_count, 1)
        self.assertIn("dummyjson.com", get_mock.await_args.args[0])

    def test_serpapi_timeout_falls_back_to_dummyjson(self) -> None:
        fallback_response = _Response({"products": [{"title": "Fallback Laptop", "price": 900.0}]})
        get_mock = AsyncMock(side_effect=[httpx.ReadTimeout("timeout"), fallback_response])

        with (
            patch("app.pricing_analyzer.get_settings", return_value=_settings("serpapi", "test-key")),
            patch("httpx.AsyncClient.get", new=get_mock),
            patch("app.pricing_analyzer.logger.warning"),
        ):
            analysis = self._run(analyze_price_details("laptop", 1000.0))

        self.assertEqual(analysis["signal"], "good")
        self.assertEqual(analysis["source"], "dummyjson")
        self.assertEqual(get_mock.await_count, 2)
        self.assertEqual(get_mock.await_args_list[0].args[0], "https://serpapi.com/search")
        self.assertIn("dummyjson.com", get_mock.await_args_list[1].args[0])

    def test_serpapi_and_dummyjson_no_match_returns_unknown_reason(self) -> None:
        get_mock = AsyncMock(
            side_effect=[
                _Response({"shopping_results": []}),
                _Response({"products": []}),
            ]
        )

        with (
            patch("app.pricing_analyzer.get_settings", return_value=_settings("serpapi", "test-key")),
            patch("httpx.AsyncClient.get", new=get_mock),
        ):
            analysis = self._run(analyze_price_details("unmatched procurement item", 1000.0))

        self.assertEqual(analysis["signal"], "unknown")
        self.assertEqual(analysis["source"], "dummyjson")
        self.assertIsNone(analysis["market_price"])
        self.assertIsNone(analysis["market_price_range"])
        self.assertEqual(analysis["matched_items"], [])
        self.assertIn("SerpApi did not return", analysis["reason"])
        self.assertIn("DummyJSON fallback", analysis["reason"])


if __name__ == "__main__":
    unittest.main()
