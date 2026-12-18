"""Email Notification & Persistent Outbox Service (SAD Section 9)."""
from datetime import datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import smtplib
import uuid
from flask import current_app

from backend.models import ApprovalAudit, EmailOutbox, PurchaseOrder


def build_po_email_content(po: PurchaseOrder, review_link: str) -> tuple[str, str, str]:
    supplier_name = po.supplier.name if po.supplier else po.supplier_id
    urgent_lines = [ln for ln in po.lines if ln.priority == "HIGH"]
    subject = f"[{po.highest_priority} PRIORITY] Purchase Order Draft {po.po_id} (v{po.version}) — {supplier_name} (${po.estimated_total:,.2f})"

    rows_html = ""
    rows_txt = []
    for ln in sorted(po.lines, key=lambda x: (0 if x.priority == "HIGH" else 1 if x.priority == "MEDIUM" else 2, -x.line_total)):
        pname = ln.product.name if ln.product else ln.product_id
        badge_color = "#dc2626" if ln.priority == "HIGH" else "#d97706" if ln.priority == "MEDIUM" else "#2563eb"
        rows_html += (
            f"<tr>"
            f"<td style='padding:8px;border-bottom:1px solid #e2e8f0;'><strong>{ln.product_id}</strong><br><small>{pname}</small></td>"
            f"<td style='padding:8px;border-bottom:1px solid #e2e8f0;'><span style='color:{badge_color};font-weight:700;'>{ln.priority}</span></td>"
            f"<td style='padding:8px;border-bottom:1px solid #e2e8f0;text-align:right;'>{ln.quantity}</td>"
            f"<td style='padding:8px;border-bottom:1px solid #e2e8f0;text-align:right;'>${ln.unit_cost:,.2f}</td>"
            f"<td style='padding:8px;border-bottom:1px solid #e2e8f0;text-align:right;'><strong>${ln.line_total:,.2f}</strong></td>"
            f"</tr>"
        )
        rows_txt.append(f"  - [{ln.priority}] {ln.product_id} ({pname}): Qty {ln.quantity} x ${ln.unit_cost:.2f} = ${ln.line_total:.2f}")

    body_html = f"""
    <div style="font-family:Arial,sans-serif;max-width:680px;margin:0 auto;color:#0f172a;border:1px solid #e2e8f0;border-radius:10px;overflow:hidden;">
      <div style="background:#0f172a;color:#f8fafc;padding:20px 24px;">
        <h2 style="margin:0;font-size:18px;">DemandSense AI — Prioritized Purchase Order Draft</h2>
        <p style="margin:6px 0 0;color:#94a3b8;font-size:13px;">PO {po.po_id} • Version {po.version} • Supplier: {supplier_name}</p>
      </div>
      <div style="padding:20px 24px;">
        <p style="margin-top:0;">Hello Store Buyer,</p>
        <p>The UC-47 Demand Sensing Engine has generated a prioritized replenishment draft containing <strong>{len(po.lines)} SKU(s)</strong>
        (<strong>{len(urgent_lines)} High-Priority stockout risk</strong>) with an estimated total of <strong>${po.estimated_total:,.2f}</strong>.</p>
        <table style="width:100%;border-collapse:collapse;font-size:13px;margin:16px 0;">
          <thead>
            <tr style="background:#f1f5f9;text-align:left;">
              <th style="padding:8px;">Product</th>
              <th style="padding:8px;">Priority</th>
              <th style="padding:8px;text-align:right;">Qty</th>
              <th style="padding:8px;text-align:right;">Unit Cost</th>
              <th style="padding:8px;text-align:right;">Line Total</th>
            </tr>
          </thead>
          <tbody>{rows_html}</tbody>
        </table>
        <div style="margin:24px 0;text-align:center;">
          <a href="{review_link}" style="display:inline-block;background:#2563eb;color:#ffffff;text-decoration:none;padding:12px 24px;border-radius:8px;font-weight:700;">
            Review &amp; One-Click Confirm PO Draft
          </a>
        </div>
        <p style="font-size:12px;color:#64748b;">
          Security Notice: Opening this link opens the Buyer Review screen and does <strong>not</strong> auto-approve the order.
          Explicit confirmation is required. Token expires in 24 hours and is single-use.
        </p>
      </div>
    </div>
    """

    body_text = (
        f"DemandSense AI — Prioritized Purchase Order Draft\n"
        f"PO ID: {po.po_id} (v{po.version})\n"
        f"Supplier: {supplier_name}\n"
        f"Urgent High-Priority Lines: {len(urgent_lines)} / {len(po.lines)}\n"
        f"Estimated Total: ${po.estimated_total:,.2f}\n\n"
        + "\n".join(rows_txt)
        + f"\n\nReview & One-Click Confirm Link:\n{review_link}\n"
        + "\nSecurity Notice: Opening the link opens the review page; explicit buyer confirmation is required.\n"
    )
    return subject, body_html, body_text


def dispatch_po_email(
    db,
    po: PurchaseOrder,
    review_link: str,
    recipient_email: str | None = None,
    actor_id: str = "system",
    actor_role: str = "manager",
    simulate_failure: bool = False,
) -> EmailOutbox:
    """Send buyer notification via SMTP if configured, otherwise queue in persistent Email Outbox."""
    to_email = recipient_email or current_app.config["BUYER_DEFAULT_EMAIL"]
    subject, body_html, body_text = build_po_email_content(po, review_link)

    smtp_host = current_app.config.get("SMTP_HOST", "")
    status = "QUEUED_OUTBOX"
    error_message = None

    if simulate_failure:
        status = "FAILED"
        error_message = "Simulated SMTP transport error (draft safely preserved for retry)."
    elif smtp_host:
        try:
            msg = MIMEMultipart("alternative")
            msg["Subject"] = subject
            msg["From"] = current_app.config["SMTP_FROM"]
            msg["To"] = to_email
            msg.attach(MIMEText(body_text, "plain"))
            msg.attach(MIMEText(body_html, "html"))

            with smtplib.SMTP(smtp_host, current_app.config["SMTP_PORT"], timeout=10) as server:
                server.starttls()
                smtp_user = current_app.config.get("SMTP_USER", "")
                smtp_pass = current_app.config.get("SMTP_PASSWORD", "")
                if smtp_user and smtp_pass:
                    server.login(smtp_user, smtp_pass)
                server.sendmail(msg["From"], [to_email], msg.as_string())
            status = "SENT"
        except Exception as exc:
            status = "FAILED"
            error_message = f"SMTP delivery failed: {exc}"

    now_utc = datetime.now(timezone.utc)
    email_rec = EmailOutbox(
        email_id=f"EML-{uuid.uuid4().hex[:10].upper()}",
        po_id=po.po_id,
        recipient_email=to_email,
        subject=subject,
        body_html=body_html,
        body_text=body_text,
        review_link=review_link,
        status=status,
        error_message=error_message,
        sent_at=now_utc,
    )
    po.email_status = status
    po.email_sent_at = now_utc

    db.add(email_rec)
    db.add(
        ApprovalAudit(
            audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
            po_id=po.po_id,
            actor_id=actor_id,
            actor_role=actor_role,
            action="EMAIL_DISPATCHED" if status != "FAILED" else "EMAIL_FAILED",
            version=po.version,
            comment=f"Email {status} to {to_email}" + (f" ({error_message})" if error_message else ""),
        )
    )
    db.commit()
    return email_rec
