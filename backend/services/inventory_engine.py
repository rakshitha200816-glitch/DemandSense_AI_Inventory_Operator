"""Deterministic Inventory Decision Engine (SAD Section 6 & PRD Section 10)."""
from datetime import datetime, timezone
import math
import uuid

from backend.models import ForecastResult, ForecastRun, InventorySnapshot, Product, Recommendation, SystemConfig


DEFAULT_CONFIG = {
    "review_buffer_days": 7.0,
    "overstock_surplus_min_units": 15.0,
    "overstock_surplus_min_pct": 0.25,
    "stale_snapshot_hours": 48.0,
    "weight_stockout": 0.50,
    "weight_lead_time": 0.25,
    "weight_demand": 0.15,
    "weight_confidence": 0.10,
}


def get_engine_config(db) -> dict[str, float]:
    cfg = dict(DEFAULT_CONFIG)
    rows = db.query(SystemConfig).all()
    for row in rows:
        if row.key in cfg:
            try:
                cfg[row.key] = float(row.value)
            except ValueError:
                pass
    return cfg


def evaluate_inventory_decisions(db, run: ForecastRun) -> list[Recommendation]:
    """Combine forecast demand with latest snapshots & supplier rules to produce deterministic actions."""
    cfg = get_engine_config(db)
    review_buffer_days = cfg["review_buffer_days"]
    surplus_min_units = cfg["overstock_surplus_min_units"]
    surplus_min_pct = cfg["overstock_surplus_min_pct"]
    stale_hours = cfg["stale_snapshot_hours"]

    w_stockout = cfg["weight_stockout"]
    w_lead = cfg["weight_lead_time"]
    w_demand = cfg["weight_demand"]
    w_conf = cfg["weight_confidence"]

    results = db.query(ForecastResult).filter(ForecastResult.run_id == run.run_id).all()
    if not results:
        return []

    max_daily_demand = max([r.avg_daily_demand for r in results] + [1.0])
    now_utc = datetime.now(timezone.utc)
    recommendations: list[Recommendation] = []

    for res in results:
        prod: Product = res.product
        sup = prod.supplier
        lead_time = int(sup.lead_time_days) if sup else 5
        moq = max(1, int(prod.moq or (sup.moq if sup else 1)))
        pack_size = max(1, int(prod.pack_size or (sup.pack_size if sup else 1)))

        latest_snap = (
            db.query(InventorySnapshot)
            .filter(InventorySnapshot.product_id == prod.product_id)
            .order_by(InventorySnapshot.captured_at.desc())
            .first()
        )

        on_hand = float(latest_snap.on_hand) if latest_snap else 0.0
        reserved = float(latest_snap.reserved) if latest_snap else 0.0
        safety_stock = float(latest_snap.safety_stock) if latest_snap else 0.0
        confirmed_incoming = float(latest_snap.confirmed_incoming) if latest_snap else 0.0

        stale_warning = False
        if latest_snap and latest_snap.captured_at:
            snap_ts = latest_snap.captured_at
            if snap_ts.tzinfo is None:
                snap_ts = snap_ts.replace(tzinfo=timezone.utc)
            age_hours = (now_utc - snap_ts).total_seconds() / 3600.0
            stale_warning = age_hours > stale_hours
        elif not latest_snap:
            stale_warning = True

        # SAD 6.1 Planning stock
        usable_stock = max(0.0, on_hand - reserved)
        effective_stock = usable_stock + confirmed_incoming
        daily_demand = max(0.0, float(res.avg_daily_demand))

        # SAD 6.2 Reorder Point
        reorder_point = round((daily_demand * lead_time) + safety_stock, 2)

        # SAD 6.3 Target Stock Level & Suggested Order Quantity
        target_stock = round((daily_demand * (lead_time + review_buffer_days)) + safety_stock, 2)
        raw_suggested = max(0.0, target_stock - usable_stock - confirmed_incoming)

        suggested_qty = 0
        if raw_suggested > 0:
            rounded_qty = int(math.ceil(raw_suggested / pack_size) * pack_size)
            suggested_qty = max(rounded_qty, moq)

        # Days of cover & stockout risk (SAD 6.4)
        days_of_cover = round(effective_stock / daily_demand, 1) if daily_demand > 0.01 else 999.0
        demand_during_lead_time = daily_demand * lead_time
        projected_stockout = demand_during_lead_time > effective_stock or usable_stock < reorder_point

        # SAD 6.5 Overstock detection
        projected_surplus = round(max(0.0, effective_stock - target_stock), 2)
        surplus_ratio = projected_surplus / max(1.0, target_stock)
        is_overstock = projected_surplus >= surplus_min_units and surplus_ratio >= surplus_min_pct

        # Priority Score (SAD 6.6)
        if daily_demand > 0:
            stockout_severity = min(100.0, max(0.0, ((demand_during_lead_time - effective_stock) / max(1.0, demand_during_lead_time)) * 100.0 + (40.0 if effective_stock < reorder_point else 0.0)))
            lead_time_urgency = min(100.0, max(0.0, (lead_time / max(0.5, days_of_cover)) * 60.0))
        else:
            stockout_severity = 0.0
            lead_time_urgency = 0.0

        demand_importance = min(100.0, (daily_demand / max_daily_demand) * 100.0)
        data_confidence = 45.0 if res.quality_flag == "LOW_CONFIDENCE_FALLBACK" else 92.0

        priority_score = round(
            w_stockout * stockout_severity
            + w_lead * lead_time_urgency
            + w_demand * demand_importance
            + w_conf * data_confidence,
            1,
        )

        if is_overstock and suggested_qty == 0:
            action_type = "OVERSTOCK_CLEARANCE"
            priority = "MEDIUM" if surplus_ratio >= 0.6 else "LOW"
            priority_score = round(min(95.0, surplus_ratio * 50.0), 1)
            rationale = (
                f"Projected surplus of {projected_surplus:.0f} units ({surplus_ratio * 100:.0f}% above target {target_stock:.0f}). "
                f"Days of cover: {days_of_cover:.1f}d vs lead time {lead_time}d. Recommend clearance/bundle review (no auto-markdown)."
            )
        elif suggested_qty > 0 and (projected_stockout or days_of_cover <= lead_time + review_buffer_days):
            action_type = "REORDER"
            if days_of_cover <= lead_time or priority_score >= 70.0:
                priority = "HIGH"
            elif usable_stock <= reorder_point or priority_score >= 40.0:
                priority = "MEDIUM"
            else:
                priority = "LOW"

            constraint_note = ""
            if pack_size > 1 or moq > 1:
                constraint_note = f" Rounded to supplier pack={pack_size}, MOQ={moq}."
            uplift_note = (
                f" Includes {res.event_uplift_pct * 100:+.0f}% event uplift."
                if res.event_uplift_pct != 0
                else ""
            )
            rationale = (
                f"Usable stock ({usable_stock:.0f}) + incoming ({confirmed_incoming:.0f}) covers {days_of_cover:.1f}d "
                f"vs {lead_time}d lead time (ROP {reorder_point:.0f}, Target {target_stock:.0f}).{uplift_note}{constraint_note}"
            )
        else:
            action_type = "HEALTHY"
            priority = "NONE"
            rationale = (
                f"Stock position healthy: {effective_stock:.0f} units available ({days_of_cover:.1f}d cover, "
                f"ROP {reorder_point:.0f}, Target {target_stock:.0f})."
            )

        if stale_warning:
            rationale += " [Warning: inventory snapshot is stale or missing—refresh recommended before approval.]"

        estimated_cost = round(suggested_qty * float(prod.unit_cost), 2)
        rec = Recommendation(
            rec_id=f"REC-{uuid.uuid4().hex[:10].upper()}",
            run_id=run.run_id,
            forecast_id=res.forecast_id,
            product_id=prod.product_id,
            action_type=action_type,
            priority=priority,
            priority_score=priority_score,
            usable_stock=usable_stock,
            confirmed_incoming=confirmed_incoming,
            safety_stock=safety_stock,
            reorder_point=reorder_point,
            target_stock_level=target_stock,
            days_of_cover=days_of_cover,
            suggested_qty=suggested_qty,
            projected_surplus=projected_surplus,
            estimated_cost=estimated_cost,
            stale_snapshot_warning=stale_warning,
            rationale=rationale,
        )
        db.add(rec)
        recommendations.append(rec)

    db.commit()
    return recommendations
