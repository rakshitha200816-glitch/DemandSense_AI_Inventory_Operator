# Software Architecture Document (SAD)
## UC-47: Demand Sensing & Inventory Optimization Agent
### AI-Powered Retail Inventory Forecasting & Smart Purchase Order Automation

| Field | Details |
| :--- | :--- |
| **Document ID** | `INV-AI-SAD-001` |
| **Use Case ID** | `UC-47` — Demand Sensing & Inventory Optimization Agent |
| **Version** | `1.0` |
| **Status** | Final Implementation Architecture |
| **Audience** | Evaluators, Project Guide, Architects, Developers, QA |

---

## Document Control

| Item | Description |
| :--- | :--- |
| **Purpose** | Defines logical components, data flow, ML pipeline, deterministic inventory rules, database schema, API contracts, security controls, and deployment topology. |
| **Architecture Style** | Modular layered web application with batch spreadsheet ingestion, decoupled AI forecasting, deterministic rules engine, and human-in-the-loop approval workflow. |
| **Core Principle** | **Separation of Concerns:** The ML/AI service estimates demand; deterministic business rules calculate reorder quantities, overstock surplus, and priority scores so calculations remain explainable and independently testable. |

---

## 1. Architecture Overview

The application is structured as a modular **Flask + SQLite/SQLAlchemy** backend paired with a responsive **HTML5/CSS3/Vanilla JS** single-page operations dashboard (`frontend/`).

Spreadsheet files enter via a controlled upload API (`POST /api/uploads/sales`, `POST /api/uploads/events`). An **ETL & Validation layer** computes SHA-256 file hashes, validates schemas, normalizes IDs, aggregates weekly demand, and quarantines unknown or malformed rows. A **Feature Engineering & Forecasting Service** builds lag, rolling, calendar, and event-proximity features, runs chronological model validation, and outputs SKU-level demand estimates. A **Deterministic Inventory Decision Engine** combines forecasts with latest inventory snapshots and supplier constraints to populate **Reorder** and **Overstock Clearance** queues. A **PO Draft & Notification Service** groups lines by supplier into versioned drafts and dispatches buyer emails containing signed, short-lived, single-use review links. Finally, an **Idempotent Approval & Audit Service** enforces RBAC, version checks, and full audit logging.

---

## 2. High-Level System Architecture

```
+-------------------------------------------------------------------------+
|                    ADMIN / STORE MANAGER / STORE BUYER                  |
+------------------------------------+------------------------------------+
                                     | HTTPS / HTTP
                                     v
+-------------------------------------------------------------------------+
|                  PRESENTATION LAYER (Responsive Web UI)                 |
|   Upload | Dashboard | Forecasts | Reorder Queue | Overstock | PO/Audit |
+------------------------------------+------------------------------------+
                                     | REST JSON + JWT Bearer Auth
                                     v
+-------------------------------------------------------------------------+
|               API & ACCESS CONTROL LAYER (Flask Blueprints)             |
|         JWT Validation | Role-Based Access Control | Input Schemas      |
+-----------------+----------------------------------+--------------------+
                  |                                  |
                  v                                  v
+---------------------------------+    +----------------------------------+
|     INGESTION & ETL SERVICE     |    |     BUYER APPROVAL & AUDIT       |
|  CSV/XLSX Parse | Schema Check  |    |  Token Check | Version Lock      |
|  ID Normalize | Quarantine Log  |    |  Idempotent Approve/Reject       |
+-----------------+---------------+    +-----------------+----------------+
                  |                                      ^
                  v                                      |
+-------------------------------------------------------------------------+
|                     NORMALIZED DATA STORE (SQLite)                      |
| Products | Suppliers | Sales | Snapshots | Events | Forecasts | POs/Log |
+------------------------------------+------------------------------------+
                                     |
                                     v
+-------------------------------------------------------------------------+
|                   FEATURE ENGINEERING & AI FORECASTING                  |
|  Lag/Rolling/Calendar/Event Features | Chronological Split | MAE/WAPE   |
|  Models: Random Forest | Exp. Smoothing | Moving Avg | Fallback Baseline|
+------------------------------------+------------------------------------+
                                     |
                                     v
+-------------------------------------------------------------------------+
|                  DETERMINISTIC INVENTORY RULES ENGINE                   |
|  Usable Stock | ROP | Target Stock | MOQ/Pack Rounding | Priority Score |
+-----------------+----------------------------------+--------------------+
                  |                                  |
                  v                                  v
       [ REORDER QUEUE ]                 [ OVERSTOCK CLEARANCE QUEUE ]
                  |
                  v
+-------------------------------------------------------------------------+
|             PO RECOMMENDATION & EMAIL NOTIFICATION SERVICE              |
|  Supplier Grouping | Versioned Drafts | Signed Review Token | SMTP/Outbox|
+------------------------------------+------------------------------------+
                                     |
                                     v
                   [ STORE BUYER: EXPLICIT APPROVE / REJECT ]
```

