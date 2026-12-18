"""Purchase Order Draft Generation, Versioning, Email Review, and Idempotent Approval Service."""
from datetime import datetime, timezone
import json
import uuid
import jwt
from flask import current_app

from backend.auth import create_review_token, decode_token
from backend.models import ApprovalAudit, POLine, PurchaseOrder, Recommendation, Supplier
from backend.services.email_service import dispatch_po_email

PRIORITY_RANK = {"HIGH": 0, "MEDIUM": 1, "LOW": 2, "NONE": 3}


def _highest_priority(priorities: list[str]) -> str:
    if not priorities:
        return "LOW"
    return min(priorities, key=lambda p: PRIORITY_RANK.get(p, 9))


def generate_po_drafts_for_run(
    db,
    run_id: str,
    actor_id: str,
    actor_role: str,
    send_emails: bool = True,
    buyer_email: str | None = None,
) -> list[PurchaseOrder]:
    """Group REORDER recommendations by supplier into versioned PO drafts and notify buyer."""
    reorders = (
        db.query(Recommendation)
        .filter(
            Recommendation.run_id == run_id,
            Recommendation.action_type == "REORDER",
            Recommendation.suggested_qty > 0,
        )
        .all()
    )
    if not reorders:
        return []

    # Group by supplier_id
    by_supplier: dict[str, list[Recommendation]] = {}
    for rec in reorders:
        sup_id = rec.product.supplier_id
        by_supplier.setdefault(sup_id, []).append(rec)

    created_pos: list[PurchaseOrder] = []
    base_url = current_app.config["APP_BASE_URL"].rstrip("/")

    for sup_id, recs in by_supplier.items():
        # Sort lines by urgency descending
        recs_sorted = sorted(recs, key=lambda r: (PRIORITY_RANK.get(r.priority, 9), -r.priority_score))
        po_id = f"PO-{uuid.uuid4().hex[:8].upper()}"
        version = 1
        token, jti, expires_at = create_review_token(po_id, version)

        total_cost = round(sum(r.suggested_qty * float(r.product.unit_cost) for r in recs_sorted), 2)
        highest_prio = _highest_priority([r.priority for r in recs_sorted])

        po = PurchaseOrder(
            po_id=po_id,
            run_id=run_id,
            supplier_id=sup_id,
            version=version,
            status="PENDING_BUYER",
            estimated_total=total_cost,
            highest_priority=highest_prio,
            review_token_jti=jti,
            token_expires_at=expires_at,
            token_used=False,
            email_status="NOT_SENT",
        )
        db.add(po)
        db.flush()

        for rec in recs_sorted:
            unit_cost = float(rec.product.unit_cost)
            line_total = round(rec.suggested_qty * unit_cost, 2)
            db.add(
                POLine(
                    po_line_id=f"POL-{uuid.uuid4().hex[:10].upper()}",
                    po_id=po_id,
                    product_id=rec.product_id,
                    rec_id=rec.rec_id,
                    priority=rec.priority,
                    quantity=int(rec.suggested_qty),
                    original_quantity=int(rec.suggested_qty),
                    unit_cost=unit_cost,
                    line_total=line_total,
                    rationale=rec.rationale,
                )
            )

        db.add(
            ApprovalAudit(
                audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
                po_id=po_id,
                actor_id=actor_id,
                actor_role=actor_role,
                action="PO_DRAFT_CREATED",
                version=version,
                comment=f"Created PO draft {po_id} v{version} for supplier {sup_id} ({len(recs_sorted)} lines, ${total_cost:,.2f}).",
            )
        )
        db.commit()

        if send_emails:
            review_link = f"{base_url}/#review?po_id={po_id}&token={token}"
            dispatch_po_email(
                db,
                po=po,
                review_link=review_link,
                recipient_email=buyer_email,
                actor_id=actor_id,
                actor_role=actor_role,
            )

        created_pos.append(po)

    return created_pos


def edit_po_lines(
    db,
    po: PurchaseOrder,
    line_updates: list[dict],
    expected_version: int,
    actor_id: str,
    actor_role: str,
    comment: str = "",
) -> tuple[PurchaseOrder | None, str | None, int]:
    """Allow buyer to adjust line quantities on a pending draft, incrementing version safely."""
    if po.status in ("APPROVED", "REJECTED"):
        return None, f"PO {po.po_id} is already {po.status} and cannot be edited.", 409

    if int(expected_version) != po.version:
        return None, f"Version mismatch: draft is at v{po.version}, received v{expected_version}. Refresh before editing.", 409

    lines_by_id = {ln.po_line_id: ln for ln in po.lines}
    changes = []
    for upd in line_updates:
        lid = upd.get("po_line_id")
        if lid not in lines_by_id:
            return None, f"PO line '{lid}' not found in {po.po_id}.", 400
        try:
            new_qty = int(upd.get("quantity"))
        except (TypeError, ValueError):
            return None, f"Invalid integer quantity for line '{lid}'.", 400
        if new_qty < 0:
            return None, f"Quantity cannot be negative for line '{lid}'.", 400

        ln = lines_by_id[lid]
        if ln.quantity != new_qty:
            changes.append({"po_line_id": lid, "product_id": ln.product_id, "from": ln.quantity, "to": new_qty})
            ln.quantity = new_qty
            ln.line_total = round(new_qty * ln.unit_cost, 2)

    po.version += 1
    po.estimated_total = round(sum(ln.line_total for ln in po.lines), 2)
    po.updated_at = datetime.now(timezone.utc)

    # Re-issue review token bound to the new version
    token, jti, expires_at = create_review_token(po.po_id, po.version)
    po.review_token_jti = jti
    po.token_expires_at = expires_at
    po.token_used = False

    db.add(
        ApprovalAudit(
            audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
            po_id=po.po_id,
            actor_id=actor_id,
            actor_role=actor_role,
            action="PO_DRAFT_EDITED",
            version=po.version,
            comment=comment or f"Updated {len(changes)} line(s); bumped to v{po.version}.",
            details_json=json.dumps({"changes": changes, "new_total": po.estimated_total}),
        )
    )
    db.commit()
    return po, None, 200


