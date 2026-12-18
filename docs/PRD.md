# Product Requirements Document (PRD)
## UC-47: Demand Sensing & Inventory Optimization Agent
### AI-Powered Retail Inventory Forecasting & Smart Purchase Order Automation

| Field | Details |
| :--- | :--- |
| **Document ID** | `INV-AI-PRD-001` |
| **Use Case ID** | `UC-47` — Demand Sensing & Inventory Optimization Agent (FMCG / Retail / SCL — Data + AI) |
| **Version** | `1.0` |
| **Status** | Final Implementation Specification |
| **Reference Organizations** | Mars, The Campbell's Company, Marriott International, AIT Worldwide |
| **Audience** | Project Guide, Evaluators, Product Owner, Developers, Store Operations & QA |

---

## Document Control

| Item | Description |
| :--- | :--- |
| **Purpose** | Defines product vision, business requirements, user roles, functional & non-functional features, calculation rules, constraints, and acceptance criteria. |
| **System Boundary** | Spreadsheet-driven inventory demand forecasting, overstock detection, and buyer-approved purchase order recommendations. |
| **Core Principle** | **Human-in-the-Loop Control:** The AI/rules engine recommends prioritized replenishment and clearance actions; an authorized store buyer makes the final purchasing decision. |

---

## 1. Executive Summary

The **DemandSense AI Inventory Optimizer** (AI-Powered Retail Inventory Forecasting & Smart Purchase Order Automation System) is an intelligent inventory decision-support application designed for FMCG, Retail, and Supply Chain & Logistics (SCL) operations.

The system ingests two primary operational spreadsheets:
1. **Weekly Sales Sheet** (historical SKU-level unit sales & net sales)
2. **Upcoming Local Events / Holidays Sheet** (local festivals, public holidays, sporting/community events, and category impact signals)

It combines these feeds with current **inventory snapshots** (on-hand, reserved, safety stock, confirmed incoming orders) and **supplier constraints** (lead time, Minimum Order Quantity [MOQ], pack size). An AI forecasting node predicts demand over a configurable planning horizon, while a deterministic inventory decision engine:
- Identifies SKUs likely to sell out soon (stockout risk)
- Calculates suggested reorder quantities rounded to supplier constraints
- Flags overstocked / slow-moving items for clearance review
- Ranks purchase needs by urgency and groups them by supplier into versioned Purchase Order (PO) drafts
- Emails a prioritized PO draft with a secure review link to the store buyer for explicit **one-click confirmation** (or line-item edit / rejection)

The system **never** places purchases automatically without explicit human authorization.

---

## 2. Product Vision & Business Value

**Vision:** Enable retail stores and FMCG supply teams to make timely, explainable, and data-supported replenishment decisions while eliminating avoidable stockouts, excess holding costs, and repetitive manual spreadsheet reconciliation.

| Business Problem | System Capability | Expected Business Value |
| :--- | :--- | :--- |
| **Unexpected Stockouts** | AI demand forecasting + lead-time stock cover analysis | Fewer missed sales and costly emergency shipments |
| **Excess / Slow-Moving Stock** | Projected surplus detection and clearance review queue | Lower working capital lock-in and reduced spoilage/holding cost |
| **Local Events Shift Demand** | Event & holiday proximity + category uplift modeling | Proactive stock build ahead of predictable demand spikes |
| **Manual Purchasing Overhead** | Automated priority ranking and supplier-grouped PO drafts | Faster buyer review cycles and fewer manual data-entry errors |
| **Opaque AI Recommendations** | Full calculation trace, model metadata, and rationale per SKU | Complete auditability, explainability, and buyer trust |

---

## 3. Problem Statement

Retail and FMCG store teams frequently rely on manual spreadsheet reviews to decide what and when to reorder. Local festivals, public holidays, community events, and seasonal shifts cause significant localized demand spikes, yet those signals are rarely combined systematically with SKU-level sales velocity, current usable stock, confirmed open POs, and supplier lead times. Consequently, stores either reorder too late (causing shelf stockouts and lost revenue) or over-order slow-moving goods (tying up shelf space and capital).