---

## 3. Architecture Layers & Responsibilities

| Layer / Module | File Path | Responsibilities |
| :--- | :--- | :--- |
| **Presentation Layer** | `frontend/index.html`, `styles.css`, `app.js` | Interactive uploaders, KPI charts, forecast inspector, prioritized queues, email outbox preview, and one-click PO approval UI. |
| **API & Auth Layer** | `backend/app.py`, `backend/auth.py`, `backend/routes/*.py` | JWT authentication, RBAC decorators (`@require_roles`), request validation, error formatting. |
| **Ingestion / ETL** | `backend/services/etl_service.py` | CSV & pure-Python/Pandas XLSX parsing, schema validation, SHA-256 hashing, SKU normalization, quarantine reporting. |
| **Data Layer** | `backend/models.py`, `backend/database.py` | SQLAlchemy ORM models, indexed tables, transactional persistence, seed initialization. |
| **Forecast Service** | `backend/services/forecast_service.py` | Feature engineering, chronological train/val split, Moving Average, Exponential Smoothing, Random Forest, Fallback baseline, Event Uplift, MAE/RMSE/WAPE. |
| **Inventory Rules** | `backend/services/inventory_engine.py` | Usable stock, Reorder Point, Target Stock, Suggested Qty, MOQ/pack-size rounding, Stockout risk, Overstock surplus, weighted Priority Scoring. |
| **PO & Email Service** | `backend/services/po_service.py`, `backend/services/email_service.py` | Supplier grouping, versioned draft creation, signed single-use review JWTs, SMTP delivery + persistent Email Outbox fallback. |
| **Approval & Audit** | `backend/services/po_service.py` | Idempotent approve/reject, stale version conflict detection (`409 Conflict`), immutable `approval_audits` logging. |

---

## 4. End-to-End Data Flow

1. User authenticates via `POST /api/auth/login` and receives a signed JWT with role claim.
2. Admin uploads Weekly Sales (`POST /api/uploads/sales`) and Events/Holidays (`POST /api/uploads/events`) files.
3. ETL validates columns/types/ranges, computes SHA-256 hash, normalizes `product_id`, stores clean rows, and logs quarantined/rejected rows in `import_batches`.
4. Manager/Admin invokes `POST /api/forecast-runs` with `horizon_days` (default `14`) and `model_strategy` (default `auto`).
5. Feature engineering constructs time-series & event features; Forecast Service fits/evaluates models chronologically, records metrics, and writes `forecast_results`.
6. Inventory Engine fetches latest `inventory_snapshots` and `suppliers`, computes stock cover, ROP, suggested order qty, overstock surplus, and priority score, persisting `recommendations`.
7. Buyer/Manager calls `POST /api/purchase-orders/drafts` (or auto-triggers after forecast); PO Service groups `REORDER` items by supplier, builds versioned `purchase_orders` + `po_lines`, and issues a secure single-use review token.
8. Email Service dispatches (via SMTP if configured, and always saves to `email_outbox`) a formatted PO draft email containing urgent items, total cost, and review link.
9. Buyer opens the review link (`GET /api/purchase-orders/review-token?token=...`), inspects/optionally edits line quantities (`PATCH /api/purchase-orders/{po_id}` -> bumps version), and explicitly submits `POST /api/purchase-orders/{po_id}/approve` or `/reject`.
10. Approval Service validates role (`buyer`), token validity/single-use, and exact `version`, commits status idempotently, and appends to `approval_audits`.

---

## 5. Forecasting Service Design

### 5.1 Forecast Target & Horizon
- **Target:** Units demanded per product over the planning horizon (`7`, `14`, `21`, or `28` days; default `14` days covering typical FMCG supplier lead time + store review buffer).
- **Visibility:** Every `ForecastResult` persists `horizon_start`, `horizon_end`, `model_used`, `baseline_units`, `event_uplift_pct`, `predicted_units`, and `quality_flag`.

### 5.2 Candidate Model Strategy

