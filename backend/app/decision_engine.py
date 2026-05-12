from __future__ import annotations

import asyncio
import math
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from .models import BusinessImpact, DecisionResult
from .schemas import SubmissionCreate


MarketPriceSignal = Literal["above", "good", "unknown"]


@dataclass(slots=True)
class _PriceIncreaseAnalysis:
    percent: Decimal | None
    is_above_cpi: bool
    display_value: str


@dataclass(slots=True)
class _EvaluationContext:
    score: int = 0
    hard_reject: bool = False
    mandatory_review: bool = False
    approval_candidate: bool = False
    reasons: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    score_breakdown: list[dict[str, int | str]] = field(default_factory=list)

    def reject(self, reason: str) -> None:
        """Record a hard-reject reason for the current evaluation."""
        self.hard_reject = True
        self.reasons.append(reason)

    def review(self, reason: str) -> None:
        """Record a mandatory-review reason for the current evaluation."""
        self.mandatory_review = True
        self.reasons.append(reason)

    def approve_candidate_reason(self, reason: str) -> None:
        """Record that the submission is eligible for rule-based approval."""
        self.approval_candidate = True
        self.reasons.append(reason)

    def note(self, reason: str) -> None:
        """Append an explanatory note to the evaluation reasoning."""
        self.reasons.append(reason)

    def flag(self, value: str) -> None:
        """Add a unique pricing or review flag to the evaluation."""
        if value not in self.flags:
            self.flags.append(value)

    def add_score(self, factor: str, points: int, reason: str | None = None) -> None:
        """Apply a score adjustment and record its audit explanation."""
        self.score += points
        self.score_breakdown.append({"factor": factor, "points": points})

        if reason is not None:
            self.reasons.append(reason)
            return

        sign = "+" if points >= 0 else ""
        self.reasons.append(f"({sign}{points}) {factor.capitalize()}.")


