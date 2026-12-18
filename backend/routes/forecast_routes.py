"""Forecasting, recommendation queue, and CSV export routes."""
import csv
from datetime import date
import io
import json
from flask import Blueprint, Response, g, jsonify, request

from backend.auth import require_auth, require_roles
from backend.database import get_session
from backend.models import ForecastResult, ForecastRun, Recommendation
from backend.services.forecast_service import run_forecast_pipeline
from backend.services.inventory_engine import evaluate_inventory_decisions

forecast_bp = Blueprint("forecasts", __name__, url_prefix="/api")


def _serialize_run(run: ForecastRun) -> dict:
    return {
        "run_id": run.run_id,
        "created_at": run.created_at.isoformat(),
        "created_by": run.created_by,
        "horizon_days": run.horizon_days,
        "horizon_start": run.horizon_start.isoformat(),
        "horizon_end": run.horizon_end.isoformat(),
        "model_strategy": run.model_strategy,
        "model_version": run.model_version,
        "status": run.status,
        "duration_ms": run.duration_ms,
        "metrics": json.loads(run.metrics_json or "{}"),
        "error_message": run.error_message,
    }


def _serialize_recommendation(rec: Recommendation) -> dict:
    prod = rec.product
    sup = prod.supplier
    frc = rec.forecast
    return {
        "rec_id": rec.rec_id,
        "run_id": rec.run_id,
        "product_id": rec.product_id,
        "product_name": prod.name,
        "category": prod.category,
        "supplier_id": sup.supplier_id if sup else None,
        "supplier_name": sup.name if sup else None,
        "lead_time_days": sup.lead_time_days if sup else 5,
        "moq": prod.moq,
        "pack_size": prod.pack_size,
        "unit_cost": prod.unit_cost,
        "action_type": rec.action_type,
        "priority": rec.priority,
        "priority_score": rec.priority_score,
        "usable_stock": rec.usable_stock,
        "confirmed_incoming": rec.confirmed_incoming,
        "safety_stock": rec.safety_stock,
        "reorder_point": rec.reorder_point,
        "target_stock_level": rec.target_stock_level,
        "days_of_cover": rec.days_of_cover,
        "suggested_qty": rec.suggested_qty,
        "projected_surplus": rec.projected_surplus,
        "estimated_cost": rec.estimated_cost,
        "stale_snapshot_warning": rec.stale_snapshot_warning,
        "rationale": rec.rationale,
        "predicted_units": frc.predicted_units if frc else 0,
        "baseline_units": frc.baseline_units if frc else 0,
        "event_uplift_pct": frc.event_uplift_pct if frc else 0,
        "avg_daily_demand": frc.avg_daily_demand if frc else 0,
        "model_used": frc.model_used if frc else "",
        "quality_flag": frc.quality_flag if frc else "",
        "events_applied": json.loads(frc.event_names_json or "[]") if frc else [],
    }


@forecast_bp.post("/forecast-runs")
@require_roles("admin", "manager")
def start_forecast_run():
    data = request.get_json(silent=True) or {}
    horizon_days = int(data.get("horizon_days", 14))
    model_strategy = (data.get("model_strategy") or "auto").strip()
    ref_date_str = data.get("reference_date")
    ref_date = date.fromisoformat(ref_date_str) if ref_date_str else None

    db = get_session()
    run = run_forecast_pipeline(
        db,
        horizon_days=horizon_days,
        model_strategy=model_strategy,
        actor_id=g.current_user.username,
        actor_role=g.current_user.role,
        reference_date=ref_date,
    )
    recs = evaluate_inventory_decisions(db, run)
    return jsonify({
        "run": _serialize_run(run),
        "recommendations_count": len(recs),
        "reorder_count": sum(1 for r in recs if r.action_type == "REORDER"),
        "overstock_count": sum(1 for r in recs if r.action_type == "OVERSTOCK_CLEARANCE"),
    }), 201


@forecast_bp.get("/forecast-runs")
@require_auth
def list_forecast_runs():
    db = get_session()
    runs = db.query(ForecastRun).order_by(ForecastRun.created_at.desc()).limit(20).all()
    return jsonify([_serialize_run(r) for r in runs])


@forecast_bp.get("/forecast-runs/<run_id>")
@require_auth
def get_forecast_run(run_id: str):
    db = get_session()
    run = db.query(ForecastRun).filter(ForecastRun.run_id == run_id).first()
    if not run:
        return jsonify({"error": f"Forecast run '{run_id}' not found."}), 404

    results = db.query(ForecastResult).filter(ForecastResult.run_id == run_id).all()
    return jsonify({
        "run": _serialize_run(run),
        "results": [
            {
                "forecast_id": r.forecast_id,
                "product_id": r.product_id,
                "product_name": r.product.name,
                "category": r.product.category,
                "baseline_units": r.baseline_units,
                "event_uplift_pct": r.event_uplift_pct,
                "predicted_units": r.predicted_units,
                "avg_daily_demand": r.avg_daily_demand,
                "model_used": r.model_used,
                "quality_flag": r.quality_flag,
                "confidence_note": r.confidence_note,
                "mae": r.mae,
                "rmse": r.rmse,
                "wape": r.wape,
                "events_applied": json.loads(r.event_names_json or "[]"),
            }
            for r in results
        ],
    })


@forecast_bp.get("/recommendations")
@require_auth
def list_recommendations():
    db = get_session()
    run_id = request.args.get("run_id")
    action_type = request.args.get("action_type")
    priority = request.args.get("priority")

    if not run_id:
        latest = db.query(ForecastRun).filter(ForecastRun.status == "COMPLETED").order_by(ForecastRun.created_at.desc()).first()
        if not latest:
            return jsonify({"run_id": None, "items": []})
        run_id = latest.run_id

    q = db.query(Recommendation).filter(Recommendation.run_id == run_id)
    if action_type:
        q = q.filter(Recommendation.action_type == action_type.upper())
    if priority:
        q = q.filter(Recommendation.priority == priority.upper())

    recs = q.order_by(Recommendation.priority_score.desc()).all()
    return jsonify({
        "run_id": run_id,
        "items": [_serialize_recommendation(r) for r in recs],
    })


@forecast_bp.get("/export/recommendations")
@require_auth
def export_recommendations_csv():
    db = get_session()
    run_id = request.args.get("run_id")
    if not run_id:
        latest = db.query(ForecastRun).filter(ForecastRun.status == "COMPLETED").order_by(ForecastRun.created_at.desc()).first()
        if not latest:
            return jsonify({"error": "No forecast run available to export."}), 404
        run_id = latest.run_id

    recs = db.query(Recommendation).filter(Recommendation.run_id == run_id).order_by(Recommendation.priority_score.desc()).all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "run_id", "product_id", "product_name", "category", "supplier",
        "action_type", "priority", "priority_score", "predicted_units",
        "usable_stock", "confirmed_incoming", "reorder_point", "target_stock",
        "days_of_cover", "suggested_qty", "projected_surplus", "estimated_cost", "rationale",
    ])
    for r in recs:
        writer.writerow([
            r.run_id, r.product_id, r.product.name, r.product.category,
            r.product.supplier.name if r.product.supplier else "",
            r.action_type, r.priority, r.priority_score,
            r.forecast.predicted_units if r.forecast else 0,
            r.usable_stock, r.confirmed_incoming, r.reorder_point, r.target_stock_level,
            r.days_of_cover, r.suggested_qty, r.projected_surplus, r.estimated_cost, r.rationale,
        ])

    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=recommendations_{run_id}.csv"},
    )
