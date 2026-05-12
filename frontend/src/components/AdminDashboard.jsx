import { useEffect, useMemo, useState } from "react";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";

const SUBMISSIONS_ENDPOINT = "/api/submissions?limit=100";

const currencyFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
});

const percentFormatter = new Intl.NumberFormat("en-US", {
  maximumFractionDigits: 1,
  minimumFractionDigits: 1,
});

const decisionOptions = [
  { value: "all", label: "All decisions" },
  { value: "approve", label: "Approve" },
  { value: "review", label: "Review" },
  { value: "reject", label: "Reject" },
];

function formatMoney(value) {
  const numberValue = Number(value);
  return Number.isFinite(numberValue) ? currencyFormatter.format(numberValue) : "$0.00";
}

function formatDecisionLabel(value) {
  if (!value) {
    return "";
  }

  return String(value).replace(/_/g, " ").replace(/\b\w/g, (character) => character.toUpperCase());
}

function formatDate(value) {
  if (!value) {
    return "Unknown";
  }

  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return String(value);
  }

  return date.toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

function getScoreFactors(pricingAnalysisResult) {
  return new Set(
    (pricingAnalysisResult?.score_breakdown ?? [])
      .map((entry) => String(entry?.factor ?? "").trim().toLowerCase())
      .filter(Boolean),
  );
}

function getRawFlags(pricingAnalysisResult) {
  return new Set(
    (pricingAnalysisResult?.flags ?? [])
      .map((flag) => String(flag ?? "").trim().toLowerCase())
      .filter(Boolean),
  );
}

function keyFlagsForSubmission(submission) {
  const pricing = submission.pricing_analysis_result ?? {};
  const flags = getRawFlags(pricing);
  const factors = getScoreFactors(pricing);
  const priceIncrease = pricing.price_increase ?? {};
  const result = [];

  if (
    priceIncrease.above_cpi ||
    flags.has("excessive_price_increase") ||
    factors.has("above-cpi price increase")
  ) {
    result.push("CPI issue");
  }

  if (flags.has("should_be_renegotiated") || [...flags].some((flag) => flag.includes("renewal"))) {
    result.push("Renewal issue");
  }

  if (pricing.market_price_signal === "above" || factors.has("above-market price")) {
    result.push("Pricing issue");
  }

  return result.length > 0 ? result : ["None"];
}

