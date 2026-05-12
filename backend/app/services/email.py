from __future__ import annotations

import asyncio
import logging
import smtplib
import uuid
from email.message import EmailMessage
from html import escape
from smtplib import SMTPAuthenticationError
from typing import Any

from ..config import get_settings


logger = logging.getLogger(__name__)


def _format_recipients(recipients: list[str]) -> str:
    """Return a display-safe recipient list for logs."""
    return ", ".join(recipients) if recipients else "not configured"


def _format_money(value: float | int | None) -> str:
    """Return a display-ready USD amount."""
    return "$0.00" if value is None else f"${value:,.2f}"


def _format_percent(value: float | int | None) -> str:
    """Return a display-ready percentage."""
    return "0.00%" if value is None else f"{value:.2f}%"


def _score_factors(pricing_analysis_result: dict[str, Any]) -> set[str]:
    """Return normalized score factor names from the pricing payload."""
    return {
        str(entry.get("factor", "")).strip().lower()
        for entry in pricing_analysis_result.get("score_breakdown", [])
        if isinstance(entry, dict)
    }


def _raw_flags(pricing_analysis_result: dict[str, Any]) -> set[str]:
    """Return normalized raw flag names from the pricing payload."""
    return {
        str(flag).strip().lower()
        for flag in pricing_analysis_result.get("flags", [])
        if str(flag).strip()
    }


def _format_flag_label(value: str) -> str:
    """Return a human-readable flag label."""
    labels = {
        "should_be_renegotiated": "Should be renegotiated",
        "excessive_price_increase": "Excessive price increase",
    }
    normalized = value.strip().lower()
    return labels.get(normalized, normalized.replace("_", " ").replace("-", " ").title())


def summarize_key_flags(pricing_analysis_result: dict[str, Any]) -> list[dict[str, str]]:
    """Summarize CPI, renewal, and pricing issues for notification emails."""
    flags = _raw_flags(pricing_analysis_result)
    score_factors = _score_factors(pricing_analysis_result)
    price_increase = pricing_analysis_result.get("price_increase", {})
    market_signal = pricing_analysis_result.get("market_price_signal")
    market_analysis = pricing_analysis_result.get("market_price_analysis", {})

    cpi_issue = (
        bool(price_increase.get("above_cpi"))
        or "excessive_price_increase" in flags
        or "above-cpi price increase" in score_factors
    )
    renewal_flags = sorted(flag for flag in flags if flag == "should_be_renegotiated" or "renewal" in flag)
    renewal_issue = bool(renewal_flags)
    pricing_issue = market_signal == "above" or "above-market price" in score_factors

    pricing_detail = "None"
    if pricing_issue:
        pricing_detail = str(
            market_analysis.get("reason")
            or "Requested price is above the matched market signal."
        )

    return [
        {
            "label": "CPI issue",
            "status": "Yes" if cpi_issue else "No",
            "detail": (
                f"Price increase is {price_increase.get('value')}"
                if cpi_issue and price_increase.get("value")
                else "Excessive price increase"
                if cpi_issue
                else "None"
            ),
        },
        {
            "label": "Renewal issue",
            "status": "Yes" if renewal_issue else "No",
            "detail": ", ".join(_format_flag_label(flag) for flag in renewal_flags) if renewal_issue else "None",
        },
        {
            "label": "Pricing issue",
            "status": "Yes" if pricing_issue else "No",
            "detail": pricing_detail,
        },
    ]


def _key_flags_text(pricing_analysis_result: dict[str, Any]) -> str:
    """Return key flags as plain text."""
    active_flags = [
        f"- {flag['label']}: {flag['detail']}"
        for flag in summarize_key_flags(pricing_analysis_result)
        if flag['status'] == "Yes"
    ]
    return "\n".join(active_flags) if active_flags else "None"


def _key_flags_html(pricing_analysis_result: dict[str, Any]) -> str:
    """Return key flags as HTML list items."""
    rows = []
    for flag in summarize_key_flags(pricing_analysis_result):
        if flag['status'] == "Yes":
            rows.append(
                "<li>"
                f"<strong>{escape(flag['label'])}:</strong> "
                f"{escape(flag['detail'])}"
                "</li>"
            )
    return "\n".join(rows) if rows else "<li>None</li>"


