"""Purchase Order draft, buyer review token, email dispatch, and approval/rejection routes."""
from flask import Blueprint, current_app, g, jsonify, request

from backend.auth import create_review_token, require_auth, require_roles
from backend.database import get_session
from backend.models import EmailOutbox, ForecastRun, PurchaseOrder
from backend.services.email_service import dispatch_po_email
from backend.services.po_service import (
    decide_po,
    edit_po_lines,
    generate_po_drafts_for_run,
    validate_review_token,
)

po_bp = Blueprint("purchase_orders", __name__, url_prefix="/api")


def _serialize_po(po: PurchaseOrder, include_lines: bool = True) -> dict:
    data = {
        "po_id": po.po_id,
        "run_id": po.run_id,
        "supplier_id": po.supplier_id,
        "supplier_name": po.supplier.name if po.supplier else po.supplier_id,
        "supplier_email": po.supplier.email if po.supplier else "",
        "lead_time_days": po.supplier.lead_time_days if po.supplier else 5,
        "version": po.version,
        "status": po.status,
        "estimated_total": po.estimated_total,
        "highest_priority": po.highest_priority,
        "email_status": po.email_status,
        "email_sent_at": po.email_sent_at.isoformat() if po.email_sent_at else None,
        "created_at": po.created_at.isoformat(),
        "updated_at": po.updated_at.isoformat(),
        "decided_by": po.decided_by,
        "decided_at": po.decided_at.isoformat() if po.decided_at else None,
        "decision_comment": po.decision_comment,
        "line_count": len(po.lines),
    }
    if include_lines:
        data["lines"] = [
            {
                "po_line_id": ln.po_line_id,
                "product_id": ln.product_id,
                "product_name": ln.product.name if ln.product else ln.product_id,
                "category": ln.product.category if ln.product else "",
                "priority": ln.priority,
                "quantity": ln.quantity,
                "original_quantity": ln.original_quantity,
                "unit_cost": ln.unit_cost,
                "line_total": ln.line_total,
                "rationale": ln.rationale,
            }
            for ln in sorted(po.lines, key=lambda x: (0 if x.priority == "HIGH" else 1 if x.priority == "MEDIUM" else 2, -x.line_total))
        ]
    return data


@po_bp.post("/purchase-orders/drafts")
@require_roles("admin", "manager", "buyer")
def create_po_drafts():
    data = request.get_json(silent=True) or {}
    db = get_session()
    run_id = data.get("run_id")
    if not run_id:
        latest = db.query(ForecastRun).filter(ForecastRun.status == "COMPLETED").order_by(ForecastRun.created_at.desc()).first()
        if not latest:
            return jsonify({"error": "No completed forecast run found. Run forecast first."}), 400
        run_id = latest.run_id

    send_emails = bool(data.get("send_emails", True))
    buyer_email = data.get("buyer_email")
    pos = generate_po_drafts_for_run(
        db,
        run_id=run_id,
        actor_id=g.current_user.username,
        actor_role=g.current_user.role,
        send_emails=send_emails,
        buyer_email=buyer_email,
    )
    return jsonify({
        "run_id": run_id,
        "drafts_created": len(pos),
        "purchase_orders": [_serialize_po(p) for p in pos],
    }), 201


@po_bp.get("/purchase-orders")
@require_auth
def list_pos():
    db = get_session()
    status = request.args.get("status")
    q = db.query(PurchaseOrder)
    if status:
        q = q.filter(PurchaseOrder.status == status.upper())
    pos = q.order_by(PurchaseOrder.created_at.desc()).all()
    return jsonify([_serialize_po(p, include_lines=True) for p in pos])


@po_bp.get("/purchase-orders/review-token")
@require_auth
def review_by_token():
    """Read-only inspection of a PO via secure email link (NEVER mutates order status)."""
    token = request.args.get("token", "").strip()
    if not token:
        return jsonify({"error": "Missing review token."}), 400
    db = get_session()
    po, err, code = validate_review_token(db, token)
    if err:
        return jsonify({"error": err}), code
    return jsonify({"purchase_order": _serialize_po(po), "review_token": token}), 200


@po_bp.get("/purchase-orders/<po_id>")
@require_auth
def get_po(po_id: str):
    db = get_session()
    po = db.query(PurchaseOrder).filter(PurchaseOrder.po_id == po_id).first()
    if not po:
        return jsonify({"error": f"Purchase order '{po_id}' not found."}), 404
    return jsonify(_serialize_po(po))