@dataclass(slots=True)
class DecisionEngine:
    """Rule-based and score-based procurement decision engine."""

    low_cost_threshold: float = 1_000.0
    high_cost_threshold: float = 10_000.0
    cpi_threshold_percent: float = 8.0
    high_cost_per_user_threshold: float = 1_000.0
    renewal_cycle_review_threshold: int = 2
    max_reasoning_length: int = 5_000
    as_of_date: date | None = None

    low_usage_terms: tuple[str, ...] = (
        "low", "limited", "minimal", "rare", "rarely", "occasional",
        "none", "no usage", "unknown", "n/a", "na", "not sure",
    )
    unclear_terms: tuple[str, ...] = (
        "unclear", "unknown", "tbd", "to be determined", "none",
        "n/a", "na", "not sure", "unsure",
    )
    above_market_terms: tuple[str, ...] = (
        "above market", "over market", "higher than market",
        "premium pricing", "expensive compared",
    )
    good_market_terms: tuple[str, ...] = (
        "below market", "at market", "market rate", "competitive price",
        "competitive pricing", "discounted", "good market price",
    )
    no_usage_justification_terms: tuple[str, ...] = (
        "none", "no usage", "unknown", "n/a", "na",
        "not sure", "tbd", "to be determined",
    )

    def __post_init__(self) -> None:
        """Validate engine configuration before evaluating submissions."""
        for field_name in (
            "low_cost_threshold",
            "high_cost_threshold",
            "cpi_threshold_percent",
            "high_cost_per_user_threshold",
        ):
            value = getattr(self, field_name)
            if not self._is_finite_number(value):
                raise ValueError(f"{field_name} must be finite.")

        if self.low_cost_threshold < 0:
            raise ValueError("low_cost_threshold cannot be negative.")
        if self.high_cost_threshold <= self.low_cost_threshold:
            raise ValueError("high_cost_threshold must exceed low_cost_threshold.")
        if self.cpi_threshold_percent < 0:
            raise ValueError("cpi_threshold_percent cannot be negative.")
        if self.high_cost_per_user_threshold < 0:
            raise ValueError("high_cost_per_user_threshold cannot be negative.")
        if self.renewal_cycle_review_threshold < 1:
            raise ValueError("renewal_cycle_review_threshold must be at least 1.")
        if self.max_reasoning_length < 120:
            raise ValueError("max_reasoning_length is too small for audit explanations.")

    async def evaluate(self, submission: SubmissionCreate) -> dict[str, Any]:
        """Evaluate a procurement submission and return decision metadata."""
        ctx = _EvaluationContext()

        if not self._validate_numeric_inputs(submission, ctx):
            decision, final_reason = self._resolve_decision(ctx)
            ctx.note(final_reason)
            return await self._build_result(decision, ctx, submission, None, None, None)

        total_cost = self._to_decimal(submission.total_cost)
        cost_per_user = self._to_decimal(submission.cost_per_user)
        price_increase = self._price_increase_analysis(submission)

        from .justification_analyzer import analyze_justification_details
        market_price_analysis, justification_analysis = await asyncio.gather(
            self._market_price_analysis(submission),
            analyze_justification_details(
                submission.item_service_name,
                submission.reason_for_purchase,
            ),
        )
        market_price_signal = str(market_price_analysis["signal"])
        has_poor_justification = justification_analysis.is_poor

        self._apply_core_rules(submission, total_cost, ctx)
        self._apply_renewal_rules(submission, price_increase, ctx)
        self._apply_cpi_rules(price_increase, ctx)
        self._apply_cost_value_rules(submission, total_cost, cost_per_user, ctx)
        self._apply_scoring_rules(
            submission, total_cost, price_increase, market_price_signal, has_poor_justification, ctx
        )

        decision, final_reason = self._resolve_decision(ctx)
        ctx.note(final_reason)

        return await self._build_result(
            decision,
            ctx,
            submission,
            price_increase,
            market_price_analysis,
            justification_analysis,
        )

    def _apply_core_rules(
        self,
        submission: SubmissionCreate,
        total_cost: Decimal,
        ctx: _EvaluationContext,
    ) -> None:
        """Apply baseline procurement rules for justification, vendor, and cost."""
        missing_justification = self._is_blank(submission.reason_for_purchase)
        unclear_deliverables = self._is_unclear(submission.deliverables_received)
        no_vendor = not submission.vendor_selected or self._is_blank(submission.vendor_name)

        if missing_justification:
            ctx.reject("Missing business justification — rejection required.")

        if no_vendor and unclear_deliverables:
            ctx.reject("No vendor selected and deliverables are unclear — rejection required.")
        elif no_vendor:
            ctx.reject("No vendor selected — rejection required.")
        elif unclear_deliverables:
            ctx.reject("Deliverables are unclear — rejection required.")

        low_threshold = self._to_decimal(self.low_cost_threshold)
        high_threshold = self._to_decimal(self.high_cost_threshold)

        if total_cost < low_threshold and submission.is_budgeted:
            ctx.approve_candidate_reason(
                f"Total cost ({self._format_money(total_cost)}) is below {self._format_money(low_threshold)} "
                f"and budgeted — eligible for approval."
            )
        elif low_threshold <= total_cost < high_threshold:
            ctx.review(
                f"Total cost ({self._format_money(total_cost)}) falls between {self._format_money(low_threshold)} "
                f"and {self._format_money(high_threshold)} — review required."
            )
        elif total_cost >= high_threshold:
            ctx.review(
                f"Total cost ({self._format_money(total_cost)}) exceeds {self._format_money(high_threshold)} "
                f"— review or escalation required."
            )

    def _apply_renewal_rules(
        self,
        submission: SubmissionCreate,
        price_increase: _PriceIncreaseAnalysis,
        ctx: _EvaluationContext,
    ) -> None:
        """Apply renewal-specific rules for usage, dates, cycles, and increases."""
        if not submission.is_renewal:
            return

        today = self._today()

        if self._has_no_usage_justification(submission.usage_volume):
            ctx.reject("Renewal has no usage justification — rejection required.")

        if price_increase.is_above_cpi:
            ctx.review(
                f"Renewal price increase ({price_increase.display_value}) exceeds CPI threshold "
                f"({self._format_percent(self._cpi_threshold())}) — review required."
            )

        if submission.original_contract_start_date is not None and submission.original_contract_start_date > today:
            ctx.review("Original contract start date is in the future — review required.")

        if submission.last_renewal_date is not None and submission.last_renewal_date > today:
            ctx.review("Last renewal date is in the future — review required.")

        renewal_cycles = self._renewal_cycle_count(submission, today)
        if renewal_cycles >= self.renewal_cycle_review_threshold:
            ctx.review(
                f"{renewal_cycles} renewal cycles elapsed with no renegotiation evidence — review required."
            )

        if submission.last_renewal_date is not None and submission.last_renewal_date <= today:
            months_since_last_renewal = self._months_between(submission.last_renewal_date, today)
            if months_since_last_renewal > 12:
                ctx.flag("should_be_renegotiated")
                ctx.note(
                    f"Last renewal was {months_since_last_renewal} months ago — renegotiation recommended."
                )

    def _apply_cpi_rules(self, price_increase: _PriceIncreaseAnalysis, ctx: _EvaluationContext) -> None:
        """Apply CPI threshold review and flag rules for renewal increases."""
        if not price_increase.is_above_cpi:
            return

        ctx.flag("excessive_price_increase")
        ctx.review(
            f"Price increase ({price_increase.display_value}) exceeds CPI threshold "
            f"({self._format_percent(self._cpi_threshold())}) — flagged as excessive, review required."
        )

    def _apply_cost_value_rules(
        self,
        submission: SubmissionCreate,
        total_cost: Decimal,
        cost_per_user: Decimal,
        ctx: _EvaluationContext,
    ) -> None:
        """Apply cost-versus-value rules using total cost and cost per user."""
        high_cost = total_cost >= self._to_decimal(self.high_cost_threshold)
        high_cost_per_user = cost_per_user >= self._to_decimal(self.high_cost_per_user_threshold)
        low_usage = self._has_low_or_missing_usage(submission.usage_volume)

        if high_cost_per_user and low_usage:
            if submission.business_impact == BusinessImpact.NICE_TO_HAVE or not submission.is_budgeted:
                ctx.reject(
                    f"Cost per user ({self._format_money(cost_per_user)}) is high with low/missing usage "
                    "— rejection required."
                )
            else:
                ctx.review(
                    f"Cost per user ({self._format_money(cost_per_user)}) is high with low/missing usage "
                    "— review required."
                )

        if submission.business_impact == BusinessImpact.NICE_TO_HAVE and high_cost:
            ctx.reject("Nice-to-have request with high cost — rejection required.")

    def _apply_scoring_rules(
        self,
        submission: SubmissionCreate,
        total_cost: Decimal,
        price_increase: _PriceIncreaseAnalysis,
        market_price_signal: MarketPriceSignal,
        has_poor_justification: bool,
        ctx: _EvaluationContext,
    ) -> None:
        """Apply additive scoring rules after mandatory rule checks."""
        if submission.is_budgeted:
            ctx.add_score("budgeted request", 2)

        if submission.business_impact == BusinessImpact.REVENUE_GENERATING:
            ctx.add_score(
                "revenue-generating business impact",
                3,
                "(+3) Revenue-generating impact — increases approval likelihood.",
            )
        elif submission.business_impact == BusinessImpact.COST_SAVING:
            ctx.add_score("cost-saving business impact", 2)

        if total_cost >= self._to_decimal(self.high_cost_threshold):
            ctx.add_score("high cost", -2)

        if price_increase.is_above_cpi:
            ctx.add_score("above-CPI price increase", -2)

        if has_poor_justification:
            ctx.add_score("poor justification", -3)

        if market_price_signal == "above":
            ctx.add_score("above-market price", -2)
        elif market_price_signal == "good":
            ctx.add_score("good market price", 2)

    def _resolve_decision(self, ctx: _EvaluationContext) -> tuple[DecisionResult, str]:
        """Resolve the final decision from hard rules, review rules, and score."""
        if ctx.hard_reject:
            return DecisionResult.REJECT, f"Final: Rejected (score: {ctx.score}) — hard-reject rule(s) triggered."

        if ctx.mandatory_review:
            return DecisionResult.REVIEW, f"Final: Review required (score: {ctx.score}) — mandatory-review rule(s) triggered."

        if ctx.approval_candidate and ctx.score >= 0:
            return DecisionResult.APPROVE, (
                f"Final: Approved (score: {ctx.score}) — low-cost budgeted rule satisfied."
            )

        decision = self._decision_from_score(ctx.score)
        return decision, f"Final: {decision.value.capitalize()} (score: {ctx.score}) — determined by score bands."

    def _decision_from_score(self, score: int) -> DecisionResult:
        """Map the numeric score to its configured decision band."""
        if score >= 3:
            return DecisionResult.APPROVE
        if score >= 0:
            return DecisionResult.REVIEW
        return DecisionResult.REJECT

    def _price_increase_analysis(self, submission: SubmissionCreate) -> _PriceIncreaseAnalysis:
        """Calculate renewal price increase metadata for rule evaluation."""
        if submission.previous_cost is None or submission.current_cost is None:
            return _PriceIncreaseAnalysis(None, False, "not available")

        previous_cost = self._to_decimal(submission.previous_cost)
        current_cost = self._to_decimal(submission.current_cost)

        if previous_cost == 0:
            if current_cost > 0:
                return _PriceIncreaseAnalysis(
                    None,
                    True,
                    f"undefined increase from {self._format_money(previous_cost)} to {self._format_money(current_cost)}",
                )
            return _PriceIncreaseAnalysis(Decimal("0"), False, "0.00%")

        percent = ((current_cost - previous_cost) / previous_cost) * Decimal("100")
        return _PriceIncreaseAnalysis(
            percent,
            percent > self._cpi_threshold(),
            self._format_percent(percent),
        )

    def _renewal_cycle_count(self, submission: SubmissionCreate, today: date) -> int:
        """Return elapsed renewal cycles from contract start through today."""
        if submission.original_contract_start_date is None or submission.contract_length_months is None:
            return 0
        if submission.contract_length_months <= 0 or submission.original_contract_start_date > today:
            return 0

        months_since_start = self._months_between(submission.original_contract_start_date, today)
        return months_since_start // submission.contract_length_months

    def _months_between(self, start: date, end: date) -> int:
        """Return the full calendar months elapsed between two dates."""
        if start > end:
            return 0

        months = (end.year - start.year) * 12 + (end.month - start.month)
        if end.day < start.day:
            months -= 1
        return max(months, 0)

    async def _market_price_analysis(self, submission: SubmissionCreate) -> dict[str, Any]:
        """Infer market pricing signal from external API, then submission text fields."""
        from .pricing_analyzer import analyze_price_details

        # 1. Attempt external API lookup first
        analysis = await analyze_price_details(submission.item_service_name, float(submission.unit_cost))
        if analysis["signal"] != "unknown":
            return analysis

        # 2. Fallback to NLP text analysis if scrape fails
        text = " ".join(
            (
                submission.description,
                submission.reason_for_purchase,
                submission.service_purpose,
                submission.deliverables_received,
                submission.usage_volume or "",
            )
        )

        if self._contains_term(text, self.above_market_terms):
            return {
                **analysis,
                "signal": "above",
                "source": "submission_text",
                "reason": "Submission text indicates the price is above market.",
            }
        if self._contains_term(text, self.good_market_terms):
            return {
                **analysis,
                "signal": "good",
                "source": "submission_text",
                "reason": "Submission text indicates the price is competitive or at market.",
            }
        return analysis

    def _has_low_or_missing_usage(self, value: str | None) -> bool:
        """Return whether usage information is absent or indicates low usage."""
        return self._is_blank(value) or self._contains_term(value, self.low_usage_terms)

    def _has_no_usage_justification(self, value: str | None) -> bool:
        """Return whether usage justification is absent or explicitly unavailable."""
        return self._is_blank(value) or self._contains_term(value, self.no_usage_justification_terms)

    def _is_unclear(self, value: str | None) -> bool:
        """Return whether a text value is blank or contains unclear language."""
        return self._is_blank(value) or self._contains_term(value, self.unclear_terms)

    def _validate_numeric_inputs(self, submission: SubmissionCreate, ctx: _EvaluationContext) -> bool:
        """Validate numeric submission inputs before Decimal conversion."""
        valid = True

        if not isinstance(submission.quantity, int) or submission.quantity <= 0:
            ctx.reject("Invalid quantity — rejection required.")
            valid = False

        if not isinstance(submission.number_of_users, int) or submission.number_of_users <= 0:
            ctx.reject("Invalid number of users — rejection required.")
            valid = False

        if not valid:
            return False

        try:
            numeric_values = {
                "unit_cost": submission.unit_cost,
                "total_cost": submission.total_cost,
                "cost_per_user": submission.cost_per_user,
            }
        except (ArithmeticError, TypeError, ValueError, OverflowError):
            ctx.reject("Derived cost values could not be evaluated — rejection required.")
            return False

        if submission.previous_cost is not None:
            numeric_values["previous_cost"] = submission.previous_cost
        if submission.current_cost is not None:
            numeric_values["current_cost"] = submission.current_cost

        for field_name, value in numeric_values.items():
            if not self._is_finite_number(value):
                ctx.reject(f"{field_name} must be finite — rejection required.")
                valid = False
            elif value < 0:
                ctx.reject(f"{field_name} cannot be negative — rejection required.")
                valid = False

        return valid

    async def _build_result(
        self,
        decision: DecisionResult,
        ctx: _EvaluationContext,
        submission: SubmissionCreate,
        price_increase: _PriceIncreaseAnalysis | None,
        market_price_analysis: dict[str, Any] | None,
        justification_analysis: Any | None,
    ) -> dict[str, Any]:
        """Build the API-facing decision result from evaluation context."""
        market_price_signal = (
            str(market_price_analysis["signal"]) if market_price_analysis is not None else "unknown"
        )
        pricing_analysis_result: dict[str, Any] = {
            "flags": list(ctx.flags),
            "market_price_signal": market_price_signal,
            "market_price_analysis": market_price_analysis or {},
            "score_breakdown": list(ctx.score_breakdown),
            "justification_analysis": (
                justification_analysis.model_dump() if justification_analysis is not None else {}
            ),
            "cpi_threshold_percent": self._format_percent(self._cpi_threshold()),
        }

        if price_increase is not None:
            pricing_analysis_result["price_increase"] = {
                "value": price_increase.display_value,
                "above_cpi": price_increase.is_above_cpi,
            }

        return {
            "decision_result": decision.value,
            "score": ctx.score,
            "reasoning": await self._format_reasoning(
                decision,
                ctx,
                submission,
                market_price_analysis,
                justification_analysis,
            ),
            "pricing_analysis_result": pricing_analysis_result,
        }

    def _contains_term(self, value: str, terms: tuple[str, ...]) -> bool:
        """Return whether normalized text contains any configured term."""
        normalized_value = self._normalize_text(value)
        tokens = set(re.findall(r"[a-z0-9]+", normalized_value))

        for term in terms:
            normalized_term = self._normalize_text(term)

            if normalized_term == "n/a":
                if re.search(r"(?<!\w)n\s*/\s*a(?!\w)", normalized_value):
                    return True
                continue

            if " " in normalized_term:
                pattern = r"\b" + re.escape(normalized_term).replace(r"\ ", r"\s+") + r"\b"
                if re.search(pattern, normalized_value):
                    return True
                continue

            if normalized_term in tokens:
                return True

        return False

    async def _format_reasoning(
        self,
        decision: DecisionResult,
        ctx: _EvaluationContext,
        submission: SubmissionCreate,
        market_price_analysis: dict[str, Any] | None,
        justification_analysis: Any | None,
    ) -> str:
        """Format reasoning notes as a concise user-facing paragraph."""
        fallback_message = self._fallback_reasoning(
            ctx,
            submission,
            market_price_analysis,
            justification_analysis,
        )

        from .decision_messenger import draft_decision_message

        reasoning = await draft_decision_message(
            decision=decision.value,
            score=ctx.score,
            item_name=submission.item_service_name,
            reasoning_notes=list(ctx.reasons),
            score_breakdown=list(ctx.score_breakdown),
            pricing_analysis=market_price_analysis or {},
            justification_analysis=(
                justification_analysis.model_dump() if justification_analysis is not None else {}
            ),
            fallback_message=fallback_message,
        )
        reasoning = self._include_required_flag_reasoning(reasoning, ctx)

        if len(reasoning) <= self.max_reasoning_length:
            return reasoning
        return reasoning[: self.max_reasoning_length - 3].rstrip() + "..."

    def _fallback_reasoning(
        self,
        ctx: _EvaluationContext,
        submission: SubmissionCreate,
        market_price_analysis: dict[str, Any] | None,
        justification_analysis: Any | None,
    ) -> str:
        """Build a deterministic paragraph if Gemini is unavailable or slow."""
        item_name = submission.item_service_name
        display_item_name = item_name[:1].upper() + item_name[1:]
        applied_factors = {str(entry["factor"]) for entry in ctx.score_breakdown if "factor" in entry}
        rule_notes = [
            self._normalize_reason_note(reason)
            for reason in ctx.reasons
            if reason and not reason.startswith("Final:") and not re.match(r"^\([+-]?\d+\)", reason)
        ]

        sentences: list[str] = []
        pricing_reason = (market_price_analysis or {}).get("reason")
        if "above-market price" in applied_factors and pricing_reason:
            sentences.append(
                f"{display_item_name} was flagged for pricing because {self._reason_fragment(str(pricing_reason))}."
            )

        justification_reason = getattr(justification_analysis, "reason", None)
        if "poor justification" in applied_factors and justification_reason:
            sentences.append(
                f"The justification was rated poor because {self._reason_fragment(str(justification_reason))}."
            )

        renegotiation_note = self._renegotiation_note(ctx)
        if renegotiation_note is not None:
            sentences.append(renegotiation_note)

        if not sentences and rule_notes:
            sentences.append(rule_notes[0])

        if "budgeted request" in applied_factors and len(applied_factors) > 1:
            sentences.append("The request being budgeted helped, but the negative factors outweighed that credit.")
        elif "budgeted request" in applied_factors:
            sentences.append("The request being budgeted supported approval.")

        if not sentences:
            sentences.append(f"{display_item_name} was evaluated against the configured procurement rules and scoring criteria.")

        return " ".join(sentences)

    def _include_required_flag_reasoning(self, reasoning: str, ctx: _EvaluationContext) -> str:
        """Append required flag explanations that the generated message omitted."""
        renegotiation_note = self._renegotiation_note(ctx)
        if renegotiation_note is None:
            return reasoning

        normalized_reasoning = self._normalize_text(reasoning)
        if "renegotiat" in normalized_reasoning:
            return reasoning

        return f"{reasoning.rstrip()} {renegotiation_note}"

    def _renegotiation_note(self, ctx: _EvaluationContext) -> str | None:
        """Return the plain-language renegotiation flag note when applicable."""
        if "should_be_renegotiated" not in ctx.flags:
            return None

        for reason in ctx.reasons:
            if "renegotiation recommended" in reason.lower():
                return self._normalize_reason_note(reason).replace(
                    "renegotiation recommended",
                    "it should be renegotiated",
                )

        return "This renewal should be renegotiated before approval."

    def _format_applied_score_factors(self, score_breakdown: list[dict[str, int | str]]) -> str:
        """Return a natural-language list of applied score factors."""
        factors = [
            f"{str(entry['factor']).replace('-', ' ')} ({int(entry['points']):+d})"
            for entry in score_breakdown
            if "factor" in entry and "points" in entry
        ]
        return self._join_phrases(factors)

    def _join_phrases(self, phrases: list[str]) -> str:
        """Join a short list of phrases in prose."""
        if not phrases:
            return ""
        if len(phrases) == 1:
            return phrases[0]
        if len(phrases) == 2:
            return f"{phrases[0]} and {phrases[1]}"
        return f"{', '.join(phrases[:-1])}, and {phrases[-1]}"

    def _normalize_reason_note(self, reason: str) -> str:
        """Normalize one audit note for use inside a paragraph."""
        cleaned = re.sub(r"\s+", " ", reason).strip()
        cleaned = cleaned.replace(" — eligible for approval", ", which supports approval eligibility")
        if cleaned.endswith((".", "!", "?")):
            return cleaned
        return f"{cleaned}."

    def _reason_fragment(self, reason: str) -> str:
        """Convert a sentence into a lower-case fragment after 'because'."""
        cleaned = re.sub(r"\s+", " ", reason).strip().rstrip(".")
        if not cleaned:
            return "the available evidence supports this factor"
        if cleaned.lower().startswith("the "):
            return "the " + cleaned[4:]
        return cleaned[0].lower() + cleaned[1:]

    def _format_money(self, value: Decimal | float | int) -> str:
        """Format a numeric value as currency for audit reasoning."""
        return f"${self._to_decimal(value):,.2f}"

    def _format_percent(self, value: Decimal) -> str:
        """Format a Decimal percentage to two fractional digits."""
        return f"{value.quantize(Decimal('0.01'))}%"

    def _cpi_threshold(self) -> Decimal:
        """Return the configured CPI threshold as a Decimal."""
        return self._to_decimal(self.cpi_threshold_percent)

    def _to_decimal(self, value: Decimal | float | int) -> Decimal:
        """Convert a numeric value to a finite Decimal."""
        try:
            result = Decimal(str(value))
        except (InvalidOperation, ValueError) as exc:
            raise ValueError(f"Invalid numeric value: {value!r}") from exc

        if not result.is_finite():
            raise ValueError(f"Numeric value must be finite: {value!r}")
        return result

    def _is_finite_number(self, value: object) -> bool:
        """Return whether a value is a finite non-boolean number."""
        if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
            return False
        try:
            return math.isfinite(float(value))
        except (OverflowError, ValueError):
            return False

    def _normalize_text(self, value: str) -> str:
        """Normalize text for case-insensitive term matching."""
        return re.sub(r"\s+", " ", value.strip().lower())

    def _is_blank(self, value: str | None) -> bool:
        """Return whether a text value is missing or only whitespace."""
        return value is None or not value.strip()

    def _today(self) -> date:
        """Return the configured evaluation date or the current date."""
        return self.as_of_date or date.today()
