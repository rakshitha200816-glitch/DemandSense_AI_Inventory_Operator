"""SQLAlchemy ORM models aligned with SAD Section 7 (INV-AI-SAD-001)."""
from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from backend.database import Base


def utcnow():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    user_id = Column(String(64), primary_key=True)
    username = Column(String(80), unique=True, nullable=False, index=True)
    full_name = Column(String(120), nullable=False)
    email = Column(String(150), nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(32), nullable=False, index=True)  # admin | manager | buyer | operator | auditor
    active_status = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class Supplier(Base):
    __tablename__ = "suppliers"

    supplier_id = Column(String(64), primary_key=True)
    name = Column(String(150), nullable=False)
    email = Column(String(150), nullable=False)
    lead_time_days = Column(Integer, nullable=False, default=5)
    moq = Column(Integer, nullable=False, default=1)
    pack_size = Column(Integer, nullable=False, default=1)
    active_status = Column(Boolean, default=True, nullable=False)

    products = relationship("Product", back_populates="supplier")
    purchase_orders = relationship("PurchaseOrder", back_populates="supplier")


class Product(Base):
    __tablename__ = "products"

    product_id = Column(String(64), primary_key=True)
    name = Column(String(180), nullable=False)
    category = Column(String(100), nullable=False, index=True)
    unit_cost = Column(Float, nullable=False, default=1.0)
    unit_price = Column(Float, nullable=False, default=2.0)
    supplier_id = Column(String(64), ForeignKey("suppliers.supplier_id"), nullable=False, index=True)
    pack_size = Column(Integer, nullable=False, default=1)
    moq = Column(Integer, nullable=False, default=1)
    active_status = Column(Boolean, default=True, nullable=False)

    supplier = relationship("Supplier", back_populates="products")
    sales = relationship("Sales", back_populates="product", cascade="all, delete-orphan")
    snapshots = relationship("InventorySnapshot", back_populates="product", cascade="all, delete-orphan")


class ImportBatch(Base):
    __tablename__ = "import_batches"

    batch_id = Column(String(64), primary_key=True)
    file_type = Column(String(32), nullable=False)  # sales | events | inventory
    filename = Column(String(255), nullable=False)
    file_hash = Column(String(64), nullable=False)
    uploaded_by = Column(String(64), nullable=False)
    uploaded_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    total_rows = Column(Integer, nullable=False, default=0)
    accepted_rows = Column(Integer, nullable=False, default=0)
    rejected_rows = Column(Integer, nullable=False, default=0)
    status = Column(String(32), nullable=False, default="COMPLETED")
    warnings_json = Column(Text, default="[]", nullable=False)
    rejected_details_json = Column(Text, default="[]", nullable=False)


class Sales(Base):
    __tablename__ = "sales"
    __table_args__ = (
        UniqueConstraint("product_id", "sales_period", name="uq_sales_product_period"),
    )

    sales_id = Column(String(64), primary_key=True)
    product_id = Column(String(64), ForeignKey("products.product_id"), nullable=False, index=True)
    sales_period = Column(Date, nullable=False, index=True)
    units_sold = Column(Float, nullable=False)
    net_sales = Column(Float, nullable=False, default=0.0)
    stockout_flag = Column(Boolean, default=False, nullable=False)
    batch_id = Column(String(64), ForeignKey("import_batches.batch_id"), nullable=True)

    product = relationship("Product", back_populates="sales")


class InventorySnapshot(Base):
    __tablename__ = "inventory_snapshots"

    snapshot_id = Column(String(64), primary_key=True)
    product_id = Column(String(64), ForeignKey("products.product_id"), nullable=False, index=True)
    captured_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    on_hand = Column(Float, nullable=False, default=0.0)
    reserved = Column(Float, nullable=False, default=0.0)
    safety_stock = Column(Float, nullable=False, default=0.0)
    confirmed_incoming = Column(Float, nullable=False, default=0.0)

    product = relationship("Product", back_populates="snapshots")


