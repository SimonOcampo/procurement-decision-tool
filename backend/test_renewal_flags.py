from __future__ import annotations

import asyncio
import unittest
from datetime import date
from unittest.mock import AsyncMock, patch

from app.decision_engine import DecisionEngine
from app.justification_analyzer import JustificationAnalysis
from app.schemas import SubmissionCreate
from app.services.email import _key_flags_html, _key_flags_text


def _renewal_submission(**overrides) -> SubmissionCreate:
    payload = {
        "requester_name": "Renewal Test",
        "department": "Procurement",
        "item_service_name": "Vendor management platform renewal",
        "description": "Annual renewal for a technology service used by procurement.",
        "unit_cost": 900.0,
        "quantity": 1,
        "is_renewal": True,
        "original_contract_start_date": date(2023, 1, 1),
        "last_renewal_date": date(2024, 1, 1),
        "contract_length_months": 12,
        "renewal_frequency": "annual",
        "previous_cost": 900.0,
        "current_cost": 940.0,
        "reason_for_purchase": (
            "The renewal supports procurement workflow continuity and avoids disruption "
            "to vendor review activities."
        ),
        "urgency": "medium",
        "business_impact": "operational_necessity",
        "service_purpose": "Supports procurement operations and vendor management workflows.",
        "deliverables_received": "Subscription access, support, reporting features, and user administration.",
        "number_of_users": 20,
        "usage_volume": "Used daily by procurement analysts and department approvers.",
        "is_budgeted": True,
        "vendor_selected": True,
        "vendor_name": "Renewal Vendor",
        "is_recurring_cost": True,
    }
    payload.update(overrides)
    return SubmissionCreate(**payload)


async def _fake_pricing(item_name: str, unit_cost: float) -> dict:
    return {
        "signal": "unknown",
        "requested_item_name": item_name,
        "requested_unit_cost": unit_cost,
        "source": None,
        "matched_item_name": None,
        "market_price": None,
        "market_price_range": None,
        "matched_items": [],
        "percent_difference": None,
        "reason": "Market pricing skipped for renewal flag test.",
    }


async def _fake_message(**kwargs) -> str:
    return "The request is budgeted and has enough operational context."


class RenewalFlagTests(unittest.TestCase):
    def test_renegotiation_flag_is_included_in_frontend_reasoning(self) -> None:
        engine = DecisionEngine(as_of_date=date(2026, 5, 12))

        with (
            patch("app.pricing_analyzer.analyze_price_details", new=_fake_pricing),
            patch(
                "app.justification_analyzer.analyze_justification_details",
                new=AsyncMock(
                    return_value=JustificationAnalysis(
                        is_poor=False,
                        reason="The justification gives enough detail.",
                    )
                ),
            ),
            patch("app.decision_messenger.draft_decision_message", new=_fake_message),
        ):
            result = asyncio.run(engine.evaluate(_renewal_submission()))

        self.assertEqual(result["decision_result"], "review")
        self.assertIn("should be renegotiated", result["reasoning"].lower())
        self.assertIn("should_be_renegotiated", result["pricing_analysis_result"]["flags"])

    def test_email_flags_use_readable_labels_without_yes_prefix(self) -> None:
        pricing_analysis_result = {
            "flags": ["should_be_renegotiated"],
            "price_increase": {"value": "4.44%", "above_cpi": False},
            "market_price_signal": "unknown",
            "market_price_analysis": {},
            "score_breakdown": [],
        }

        text = _key_flags_text(pricing_analysis_result)
        html = _key_flags_html(pricing_analysis_result)

        self.assertIn("Renewal issue: Should be renegotiated", text)
        self.assertIn("<strong>Renewal issue:</strong> Should be renegotiated", html)
        self.assertNotIn("Yes", text)
        self.assertNotIn("Yes", html)
        self.assertNotIn("should_be_renegotiated", text)
        self.assertNotIn("should_be_renegotiated", html)


if __name__ == "__main__":
    unittest.main()
