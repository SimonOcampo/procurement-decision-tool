from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..decision_engine import DecisionEngine
from ..models import DecisionResult, ProcurementSubmission
from ..schemas import SubmissionCreate, SubmissionRead
from ..services.email import send_submission_email


router = APIRouter(tags=["submissions"])


@router.post("/submit-request", response_model=SubmissionRead)
async def submit_request(
    submission: SubmissionCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> ProcurementSubmission:
    """Create, evaluate, persist, and notify for a procurement submission."""
    engine_instance = DecisionEngine()
    eval_result = engine_instance.evaluate(submission)

    db_submission = ProcurementSubmission(
        **submission.model_dump(),
        decision_result=DecisionResult(eval_result["decision_result"]),
        score=eval_result["score"],
        reasoning=eval_result["reasoning"],
        pricing_analysis_result=eval_result["pricing_analysis_result"],
    )

    db.add(db_submission)
    db.commit()
    db.refresh(db_submission)

    flags = eval_result["pricing_analysis_result"].get("flags", [])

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


@router.get("/submissions", response_model=list[SubmissionRead])
def get_submissions(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
) -> list[ProcurementSubmission]:
    """Return a paginated list of procurement submissions."""
    stmt = select(ProcurementSubmission).offset(skip).limit(limit)
    submissions = db.scalars(stmt).all()
    return list(submissions)


@router.get("/submission/{id}", response_model=SubmissionRead)
def get_submission(id: uuid.UUID, db: Session = Depends(get_db)) -> ProcurementSubmission:
    """Return a single procurement submission by UUID."""
    stmt = select(ProcurementSubmission).where(ProcurementSubmission.id == id)
    submission = db.scalars(stmt).first()

    if submission is None:
        raise HTTPException(status_code=404, detail="Submission not found")

    return submission
