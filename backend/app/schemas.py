from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, computed_field, field_validator, model_validator

from .models import BusinessImpact, DecisionResult, RenewalFrequency, UrgencyLevel


ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
MediumText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]
OptionalMediumText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)] | None


class StrictSchema(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        from_attributes=True,
        populate_by_name=True,
        validate_assignment=True,
    )


class SubmissionInputBase(StrictSchema):
    # 3.1 Basic Information
    requester_name: ShortText
    department: ShortText

    # 3.2 Procurement Details
    item_service_name: MediumText
    description: LongText
    unit_cost: float = Field(..., ge=0)
    quantity: int = Field(..., gt=0)

    # 3.3 Contract & Renewal Information
    is_renewal: bool
    original_contract_start_date: date | None = None
    last_renewal_date: date | None = None
    contract_length_months: int | None = Field(default=None, gt=0)
    renewal_frequency: RenewalFrequency | None = None
    previous_cost: float | None = Field(default=None, ge=0)
    current_cost: float | None = Field(default=None, ge=0)

    # 3.4 Business Justification
    reason_for_purchase: LongText
    urgency: UrgencyLevel
    business_impact: BusinessImpact

    # 3.5 Value Assessment
    service_purpose: LongText = Field(..., description="What this service is for.")
    deliverables_received: LongText = Field(..., description="Features, deliverables, access, or other received value.")
    number_of_users: int = Field(..., gt=0)
    usage_volume: OptionalMediumText = None

    # 3.6 Risk & Compliance
    is_budgeted: bool
    vendor_selected: bool
    vendor_name: OptionalMediumText = None
    is_recurring_cost: bool

    @field_validator("usage_volume", "vendor_name", mode="before")
    @classmethod
    def empty_optional_strings_to_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def validate_conditional_fields(self) -> "SubmissionInputBase":
        if self.vendor_selected and self.vendor_name is None:
            raise ValueError("vendor_name is required when vendor_selected is true.")
        if not self.vendor_selected and self.vendor_name is not None:
            raise ValueError("vendor_name must be omitted when vendor_selected is false.")

        if self.is_renewal:
            missing_fields = [
                field_name
                for field_name in (
                    "original_contract_start_date",
                    "last_renewal_date",
                    "contract_length_months",
                    "renewal_frequency",
                    "previous_cost",
                    "current_cost",
                )
                if getattr(self, field_name) is None
            ]
            if missing_fields:
                raise ValueError(f"Renewal submissions require: {', '.join(missing_fields)}.")

        if (
            self.original_contract_start_date is not None
            and self.last_renewal_date is not None
            and self.last_renewal_date < self.original_contract_start_date
        ):
            raise ValueError("last_renewal_date cannot be before original_contract_start_date.")

        return self


class SubmissionCreate(SubmissionInputBase):
    @computed_field(return_type=float)
    @property
    def total_cost(self) -> float:
        return round(self.unit_cost * self.quantity, 2)

    @computed_field(return_type=float | None)
    @property
    def percent_increase(self) -> float | None:
        if self.previous_cost is None or self.current_cost is None or self.previous_cost == 0:
            return None
        return round(((self.current_cost - self.previous_cost) / self.previous_cost) * 100, 2)

    @computed_field(return_type=float)
    @property
    def cost_per_user(self) -> float:
        return round(self.total_cost / self.number_of_users, 2)


class SubmissionDecisionData(StrictSchema):
    decision_result: DecisionResult
    score: int
    reasoning: LongText
    pricing_analysis_result: dict[str, Any] = Field(default_factory=dict)


class SubmissionStored(SubmissionCreate, SubmissionDecisionData):
    submission_date: date


class SubmissionRead(StrictSchema):
    id: uuid.UUID
    created_at: datetime

    # 3.1 Basic Information
    requester_name: str
    department: str
    submission_date: date

    # 3.2 Procurement Details
    item_service_name: str
    description: str
    unit_cost: float
    quantity: int
    total_cost: float

    # 3.3 Contract & Renewal Information
    is_renewal: bool
    original_contract_start_date: date | None
    last_renewal_date: date | None
    contract_length_months: int | None
    renewal_frequency: RenewalFrequency | None
    previous_cost: float | None
    current_cost: float | None
    percent_increase: float | None

    # 3.4 Business Justification
    reason_for_purchase: str
    urgency: UrgencyLevel
    business_impact: BusinessImpact

    # 3.5 Value Assessment
    service_purpose: str
    deliverables_received: str
    number_of_users: int
    usage_volume: str | None
    cost_per_user: float

    # 3.6 Risk & Compliance
    is_budgeted: bool
    vendor_selected: bool
    vendor_name: str | None
    is_recurring_cost: bool

    # 7. Database Requirements
    decision_result: DecisionResult
    score: int
    reasoning: str
    pricing_analysis_result: dict[str, Any]