This platform automates the end-to-end workflow from spreadsheet ingestion to prioritized, buyer-confirmed purchase order drafts.

---

## 4. Objectives & Success Measures

| Objective | Success Measure / Acceptance Target |
| :--- | :--- |
| **Ingest Input Files** | Both CSV/XLSX files upload, validate schema, and produce a clear accepted/rejected processing report. |
| **Forecast Product Demand** | Demand forecast produced for all eligible SKUs with explicit horizon dates, model used, and accuracy/confidence metadata. |
| **Identify Stockout Risk** | Each alert clearly displays forecasted demand, usable stock, supplier lead time, days of cover, and plain-language rationale. |
| **Calculate Reorder Quantity** | Suggested quantities are non-negative, account for open orders & MOQ/pack size, and expose all calculation inputs. |
| **Detect Overstock** | Projected surplus units, excess value, stock cover days, and clearance-review rationale are displayed. |
| **Prepare Buyer Draft** | Prioritized, supplier-grouped PO drafts include SKU lines, quantities, priority, rationale, and estimated cost. |
| **Retain Buyer Control** | Zero orders are confirmed without an authenticated, authorized buyer's explicit approval action. |

---

## 5. Stakeholders & User Roles

| Role | Responsibilities | Permissions |
| :--- | :--- | :--- |
| **Administrator (`admin`)** | Upload Weekly Sales and Events/Holidays sheets; manage product/supplier master data; configure rules & thresholds. | Full configuration, upload, forecast execution, and audit access. |
| **Store Manager (`manager`)** | Review demand forecasts, stockout alerts, overstock clearance flags, and executive KPIs; trigger forecast runs & PO draft generation. | View dashboards/reports, run forecasts, generate PO drafts (cannot finalize buyer approval). |
| **Store Buyer (`buyer`)** | Review prioritized PO drafts via dashboard or email review link; edit line quantities; approve or reject drafts. | Exclusive authority to approve/edit/reject PO drafts. |
| **System Operator / Auditor (`operator` / `auditor`)** | Monitor import batches, forecast pipeline health, email delivery outbox, and compliance audit logs. | Read-only operational monitoring and audit log export. |

---

## 6. Scope

### 6.1 Included in Initial Release (MVP)
- CSV & XLSX upload for Weekly Sales and Upcoming Events/Holidays sheets
- Strict schema validation, data sanitization, SKU normalization, and rejected-row reporting
- Chronological AI demand forecasting (Moving Average, Exponential Smoothing, Random Forest Regressor, and Low-History Fallback)
- Evidence-based event/holiday uplift adjustment
- Deterministic inventory engine (usable stock, reorder point, target stock, suggested order quantity, MOQ/pack-size rounding, stockout risk, overstock surplus)
- Configurable weighted priority scoring (`HIGH`, `MEDIUM`, `LOW`)
- Supplier-grouped, versioned PO draft creation
- Buyer email notification (SMTP + built-in Email Outbox Simulator) with secure short-lived single-use review token
- Dedicated Buyer One-Click Confirmation / Edit / Rejection screen with idempotency and optimistic version locking
- Full Audit Trail and CSV/JSON summary export

### 6.2 Excluded from Initial Release
- Automatic supplier ordering without explicit buyer confirmation
- Payment processing, invoicing, or ERP financial settlement
- Live external supplier catalog/EDI inventory API integration
- Real-time POS streaming synchronization
- Guaranteed prediction of unscheduled external disruptions (e.g., natural disasters)

---

## 7. Assumptions, Dependencies & Constraints