| Method | Prototype Role | Selection & Fallback Criteria |
| :--- | :--- | :--- |
| **Moving Average** | Interpretable baseline (weighted recent 4-week window) | Used when history has 4–5 weeks or wins chronological holdout validation. |
| **Exponential Smoothing** | Level + damped trend smoothing (Holt-style alpha/beta) | Evaluated when SKU has >= 6 weeks of sales history. |
| **Random Forest Regressor** | Non-linear ML model (`scikit-learn`) with lag, rolling, calendar & event features | Evaluated globally/per-SKU when sufficient training rows exist (>= 8 weeks). |
| **Fallback Baseline** | Mean of available observations (`LOW_CONFIDENCE_FALLBACK`) | Activated automatically when SKU has < 4 weekly observations to avoid unsupported predictions. |

### 5.3 Feature Inputs
- **Lag Sales:** `lag_1`, `lag_2`, `lag_3`, `lag_4` weekly units sold
- **Rolling Statistics:** 4-week rolling mean and standard deviation
- **Calendar Features:** `week_of_year`, `month`, holiday-season indicator
- **Event Features:** Matching upcoming events within `[horizon_start, horizon_end]` by `relevant_product_id` or `relevant_category`, weighted by `impact_factor`
- **Product Context:** Category, unit cost, supplier lead time

### 5.4 Chronological Validation
- Never randomly shuffle time-series rows.
- Hold out the most recent 20% (minimum 1–2 weeks) chronologically for each eligible SKU to compute:
  - **MAE** (Mean Absolute Error)
  - **RMSE** (Root Mean Squared Error)
  - **WAPE** (Weighted Absolute Percentage Error: $\sum |y - \hat{y}| / \sum y$)

---

## 6. Inventory Decision Engine

All calculations are deterministic and transparent:

1. **Usable Stock:** `usable_stock = max(0, on_hand - reserved)`
2. **Reorder Point (ROP):** `rop = avg_daily_demand * lead_time_days + safety_stock`
3. **Target Stock Level:** `target_stock = avg_daily_demand * (lead_time_days + review_buffer_days) + safety_stock`
4. **Suggested Reorder Quantity:**
   - `raw_qty = max(0, target_stock - usable_stock - confirmed_incoming)`
   - If `raw_qty > 0` and `pack_size > 1`: `qty = ceil(raw_qty / pack_size) * pack_size`
   - If `qty > 0` and `moq > 1`: `qty = max(qty, moq)`
5. **Stockout Risk:** `days_of_cover = (usable_stock + confirmed_incoming) / max(avg_daily_demand, 0.01)`. Flagged when `days_of_cover < lead_time_days + review_buffer_days` or `raw_qty > 0`.
6. **Overstock Surplus:** `surplus = max(0, usable_stock + confirmed_incoming - target_stock)`. Flagged as `OVERSTOCK_CLEARANCE` when `surplus >= min_surplus_units` and `surplus / max(1, target_stock) >= min_surplus_pct`.
7. **Priority Score (0–100):**
   $$\text{Score} = 0.50 \cdot S_{\text{stockout}} + 0.25 \cdot S_{\text{lead\_time}} + 0.15 \cdot S_{\text{demand}} + 0.10 \cdot S_{\text{confidence}}$$
   - `HIGH`: `days_of_cover <= lead_time_days` or `Score >= 70`
   - `MEDIUM`: `40 <= Score < 70`
   - `LOW`: `Score < 40`

---

## 7. Logical Database Design

```
SUPPLIER (supplier_id PK)
   │ 1
   ▼ *
PRODUCT (product_id PK, supplier_id FK)
   ├── 1 : * ──► SALES (sales_id PK, product_id FK, batch_id FK)
   ├── 1 : * ──► INVENTORY_SNAPSHOT (snapshot_id PK, product_id FK)
   └── 1 : * ──► FORECAST_RESULT (forecast_id PK, run_id FK, product_id FK)
                    │ 1
                    ▼ *
                 RECOMMENDATION (rec_id PK, forecast_id FK, product_id FK)
                    │
                    ▼
PURCHASE_ORDER (po_id PK, supplier_id FK, run_id FK, version, status)
   ├── 1 : * ──► PO_LINE (po_line_id PK, po_id FK, product_id FK)
   ├── 1 : * ──► APPROVAL_AUDIT (audit_id PK, po_id FK, actor_id FK)
   └── 1 : * ──► EMAIL_OUTBOX (email_id PK, po_id FK)
```

Key indexed columns: `products.product_id`, `sales.product_id`, `sales.sales_period`, `forecast_results.run_id`, `purchase_orders.status`.

---

## 8. API Design

