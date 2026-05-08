from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import desc, select

from .config import get_settings
from .database import SessionLocal, engine
from .models import Base, DecisionResult, ProcurementSubmission
from .routers.submissions import router as submissions_router
from .services.email import send_weekly_summary_email


settings = get_settings()
logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))
logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler()


def gather_weekly_metrics() -> dict:
    """Query procurement activity from the last seven days for summary reporting."""
    with SessionLocal() as db:
        one_week_ago = datetime.now(timezone.utc) - timedelta(days=7)

        stmt = select(ProcurementSubmission).where(ProcurementSubmission.created_at >= one_week_ago)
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

        return {
            "total_submissions": total_submissions,
            "approve_count": approve_count,
            "review_count": review_count,
            "reject_count": reject_count,
            "total_requested": total_requested,
            "total_approved": total_approved,
            "percent_review": percent_review,
            "top_5": top_5_data,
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

    scheduler.add_job(weekly_summary_job, CronTrigger(day_of_week="fri", hour=17, minute=0))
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

    return api


app = create_app()
