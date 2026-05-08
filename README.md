# Procurement Decision Tool

A web-based procurement decision tool that captures procurement requests, evaluates them using a business logic scoring engine, and outputs an automated decision (Approve / Review / Reject). The system persists submissions in a database, triggers email notifications, and generates weekly summary reports.

---

## 🚀 Current Progress against End Goal

### 1. System Overview & Architecture
- [x] **Frontend:** React/Vite-based form UI capturing the structured procurement request details.
- [x] **Backend:** FastAPI application providing REST API endpoints.
- [x] **Database:** PostgreSQL for persistent storage, orchestrated locally via Docker Compose.
- [x] **Decision Engine:** Integrated rules + scoring system.
- [x] **Notification Service:** Simulated email notifications configured for both individual submissions and weekly summaries.
- [x] **Scheduler:** `apscheduler` implemented for automated Friday weekly reports.
- [ ] **Pricing Analyzer:** Currently implemented as a mock/stub (needs external API or scraper integration).

### 2. Input Form Requirements
- [x] **3.1 Basic Information** (Requester Name, Department, Submission Date)
- [x] **3.2 Procurement Details** (Item/Service Name, Description, Unit Cost, Quantity, Total Cost)
- [x] **3.3 Contract & Renewal Information** (Renewal status, dates, costs, % increase)
- [x] **3.4 Business Justification** (Reason, Urgency, Business impact)
- [x] **3.5 Value Assessment** (Service purpose, deliverables, users, cost per user)
- [x] **3.6 Risk & Compliance** (Budgeted, Vendor selected, Recurring cost)

### 3. Decision Engine & Scoring
- [x] **Core Rules:** Cost threshold rules, missing justification flags, vendor transparency rules.
- [x] **Renewal Logic:** Price increase thresholds and renegotiation flags.
- [x] **Cost vs Value Logic:** High cost per user, "Nice to have", Revenue generating rules.
- [x] **Scoring System:** Point-based system (-3 to +3) determining Final Decision (Approve ≥3, Review 0-2, Reject <0).
- [x] **Output Requirements:** System returns final decision, score, and clear reasoning.

### 4. API & Backend Services
- [x] `POST /submit-request`
- [x] `GET /submissions`
- [x] `GET /submission/{id}`
- [x] Background tasks for immediate email notifications upon submission.
- [x] Cron-based weekly summary email (runs every Friday at 5 PM).

---

## 🛠️ Tech Stack
- **Frontend:** React, Vite
- **Backend:** Python, FastAPI, SQLAlchemy, APScheduler
- **Database:** PostgreSQL (v15)
- **Infrastructure:** Docker Compose

---

## 💻 Getting Started (Local Development)

### 1. Database Setup
Ensure you have Docker Desktop installed and running. Start the PostgreSQL database:
```bash
docker compose up -d
```
*(Note: The database runs on port `5433` locally to avoid conflicts with existing Postgres installations, mapped to standard port `5432` internally).*

### 2. Backend Setup
The backend runs on FastAPI and requires Python.
```bash
cd backend
# Run the backend development server
uvicorn app.main:app --reload
```
The API will be available at `http://localhost:8000`. You can view the interactive API documentation at `http://localhost:8000/docs`.

### 3. Frontend Setup
The frontend is a Vite-based React application.
```bash
cd frontend
# Install dependencies
npm install

# Start the development server
npm run dev
```
The frontend will be available at `http://localhost:5173`.