async def _send_email(subject: str, recipients: list[str], html_content: str, text_content: str) -> None:
    """Send an email with SMTP, logging failures without raising into request flow."""
    settings = get_settings()

    if not recipients:
        logger.warning("Email not sent because no recipients are configured. Subject: %s", subject)
        return

    if not settings.smtp_host:
        logger.warning("Email not sent because SMTP_HOST is not configured. Subject: %s", subject)
        logger.info("Email recipients: %s", _format_recipients(recipients))
        logger.info("Email body:\n%s", html_content.strip())
        return

    try:
        await asyncio.to_thread(
            _send_email_sync,
            settings.email_from,
            recipients,
            subject,
            html_content,
            text_content,
        )
        logger.info("Email sent to %s with subject %s", _format_recipients(recipients), subject)
    except Exception:
        logger.exception("Failed to send email with subject %s", subject)


def _send_email_sync(
    sender: str,
    recipients: list[str],
    subject: str,
    html_content: str,
    text_content: str,
) -> None:
    """Synchronous SMTP send used from a worker thread."""
    settings = get_settings()
    message = EmailMessage()
    message["From"] = sender
    message["To"] = ", ".join(recipients)
    message["Subject"] = subject
    message.set_content(text_content)
    message.add_alternative(html_content, subtype="html")

    smtp_class = smtplib.SMTP_SSL if settings.smtp_use_tls else smtplib.SMTP
    with smtp_class(settings.smtp_host, settings.smtp_port, timeout=settings.smtp_timeout_seconds) as smtp:
        if not settings.smtp_use_tls and settings.smtp_use_starttls:
            smtp.starttls()

        if settings.smtp_username:
            try:
                smtp.login(settings.smtp_username, settings.smtp_password or "")
            except SMTPAuthenticationError as exc:
                smtp_error = exc.smtp_error.decode(errors="ignore") if isinstance(exc.smtp_error, bytes) else exc.smtp_error
                logger.error("SMTP authentication failed with code %s: %s", exc.smtp_code, smtp_error)
                raise

        smtp.send_message(message)


async def send_submission_email(
    submission_id: uuid.UUID,
    requester: str,
    item: str,
    total_cost: float,
    decision: str,
    score: int,
    pricing_analysis_result: dict[str, Any],
) -> None:
    """Send an immediate email notification after every submission is evaluated."""
    settings = get_settings()
    subject = f"Procurement submission {decision.upper()}: {item}"
    text_content = f"""Procurement Submission Notification

Submission ID: {submission_id}
Requester: {requester}
Item / Service: {item}
Total Cost: {_format_money(total_cost)}
Decision: {decision}
Score: {score}
Key flags:
{_key_flags_text(pricing_analysis_result)}
"""
    html_content = f"""
    <html>
        <body>
            <h2>Procurement Submission Notification</h2>
            <p><strong>Submission ID:</strong> {escape(str(submission_id))}</p>
            <p><strong>Requester:</strong> {escape(requester)}</p>
            <p><strong>Item / Service:</strong> {escape(item)}</p>
            <p><strong>Total Cost:</strong> {escape(_format_money(total_cost))}</p>
            <p><strong>Decision:</strong> {escape(decision)}</p>
            <p><strong>Score:</strong> {escape(str(score))}</p>
            <h3>Key Flags</h3>
            <ul>
                {_key_flags_html(pricing_analysis_result)}
            </ul>
        </body>
    </html>
    """
    await _send_email(
        subject,
        settings.submission_email_recipients,
        html_content,
        text_content,
    )


async def send_weekly_summary_email(metrics: dict[str, Any]) -> None:
    """Send the weekly procurement summary email."""
    settings = get_settings()
    subject = "Weekly Procurement Summary"
    text_content = _weekly_summary_text(metrics)
    html_content = _weekly_summary_html(metrics)
    await _send_email(
        subject,
        settings.summary_email_recipients,
        html_content,
        text_content,
    )


