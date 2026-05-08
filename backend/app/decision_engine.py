from __future__ import annotations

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

        absolute_points = abs(points)
        point_label = "point" if absolute_points == 1 else "points"
        if points >= 0:
            self.reasons.append(f"Scoring: {factor} adds {absolute_points} {point_label}.")
        else:
            self.reasons.append(f"Scoring: {factor} subtracts {absolute_points} {point_label}.")


@dataclass(slots=True)
class DecisionEngine:
    """Rule-based and score-based procurement decision engine."""

    low_cost_threshold: float = 1_000.0
    high_cost_threshold: float = 10_000.0
    cpi_threshold_percent: float = 8.0
    high_cost_per_user_threshold: float = 1_000.0
    renewal_cycle_review_threshold: int = 2
    poor_justification_min_words: int = 8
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
    vague_justification_terms: tuple[str, ...] = (
        "needed", "nice to have", "misc", "miscellaneous",
        "tbd", "asap", "important", "required",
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
        if self.poor_justification_min_words < 1:
            raise ValueError("poor_justification_min_words must be at least 1.")
        if self.max_reasoning_length < 120:
            raise ValueError("max_reasoning_length is too small for audit explanations.")

    def evaluate(self, submission: SubmissionCreate) -> dict[str, Any]:
        """Evaluate a procurement submission and return decision metadata."""
        ctx = _EvaluationContext()

        if not self._validate_numeric_inputs(submission, ctx):
            decision, final_reason = self._resolve_decision(ctx)
            ctx.note(final_reason)
            return self._build_result(decision, ctx, None, "unknown")

        total_cost = self._to_decimal(submission.total_cost)
        cost_per_user = self._to_decimal(submission.cost_per_user)
        price_increase = self._price_increase_analysis(submission)
        market_price_signal = self._market_price_signal(submission)

        self._apply_core_rules(submission, total_cost, ctx)
        self._apply_renewal_rules(submission, price_increase, ctx)
        self._apply_cpi_rules(price_increase, ctx)
        self._apply_cost_value_rules(submission, total_cost, cost_per_user, ctx)
        self._apply_scoring_rules(submission, total_cost, price_increase, market_price_signal, ctx)

        decision, final_reason = self._resolve_decision(ctx)
        ctx.note(final_reason)

        return self._build_result(decision, ctx, price_increase, market_price_signal)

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
            ctx.reject("Hard rule triggered: missing justification requires rejection.")

        if no_vendor and unclear_deliverables:
            ctx.reject("Hard rule triggered: missing vendor and unclear deliverables require rejection.")
        elif no_vendor:
            ctx.reject("Vendor transparency rule triggered: no vendor selected requires rejection.")
        elif unclear_deliverables:
            ctx.reject("Vendor transparency rule triggered: deliverables are unclear, requiring rejection.")

        low_threshold = self._to_decimal(self.low_cost_threshold)
        high_threshold = self._to_decimal(self.high_cost_threshold)

        if total_cost < low_threshold and submission.is_budgeted:
            ctx.approve_candidate_reason(
                f"Core rule triggered: total cost {self._format_money(total_cost)} is below "
                f"{self._format_money(low_threshold)} and budgeted, so the request is eligible for approval."
            )
        elif low_threshold <= total_cost < high_threshold:
            ctx.review(
                f"Core rule triggered: total cost {self._format_money(total_cost)} is between "
                f"{self._format_money(low_threshold)} and {self._format_money(high_threshold)}, requiring review."
            )
        elif total_cost >= high_threshold:
            ctx.review(
                f"Core rule triggered: total cost {self._format_money(total_cost)} is at or above "
                f"{self._format_money(high_threshold)}, requiring review or escalation."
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
            ctx.reject("Hard rule triggered: renewal has no usage justification, requiring rejection.")

        if price_increase.is_above_cpi:
            ctx.review(
                f"Renewal rule triggered: renewal price increase of {price_increase.display_value} exceeds "
                f"the CPI threshold of {self._format_percent(self._cpi_threshold())}, requiring review."
            )

        if submission.original_contract_start_date is not None and submission.original_contract_start_date > today:
            ctx.review("Renewal rule triggered: original contract start date is in the future, requiring review.")

        if submission.last_renewal_date is not None and submission.last_renewal_date > today:
            ctx.review("Renewal rule triggered: last renewal date is in the future, requiring review.")

        renewal_cycles = self._renewal_cycle_count(submission, today)
        if renewal_cycles >= self.renewal_cycle_review_threshold:
            ctx.review(
                f"Renewal rule triggered: {renewal_cycles} renewal cycles have elapsed and the schema has no "
                "renegotiation evidence field, requiring review."
            )

        if submission.last_renewal_date is not None and submission.last_renewal_date <= today:
            months_since_last_renewal = self._months_between(submission.last_renewal_date, today)
            if months_since_last_renewal > 12:
                ctx.flag("should_be_renegotiated")
                ctx.note(
                    f"Renewal flag: last renewal was {months_since_last_renewal} months ago, "
                    "so it should be renegotiated."
                )

    def _apply_cpi_rules(self, price_increase: _PriceIncreaseAnalysis, ctx: _EvaluationContext) -> None:
        """Apply CPI threshold review and flag rules for renewal increases."""
        if not price_increase.is_above_cpi:
            return

        ctx.flag("excessive_price_increase")
        ctx.review(
            f"CPI rule triggered: price increase of {price_increase.display_value} exceeds "
            f"the CPI threshold of {self._format_percent(self._cpi_threshold())}, so it is flagged as excessive "
            "and requires review."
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
                    f"Cost vs value rule triggered: cost per user {self._format_money(cost_per_user)} is high "
                    "and usage is low or missing, requiring rejection."
                )
            else:
                ctx.review(
                    f"Cost vs value rule triggered: cost per user {self._format_money(cost_per_user)} is high "
                    "and usage is low or missing, requiring review."
                )

        if submission.business_impact == BusinessImpact.NICE_TO_HAVE and high_cost:
            ctx.reject("Hard rule triggered: nice-to-have request with high cost requires rejection.")

    def _apply_scoring_rules(
        self,
        submission: SubmissionCreate,
        total_cost: Decimal,
        price_increase: _PriceIncreaseAnalysis,
        market_price_signal: MarketPriceSignal,
        ctx: _EvaluationContext,
    ) -> None:
        """Apply additive scoring rules after mandatory rule checks."""
        if submission.is_budgeted:
            ctx.add_score("budgeted request", 2)

        if submission.business_impact == BusinessImpact.REVENUE_GENERATING:
            ctx.add_score(
                "revenue-generating business impact",
                3,
                "Scoring: revenue-generating business impact adds 3 points and increases approval likelihood.",
            )
        elif submission.business_impact == BusinessImpact.COST_SAVING:
            ctx.add_score("cost-saving business impact", 2)

        if total_cost >= self._to_decimal(self.high_cost_threshold):
            ctx.add_score("high cost", -2)

        if price_increase.is_above_cpi:
            ctx.add_score("above-CPI price increase", -2)

        if self._has_poor_justification(submission.reason_for_purchase):
            ctx.add_score("poor justification", -3)

        if market_price_signal == "above":
            ctx.add_score("above-market price", -2)
        elif market_price_signal == "good":
            ctx.add_score("good market price", 2)

    def _resolve_decision(self, ctx: _EvaluationContext) -> tuple[DecisionResult, str]:
        """Resolve the final decision from hard rules, review rules, and score."""
        if ctx.hard_reject:
            return DecisionResult.REJECT, f"Final decision: reject because one or more hard-reject rules triggered; score {ctx.score}."

        if ctx.mandatory_review:
            return DecisionResult.REVIEW, f"Final decision: review because one or more mandatory-review rules triggered; score {ctx.score}."

        if ctx.approval_candidate and ctx.score >= 0:
            return DecisionResult.APPROVE, (
                f"Final decision: approve because the low-cost budgeted approval rule applies and score {ctx.score} "
                "is not negative."
            )

        decision = self._decision_from_score(ctx.score)
        return decision, f"Final decision: {decision.value} from score {ctx.score} using score bands."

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

    def _market_price_signal(self, submission: SubmissionCreate) -> MarketPriceSignal:
        """Infer market pricing signal from submission text fields."""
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
            return "above"
        if self._contains_term(text, self.good_market_terms):
            return "good"
        return "unknown"

    def _has_poor_justification(self, value: str | None) -> bool:
        """Return whether the purchase justification is missing or too vague."""
        if self._is_blank(value):
            return True

        cleaned = self._normalize_text(value)
        word_count = len(re.findall(r"[a-z0-9]+", cleaned))
        return word_count < self.poor_justification_min_words or cleaned in self.vague_justification_terms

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
            ctx.reject("Hard rule triggered: invalid quantity requires rejection.")
            valid = False

        if not isinstance(submission.number_of_users, int) or submission.number_of_users <= 0:
            ctx.reject("Hard rule triggered: invalid number_of_users requires rejection.")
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
            ctx.reject("Hard rule triggered: derived cost values could not be evaluated safely, requiring rejection.")
            return False

        if submission.previous_cost is not None:
            numeric_values["previous_cost"] = submission.previous_cost
        if submission.current_cost is not None:
            numeric_values["current_cost"] = submission.current_cost

        for field_name, value in numeric_values.items():
            if not self._is_finite_number(value):
                ctx.reject(f"Hard rule triggered: {field_name} must be finite, requiring rejection.")
                valid = False
            elif value < 0:
                ctx.reject(f"Hard rule triggered: {field_name} cannot be negative, requiring rejection.")
                valid = False

        return valid

    def _build_result(
        self,
        decision: DecisionResult,
        ctx: _EvaluationContext,
        price_increase: _PriceIncreaseAnalysis | None,
        market_price_signal: MarketPriceSignal,
    ) -> dict[str, Any]:
        """Build the API-facing decision result from evaluation context."""
        pricing_analysis_result: dict[str, Any] = {
            "flags": list(ctx.flags),
            "market_price_signal": market_price_signal,
            "score_breakdown": list(ctx.score_breakdown),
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
            "reasoning": self._format_reasoning(ctx.reasons),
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

    def _format_reasoning(self, reasons: list[str]) -> str:
        """Join and trim reasoning notes to the configured maximum length."""
        reasoning = " ".join(reason for reason in reasons if reason).strip()
        if len(reasoning) <= self.max_reasoning_length:
            return reasoning
        return reasoning[: self.max_reasoning_length - 3].rstrip() + "..."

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