def validate_review_token(db, token: str) -> tuple[PurchaseOrder | None, str | None, int]:
    """Validate review token for read-only inspection (NEVER mutates PO status)."""
    try:
        payload = decode_token(token)
    except jwt.ExpiredSignatureError:
        return None, "Review link token has expired.", 401
    except jwt.InvalidTokenError:
        return None, "Invalid review link token.", 401

    if payload.get("type") != "po_review":
        return None, "Invalid token type.", 401

    po = db.query(PurchaseOrder).filter(PurchaseOrder.po_id == payload.get("po_id")).first()
    if not po:
        return None, "Purchase order not found.", 404

    if po.review_token_jti != payload.get("jti"):
        return None, "Review token has been superseded by a newer draft version.", 409

    if po.token_used and po.status in ("APPROVED", "REJECTED"):
        # Still allow viewing the decided PO cleanly
        return po, None, 200

    return po, None, 200


def decide_po(
    db,
    po: PurchaseOrder,
    decision: str,  # APPROVED | REJECTED
    expected_version: int | None,
    actor_id: str,
    actor_role: str,
    comment: str = "",
    review_token: str | None = None,
) -> tuple[dict, int]:
    """Idempotently approve or reject a specific PO draft version with strict security checks."""
    # Idempotency check (SAD Section 8 & 13: duplicate buyer click returns existing decision)
    if po.status == decision:
        return {
            "po_id": po.po_id,
            "status": po.status,
            "version": po.version,
            "decided_by": po.decided_by,
            "decided_at": po.decided_at.isoformat() if po.decided_at else None,
            "idempotent": True,
            "message": f"PO {po.po_id} was already {po.status}; returning existing confirmation.",
        }, 200

    if po.status in ("APPROVED", "REJECTED") and po.status != decision:
        return {
            "error": f"PO {po.po_id} has already been {po.status} by {po.decided_by} and cannot transition to {decision}."
        }, 409

    if expected_version is not None and int(expected_version) != po.version:
        return {
            "error": f"Stale draft version: expected v{expected_version}, current draft is v{po.version}. Refresh before approving."
        }, 409

    if review_token:
        try:
            payload = decode_token(review_token)
        except jwt.ExpiredSignatureError:
            return {"error": "Review link token has expired."}, 401
        except jwt.InvalidTokenError:
            return {"error": "Invalid review link token."}, 401

        if payload.get("type") != "po_review" or payload.get("po_id") != po.po_id:
            return {"error": "Review token does not match this Purchase Order."}, 403
        if payload.get("jti") != po.review_token_jti:
            return {"error": "Review token is stale for the current draft version."}, 409
        if po.token_used:
            return {"error": "Single-use review token has already been consumed."}, 409

    if decision == "REJECTED" and not (comment or "").strip():
        return {"error": "A rejection reason/comment is required when rejecting a PO draft."}, 400

    now_utc = datetime.now(timezone.utc)
    po.status = decision
    po.decided_by = actor_id
    po.decided_at = now_utc
    po.decision_comment = comment.strip() if comment else ("One-click confirmed by store buyer." if decision == "APPROVED" else "")
    po.updated_at = now_utc
    po.token_used = True

    db.add(
        ApprovalAudit(
            audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
            po_id=po.po_id,
            actor_id=actor_id,
            actor_role=actor_role,
            action=f"PO_{decision}",
            version=po.version,
            comment=po.decision_comment,
            details_json=json.dumps({
                "estimated_total": po.estimated_total,
                "line_count": len(po.lines),
                "via_review_token": bool(review_token),
            }),
        )
    )
    db.commit()

    return {
        "po_id": po.po_id,
        "status": po.status,
        "version": po.version,
        "decided_by": po.decided_by,
        "decided_at": po.decided_at.isoformat(),
        "decision_comment": po.decision_comment,
        "idempotent": False,
        "message": f"PO {po.po_id} (v{po.version}) {po.status.lower()} successfully.",
    }, 200
