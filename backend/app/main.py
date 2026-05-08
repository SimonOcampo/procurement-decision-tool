import logging
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException
from sqlalchemy import create_engine, desc, select
from sqlalchemy.orm import Session, sessionmaker

from .decision_engine import DecisionEngine
from .models import Base, DecisionResult, ProcurementSubmission
from .schemas import SubmissionCreate, SubmissionRead

# Configure basic logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# --- Database Setup ---
# Use an environment variable for the database URL, defaulting to a local PostgreSQL instance
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5433/procurement_db")

engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def get_db():
    """Dependency to provide a database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# --- Mock Email Service ---

async def send_submission_email(
    submission_id: uuid.UUID,
    requester: str,
    item: str,
    total_cost: float,
    decision: str,
    score: int,
    flags: list[str],
):
    """Simulates sending an email notification after a submission is evaluated."""
    flags_text = ", ".join(flags) if flags else "None"
    
    html_content = f"""
    <html>
        <body>
            <h2>Procurement Submission Notification</h2>
            <p><strong>Submission ID:</strong> {submission_id}</p>
            <p><strong>Requester:</strong> {requester}</p>
            <p><strong>Item:</strong> {item}</p>
            <p><strong>Total Cost:</strong> ${total_cost:,.2f}</p>
            <p><strong>Decision:</strong> {decision}</p>
            <p><strong>Score:</strong> {score}</p>
            <p><strong>Flags:</strong> {flags_text}</p>
        </body>
    </html>
    """
    logger.info("--- SIMULATING EMAIL SENT ---")
    logger.info(html_content)
    logger.info("-----------------------------")


async def send_weekly_summary_email(metrics: dict):
    """Simulates sending the weekly summary email to stakeholders."""
    html_content = f"""
    <html>
        <body>
            <h2>Weekly Procurement Summary</h2>
            <p><strong>Total Submissions This Week:</strong> {metrics['total_submissions']}</p>
            <p><strong>Breakdown:</strong> 
                Approve: {metrics['approve_count']}, 
                Review: {metrics['review_count']}, 
                Reject: {metrics['reject_count']}
            </p>
            <p><strong>Total Spend Requested:</strong> ${metrics['total_requested']:,.2f}</p>
            <p><strong>Total Spend Approved:</strong> ${metrics['total_approved']:,.2f}</p>
            <p><strong>% Flagged for Review:</strong> {metrics['percent_review']:.2f}%</p>
            <h3>Top 5 Highest-Cost Requests:</h3>
            <ul>
    """
    for req in metrics["top_5"]:
        html_content += (
            f"<li>{req['item_service_name']} by {req['requester_name']} "
            f"- ${req['total_cost']:,.2f} ({req['decision']})</li>\n"
        )
    
    html_content += """
            </ul>
        </body>
    </html>
    """
    logger.info("--- SIMULATING WEEKLY SUMMARY EMAIL SENT ---")
    logger.info(html_content)
    logger.info("--------------------------------------------")


# --- Scheduler Tasks ---

def gather_weekly_metrics() -> dict:
    """Queries the database to gather metrics for the weekly report."""
    with SessionLocal() as db:
        one_week_ago = datetime.now(timezone.utc) - timedelta(days=7)
        
        stmt = select(ProcurementSubmission).where(ProcurementSubmission.created_at >= one_week_ago)
        recent_submissions = list(db.scalars(stmt).all())
        
        total_submissions = len(recent_submissions)
        
        approve_count = sum(1 for s in recent_submissions if s.decision_result == DecisionResult.APPROVE)
        review_count = sum(1 for s in recent_submissions if s.decision_result == DecisionResult.REVIEW)
        reject_count = sum(1 for s in recent_submissions if s.decision_result == DecisionResult.REJECT)
        
        total_requested = sum(s.total_cost for s in recent_submissions)
        total_approved = sum(s.total_cost for s in recent_submissions if s.decision_result == DecisionResult.APPROVE)
        
        percent_review = (review_count / total_submissions * 100) if total_submissions > 0 else 0.0
        
        # Query top 5 highest-cost requests from this week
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

async def weekly_summary_job():
    """Scheduled job to generate and send the weekly summary."""
    logger.info("Running weekly summary job...")
    metrics = gather_weekly_metrics()
    await send_weekly_summary_email(metrics)


# --- FastAPI Application Setup ---

scheduler = AsyncIOScheduler()

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create tables automatically for ease of testing.
    # In a real environment, you'd likely use Alembic migrations instead.
    Base.metadata.create_all(bind=engine)
    
    # Schedule the weekly job for Friday at 17:00 (5 PM)
    scheduler.add_job(weekly_summary_job, CronTrigger(day_of_week="fri", hour=17, minute=0))
    scheduler.start()
    logger.info("APScheduler started and weekly job configured.")
    
    yield
    
    # Shutdown scheduler on exit
    scheduler.shutdown()
    logger.info("APScheduler shut down.")


app = FastAPI(title="Procurement Decision Tool", lifespan=lifespan)

# --- API Routes ---

@app.post("/submit-request", response_model=SubmissionRead)
async def submit_request(
    submission: SubmissionCreate, 
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    """
    Submits a new procurement request, evaluates it with the Decision Engine,
    saves it to the database, and triggers an email notification.
    """
    engine_instance = DecisionEngine()
    eval_result = engine_instance.evaluate(submission)
    
    # Map pydantic values + decision outputs into our SQLAlchemy model
    db_submission = ProcurementSubmission(
        **submission.model_dump(),
        decision_result=DecisionResult(eval_result["decision_result"]),
        score=eval_result["score"],
        reasoning=eval_result["reasoning"],
        pricing_analysis_result=eval_result["pricing_analysis_result"]
    )
    
    db.add(db_submission)
    db.commit()
    db.refresh(db_submission)
    
    flags = eval_result["pricing_analysis_result"].get("flags", [])
    
    # Queue up the email simulation task in the background
    background_tasks.add_task(
        send_submission_email,
        submission_id=db_submission.id,
        requester=db_submission.requester_name,
        item=db_submission.item_service_name,
        total_cost=db_submission.total_cost,
        decision=db_submission.decision_result.value,
        score=db_submission.score,
        flags=flags,
    )
    
    return db_submission


@app.get("/submissions", response_model=list[SubmissionRead])
def get_submissions(skip: int = 0, limit: int = 100, db: Session = Depends(get_db)):
    """
    Retrieves a paginated list of all procurement submissions.
    """
    stmt = select(ProcurementSubmission).offset(skip).limit(limit)
    submissions = db.scalars(stmt).all()
    return list(submissions)


@app.get("/submission/{id}", response_model=SubmissionRead)
def get_submission(id: uuid.UUID, db: Session = Depends(get_db)):
    """
    Retrieves a single procurement submission by its UUID.
    """
    stmt = select(ProcurementSubmission).where(ProcurementSubmission.id == id)
    submission = db.scalars(stmt).first()
    
    if not submission:
        raise HTTPException(status_code=404, detail="Submission not found")
        
    return submission