function csvEscape(value) {
  const text = String(value ?? "");
  if (/[",\n\r]/.test(text)) {
    return `"${text.replace(/"/g, '""')}"`;
  }

  return text;
}

function exportRowsToCsv(rows) {
  const headers = [
    "Date",
    "Requester",
    "Department",
    "Item / Service",
    "Vendor",
    "Total Cost",
    "Decision",
    "Score",
    "Key Flags",
  ];
  const csvRows = [
    headers,
    ...rows.map((row) => [
      formatDate(row.created_at),
      row.requester_name,
      row.department,
      row.item_service_name,
      row.vendor_name || "Not selected",
      formatMoney(row.total_cost),
      formatDecisionLabel(row.decision_result),
      row.score,
      keyFlagsForSubmission(row).join("; "),
    ]),
  ];
  const csv = csvRows.map((row) => row.map(csvEscape).join(",")).join("\n");
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "procurement-submissions.csv";
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

export default function AdminDashboard() {
  const [submissions, setSubmissions] = useState([]);
  const [loadStatus, setLoadStatus] = useState("idle");
  const [loadError, setLoadError] = useState(null);
  const [query, setQuery] = useState("");
  const [decisionFilter, setDecisionFilter] = useState("all");

  async function loadSubmissions() {
    setLoadStatus("loading");
    setLoadError(null);

    try {
      const response = await fetch(SUBMISSIONS_ENDPOINT);
      if (!response.ok) {
        throw new Error(`Could not load submissions (${response.status}).`);
      }

      const data = await response.json();
      setSubmissions(Array.isArray(data) ? data : []);
      setLoadStatus("success");
    } catch (error) {
      setLoadError(error.message);
      setLoadStatus("error");
    }
  }

  useEffect(() => {
    loadSubmissions();
  }, []);

  const filteredSubmissions = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();

    return submissions.filter((submission) => {
      const matchesDecision =
        decisionFilter === "all" || submission.decision_result === decisionFilter;

      if (!matchesDecision) {
        return false;
      }

      if (!normalizedQuery) {
        return true;
      }

      const searchableText = [
        submission.requester_name,
        submission.department,
        submission.item_service_name,
        submission.vendor_name,
        submission.decision_result,
      ]
        .join(" ")
        .toLowerCase();

      return searchableText.includes(normalizedQuery);
    });
  }, [decisionFilter, query, submissions]);

  const metrics = useMemo(() => {
    const total = submissions.length;
    const approveCount = submissions.filter((submission) => submission.decision_result === "approve").length;
    const reviewCount = submissions.filter((submission) => submission.decision_result === "review").length;
    const rejectCount = submissions.filter((submission) => submission.decision_result === "reject").length;
    const totalRequested = submissions.reduce((sum, submission) => sum + Number(submission.total_cost || 0), 0);
    const totalApproved = submissions
      .filter((submission) => submission.decision_result === "approve")
      .reduce((sum, submission) => sum + Number(submission.total_cost || 0), 0);
    const percentReview = total > 0 ? (reviewCount / total) * 100 : 0;

    return {
      total,
      approveCount,
      reviewCount,
      rejectCount,
      totalRequested,
      totalApproved,
      percentReview,
    };
  }, [submissions]);

  return (
    <main className="procurement-shell">
      <header className="page-header">
        <div>
          <p className="eyebrow">Admin Dashboard</p>
          <h1>Submission command center</h1>
        </div>
      </header>

      <section className="dashboard-panel">
        <div className="dashboard-metrics">
          <div className="metric-tile">
            <span>Total submissions</span>
            <strong>{metrics.total}</strong>
          </div>
          <div className="metric-tile metric-tile--approve">
            <span>Approved</span>
            <strong>{metrics.approveCount}</strong>
          </div>
          <div className="metric-tile metric-tile--review">
            <span>Review</span>
            <strong>{metrics.reviewCount}</strong>
          </div>
          <div className="metric-tile metric-tile--reject">
            <span>Rejected</span>
            <strong>{metrics.rejectCount}</strong>
          </div>
          <div className="metric-tile">
            <span>Requested spend</span>
            <strong>{formatMoney(metrics.totalRequested)}</strong>
          </div>
          <div className="metric-tile">
            <span>Approved spend</span>
            <strong>{formatMoney(metrics.totalApproved)}</strong>
          </div>
          <div className="metric-tile">
            <span>Flagged for review</span>
            <strong>{percentFormatter.format(metrics.percentReview)}%</strong>
          </div>
        </div>

        <div className="dashboard-toolbar">
          <TextField
            label="Search submissions"
            fullWidth
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
          <TextField
            select
            label="Decision"
            value={decisionFilter}
            onChange={(event) => setDecisionFilter(event.target.value)}
            sx={{ minWidth: 180 }}
          >
            {decisionOptions.map((option) => (
              <MenuItem key={option.value} value={option.value}>
                {option.label}
              </MenuItem>
            ))}
          </TextField>
          <button
            className="dashboard-button"
            type="button"
            onClick={() => exportRowsToCsv(filteredSubmissions)}
            disabled={filteredSubmissions.length === 0}
          >
            Export CSV
          </button>
          <button className="dashboard-button dashboard-button--secondary" type="button" onClick={loadSubmissions}>
            Refresh
          </button>
        </div>

        {loadStatus === "loading" ? (
          <p className="dashboard-status">Loading submissions...</p>
        ) : loadStatus === "error" ? (
          <p className="dashboard-status dashboard-status--error">{loadError}</p>
        ) : (
          <div className="submission-table-wrap">
            <table className="submission-table">
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Requester</th>
                  <th>Department</th>
                  <th>Item / Service</th>
                  <th>Vendor</th>
                  <th>Total Cost</th>
                  <th>Decision</th>
                  <th>Score</th>
                  <th>Key Flags</th>
                </tr>
              </thead>
              <tbody>
                {filteredSubmissions.length > 0 ? (
                  filteredSubmissions.map((submission) => (
                    <tr key={submission.id}>
                      <td>{formatDate(submission.created_at)}</td>
                      <td>{submission.requester_name}</td>
                      <td>{submission.department}</td>
                      <td>{submission.item_service_name}</td>
                      <td>{submission.vendor_name || "Not selected"}</td>
                      <td>{formatMoney(submission.total_cost)}</td>
                      <td>
                        <span className={`decision-pill decision-pill--${submission.decision_result}`}>
                          {formatDecisionLabel(submission.decision_result)}
                        </span>
                      </td>
                      <td>{submission.score}</td>
                      <td>{keyFlagsForSubmission(submission).join(", ")}</td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan="9">No submissions match the current view.</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </main>
  );
}