1. Sales records contain consistent `product_id` keys aligned with the product/inventory master.
2. Current inventory snapshots (`on_hand`, `reserved`, `safety_stock`, `confirmed_incoming`) are refreshed prior to forecast execution.
3. Supplier lead time, MOQ, and pack size are provided or gracefully default when omitted.
4. Event uplift is applied only from configured rules or historical evidence—the system never fabricates arbitrary multipliers.
5. Opening an email review link **must never** directly mutate order status; explicit buyer confirmation is mandatory.

---

## 8. Input Data Requirements

| Input Source | Required Fields | Validation Rules |
| :--- | :--- | :--- |
| **Weekly Sales Sheet** | `product_id`, `product_name`, `week_date` (or `week`/`date`), `units_sold`, `net_sales` (optional) | `product_id` required; `units_sold` numeric and `>= 0`; valid ISO/parseable date; duplicate `(product_id, week_date)` flagged/quarantined. |
| **Events / Holidays Sheet** | `event_name`, `date`, `location`, `event_type`, `relevant_category` or `relevant_product_id`, `impact_factor` (optional) | Valid date; only events falling within the active forecast horizon affect that run; `impact_factor` bounded safely. |
| **Inventory / Product Master** | `product_id`, `name`, `category`, `unit_cost`, `supplier_id`, `on_hand`, `reserved`, `safety_stock`, `confirmed_incoming` | Non-negative stock quantities; unique `product_id`; snapshot timestamp recorded. |
| **Supplier Master** | `supplier_id`, `name`, `email`, `lead_time_days`, `moq`, `pack_size` | Positive `lead_time_days`; valid email format; optional MOQ/pack size (`>= 1`). |

---

## 9. Functional Requirements

| ID | Requirement | Description |
| :--- | :--- | :--- |
| **FR-01** | File Upload | Accept Weekly Sales and Events/Holidays spreadsheets in `.csv` or `.xlsx` format. |
| **FR-02** | Schema Validation | Verify file type, size, required columns, date formats, numeric bounds, and duplicates; reject invalid files/rows explicitly. |
| **FR-03** | Data Preparation | Normalize `product_id` casing/whitespace, aggregate sales by weekly period, quarantine unknown SKUs, and store import batch hash. |
| **FR-04** | Demand Forecast | Estimate demand per SKU over a configurable horizon (e.g., 7, 14, 21, 28 days) and store model version, metrics (`MAE`, `RMSE`, `WAPE`), and run ID. |
| **FR-05** | Event Adjustment | Apply event uplift only when event falls in horizon and matches product/category with configured/historical support. |
| **FR-06** | Stockout Detection | Flag products where cumulative projected demand before replenishment exceeds usable stock plus confirmed incoming supply. |
| **FR-07** | Reorder Calculation | Compute suggested reorder quantity using forecast, usable stock, safety stock, confirmed open orders, MOQ, and pack size. |
| **FR-08** | Overstock Detection | Flag items where usable stock + confirmed supply exceeds Target Stock Level by a configurable surplus threshold. |
| **FR-09** | Prioritization | Score and rank recommendations (`HIGH`, `MEDIUM`, `LOW`) using weighted stockout severity, lead-time urgency, demand importance, and confidence. |
| **FR-10** | PO Draft Generation | Group reorder recommendations by supplier into versioned PO drafts with line quantities, unit costs, estimated totals, and rationale. |
| **FR-11** | Email Notification | Generate and send/queue buyer email containing urgent summary, estimated total, and secure short-lived single-use review link. |
| **FR-12** | Buyer Approval | Allow authorized buyer to review, optionally edit line quantities (creating a new draft version), and explicitly approve or reject with comment. |
| **FR-13** | Audit Trail | Record every upload hash, forecast run, draft edit, email dispatch, and approval/rejection event with actor ID and timestamp. |
| **FR-14** | Dashboard & Export | Present KPI summary cards, forecast charts, queues, and exportable CSV/JSON reports. |

---

## 10. Business Rules & Calculation Logic

