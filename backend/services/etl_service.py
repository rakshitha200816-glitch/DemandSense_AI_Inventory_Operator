"""Ingestion, schema validation, normalization, and ETL service for CSV/XLSX spreadsheets."""
import hashlib
import io
import json
import uuid
from datetime import date, datetime
import pandas as pd

from backend.models import ApprovalAudit, Event, ImportBatch, Product, Sales
from backend.utils.xlsx_io import read_xlsx_rows

ALLOWED_EXTENSIONS = {".csv", ".xlsx"}

# Canonical column aliases so clean spreadsheets don't fail on minor casing/underscore differences,
# while still strictly rejecting files missing required concepts (AC-02).
SALES_COLUMN_ALIASES = {
    "product_id": ["product_id", "sku", "sku_id", "item_id"],
    "product_name": ["product_name", "name", "sku_name", "item_name"],
    "week_date": ["week_date", "sales_period", "week", "date", "period_date"],
    "units_sold": ["units_sold", "units", "quantity", "qty_sold", "sales_units"],
    "net_sales": ["net_sales", "revenue", "sales_amount", "amount"],
    "stockout_flag": ["stockout_flag", "stockout", "was_stockout"],
}

EVENTS_COLUMN_ALIASES = {
    "event_name": ["event_name", "name", "event", "holiday_name"],
    "date": ["date", "event_date", "holiday_date"],
    "location": ["location", "area", "region", "store_location"],
    "event_type": ["event_type", "type", "category_type"],
    "relevant_category": ["relevant_category", "category", "product_category"],
    "relevant_product_id": ["relevant_product_id", "product_id", "sku"],
    "impact_factor": ["impact_factor", "impact_estimate", "uplift", "expected_uplift"],
    "source": ["source", "reference"],
}


class SchemaValidationError(ValueError):
    """Raised when an uploaded file has an unsupported format or missing required columns."""


def _compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _parse_spreadsheet_bytes(filename: str, file_bytes: bytes) -> pd.DataFrame:
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise SchemaValidationError(
            f"Unsupported file format '{ext or 'unknown'}'. Only CSV (.csv) and Excel (.xlsx) files are accepted."
        )
    if not file_bytes:
        raise SchemaValidationError("Uploaded file is empty.")

    if ext == ".csv":
        try:
            df = pd.read_csv(io.BytesIO(file_bytes), dtype=str, keep_default_na=False)
        except Exception as exc:
            raise SchemaValidationError(f"Unable to parse CSV file: {exc}") from exc
    else:
        try:
            rows = read_xlsx_rows(file_bytes)
            df = pd.DataFrame(rows, dtype=str)
        except Exception as exc:
            raise SchemaValidationError(f"Unable to parse XLSX workbook: {exc}") from exc

    if df.empty and len(df.columns) == 0:
        raise SchemaValidationError("Spreadsheet contains no header row or data.")

    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    return df


def _resolve_columns(df: pd.DataFrame, alias_map: dict[str, list[str]], required_keys: list[str]) -> dict[str, str]:
    resolved: dict[str, str] = {}
    existing = set(df.columns)
    for canonical, aliases in alias_map.items():
        for alias in aliases:
            if alias in existing:
                resolved[canonical] = alias
                break

    missing = [k for k in required_keys if k not in resolved]
    if missing:
        raise SchemaValidationError(
            f"Schema mismatch: missing required column(s): {', '.join(missing)}. "
            f"Found columns: {', '.join(sorted(existing))}"
        )
    return resolved


def _parse_date_safe(val: str) -> date | None:
    text = str(val).strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d-%m-%Y", "%m/%d/%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text[:10], fmt).date()
        except ValueError:
            continue
    try:
        parsed = pd.to_datetime(text, errors="raise")
        return parsed.date()
    except Exception:
        return None


def _normalize_product_id(raw_id: str) -> str:
    return str(raw_id).strip().upper().replace(" ", "-")