class Event(Base):
    __tablename__ = "events"

    event_id = Column(String(64), primary_key=True)
    name = Column(String(180), nullable=False)
    date = Column(Date, nullable=False, index=True)
    location = Column(String(120), nullable=False, default="All Stores")
    event_type = Column(String(80), nullable=False, default="Local Event")
    relevant_category = Column(String(100), nullable=True)
    relevant_product_id = Column(String(64), nullable=True)
    impact_factor = Column(Float, nullable=True)  # e.g., 0.25 for +25% uplift; None if unknown
    source = Column(String(120), nullable=False, default="Uploaded Sheet")
    batch_id = Column(String(64), ForeignKey("import_batches.batch_id"), nullable=True)


class ForecastRun(Base):
    __tablename__ = "forecast_runs"

    run_id = Column(String(64), primary_key=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    created_by = Column(String(64), nullable=False)
    horizon_days = Column(Integer, nullable=False, default=14)
    horizon_start = Column(Date, nullable=False)
    horizon_end = Column(Date, nullable=False)
    model_strategy = Column(String(64), nullable=False, default="auto")
    model_version = Column(String(64), nullable=False, default="uc47-v1.0")
    status = Column(String(32), nullable=False, default="COMPLETED")  # RUNNING | COMPLETED | FAILED
    duration_ms = Column(Integer, nullable=False, default=0)
    metrics_json = Column(Text, default="{}", nullable=False)
    error_message = Column(Text, nullable=True)

    results = relationship("ForecastResult", back_populates="run", cascade="all, delete-orphan")


class ForecastResult(Base):
    __tablename__ = "forecast_results"

    forecast_id = Column(String(64), primary_key=True)
    run_id = Column(String(64), ForeignKey("forecast_runs.run_id"), nullable=False, index=True)
    product_id = Column(String(64), ForeignKey("products.product_id"), nullable=False, index=True)
    baseline_units = Column(Float, nullable=False)
    event_uplift_pct = Column(Float, nullable=False, default=0.0)
    predicted_units = Column(Float, nullable=False)
    avg_daily_demand = Column(Float, nullable=False)
    model_used = Column(String(64), nullable=False)
    quality_flag = Column(String(64), nullable=False, default="OK")  # OK | LOW_CONFIDENCE_FALLBACK
    confidence_note = Column(Text, nullable=False, default="")
    mae = Column(Float, nullable=True)
    rmse = Column(Float, nullable=True)
    wape = Column(Float, nullable=True)
    event_names_json = Column(Text, default="[]", nullable=False)

    run = relationship("ForecastRun", back_populates="results")
    product = relationship("Product")


class Recommendation(Base):
    __tablename__ = "recommendations"

    rec_id = Column(String(64), primary_key=True)
    run_id = Column(String(64), ForeignKey("forecast_runs.run_id"), nullable=False, index=True)
    forecast_id = Column(String(64), ForeignKey("forecast_results.forecast_id"), nullable=False)
    product_id = Column(String(64), ForeignKey("products.product_id"), nullable=False, index=True)
    action_type = Column(String(32), nullable=False, index=True)  # REORDER | OVERSTOCK_CLEARANCE | HEALTHY
    priority = Column(String(16), nullable=False, index=True)  # HIGH | MEDIUM | LOW | NONE
    priority_score = Column(Float, nullable=False, default=0.0)
    usable_stock = Column(Float, nullable=False, default=0.0)
    confirmed_incoming = Column(Float, nullable=False, default=0.0)
    safety_stock = Column(Float, nullable=False, default=0.0)
    reorder_point = Column(Float, nullable=False, default=0.0)
    target_stock_level = Column(Float, nullable=False, default=0.0)
    days_of_cover = Column(Float, nullable=False, default=0.0)
    suggested_qty = Column(Integer, nullable=False, default=0)
    projected_surplus = Column(Float, nullable=False, default=0.0)
    estimated_cost = Column(Float, nullable=False, default=0.0)
    stale_snapshot_warning = Column(Boolean, default=False, nullable=False)
    rationale = Column(Text, nullable=False, default="")

    product = relationship("Product")
    forecast = relationship("ForecastResult")


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"

    po_id = Column(String(64), primary_key=True)
    run_id = Column(String(64), ForeignKey("forecast_runs.run_id"), nullable=False, index=True)
    supplier_id = Column(String(64), ForeignKey("suppliers.supplier_id"), nullable=False, index=True)
    version = Column(Integer, nullable=False, default=1)
    status = Column(String(32), nullable=False, default="PENDING_BUYER", index=True)  # DRAFT | PENDING_BUYER | APPROVED | REJECTED
    estimated_total = Column(Float, nullable=False, default=0.0)
    highest_priority = Column(String(16), nullable=False, default="LOW")
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    review_token_jti = Column(String(64), nullable=True)
    token_expires_at = Column(DateTime(timezone=True), nullable=True)
    token_used = Column(Boolean, default=False, nullable=False)
    email_status = Column(String(32), nullable=False, default="NOT_SENT")  # NOT_SENT | QUEUED_OUTBOX | SENT | FAILED
    email_sent_at = Column(DateTime(timezone=True), nullable=True)
    decided_by = Column(String(64), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    decision_comment = Column(Text, nullable=True)

    supplier = relationship("Supplier", back_populates="purchase_orders")
    lines = relationship("POLine", back_populates="purchase_order", cascade="all, delete-orphan")
    audits = relationship("ApprovalAudit", back_populates="purchase_order", cascade="all, delete-orphan")


class POLine(Base):
    __tablename__ = "po_lines"

    po_line_id = Column(String(64), primary_key=True)
    po_id = Column(String(64), ForeignKey("purchase_orders.po_id"), nullable=False, index=True)
    product_id = Column(String(64), ForeignKey("products.product_id"), nullable=False)
    rec_id = Column(String(64), ForeignKey("recommendations.rec_id"), nullable=True)
    priority = Column(String(16), nullable=False, default="MEDIUM")
    quantity = Column(Integer, nullable=False)
    original_quantity = Column(Integer, nullable=False)
    unit_cost = Column(Float, nullable=False)
    line_total = Column(Float, nullable=False)
    rationale = Column(Text, nullable=False, default="")

    purchase_order = relationship("PurchaseOrder", back_populates="lines")
    product = relationship("Product")


class ApprovalAudit(Base):
    __tablename__ = "approval_audits"

    audit_id = Column(String(64), primary_key=True)
    po_id = Column(String(64), ForeignKey("purchase_orders.po_id"), nullable=True, index=True)
    actor_id = Column(String(64), nullable=False)
    actor_role = Column(String(32), nullable=False)
    action = Column(String(64), nullable=False, index=True)
    version = Column(Integer, nullable=True)
    timestamp = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    comment = Column(Text, nullable=True)
    details_json = Column(Text, default="{}", nullable=False)

    purchase_order = relationship("PurchaseOrder", back_populates="audits")


class EmailOutbox(Base):
    __tablename__ = "email_outbox"

    email_id = Column(String(64), primary_key=True)
    po_id = Column(String(64), ForeignKey("purchase_orders.po_id"), nullable=False, index=True)
    recipient_email = Column(String(150), nullable=False)
    subject = Column(String(255), nullable=False)
    body_html = Column(Text, nullable=False)
    body_text = Column(Text, nullable=False)
    review_link = Column(String(500), nullable=False)
    status = Column(String(32), nullable=False, default="QUEUED_OUTBOX")  # SENT | QUEUED_OUTBOX | FAILED
    error_message = Column(Text, nullable=True)
    sent_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class SystemConfig(Base):
    __tablename__ = "system_config"

    key = Column(String(80), primary_key=True)
    value = Column(String(255), nullable=False)
    description = Column(String(255), nullable=False, default="")
    updated_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