@po_bp.patch("/purchase-orders/<po_id>")
@require_roles("buyer")
def update_po(po_id: str):
    data = request.get_json(silent=True) or {}
    db = get_session()
    po = db.query(PurchaseOrder).filter(PurchaseOrder.po_id == po_id).first()
    if not po:
        return jsonify({"error": f"Purchase order '{po_id}' not found."}), 404

    expected_version = data.get("version")
    lines = data.get("lines")
    if expected_version is None or not isinstance(lines, list):
        return jsonify({"error": "Both 'version' and 'lines' list are required."}), 400

    updated, err, code = edit_po_lines(
        db,
        po=po,
        line_updates=lines,
        expected_version=expected_version,
        actor_id=g.current_user.username,
        actor_role=g.current_user.role,
        comment=data.get("comment", ""),
    )
    if err:
        return jsonify({"error": err}), code
    return jsonify(_serialize_po(updated)), 200


@po_bp.post("/purchase-orders/<po_id>/send-email")
@require_roles("admin", "manager", "buyer")
def send_or_retry_email(po_id: str):
    data = request.get_json(silent=True) or {}
    db = get_session()
    po = db.query(PurchaseOrder).filter(PurchaseOrder.po_id == po_id).first()
    if not po:
        return jsonify({"error": f"Purchase order '{po_id}' not found."}), 404

    token, jti, expires_at = create_review_token(po.po_id, po.version)
    po.review_token_jti = jti
    po.token_expires_at = expires_at
    po.token_used = False
    db.commit()

    base_url = current_app.config["APP_BASE_URL"].rstrip("/")
    review_link = f"{base_url}/#review?po_id={po.po_id}&token={token}"
    email_rec = dispatch_po_email(
        db,
        po=po,
        review_link=review_link,
        recipient_email=data.get("buyer_email"),
        actor_id=g.current_user.username,
        actor_role=g.current_user.role,
        simulate_failure=bool(data.get("simulate_failure", False)),
    )
    return jsonify({
        "email_id": email_rec.email_id,
        "po_id": po.po_id,
        "status": email_rec.status,
        "error_message": email_rec.error_message,
        "review_link": email_rec.review_link,
    }), 200


@po_bp.post("/purchase-orders/<po_id>/approve")
@require_roles("buyer")
def approve_po(po_id: str):
    data = request.get_json(silent=True) or {}
    db = get_session()
    po = db.query(PurchaseOrder).filter(PurchaseOrder.po_id == po_id).first()
    if not po:
        return jsonify({"error": f"Purchase order '{po_id}' not found."}), 404

    res, code = decide_po(
        db,
        po=po,
        decision="APPROVED",
        expected_version=data.get("version"),
        actor_id=g.current_user.username,
        actor_role=g.current_user.role,
        comment=data.get("comment", ""),
        review_token=data.get("review_token"),
    )
    return jsonify(res), code


@po_bp.post("/purchase-orders/<po_id>/reject")
@require_roles("buyer")
def reject_po(po_id: str):
    data = request.get_json(silent=True) or {}
    db = get_session()
    po = db.query(PurchaseOrder).filter(PurchaseOrder.po_id == po_id).first()
    if not po:
        return jsonify({"error": f"Purchase order '{po_id}' not found."}), 404

    res, code = decide_po(
        db,
        po=po,
        decision="REJECTED",
        expected_version=data.get("version"),
        actor_id=g.current_user.username,
        actor_role=g.current_user.role,
        comment=data.get("comment", ""),
        review_token=data.get("review_token"),
    )
    return jsonify(res), code


@po_bp.get("/emails")
@require_auth
def list_emails():
    db = get_session()
    emails = db.query(EmailOutbox).order_by(EmailOutbox.sent_at.desc()).limit(50).all()
    return jsonify([
        {
            "email_id": e.email_id,
            "po_id": e.po_id,
            "recipient_email": e.recipient_email,
            "subject": e.subject,
            "body_html": e.body_html,
            "body_text": e.body_text,
            "review_link": e.review_link,
            "status": e.status,
            "error_message": e.error_message,
            "sent_at": e.sent_at.isoformat(),
        }
        for e in emails
    ])