### 10.1 Demand Forecasting & Event Uplift
- **Chronological Evaluation:** Sales history is split chronologically (no random shuffling) to evaluate candidate models using **MAE**, **RMSE**, and **WAPE**.
- **Model Selection:**
  - *Moving Average* (baseline for steady recent history)
  - *Exponential Smoothing* (captures level/trend when history >= 6 periods)
  - *Random Forest Regressor* (lag, rolling mean/std, calendar, and event features when history >= 8 periods)
  - *Fallback Baseline* (when history < 4 weeks; labeled `LOW_CONFIDENCE`)
- **Event Uplift Formula:**
  $$\text{Adjusted Forecast} = \text{Baseline Forecast} \times (1 + \text{Event Uplift})$$
  If evidence is insufficient or no matching event falls in the horizon, `Event Uplift = 0` and confidence metadata notes `"No qualifying event uplift"` or `"Low-confidence fallback"`.

### 10.2 Usable Stock & Reorder Point
$$\text{Usable Inventory} = \max(0,\; \text{On-Hand Stock} - \text{Reserved Stock})$$
$$\text{Reorder Point (ROP)} = (\text{Average Daily Demand} \times \text{Supplier Lead Time Days}) + \text{Safety Stock}$$

### 10.3 Target Stock Level & Suggested Order Quantity
$$\text{Target Stock Level} = \big(\text{Average Daily Demand} \times (\text{Supplier Lead Time Days} + \text{Review Buffer Days})\big) + \text{Safety Stock}$$
$$\text{Raw Suggested Qty} = \max(0,\; \text{Target Stock Level} - \text{Usable Inventory} - \text{Confirmed Outstanding Orders})$$
When supplier `pack_size > 1` or `MOQ > 1` are defined and `Raw Suggested Qty > 0`:
1. Round up to nearest multiple of `pack_size`: $\lceil \text{Raw Qty} / \text{pack\_size} \rceil \times \text{pack\_size}$
2. Enforce minimum: $\max(\text{Rounded Qty},\; \text{MOQ})$

### 10.4 Overstock & Clearance Detection
$$\text{Projected Surplus} = \max(0,\; \text{Usable Inventory} + \text{Confirmed Incoming Supply} - \text{Target Stock Level})$$
Item is flagged for **Clearance Review** (never automatic markdown) when:
$$\text{Projected Surplus} \ge \text{Surplus Qty Threshold} \quad \text{AND} \quad \frac{\text{Projected Surplus}}{\max(1,\; \text{Target Stock Level})} \ge \text{Surplus Pct Threshold}$$

### 10.5 Priority Scoring Rules
Transparent weighted rule score (0–100):
- **50%** Stockout Severity (deficit vs. demand during lead time / days of cover ratio)
- **25%** Lead-Time Urgency (inverse relationship to days of cover relative to lead time)
- **15%** Demand Importance (revenue/volume contribution of the SKU)
- **10%** Data Confidence (model reliability & history completeness)

Classification:
- **HIGH:** Projected stockout before replenishment can arrive (`Days of Cover <= Lead Time`) or score >= 70.
- **MEDIUM:** Stock forecast to breach Reorder Point within planning horizon or score 40–69.
- **LOW:** Replenishment useful within buffer window or score < 40.

---

## 11. Primary User Workflow

1. **Upload:** Administrator signs in and uploads `weekly_sales` and `upcoming_events` spreadsheets (or loads built-in sample dataset).
2. **Validate:** System validates schemas, normalizes IDs, quarantines unknown SKUs, and displays accepted/rejected counts.
3. **Forecast:** Manager/Admin selects forecast horizon (e.g., 14 days) and strategy (`auto` / `random_forest` / `exponential_smoothing` / `moving_average`) and runs the AI Forecast Pipeline.
4. **Decide:** Deterministic Inventory Engine evaluates all SKUs, generating prioritized Reorder recommendations and Overstock Clearance flags.
5. **Draft & Notify:** System creates supplier-grouped versioned PO drafts and emails the Store Buyer with a secure one-click review link.
6. **Confirm:** Buyer opens the secure link (or PO Review tab), inspects/edits lines, and clicks **One-Click Confirm & Approve** (or **Reject** with reason).
7. **Audit:** System performs idempotent versioned commit and logs the complete decision in the Audit Trail.

