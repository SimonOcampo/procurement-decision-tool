from __future__ import annotations

import logging
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import BackgroundTasks, Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from .config import get_settings
from .database import SessionLocal, engine, get_db
from .models import Base, DecisionResult, ProcurementSubmission
from .routers.submissions import router as submissions_router
from .services.email import send_weekly_summary_email, summarize_key_flags


settings = get_settings()
logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))
logger = logging.getLogger(__name__)

scheduler_timezone = ZoneInfo(settings.scheduler_timezone)
scheduler = AsyncIOScheduler(timezone=scheduler_timezone)


def _active_key_flags(pricing_analysis_result: dict) -> str:
    """Return active key flag labels for summary tables."""
    active_flags = [
        flag["label"]
        for flag in summarize_key_flags(pricing_analysis_result)
        if flag["status"] == "Yes"
    ]
    return ", ".join(active_flags) if active_flags else "None"


def gather_weekly_metrics() -> dict:
    """Query procurement activity from the last seven days for summary reporting."""
    with SessionLocal() as db:
        one_week_ago = datetime.now(timezone.utc) - timedelta(days=7)

        stmt = (
            select(ProcurementSubmission)
            .where(ProcurementSubmission.created_at >= one_week_ago)
            .order_by(desc(ProcurementSubmission.created_at))
        )
        recent_submissions = list(db.scalars(stmt).all())

        total_submissions = len(recent_submissions)

        approve_count = sum(
            1 for s in recent_submissions if s.decision_result == DecisionResult.APPROVE
        )
        review_count = sum(
            1 for s in recent_submissions if s.decision_result == DecisionResult.REVIEW
        )
        reject_count = sum(
            1 for s in recent_submissions if s.decision_result == DecisionResult.REJECT
        )

        total_requested = sum(s.total_cost for s in recent_submissions)
        total_approved = sum(
            s.total_cost for s in recent_submissions if s.decision_result == DecisionResult.APPROVE
        )

        percent_review = (review_count / total_submissions * 100) if total_submissions > 0 else 0.0

        stmt_top = (
            select(ProcurementSubmission)
            .where(ProcurementSubmission.created_at >= one_week_ago)
            .order_by(desc(ProcurementSubmission.total_cost))
            .limit(5)
        )
        top_5 = list(db.scalars(stmt_top).all())

        top_5_data = [
            {
                "item_service_name": s.item_service_name,
                "requester_name": s.requester_name,
                "total_cost": s.total_cost,
                "decision": s.decision_result.value,
            }
            for s in top_5
        ]

        vendor_counts = Counter(
            s.vendor_name for s in recent_submissions if s.vendor_name and s.vendor_name.strip()
        )
        frequent_vendors = [
            {"vendor_name": vendor_name, "submission_count": submission_count}
            for vendor_name, submission_count in vendor_counts.most_common()
        ]

        submission_rows = [
            {
                "id": str(s.id),
                "created_at": s.created_at.isoformat(),
                "requester_name": s.requester_name,
                "vendor_name": s.vendor_name or "Not selected",
                "item_service_name": s.item_service_name,
                "total_cost": s.total_cost,
                "decision": s.decision_result.value,
                "score": s.score,
                "key_flags": _active_key_flags(s.pricing_analysis_result),
            }
            for s in recent_submissions
        ]

        return {
            "total_submissions": total_submissions,
            "approve_count": approve_count,
            "review_count": review_count,
            "reject_count": reject_count,
            "total_requested": total_requested,
            "total_approved": total_approved,
            "percent_review": percent_review,
            "top_5": top_5_data,
            "frequent_vendors": frequent_vendors,
            "submissions": submission_rows,
        }


async def weekly_summary_job() -> None:
    """Generate weekly metrics and send the configured summary notification."""
    logger.info("Running weekly summary job.")
    metrics = gather_weekly_metrics()
    await send_weekly_summary_email(metrics)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize database tables and scheduler resources for the app lifecycle."""
    Base.metadata.create_all(bind=engine)

    scheduler.add_job(
        weekly_summary_job,
        CronTrigger(day_of_week="fri", hour=17, minute=0, timezone=scheduler_timezone),
    )
    scheduler.start()
    logger.info("APScheduler started and weekly job configured.")

    yield

    scheduler.shutdown()
    logger.info("APScheduler shut down.")


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    api = FastAPI(title="Procurement Decision Tool", lifespan=lifespan)

    api.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    api.include_router(submissions_router)

    @api.post("/dev/trigger-weekly-summary", tags=["Development"])
    async def trigger_weekly_summary(
        background_tasks: BackgroundTasks,
        db: Session = Depends(get_db),
    ):
        background_tasks.add_task(weekly_summary_job)
        return {"message": "Weekly summary triggered manually! Check the logs/inbox."}

    return api


app = create_app()
