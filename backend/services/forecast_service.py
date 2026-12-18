"""AI Demand Forecasting & Feature Engineering Service (SAD Section 5)."""
from datetime import date, timedelta
import json
import math
import time
import uuid
import numpy as np
from sklearn.ensemble import RandomForestRegressor

from backend.models import ApprovalAudit, Event, ForecastResult, ForecastRun, Product, Sales


def _compute_metrics(actuals: list[float], preds: list[float]) -> tuple[float | None, float | None, float | None]:
    if not actuals:
        return None, None, None
    y = np.array(actuals, dtype=float)
    yhat = np.array(preds, dtype=float)
    abs_err = np.abs(y - yhat)
    mae = float(np.mean(abs_err))
    rmse = float(np.sqrt(np.mean((y - yhat) ** 2)))
    denom = float(np.sum(np.abs(y)))
    wape = float(np.sum(abs_err) / denom) if denom > 0 else 0.0
    return round(mae, 2), round(rmse, 2), round(wape, 4)


def _moving_average_forecast(series: list[float], window: int = 4) -> float:
    recent = series[-window:] if len(series) >= window else series
    if not recent:
        return 0.0
    # Slight recency weighting on the moving average window
    weights = np.arange(1, len(recent) + 1, dtype=float)
    return float(np.average(recent, weights=weights))


def _exponential_smoothing_forecast(series: list[float], alpha: float = 0.4, beta: float = 0.2) -> float:
    """Holt's linear damped trend exponential smoothing."""
    if len(series) < 2:
        return float(series[-1]) if series else 0.0
    level = float(series[0])
    trend = float(series[1] - series[0])
    for val in series[1:]:
        prev_level = level
        level = alpha * float(val) + (1.0 - alpha) * (level + 0.8 * trend)
        trend = beta * (level - prev_level) + (1.0 - beta) * (0.8 * trend)
    return max(0.0, level + 0.8 * trend)


def _build_rf_training_rows(product_sales_map: dict[str, list[Sales]], products_by_id: dict[str, Product]):
    """Construct lag, rolling, calendar, and product-context features chronologically."""
    categories = sorted({p.category for p in products_by_id.values()})
    cat_index = {c: i for i, c in enumerate(categories)}

    X_rows, y_rows = [], []
    for pid, rows in product_sales_map.items():
        if len(rows) < 6:
            continue
        prod = products_by_id[pid]
        lead_time = prod.supplier.lead_time_days if prod.supplier else 5
        c_idx = cat_index.get(prod.category, 0)
        units = [float(r.units_sold) for r in rows]

        for idx in range(4, len(rows)):
            lag1, lag2, lag3, lag4 = units[idx - 1], units[idx - 2], units[idx - 3], units[idx - 4]
            win = units[idx - 4:idx]
            roll_mean = float(np.mean(win))
            roll_std = float(np.std(win))
            dt = rows[idx].sales_period
            week_num = dt.isocalendar().week
            month_num = dt.month
            # Account for stockout understatement per SAD 5.3
            stockout_adj = 1.0 if rows[idx - 1].stockout_flag else 0.0

            X_rows.append([
                lag1, lag2, lag3, lag4, roll_mean, roll_std,
                week_num, month_num, c_idx, prod.unit_cost, lead_time, stockout_adj,
            ])
            y_rows.append(units[idx])

    return X_rows, y_rows, cat_index


def _predict_rf_next(
    model: RandomForestRegressor,
    rows: list[Sales],
    prod: Product,
    cat_index: dict[str, int],
    target_date: date,
) -> float:
    units = [float(r.units_sold) for r in rows]
    lag1 = units[-1]
    lag2 = units[-2] if len(units) >= 2 else lag1
    lag3 = units[-3] if len(units) >= 3 else lag2
    lag4 = units[-4] if len(units) >= 4 else lag3
    win = units[-4:]
    roll_mean = float(np.mean(win))
    roll_std = float(np.std(win))
    lead_time = prod.supplier.lead_time_days if prod.supplier else 5
    stockout_adj = 1.0 if rows[-1].stockout_flag else 0.0

    feats = [[
        lag1, lag2, lag3, lag4, roll_mean, roll_std,
        target_date.isocalendar().week, target_date.month,
        cat_index.get(prod.category, 0), prod.unit_cost, lead_time, stockout_adj,
    ]]
    return max(0.0, float(model.predict(feats)[0]))