---

## 12. User Interface Requirements

| Screen | Required Content & Actions |
| :--- | :--- |
| **Login & Role Switcher** | JWT authentication for Admin, Manager, Buyer, Operator/Auditor with clear role badges. |
| **Data Upload & Validation** | Dual drag-and-drop CSV/XLSX uploaders, template download, horizon selector, and detailed accepted/rejected/warning report. |
| **Executive Dashboard** | KPI cards (SKUs Analyzed, Stockout Risk Count, Total Reorder Value, Overstock Count), Demand vs. Stock visualization, Urgent Actions table. |
| **Forecast Detail** | SKU-level baseline vs. event-adjusted forecast, active events, model selected, MAE/RMSE/WAPE metrics, confidence badge. |
| **Recommendation Queue** | Filterable prioritized queue (`HIGH`/`MEDIUM`/`LOW`), calculation breakdown drawer, rationale, one-click "Generate PO Drafts". |
| **Overstock Clearance Review** | Surplus units, excess holding value, days of cover, recommended clearance action (bundle/discount review). |
| **PO Drafts & Buyer One-Click Review** | Supplier-grouped drafts, version number, editable line quantities, estimated total, Email Previewer/Outbox, and Approve/Reject buttons. |
| **Audit History & System Config** | Immutable timeline of imports, forecast runs, PO edits, email dispatches, and buyer decisions + configurable weights/thresholds. |

---

## 13. Non-Functional Requirements

| Area | Requirement |
| :--- | :--- |
| **Performance** | Process up to 5,000 product-week rows end-to-end well within 60 seconds; display actual execution time (`duration_ms`). |
| **Forecast Quality** | Chronological holdout evaluation with MAE, RMSE, and WAPE; explicit low-history fallback labeling. |
| **Security** | Password hashing (PBKDF2/Werkzeug), JWT authentication, RBAC enforcement, parameterized SQL queries, single-use short-lived review tokens, no macro execution. |
| **Reliability** | Idempotent approval endpoints (duplicate clicks return existing decision), optimistic version checks, email failure capture & safe retry. |
| **Maintainability** | Modular separation between Ingestion/ETL, Forecasting Service, Inventory Rules Engine, PO/Email Service, and Approval/Audit API. |

---

## 14. Acceptance Criteria

| ID | Test Condition | Expected Result |
| :--- | :--- | :--- |
| **AC-01** | Upload valid Weekly Sales and Events files | Both accepted; batch summary shows accepted/rejected counts and SHA-256 file hash. |
| **AC-02** | Upload file missing required columns | HTTP 400 with clear schema mismatch message; zero silent assumptions. |
| **AC-03** | Run forecast on valid dataset | Forecast run completes with horizon, model version, MAE/RMSE/WAPE, and SKU results. |
| **AC-04** | Product demand exceeds usable stock before lead time | Product flagged with `HIGH` stockout risk, suggested reorder quantity, and rationale. |
| **AC-05** | Product stock exceeds Target Stock Level threshold | Product flagged in Overstock Clearance queue with projected surplus and rationale. |
| **AC-06** | Generate PO drafts from recommendations | Supplier-grouped drafts created with prioritized lines, version `v1`, and estimated total. |
| **AC-07** | Buyer rejects PO draft with reason | Status becomes `REJECTED`, token marked used, audit event persisted. |
| **AC-08** | Authorized buyer approves PO draft (dashboard or email link) | Status becomes `APPROVED`, approver/timestamp recorded; duplicate click is idempotent. |
| **AC-09** | Non-buyer user (e.g., Manager/Admin) attempts PO approval | Action blocked with HTTP 403 and unauthorized attempt logged in audit trail. |
