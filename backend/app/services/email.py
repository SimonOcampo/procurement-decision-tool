from __future__ import annotations

import logging
import uuid

from ..config import get_settings


logger = logging.getLogger(__name__)


def _format_recipients(recipients: list[str]) -> str:
    """Return a display-safe recipient list for simulated email logs."""
    return ", ".join(recipients) if recipients else "not configured"


async def send_submission_email(
    submission_id: uuid.UUID,
    requester: str,
    item: str,
    total_cost: float,
    decision: str,
    score: int,
    flags: list[str],
) -> None:
    """Log a simulated email notification after a submission is evaluated."""
    settings = get_settings()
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
    logger.info("Simulating submission email from %s", settings.email_from)
    logger.info("Submission email recipients: %s", _format_recipients(settings.submission_email_recipients))
    logger.info("Submission email body:\n%s", html_content.strip())


async def send_weekly_summary_email(metrics: dict) -> None:
    """Log a simulated weekly procurement summary email."""
    settings = get_settings()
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
    logger.info("Simulating weekly summary email from %s", settings.email_from)
    logger.info("Weekly summary recipients: %s", _format_recipients(settings.summary_email_recipients))
    logger.info("Weekly summary email body:\n%s", html_content.strip())
