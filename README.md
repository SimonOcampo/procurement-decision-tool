# Procurement Decision Tool

A full-stack procurement intake and decision-support system. The application captures structured purchase requests, evaluates them with explainable business rules and scoring, validates market pricing through an external pricing API, stores all submissions, sends notification emails, and provides an admin dashboard for review, filtering, and CSV export.

## GitHub About Description

Full-stack procurement decision tool with React, FastAPI, and PostgreSQL. Captures purchase requests, applies explainable rules and scoring, validates market pricing with SerpApi, sends email notifications, schedules weekly summaries, and includes an admin dashboard with filtering, CSV export, and comparable market options.

## Features

- Structured procurement request form with all required intake sections.
- Auto-calculated total cost, percent increase, and cost per user.
- Rule-based and score-based decision engine returning Approve, Review, or Reject.
- Clear decision reasoning with pricing, justification, renewal, and scoring evidence.
- Renewal logic for CPI increases, renewal cycles, stale renewals, and missing usage justification.
- External pricing validation through SerpApi Google Shopping with DummyJSON fallback.
- Market price range and comparable market options for negotiation support.
- PostgreSQL persistence for all inputs, computed fields, decisions, scores, reasoning, and pricing metadata.
- Immediate submission email for every valid request.
- APScheduler weekly summary email every Friday at 5 PM.
- Admin dashboard with summary metrics, recent submissions, search, decision filter, and CSV export.

## Tech Stack

- Frontend: React, Vite, Material UI
- Backend: Python, FastAPI, SQLAlchemy, Pydantic
- Database: PostgreSQL 15 through Docker Compose
- Scheduler: APScheduler
- Email: SMTP with safe logging fallback
- Pricing data: SerpApi Google Shopping, DummyJSON fallback

## Architecture

The app is organized around four main services:

- `DecisionEngine`: applies procurement rules, scoring, renewal logic, market-price impact, and final decision mapping.
- `PricingAnalyzer`: attempts live market validation with SerpApi and falls back safely if pricing data is unavailable.
- `NotificationService`: sends immediate submission emails and weekly summary emails.
- `SchedulerService`: runs the weekly summary job automatically through APScheduler.

Basic request flow:

1. The React form posts a procurement request to `POST /submit-request`.
2. FastAPI validates the payload with Pydantic schemas.
3. The decision engine evaluates core rules, renewal rules, cost/value rules, pricing signal, and justification quality.
4. The pricing analyzer attempts external market validation and returns market price evidence.
5. The submission, decision, score, reasoning, and pricing metadata are stored in PostgreSQL.
6. A background email notification is triggered.
7. The frontend displays the decision result, score, reasoning, score factors, and comparable market options.

## Decision Logic

The decision engine combines hard rules, mandatory-review rules, and scoring.

Core rules:

- Missing justification: Reject.
- Missing vendor or unclear deliverables: Reject.
- Total cost below $1,000 and budgeted: approval candidate.
- Total cost from $1,000 to $10,000: Review.
- Total cost at or above $10,000: Review / escalation.

Renewal rules:

- Price increase above CPI threshold: Review.
- Two or more renewal cycles without renegotiation evidence: Review.
- Missing usage justification on a renewal: Reject.
- Last renewal more than 12 months ago: flag as "Should be renegotiated."

Scoring:

| Factor | Score |
| --- | ---: |
| Budgeted | +2 |
| Revenue generating | +3 |
| Cost saving | +2 |
| High cost | -2 |
| Above-CPI price increase | -2 |
| Poor justification | -3 |
| Above-market price | -2 |
| Good market price | +2 |

Final score mapping:

- Score >= 3: Approve.
- Score 0 to 2: Review.
- Score < 0: Reject.

Hard reject and mandatory-review rules can override the score where required.

## Pricing Validation

The pricing analyzer uses a provider-based design:

- `serpapi`: live Google Shopping market data when `SERPAPI_API_KEY` is configured.
- `dummyjson`: demo-safe fallback provider.

SerpApi results are filtered to avoid used, refurbished, renewed, open-box, and installment-only results. The app calculates a market price range from accepted offers and uses the median market price for scoring. If pricing data is unavailable, the app records an `unknown` signal and does not block the procurement submission.

This avoids raw browser scraping, CAPTCHA risk, anti-bot blocks, and brittle retailer page parsing.

## API Endpoints

- `POST /submit-request`: create, evaluate, store, and notify for a procurement request.
- `GET /submissions`: retrieve stored submissions with pagination.
- `GET /submission/{id}`: retrieve a single submission by UUID.

FastAPI docs are available at `/docs` when the backend is running.

## Local Development

### 1. Start PostgreSQL

```bash
docker compose up -d
```

The database is bound to `127.0.0.1:5433` locally to avoid conflicts with other PostgreSQL installations.

### 2. Configure environment variables

Create `backend/.env` from `backend/.env.example` and set the values needed for your demo.

Pricing configuration:

```bash
PRICING_PROVIDER=serpapi
SERPAPI_API_KEY=your-serpapi-api-key
PRICING_LOOKUP_TIMEOUT_SECONDS=10
```

Email configuration can use real SMTP credentials. If SMTP is not configured, the app logs the email contents instead of failing the submission flow.

### 3. Start the backend

```bash
cd backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

Backend docs:

```text
http://127.0.0.1:8001/docs
```

### 4. Start the frontend

Create `frontend/.env` with:

```bash
VITE_API_URL=http://127.0.0.1:8001
```

Then run:

```bash
cd frontend
npm install
npm run dev
```

Frontend:

```text
http://127.0.0.1:3000
```

## Verification

Backend tests:

```bash
python -m unittest discover -s backend -p "test_*.py"
```

Frontend production build:

```bash
cd frontend
npm run build
```

## Demo Highlights

- Submit an under-$1,000 budgeted request to show approval.
- Submit a mid-cost request to show review.
- Submit a high-cost nice-to-have request with unclear deliverables to show rejection.
- Submit a renewal with an above-CPI increase to show renewal review logic.
- Submit an old renewal to show the "Should be renegotiated" flag.
- Use a specific hardware item to show live SerpApi pricing and comparable market options.
- Open the Admin Dashboard to show submission metrics, filtering, search, and CSV export.

## Notes For Reviewers

The implementation prioritizes explainability and demo reliability. External pricing validation is attempted, but the procurement workflow remains available even if a pricing provider is slow or unavailable. The provider abstraction makes it straightforward to replace SerpApi with another approved shopping-data provider later.
