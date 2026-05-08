from __future__ import annotations

import uuid
from datetime import date, datetime
from enum import Enum as PyEnum
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Float, Integer, String, Text, func, text
from sqlalchemy import Enum as SQLAlchemyEnum
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class UrgencyLevel(str, PyEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class BusinessImpact(str, PyEnum):
    REVENUE_GENERATING = "revenue_generating"
    COST_SAVING = "cost_saving"
    OPERATIONAL_NECESSITY = "operational_necessity"
    NICE_TO_HAVE = "nice_to_have"


class RenewalFrequency(str, PyEnum):
    MONTHLY = "monthly"
    ANNUAL = "annual"
    OTHER = "other"


class DecisionResult(str, PyEnum):
    APPROVE = "approve"
    REVIEW = "review"
    REJECT = "reject"


def enum_values(enum_class: type[PyEnum]) -> list[str]:
    return [member.value for member in enum_class]


class ProcurementSubmission(Base):
    __tablename__ = "procurement_submissions"

    __table_args__ = (
        CheckConstraint("unit_cost >= 0", name="ck_submission_unit_cost_non_negative"),
        CheckConstraint("quantity > 0", name="ck_submission_quantity_positive"),
        CheckConstraint("total_cost >= 0", name="ck_submission_total_cost_non_negative"),
        CheckConstraint(
            "contract_length_months IS NULL OR contract_length_months > 0",
            name="ck_submission_contract_length_positive",
        ),
        CheckConstraint("previous_cost IS NULL OR previous_cost >= 0", name="ck_submission_previous_cost_non_negative"),
        CheckConstraint("current_cost IS NULL OR current_cost >= 0", name="ck_submission_current_cost_non_negative"),
        CheckConstraint("number_of_users > 0", name="ck_submission_number_of_users_positive"),
        CheckConstraint("cost_per_user >= 0", name="ck_submission_cost_per_user_non_negative"),
        CheckConstraint(
            "(vendor_selected = false) OR (vendor_name IS NOT NULL AND length(trim(vendor_name)) > 0)",
            name="ck_submission_vendor_name_required_when_selected",
        ),
        CheckConstraint("length(trim(requester_name)) > 0", name="ck_submission_requester_name_not_blank"),
        CheckConstraint("length(trim(department)) > 0", name="ck_submission_department_not_blank"),
        CheckConstraint("length(trim(item_service_name)) > 0", name="ck_submission_item_service_name_not_blank"),
        CheckConstraint("length(trim(description)) > 0", name="ck_submission_description_not_blank"),
        CheckConstraint("length(trim(reason_for_purchase)) > 0", name="ck_submission_reason_not_blank"),
        CheckConstraint("length(trim(service_purpose)) > 0", name="ck_submission_service_purpose_not_blank"),
        CheckConstraint("length(trim(deliverables_received)) > 0", name="ck_submission_deliverables_not_blank"),
        CheckConstraint("length(trim(reasoning)) > 0", name="ck_submission_reasoning_not_blank"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), index=True)

    # 3.1 Basic Information
    requester_name: Mapped[str] = mapped_column(String(120), nullable=False)
    department: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    submission_date: Mapped[date] = mapped_column(Date, nullable=False, server_default=text("CURRENT_DATE"), index=True)

    # 3.2 Procurement Details
    item_service_name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    unit_cost: Mapped[float] = mapped_column(Float, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    total_cost: Mapped[float] = mapped_column(Float, nullable=False)

    # 3.3 Contract & Renewal Information
    is_renewal: Mapped[bool] = mapped_column(Boolean, nullable=False)
    original_contract_start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_renewal_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    contract_length_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    renewal_frequency: Mapped[RenewalFrequency | None] = mapped_column(
        SQLAlchemyEnum(
            RenewalFrequency,
            name="renewal_frequency",
            native_enum=True,
            validate_strings=True,
            values_callable=enum_values,
        ),
        nullable=True,
    )
    previous_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    percent_increase: Mapped[float | None] = mapped_column(Float, nullable=True)

    # 3.4 Business Justification
    reason_for_purchase: Mapped[str] = mapped_column(Text, nullable=False)
    urgency: Mapped[UrgencyLevel] = mapped_column(
        SQLAlchemyEnum(
            UrgencyLevel,
            name="urgency_level",
            native_enum=True,
            validate_strings=True,
            values_callable=enum_values,
        ),
        nullable=False,
    )
    business_impact: Mapped[BusinessImpact] = mapped_column(
        SQLAlchemyEnum(
            BusinessImpact,
            name="business_impact",
            native_enum=True,
            validate_strings=True,
            values_callable=enum_values,
        ),
        nullable=False,
    )

    # 3.5 Value Assessment
    service_purpose: Mapped[str] = mapped_column(Text, nullable=False)
    deliverables_received: Mapped[str] = mapped_column(Text, nullable=False)
    number_of_users: Mapped[int] = mapped_column(Integer, nullable=False)
    usage_volume: Mapped[str | None] = mapped_column(String(255), nullable=True)
    cost_per_user: Mapped[float] = mapped_column(Float, nullable=False)

    # 3.6 Risk & Compliance
    is_budgeted: Mapped[bool] = mapped_column(Boolean, nullable=False, index=True)
    vendor_selected: Mapped[bool] = mapped_column(Boolean, nullable=False)
    vendor_name: Mapped[str | None] = mapped_column(String(200), nullable=True, index=True)
    is_recurring_cost: Mapped[bool] = mapped_column(Boolean, nullable=False, index=True)

    # 7. Database Requirements
    decision_result: Mapped[DecisionResult] = mapped_column(
        SQLAlchemyEnum(
            DecisionResult,
            name="decision_result",
            native_enum=True,
            validate_strings=True,
            values_callable=enum_values,
        ),
        nullable=False,
        index=True,
    )
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    reasoning: Mapped[str] = mapped_column(Text, nullable=False)
    pricing_analysis_result: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