def ingest_sales_file(db, filename: str, file_bytes: bytes, actor_id: str, actor_role: str) -> dict:
    """Validate, normalize, and upsert Weekly Sales records."""
    df = _parse_spreadsheet_bytes(filename, file_bytes)
    col_map = _resolve_columns(
        df,
        SALES_COLUMN_ALIASES,
        required_keys=["product_id", "product_name", "week_date", "units_sold"],
    )

    file_hash = _compute_sha256(file_bytes)
    batch_id = f"BAT-SLS-{uuid.uuid4().hex[:8].upper()}"
    batch = ImportBatch(
        batch_id=batch_id,
        file_type="sales",
        filename=filename,
        file_hash=file_hash,
        uploaded_by=actor_id,
        total_rows=len(df),
        status="PROCESSING",
    )
    db.add(batch)
    db.flush()

    known_products = {p.product_id: p for p in db.query(Product).all()}
    seen_keys: set[tuple[str, date]] = set()
    accepted = 0
    rejected_details: list[dict] = []
    warnings: list[str] = []

    for row_idx, row in df.iterrows():
        line_no = int(row_idx) + 2  # 1-indexed + header
        raw_pid = str(row.get(col_map["product_id"], "")).strip()
        raw_name = str(row.get(col_map["product_name"], "")).strip()
        raw_date = str(row.get(col_map["week_date"], "")).strip()
        raw_units = str(row.get(col_map["units_sold"], "")).strip()

        pid = _normalize_product_id(raw_pid)
        if not pid:
            rejected_details.append({"row": line_no, "reason": "Missing product_id", "raw": dict(row)})
            continue

        if pid not in known_products:
            rejected_details.append({
                "row": line_no,
                "product_id": pid,
                "reason": "Unknown product_id quarantined for master mapping (no PO line will be created)",
            })
            continue

        parsed_date = _parse_date_safe(raw_date)
        if parsed_date is None:
            rejected_details.append({"row": line_no, "product_id": pid, "reason": f"Invalid week/date '{raw_date}'"})
            continue

        try:
            units = float(raw_units)
        except ValueError:
            rejected_details.append({"row": line_no, "product_id": pid, "reason": f"Non-numeric units_sold '{raw_units}'"})
            continue

        if units < 0:
            rejected_details.append({"row": line_no, "product_id": pid, "reason": f"Negative units_sold ({units})"})
            continue

        dedup_key = (pid, parsed_date)
        if dedup_key in seen_keys:
            rejected_details.append({
                "row": line_no,
                "product_id": pid,
                "reason": f"Duplicate (product_id, week_date) in file for {parsed_date.isoformat()}",
            })
            continue
        seen_keys.add(dedup_key)

        net_sales = 0.0
        if "net_sales" in col_map:
            raw_net = str(row.get(col_map["net_sales"], "")).strip()
            if raw_net != "":
                try:
                    net_sales = float(raw_net)
                    if net_sales < 0:
                        rejected_details.append({"row": line_no, "product_id": pid, "reason": "Negative net_sales"})
                        continue
                except ValueError:
                    warnings.append(f"Row {line_no} ({pid}): non-numeric net_sales '{raw_net}', computed from unit price.")
                    net_sales = round(units * known_products[pid].unit_price, 2)
            else:
                net_sales = round(units * known_products[pid].unit_price, 2)
        else:
            net_sales = round(units * known_products[pid].unit_price, 2)

        stockout_flag = False
        if "stockout_flag" in col_map:
            raw_sf = str(row.get(col_map["stockout_flag"], "")).strip().lower()
            stockout_flag = raw_sf in ("1", "true", "yes", "y")

        existing_sale = (
            db.query(Sales)
            .filter(Sales.product_id == pid, Sales.sales_period == parsed_date)
            .first()
        )
        if existing_sale:
            existing_sale.units_sold = units
            existing_sale.net_sales = net_sales
            existing_sale.stockout_flag = stockout_flag
            existing_sale.batch_id = batch_id
        else:
            db.add(
                Sales(
                    sales_id=f"SLS-{uuid.uuid4().hex[:10].upper()}",
                    product_id=pid,
                    sales_period=parsed_date,
                    units_sold=units,
                    net_sales=net_sales,
                    stockout_flag=stockout_flag,
                    batch_id=batch_id,
                )
            )
        accepted += 1

    if rejected_details:
        warnings.append(f"{len(rejected_details)} row(s) rejected/quarantined during validation.")

    batch.accepted_rows = accepted
    batch.rejected_rows = len(rejected_details)
    batch.status = "COMPLETED_WITH_WARNINGS" if rejected_details else "COMPLETED"
    batch.warnings_json = json.dumps(warnings)
    batch.rejected_details_json = json.dumps(rejected_details[:100])
    db.add(
        ApprovalAudit(
            audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
            actor_id=actor_id,
            actor_role=actor_role,
            action="IMPORT_SALES",
            comment=f"Imported {accepted}/{len(df)} sales rows from {filename} (sha256: {file_hash[:12]}...)",
            details_json=json.dumps({"batch_id": batch_id, "accepted": accepted, "rejected": len(rejected_details)}),
        )
    )
    db.commit()

    return {
        "batch_id": batch_id,
        "file_type": "sales",
        "filename": filename,
        "file_hash": file_hash,
        "total_rows": len(df),
        "accepted_rows": accepted,
        "rejected_rows": len(rejected_details),
        "warnings": warnings,
        "rejected_details": rejected_details[:50],
        "status": batch.status,
    }