def _weekly_summary_text(metrics: dict[str, Any]) -> str:
    """Return weekly summary as plain text."""
    lines = [
        "Weekly Procurement Summary",
        "",
        f"Total submissions: {metrics['total_submissions']}",
        (
            "Breakdown: "
            f"Approved {metrics['approve_count']}, "
            f"Review {metrics['review_count']}, "
            f"Rejected {metrics['reject_count']}"
        ),
        f"Total spend requested: {_format_money(metrics['total_requested'])}",
        f"Total approved spend: {_format_money(metrics['total_approved'])}",
        f"% flagged for review: {_format_percent(metrics['percent_review'])}",
        "",
        "Top 5 highest-cost requests:",
    ]

    for request in metrics["top_5"]:
        lines.append(
            f"- {request['item_service_name']} by {request['requester_name']}: "
            f"{_format_money(request['total_cost'])} ({request['decision']})"
        )

    lines.extend(["", "Most frequent vendors:"])
    for vendor in metrics["frequent_vendors"]:
        lines.append(f"- {vendor['vendor_name']}: {vendor['submission_count']}")

    lines.extend(["", "All submissions:"])
    for submission in metrics["submissions"]:
        lines.append(
            f"- {submission['id']} | {submission['created_at']} | {submission['requester_name']} | "
            f"{submission['vendor_name']} | {submission['item_service_name']} | "
            f"{_format_money(submission['total_cost'])} | {submission['decision']} | "
            f"Score {submission['score']} | {submission['key_flags']}"
        )

    return "\n".join(lines)


def _weekly_summary_html(metrics: dict[str, Any]) -> str:
    """Return weekly summary as HTML."""
    top_rows = "\n".join(
        "<tr>"
        f"<td>{escape(request['item_service_name'])}</td>"
        f"<td>{escape(request['requester_name'])}</td>"
        f"<td>{escape(_format_money(request['total_cost']))}</td>"
        f"<td>{escape(request['decision'])}</td>"
        "</tr>"
        for request in metrics["top_5"]
    )
    vendor_rows = "\n".join(
        "<tr>"
        f"<td>{escape(vendor['vendor_name'])}</td>"
        f"<td>{escape(str(vendor['submission_count']))}</td>"
        "</tr>"
        for vendor in metrics["frequent_vendors"]
    )
    submission_rows = "\n".join(
        "<tr>"
        f"<td>{escape(str(submission['id']))}</td>"
        f"<td>{escape(str(submission['created_at']))}</td>"
        f"<td>{escape(submission['requester_name'])}</td>"
        f"<td>{escape(submission['vendor_name'])}</td>"
        f"<td>{escape(submission['item_service_name'])}</td>"
        f"<td>{escape(_format_money(submission['total_cost']))}</td>"
        f"<td>{escape(submission['decision'])}</td>"
        f"<td>{escape(str(submission['score']))}</td>"
        f"<td>{escape(submission['key_flags'])}</td>"
        "</tr>"
        for submission in metrics["submissions"]
    )

    return f"""
    <html>
        <body>
            <h2>Weekly Procurement Summary</h2>
            <p><strong>Total Submissions:</strong> {escape(str(metrics['total_submissions']))}</p>
            <p><strong>Breakdown:</strong>
                Approved: {escape(str(metrics['approve_count']))},
                Review: {escape(str(metrics['review_count']))},
                Rejected: {escape(str(metrics['reject_count']))}
            </p>
            <p><strong>Total Spend Requested:</strong> {escape(_format_money(metrics['total_requested']))}</p>
            <p><strong>Total Approved Spend:</strong> {escape(_format_money(metrics['total_approved']))}</p>
            <p><strong>% Flagged for Review:</strong> {escape(_format_percent(metrics['percent_review']))}</p>

            <h3>Top 5 Highest-Cost Requests</h3>
            <table border="1" cellpadding="6" cellspacing="0">
                <thead>
                    <tr><th>Item / Service</th><th>Requester</th><th>Total Cost</th><th>Decision</th></tr>
                </thead>
                <tbody>{top_rows}</tbody>
            </table>

            <h3>Most Frequent Vendors</h3>
            <table border="1" cellpadding="6" cellspacing="0">
                <thead><tr><th>Vendor</th><th>Submissions</th></tr></thead>
                <tbody>{vendor_rows}</tbody>
            </table>

            <h3>All Submissions</h3>
            <table border="1" cellpadding="6" cellspacing="0">
                <thead>
                    <tr>
                        <th>ID</th><th>Timestamp</th><th>Requester</th><th>Vendor</th>
                        <th>Item / Service</th><th>Total Cost</th><th>Decision</th><th>Score</th><th>Key Flags</th>
                    </tr>
                </thead>
                <tbody>{submission_rows}</tbody>
            </table>
        </body>
    </html>
    """
