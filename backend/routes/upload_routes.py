"""Spreadsheet upload, validation, template download, and sample dataset loading routes."""
import json
from pathlib import Path
from flask import Blueprint, Response, current_app, g, jsonify, request

from backend.auth import require_auth, require_roles
from backend.database import get_session
from backend.models import ImportBatch
from backend.services.etl_service import SchemaValidationError, ingest_events_file, ingest_sales_file
from backend.utils.xlsx_io import write_xlsx_bytes

upload_bp = Blueprint("uploads", __name__, url_prefix="/api")


def _extract_uploaded_file():
    if "file" not in request.files:
        return None, None, (jsonify({"error": "No file field provided in multipart form-data."}), 400)
    f = request.files["file"]
    filename = (f.filename or "").strip()
    if not filename:
        return None, None, (jsonify({"error": "Empty filename."}), 400)
    file_bytes = f.read()
    max_bytes = current_app.config["MAX_UPLOAD_SIZE_BYTES"]
    if len(file_bytes) > max_bytes:
        return None, None, (jsonify({"error": f"File exceeds maximum size limit ({max_bytes // (1024 * 1024)} MB)."}), 400)
    return filename, file_bytes, None


@upload_bp.post("/uploads/sales")
@require_roles("admin", "manager")
def upload_sales():
    filename, file_bytes, err = _extract_uploaded_file()
    if err:
        return err
    db = get_session()
    try:
        report = ingest_sales_file(db, filename, file_bytes, g.current_user.username, g.current_user.role)
        return jsonify(report), 200
    except SchemaValidationError as exc:
        return jsonify({"error": str(exc)}), 400


@upload_bp.post("/uploads/events")
@require_roles("admin", "manager")
def upload_events():
    filename, file_bytes, err = _extract_uploaded_file()
    if err:
        return err
    db = get_session()
    try:
        report = ingest_events_file(db, filename, file_bytes, g.current_user.username, g.current_user.role)
        return jsonify(report), 200
    except SchemaValidationError as exc:
        return jsonify({"error": str(exc)}), 400


@upload_bp.post("/uploads/load-sample")
@require_roles("admin", "manager")
def load_sample_datasets():
    sample_dir = Path(current_app.config["SAMPLE_DATA_DIR"])
    sales_path = sample_dir / "weekly_sales.csv"
    events_path = sample_dir / "upcoming_events.csv"

    if not sales_path.exists() or not events_path.exists():
        return jsonify({"error": "Sample datasets not found in sample_data/ directory."}), 404

    db = get_session()
    sales_report = ingest_sales_file(
        db, "weekly_sales.csv", sales_path.read_bytes(), g.current_user.username, g.current_user.role
    )
    events_report = ingest_events_file(
        db, "upcoming_events.csv", events_path.read_bytes(), g.current_user.username, g.current_user.role
    )
    return jsonify({"sales_report": sales_report, "events_report": events_report}), 200


@upload_bp.get("/uploads/batches")
@require_auth
def list_batches():
    db = get_session()
    batches = db.query(ImportBatch).order_by(ImportBatch.uploaded_at.desc()).limit(30).all()
    return jsonify([
        {
            "batch_id": b.batch_id,
            "file_type": b.file_type,
            "filename": b.filename,
            "file_hash": b.file_hash,
            "uploaded_by": b.uploaded_by,
            "uploaded_at": b.uploaded_at.isoformat(),
            "total_rows": b.total_rows,
            "accepted_rows": b.accepted_rows,
            "rejected_rows": b.rejected_rows,
            "status": b.status,
            "warnings": json.loads(b.warnings_json or "[]"),
            "rejected_details": json.loads(b.rejected_details_json or "[]"),
        }
        for b in batches
    ])


@upload_bp.get("/templates/<kind>")
@require_auth
def download_template(kind: str):
    fmt = request.args.get("format", "csv").lower()
    if kind == "sales":
        headers = ["product_id", "product_name", "week_date", "units_sold", "net_sales", "stockout_flag"]
        rows = [["SKU-CHOC-001", "Galaxy & M&M's Party Mix Pack (500g)", "2026-12-07", 52, 415.48, "false"]]
        fname = "weekly_sales_template"
    elif kind == "events":
        headers = ["event_name", "date", "location", "event_type", "relevant_category", "relevant_product_id", "impact_factor", "source"]
        rows = [["Festive Weekend Market", "2026-12-24", "Downtown Retail Zone", "Festival", "Confectionery", "", 0.35, "Local Chamber Calendar"]]
        fname = "upcoming_events_template"
    else:
        return jsonify({"error": "Unknown template kind. Use 'sales' or 'events'."}), 400

    if fmt == "xlsx":
        xlsx_bytes = write_xlsx_bytes(headers, rows, sheet_name=kind.title())
        return Response(
            xlsx_bytes,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={fname}.xlsx"},
        )

    csv_lines = [",".join(headers)] + [",".join(str(c) for c in r) for r in rows]
    return Response(
        "\n".join(csv_lines),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={fname}.csv"},
    )