def ingest_events_file(db, filename: str, file_bytes: bytes, actor_id: str, actor_role: str) -> dict:
    """Validate, normalize, and store Upcoming Local Events / Holidays records."""
    df = _parse_spreadsheet_bytes(filename, file_bytes)
    col_map = _resolve_columns(
        df,
        EVENTS_COLUMN_ALIASES,
        required_keys=["event_name", "date"],
    )

    file_hash = _compute_sha256(file_bytes)
    batch_id = f"BAT-EVT-{uuid.uuid4().hex[:8].upper()}"
    batch = ImportBatch(
        batch_id=batch_id,
        file_type="events",
        filename=filename,
        file_hash=file_hash,
        uploaded_by=actor_id,
        total_rows=len(df),
        status="PROCESSING",
    )
    db.add(batch)
    db.flush()

    accepted = 0
    rejected_details: list[dict] = []
    warnings: list[str] = []

    for row_idx, row in df.iterrows():
        line_no = int(row_idx) + 2
        ename = str(row.get(col_map["event_name"], "")).strip()
        raw_date = str(row.get(col_map["date"], "")).strip()

        if not ename:
            rejected_details.append({"row": line_no, "reason": "Missing event_name"})
            continue

        parsed_date = _parse_date_safe(raw_date)
        if parsed_date is None:
            rejected_details.append({"row": line_no, "event_name": ename, "reason": f"Invalid date '{raw_date}'"})
            continue

        location = str(row.get(col_map.get("location", ""), "Local Area")).strip() or "Local Area"
        event_type = str(row.get(col_map.get("event_type", ""), "Local Event")).strip() or "Local Event"
        rel_cat = str(row.get(col_map.get("relevant_category", ""), "")).strip() or None
        rel_pid_raw = str(row.get(col_map.get("relevant_product_id", ""), "")).strip()
        rel_pid = _normalize_product_id(rel_pid_raw) if rel_pid_raw else None
        source = str(row.get(col_map.get("source", ""), filename)).strip() or filename

        impact_factor = None
        if "impact_factor" in col_map:
            raw_imp = str(row.get(col_map["impact_factor"], "")).strip()
            if raw_imp != "":
                try:
                    val = float(raw_imp.rstrip("%"))
                    # Normalize e.g. 25 -> 0.25 if > 2.0
                    if raw_imp.endswith("%") or val > 2.0:
                        val = val / 100.0
                    if val < -0.5 or val > 2.0:
                        rejected_details.append({
                            "row": line_no,
                            "event_name": ename,
                            "reason": f"impact_factor {val} out of safe bounds [-0.5, 2.0]",
                        })
                        continue
                    impact_factor = round(val, 4)
                except ValueError:
                    warnings.append(f"Row {line_no} ({ename}): invalid impact_factor '{raw_imp}', marked unconfigured.")

        if impact_factor is None:
            warnings.append(f"Row {line_no} ({ename}): no impact_factor provided; system will not invent an uplift.")

        existing = db.query(Event).filter(Event.name == ename, Event.date == parsed_date).first()
        if existing:
            existing.location = location
            existing.event_type = event_type
            existing.relevant_category = rel_cat
            existing.relevant_product_id = rel_pid
            existing.impact_factor = impact_factor
            existing.source = source
            existing.batch_id = batch_id
        else:
            db.add(
                Event(
                    event_id=f"EVT-{uuid.uuid4().hex[:8].upper()}",
                    name=ename,
                    date=parsed_date,
                    location=location,
                    event_type=event_type,
                    relevant_category=rel_cat,
                    relevant_product_id=rel_pid,
                    impact_factor=impact_factor,
                    source=source,
                    batch_id=batch_id,
                )
            )
        accepted += 1

    batch.accepted_rows = accepted
    batch.rejected_rows = len(rejected_details)
    batch.status = "COMPLETED_WITH_WARNINGS" if rejected_details else "COMPLETED"
    batch.warnings_json = json.dumps(warnings)
    batch.rejected_details_json = json.dumps(rejected_details[:100])
    db.add(
        ApprovalAudit(
            audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
            actor_id=actor_id,
            actor_role=actor_role,
            action="IMPORT_EVENTS",
            comment=f"Imported {accepted}/{len(df)} events from {filename} (sha256: {file_hash[:12]}...)",
            details_json=json.dumps({"batch_id": batch_id, "accepted": accepted, "rejected": len(rejected_details)}),
        )
    )
    db.commit()

    return {
        "batch_id": batch_id,
        "file_type": "events",
        "filename": filename,
        "file_hash": file_hash,
        "total_rows": len(df),
        "accepted_rows": accepted,
        "rejected_rows": len(rejected_details),
        "warnings": warnings,
        "rejected_details": rejected_details[:50],
        "status": batch.status,
    }
