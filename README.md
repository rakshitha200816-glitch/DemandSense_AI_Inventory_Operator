# DemandSense AI Inventory Optimizer (UC-47)

**AI-Powered Retail Inventory Forecasting & Smart Purchase Order Automation**  
Domain: FMCG / Retail / Supply Chain & Logistics (Data + AI)  
Reference Organizations: Mars, The Campbell's Company, Marriott International, AIT Worldwide

---

## Project Deliverables

1. **Product Requirements Document (PRD):** [`docs/PRD.md`](docs/PRD.md) & [`docs/UC47_PRD.pdf`](docs/UC47_PRD.pdf)
2. **Software Architecture Document (SAD):** [`docs/SAD.md`](docs/SAD.md) & [`docs/UC47_SAD.pdf`](docs/UC47_SAD.pdf)
3. **Full-Stack Application (`backend/` + `frontend/`):**
   - **Backend (`Flask + SQLAlchemy + Scikit-learn + Pandas + PyJWT`):**
     - CSV & macro-safe pure-Python XLSX ingestion with schema validation, SHA-256 hashing, SKU normalization & quarantine log
     - Chronological AI Demand Forecasting (`RandomForestRegressor`, Holt Exponential Smoothing, Weighted Moving Average, Low-History Fallback) with MAE / RMSE / WAPE evaluation and evidence-based Local Event Uplift
     - Deterministic Inventory Decision Engine (Usable Stock, Reorder Point, Target Stock Level, MOQ & Pack-Size Rounding, Stockout Risk, Overstock Clearance Flags, Weighted Priority Scoring)
     - Supplier-grouped Versioned PO Drafts, SMTP / Persistent Email Outbox, Single-Use Review Links, Idempotent One-Click Buyer Confirmation & Audit Trail
   - **Frontend (`HTML5 + CSS3 + Vanilla JS SPA`):**
     - Executive KPI Dashboard, Demand vs. Stock Telemetry Chart, Upcoming Events Feed
     - Dual CSV/XLSX Uploaders + 1-Click Demo Dataset Loader
     - Forecast Inspector, Reorder Queue, Overstock Clearance Review, Supplier PO Review & Email Outbox Previewer
4. **Sample Datasets:** [`sample_data/`](sample_data/) (`weekly_sales.csv/.xlsx` & `upcoming_events.csv/.xlsx`)
5. **Automated Test Suite:** [`tests/test_end_to_end.py`](tests/test_end_to_end.py)

---

## Quick Start

### 1. Run the Application
```powershell
python -m backend.app
```
Open your browser at `http://127.0.0.1:5000`.

### 2. Demo Accounts (Role-Based Access Control)
| Role | Username | Password | Capabilities |
| :--- | :--- | :--- | :--- |
| **Administrator** | `admin` | `admin123` | Upload CSV/XLSX sheets, run AI forecasts, update engine config |
| **Store Manager** | `manager` | `manager123` | Run forecasts, review queues, generate & email PO drafts |
| **Store Buyer** | `buyer` | `buyer123` | Review PO drafts, edit quantities, One-Click Confirm/Approve or Reject |
| **System Auditor** | `auditor` | `auditor123` | Read-only monitoring of runs, emails & immutable audit trail |

### 3. Run Automated Tests
```powershell
python -m unittest discover -s tests -v
```
