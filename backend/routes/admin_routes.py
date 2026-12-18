"""Dashboard summary, catalog, events, audit history, and system configuration routes."""
from datetime import datetime, timezone
import json
import uuid
from flask import Blueprint, g, jsonify, request
from sqlalchemy import func

from backend.auth import require_auth, require_roles
from backend.database import get_session
from backend.models import (
    ApprovalAudit,
    Event,
    ForecastResult,
    ForecastRun,
    InventorySnapshot,
    Product,
    PurchaseOrder,
    Recommendation,
    Sales,
    Supplier,
    SystemConfig,
)
from backend.seed import refresh_demo_snapshots

admin_bp = Blueprint("admin", __name__, url_prefix="/api")


@admin_bp.get("/dashboard")
@require_auth
def dashboard():
    db = get_session()
    latest_run = (
        db.query(ForecastRun)
        .filter(ForecastRun.status == "COMPLETED")
        .order_by(ForecastRun.created_at.desc())
        .first()
    )

    total_products = db.query(Product).filter(Product.active_status.is_(True)).count()
    total_sales_rows = db.query(Sales).count()
    total_events = db.query(Event).count()

    pending_pos = db.query(PurchaseOrder).filter(PurchaseOrder.status == "PENDING_BUYER").count()
    approved_pos = db.query(PurchaseOrder).filter(PurchaseOrder.status == "APPROVED").count()

    if not latest_run:
        return jsonify({
            "has_forecast": False,
            "kpis": {
                "skus_catalog": total_products,
                "sales_records": total_sales_rows,
                "events_loaded": total_events,
                "skus_analyzed": 0,
                "stockout_risk_count": 0,
                "high_priority_count": 0,
                "total_reorder_value": 0.0,
                "overstock_count": 0,
                "overstock_value": 0.0,
                "pending_pos": pending_pos,
                "approved_pos": approved_pos,
            },
            "latest_run": None,
            "chart_data": [],
            "urgent_actions": [],
            "upcoming_events": [
                {
                    "event_id": e.event_id,
                    "name": e.name,
                    "date": e.date.isoformat(),
                    "location": e.location,
                    "event_type": e.event_type,
                    "relevant_category": e.relevant_category,
                    "impact_factor": e.impact_factor,
                }
                for e in db.query(Event).order_by(Event.date.asc()).limit(10).all()
            ],
        })

    recs = db.query(Recommendation).filter(Recommendation.run_id == latest_run.run_id).all()
    reorder_recs = [r for r in recs if r.action_type == "REORDER"]
    overstock_recs = [r for r in recs if r.action_type == "OVERSTOCK_CLEARANCE"]
    high_recs = [r for r in reorder_recs if r.priority == "HIGH"]

    total_reorder_value = round(sum(r.estimated_cost for r in reorder_recs), 2)
    overstock_value = round(sum(r.projected_surplus * float(r.product.unit_cost) for r in overstock_recs), 2)

    # Chart series: top 10 SKUs by predicted demand vs usable stock
    top_recs = sorted(recs, key=lambda r: -(r.forecast.predicted_units if r.forecast else 0))[:10]
    chart_data = [
        {
            "product_id": r.product_id,
            "name": r.product.name[:24],
            "predicted_demand": round(r.forecast.predicted_units, 1) if r.forecast else 0,
            "baseline_demand": round(r.forecast.baseline_units, 1) if r.forecast else 0,
            "usable_stock": round(r.usable_stock + r.confirmed_incoming, 1),
            "reorder_point": round(r.reorder_point, 1),
            "action_type": r.action_type,
        }
        for r in top_recs
    ]

    urgent_actions = [
        {
            "rec_id": r.rec_id,
            "product_id": r.product_id,
            "product_name": r.product.name,
            "supplier_name": r.product.supplier.name if r.product.supplier else "",
            "priority": r.priority,
            "priority_score": r.priority_score,
            "usable_stock": r.usable_stock,
            "days_of_cover": r.days_of_cover,
            "suggested_qty": r.suggested_qty,
            "estimated_cost": r.estimated_cost,
            "rationale": r.rationale,
        }
        for r in sorted(reorder_recs, key=lambda x: -x.priority_score)[:8]
    ]

    horizon_events = (
        db.query(Event)
        .filter(Event.date >= latest_run.horizon_start, Event.date <= latest_run.horizon_end)
        .order_by(Event.date.asc())
        .all()
    )

    return jsonify({
        "has_forecast": True,
        "kpis": {
            "skus_catalog": total_products,
            "sales_records": total_sales_rows,
            "events_loaded": total_events,
            "skus_analyzed": len(recs),
            "stockout_risk_count": len(reorder_recs),
            "high_priority_count": len(high_recs),
            "total_reorder_value": total_reorder_value,
            "overstock_count": len(overstock_recs),
            "overstock_value": overstock_value,
            "pending_pos": pending_pos,
            "approved_pos": approved_pos,
        },
        "latest_run": {
            "run_id": latest_run.run_id,
            "created_at": latest_run.created_at.isoformat(),
            "horizon_days": latest_run.horizon_days,
            "horizon_start": latest_run.horizon_start.isoformat(),
            "horizon_end": latest_run.horizon_end.isoformat(),
            "model_version": latest_run.model_version,
            "duration_ms": latest_run.duration_ms,
            "metrics": json.loads(latest_run.metrics_json or "{}"),
        },
        "chart_data": chart_data,
        "urgent_actions": urgent_actions,
        "upcoming_events": [
            {
                "event_id": e.event_id,
                "name": e.name,
                "date": e.date.isoformat(),
                "location": e.location,
                "event_type": e.event_type,
                "relevant_category": e.relevant_category,
                "impact_factor": e.impact_factor,
            }
            for e in horizon_events
        ],
    })