def _evaluate_sku_chronological(series: list[float], strategy_fn) -> tuple[list[float], list[float]]:
    """Walk-forward chronological validation on the last 2-3 periods."""
    if len(series) < 5:
        return [], []
    holdout = min(3, max(1, len(series) // 4))
    split_idx = len(series) - holdout
    actuals, preds = [], []
    for i in range(split_idx, len(series)):
        hist = series[:i]
        actuals.append(float(series[i]))
        preds.append(max(0.0, float(strategy_fn(hist))))
    return actuals, preds


def _find_matching_events(events: list[Event], prod: Product, horizon_start: date, horizon_end: date) -> tuple[float, list[str], str | None]:
    """Compute evidence-based event uplift for events within the active horizon."""
    matched_names: list[str] = []
    uplifts: list[float] = []
    notes: list[str] = []

    prod_cat = (prod.category or "").strip().lower()
    for ev in events:
        if not (horizon_start <= ev.date <= horizon_end):
            continue
        ev_pid = (ev.relevant_product_id or "").strip().upper()
        ev_cat = (ev.relevant_category or "").strip().lower()

        is_match = (
            (ev_pid and ev_pid == prod.product_id.upper())
            or (ev_cat and (ev_cat == prod_cat or ev_cat == "all"))
            or (not ev_pid and not ev_cat)
        )
        if not is_match:
            continue

        matched_names.append(f"{ev.name} ({ev.date.isoformat()})")
        if ev.impact_factor is not None:
            uplifts.append(float(ev.impact_factor))
        else:
            notes.append(f"Event '{ev.name}' has no configured impact factor; baseline retained.")

    if not uplifts:
        return 0.0, matched_names, "; ".join(notes) if notes else None

    # Cap combined event uplift safely at +100% (-50% min) to avoid runaway compounding
    combined = max(-0.5, min(1.0, sum(uplifts)))
    return round(combined, 4), matched_names, "; ".join(notes) if notes else None


def run_forecast_pipeline(
    db,
    horizon_days: int = 14,
    model_strategy: str = "auto",
    actor_id: str = "system",
    actor_role: str = "admin",
    reference_date: date | None = None,
) -> ForecastRun:
    """Execute feature engineering, chronological model validation, and SKU demand forecasting."""
    t0 = time.perf_counter()
    horizon_days = max(7, min(60, int(horizon_days)))
    horizon_start = reference_date or date.today()
    horizon_end = horizon_start + timedelta(days=horizon_days)

    run_id = f"RUN-{uuid.uuid4().hex[:8].upper()}"
    run = ForecastRun(
        run_id=run_id,
        created_by=actor_id,
        horizon_days=horizon_days,
        horizon_start=horizon_start,
        horizon_end=horizon_end,
        model_strategy=model_strategy,
        model_version="uc47-rf-es-ma-v1.0",
        status="RUNNING",
    )
    db.add(run)
    db.flush()

    try:
        products = db.query(Product).filter(Product.active_status.is_(True)).all()
        products_by_id = {p.product_id: p for p in products}
        events = db.query(Event).all()

        sales_rows = db.query(Sales).order_by(Sales.product_id, Sales.sales_period.asc()).all()
        product_sales_map: dict[str, list[Sales]] = {p.product_id: [] for p in products}
        for sr in sales_rows:
            if sr.product_id in product_sales_map:
                product_sales_map[sr.product_id].append(sr)

        # Train global Random Forest if enough chronological training samples exist
        rf_model = None
        cat_index = {}
        X_train, y_train, cat_index = _build_rf_training_rows(product_sales_map, products_by_id)
        if len(X_train) >= 12:
            rf_model = RandomForestRegressor(n_estimators=80, max_depth=6, random_state=42)
            rf_model.fit(X_train, y_train)

        horizon_weeks = horizon_days / 7.0
        agg_actuals, agg_preds = [], []
        model_comparison_totals = {"moving_average": ([], []), "exponential_smoothing": ([], []), "random_forest": ([], [])}
        low_confidence_count = 0

        for prod in products:
            rows = product_sales_map.get(prod.product_id, [])
            series = [float(r.units_sold) for r in rows]

            if len(series) < 4:
                # Fallback baseline per SAD 5.2
                weekly_baseline = float(np.mean(series)) if series else 0.0
                chosen_model = "fallback_baseline"
                quality_flag = "LOW_CONFIDENCE_FALLBACK"
                confidence_note = (
                    f"Only {len(series)} week(s) of sales history (<4 required); using labelled fallback average."
                )
                mae, rmse, wape = None, None, None
                low_confidence_count += 1
            else:
                # Evaluate candidate models chronologically
                ma_act, ma_pred = _evaluate_sku_chronological(series, _moving_average_forecast)
                es_act, es_pred = _evaluate_sku_chronological(series, _exponential_smoothing_forecast)

                model_comparison_totals["moving_average"][0].extend(ma_act)
                model_comparison_totals["moving_average"][1].extend(ma_pred)
                model_comparison_totals["exponential_smoothing"][0].extend(es_act)
                model_comparison_totals["exponential_smoothing"][1].extend(es_pred)

                candidates: dict[str, tuple[float, float | None, float | None, float | None]] = {}
                ma_mae, ma_rmse, ma_wape = _compute_metrics(ma_act, ma_pred)
                candidates["moving_average"] = (_moving_average_forecast(series), ma_mae, ma_rmse, ma_wape)

                if len(series) >= 6:
                    es_mae, es_rmse, es_wape = _compute_metrics(es_act, es_pred)
                    candidates["exponential_smoothing"] = (_exponential_smoothing_forecast(series), es_mae, es_rmse, es_wape)

                if rf_model is not None and len(rows) >= 6:
                    # Walk-forward evaluation of RF on last holdout windows
                    rf_act, rf_pred = [], []
                    holdout = min(3, max(1, len(rows) // 4))
                    for i in range(len(rows) - holdout, len(rows)):
                        rf_act.append(float(rows[i].units_sold))
                        rf_pred.append(_predict_rf_next(rf_model, rows[:i], prod, cat_index, rows[i].sales_period))
                    rf_mae, rf_rmse, rf_wape = _compute_metrics(rf_act, rf_pred)
                    model_comparison_totals["random_forest"][0].extend(rf_act)
                    model_comparison_totals["random_forest"][1].extend(rf_pred)
                    candidates["random_forest"] = (
                        _predict_rf_next(rf_model, rows, prod, cat_index, horizon_start),
                        rf_mae,
                        rf_rmse,
                        rf_wape,
                    )

                # Choose model according to strategy or lowest chronological MAE
                if model_strategy != "auto" and model_strategy in candidates:
                    chosen_model = model_strategy
                else:
                    chosen_model = min(
                        candidates.keys(),
                        key=lambda k: candidates[k][1] if candidates[k][1] is not None else float("inf"),
                    )

                weekly_baseline, mae, rmse, wape = candidates[chosen_model]
                quality_flag = "OK"
                confidence_note = f"Chronologically validated over {len(series)} weeks."

                # Collect aggregate backtest points for chosen model
                if chosen_model == "moving_average":
                    agg_actuals.extend(ma_act)
                    agg_preds.extend(ma_pred)
                elif chosen_model == "exponential_smoothing":
                    agg_actuals.extend(es_act)
                    agg_preds.extend(es_pred)
                elif chosen_model == "random_forest" and rf_model is not None:
                    holdout = min(3, max(1, len(rows) // 4))
                    for i in range(len(rows) - holdout, len(rows)):
                        agg_actuals.append(float(rows[i].units_sold))
                        agg_preds.append(_predict_rf_next(rf_model, rows[:i], prod, cat_index, rows[i].sales_period))

                # Stockout censorship warning if recent weeks had stockouts
                if any(r.stockout_flag for r in rows[-4:]):
                    confidence_note += " Recent stockout flag detected; true demand may be understated."

            baseline_units = round(max(0.0, weekly_baseline * horizon_weeks), 2)
            uplift_pct, matched_events, event_note = _find_matching_events(events, prod, horizon_start, horizon_end)
            predicted_units = round(max(0.0, baseline_units * (1.0 + uplift_pct)), 2)
            avg_daily_demand = round(predicted_units / horizon_days, 3)

            if event_note:
                confidence_note = f"{confidence_note} {event_note}".strip()
            elif matched_events and uplift_pct != 0.0:
                confidence_note = f"{confidence_note} Applied {uplift_pct * 100:+.1f}% uplift from {len(matched_events)} horizon event(s).".strip()

            db.add(
                ForecastResult(
                    forecast_id=f"FRC-{uuid.uuid4().hex[:10].upper()}",
                    run_id=run_id,
                    product_id=prod.product_id,
                    baseline_units=baseline_units,
                    event_uplift_pct=uplift_pct,
                    predicted_units=predicted_units,
                    avg_daily_demand=avg_daily_demand,
                    model_used=chosen_model,
                    quality_flag=quality_flag,
                    confidence_note=confidence_note,
                    mae=mae,
                    rmse=rmse,
                    wape=wape,
                    event_names_json=json.dumps(matched_events),
                )
            )

        agg_mae, agg_rmse, agg_wape = _compute_metrics(agg_actuals, agg_preds)
        comparison = {}
        for m_name, (m_act, m_pred) in model_comparison_totals.items():
            m_mae, m_rmse, m_wape = _compute_metrics(m_act, m_pred)
            if m_mae is not None:
                comparison[m_name] = {"mae": m_mae, "rmse": m_rmse, "wape": m_wape, "samples": len(m_act)}

        duration_ms = int((time.perf_counter() - t0) * 1000)
        run.status = "COMPLETED"
        run.duration_ms = duration_ms
        run.metrics_json = json.dumps({
            "skus_forecasted": len(products),
            "low_confidence_skus": low_confidence_count,
            "aggregate_mae": agg_mae,
            "aggregate_rmse": agg_rmse,
            "aggregate_wape": agg_wape,
            "model_comparison": comparison,
        })

        db.add(
            ApprovalAudit(
                audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
                actor_id=actor_id,
                actor_role=actor_role,
                action="FORECAST_RUN",
                comment=f"Completed forecast {run_id} ({len(products)} SKUs, horizon {horizon_days}d, WAPE={agg_wape}).",
                details_json=run.metrics_json,
            )
        )
        db.commit()
        return run

    except Exception as exc:
        run.status = "FAILED"
        run.error_message = str(exc)
        run.duration_ms = int((time.perf_counter() - t0) * 1000)
        db.commit()
        raise