| Method & Endpoint | Purpose | Allowed Roles |
| :--- | :--- | :--- |
| `POST /api/auth/login` | Authenticate user and issue JWT | Public |
| `GET /api/auth/me` | Get current user profile | Authenticated |
| `GET /api/dashboard` | Executive KPIs, charts & recent runs | All authenticated |
| `POST /api/uploads/sales` | Upload CSV/XLSX Weekly Sales sheet | `admin` |
| `POST /api/uploads/events` | Upload CSV/XLSX Events/Holidays sheet | `admin` |
| `POST /api/uploads/load-sample` | Load built-in UC-47 demo datasets | `admin`, `manager` |
| `GET /api/uploads/batches` | List import batches & validation summaries | Authenticated |
| `POST /api/forecast-runs` | Run feature engineering + AI forecast + rules | `admin`, `manager` |
| `GET /api/forecast-runs` | List forecast runs & evaluation metrics | Authenticated |
| `GET /api/forecast-runs/{run_id}` | Detailed SKU forecast & metrics for run | Authenticated |
| `GET /api/recommendations` | List prioritized reorder & clearance items | `admin`, `manager`, `buyer` |
| `POST /api/purchase-orders/drafts` | Generate supplier-grouped PO drafts | `admin`, `manager`, `buyer` |
| `GET /api/purchase-orders` | List all PO drafts & statuses | Authenticated |
| `GET /api/purchase-orders/{po_id}` | Retrieve PO draft details, lines & audit | Authenticated |
| `GET /api/purchase-orders/review-token` | Validate secure email review link token | `buyer` (or valid token) |
| `PATCH /api/purchase-orders/{po_id}` | Edit line quantities (bumps PO version) | `buyer` |
| `POST /api/purchase-orders/{po_id}/send-email` | Send/retry PO notification email | `admin`, `manager`, `buyer` |
| `POST /api/purchase-orders/{po_id}/approve` | Idempotent versioned PO approval | `buyer` |
| `POST /api/purchase-orders/{po_id}/reject` | Idempotent versioned PO rejection | `buyer` |
| `GET /api/emails` | View Email Outbox & HTML draft previews | Authenticated |
| `GET /api/audit` | Query immutable approval & system audit log | `admin`, `auditor`, `manager`, `buyer` |
| `GET /api/export/recommendations` | Export recommendations as CSV | Authenticated |
| `GET /api/config` / `PUT /api/config` | View/update thresholds & priority weights | `admin` (PUT), All (GET) |

---

## 9. Email & One-Click Confirmation Security

1. PO Service creates a unique `po_id`, `version=1`, and a cryptographically signed JWT review token (`jti` stored in DB, short expiry e.g. 24 hours).
2. Email Service constructs an HTML + plain-text email summarizing urgent SKUs, estimated PO total, and a secure link: `/#review?po_id=<id>&token=<jwt>`.
3. **Security Invariant:** `GET` on the review link **never** mutates PO state—it only renders the Buyer Review modal/page.
4. Clicking **One-Click Confirm & Approve** submits `POST /api/purchase-orders/{po_id}/approve` with `{ "version": <v>, "review_token": "<jwt>" }`.
5. Backend enforces:
   - Authenticated user has role `buyer` (unauthorized roles receive `403 Forbidden`, logged in `approval_audits`).
   - If PO is already `APPROVED` (or `REJECTED`), returns existing decision idempotently (`idempotent: true`) without creating duplicate approvals.
   - If request `version != po.version`, returns `409 Conflict` requiring refresh.
   - Marks `token_used = True` upon terminal decision.

---

## 10. Deployment Architecture & Technology Stack

- **Backend:** Python 3.12, Flask 3.1, SQLAlchemy 2.0, SQLite (`backend/data/demandsense.db`)
- **AI / Data:** Pandas, NumPy, Scikit-learn (`RandomForestRegressor`), custom Exponential Smoothing & Moving Average evaluators
- **Auth & Security:** PyJWT, Werkzeug password hashing, parameterized ORM queries, file-type & macro-safe parsing
- **Email:** Standard `smtplib` (configurable via `.env` for Gmail/SMTP) + persistent `email_outbox` table for reliable preview & retry
- **Frontend:** Responsive HTML5, CSS3 (modern dark/light retail telemetry aesthetic), Vanilla JS + Chart.js CDN (with SVG fallback)
- **Testing:** Python `unittest` suite covering ETL validation, forecasting, deterministic inventory rules, RBAC security, idempotent approval, and recovery scenarios.