@admin_bp.get("/catalog")
@require_auth
def get_catalog():
    db = get_session()
    products = db.query(Product).order_by(Product.product_id.asc()).all()
    items = []
    for p in products:
        snap = (
            db.query(InventorySnapshot)
            .filter(InventorySnapshot.product_id == p.product_id)
            .order_by(InventorySnapshot.captured_at.desc())
            .first()
        )
        sales_cnt = db.query(func.count(Sales.sales_id)).filter(Sales.product_id == p.product_id).scalar() or 0
        items.append({
            "product_id": p.product_id,
            "name": p.name,
            "category": p.category,
            "unit_cost": p.unit_cost,
            "unit_price": p.unit_price,
            "supplier_id": p.supplier_id,
            "supplier_name": p.supplier.name if p.supplier else "",
            "lead_time_days": p.supplier.lead_time_days if p.supplier else 5,
            "moq": p.moq,
            "pack_size": p.pack_size,
            "sales_weeks": sales_cnt,
            "on_hand": snap.on_hand if snap else 0,
            "reserved": snap.reserved if snap else 0,
            "safety_stock": snap.safety_stock if snap else 0,
            "confirmed_incoming": snap.confirmed_incoming if snap else 0,
            "snapshot_at": snap.captured_at.isoformat() if snap else None,
        })
    suppliers = [
        {
            "supplier_id": s.supplier_id,
            "name": s.name,
            "email": s.email,
            "lead_time_days": s.lead_time_days,
            "moq": s.moq,
            "pack_size": s.pack_size,
        }
        for s in db.query(Supplier).all()
    ]
    return jsonify({"products": items, "suppliers": suppliers})


@admin_bp.post("/inventory/refresh")
@require_roles("admin", "manager")
def refresh_inventory():
    db = get_session()
    data = request.get_json(silent=True) or {}
    updates = data.get("updates")
    if isinstance(updates, list) and updates:
        now_utc = datetime.now(timezone.utc)
        count = 0
        for u in updates:
            pid = (u.get("product_id") or "").strip().upper()
            if not pid:
                continue
            prod = db.query(Product).filter(Product.product_id == pid).first()
            if not prod:
                continue
            db.add(
                InventorySnapshot(
                    snapshot_id=f"SNP-{uuid.uuid4().hex[:8].upper()}",
                    product_id=pid,
                    captured_at=now_utc,
                    on_hand=max(0.0, float(u.get("on_hand", 0))),
                    reserved=max(0.0, float(u.get("reserved", 0))),
                    safety_stock=max(0.0, float(u.get("safety_stock", 0))),
                    confirmed_incoming=max(0.0, float(u.get("confirmed_incoming", 0))),
                )
            )
            count += 1
        db.commit()
        return jsonify({"updated_snapshots": count}), 200

    refresh_demo_snapshots(db, g.current_user.username, g.current_user.role)
    return jsonify({"message": "Inventory snapshots refreshed to current timestamp."}), 200


@admin_bp.get("/events")
@require_auth
def list_events():
    db = get_session()
    events = db.query(Event).order_by(Event.date.asc()).all()
    return jsonify([
        {
            "event_id": e.event_id,
            "name": e.name,
            "date": e.date.isoformat(),
            "location": e.location,
            "event_type": e.event_type,
            "relevant_category": e.relevant_category,
            "relevant_product_id": e.relevant_product_id,
            "impact_factor": e.impact_factor,
            "source": e.source,
        }
        for e in events
    ])


@admin_bp.get("/audit")
@require_auth
def list_audit():
    db = get_session()
    po_id = request.args.get("po_id")
    q = db.query(ApprovalAudit)
    if po_id:
        q = q.filter(ApprovalAudit.po_id == po_id)
    logs = q.order_by(ApprovalAudit.timestamp.desc()).limit(100).all()
    return jsonify([
        {
            "audit_id": a.audit_id,
            "po_id": a.po_id,
            "actor_id": a.actor_id,
            "actor_role": a.actor_role,
            "action": a.action,
            "version": a.version,
            "timestamp": a.timestamp.isoformat(),
            "comment": a.comment,
            "details": json.loads(a.details_json or "{}"),
        }
        for a in logs
    ])


@admin_bp.get("/config")
@require_auth
def get_config():
    db = get_session()
    rows = db.query(SystemConfig).order_by(SystemConfig.key.asc()).all()
    return jsonify([
        {
            "key": r.key,
            "value": r.value,
            "description": r.description,
            "updated_at": r.updated_at.isoformat(),
        }
        for r in rows
    ])


@admin_bp.put("/config")
@require_roles("admin")
def update_config():
    data = request.get_json(silent=True) or {}
    updates = data.get("settings") or {}
    if not isinstance(updates, dict):
        return jsonify({"error": "Invalid 'settings' dictionary."}), 400
    db = get_session()
    now_utc = datetime.now(timezone.utc)
    for k, v in updates.items():
        row = db.query(SystemConfig).filter(SystemConfig.key == k).first()
        if row:
            try:
                float(v)
            except (TypeError, ValueError):
                return jsonify({"error": f"Setting '{k}' must be numeric."}), 400
            row.value = str(v)
            row.updated_at = now_utc

    db.add(
        ApprovalAudit(
            audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
            actor_id=g.current_user.username,
            actor_role=g.current_user.role,
            action="CONFIG_UPDATED",
            comment=f"Updated {len(updates)} inventory engine parameters.",
            details_json=json.dumps(updates),
        )
    )
    db.commit()
    return jsonify({"message": "Configuration saved.", "updated": list(updates.keys())}), 200
