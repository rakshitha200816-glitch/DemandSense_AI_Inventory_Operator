"""Database seeding for demo users, FMCG/Retail/SCL suppliers, products, snapshots, and sample feeds."""
from datetime import datetime, timedelta, timezone
import uuid

from backend.auth import hash_password
from backend.models import (
    ApprovalAudit,
    InventorySnapshot,
    Product,
    Supplier,
    SystemConfig,
    User,
)
from backend.services.inventory_engine import DEFAULT_CONFIG


SAMPLE_SUPPLIERS = [
    {
        "supplier_id": "SUP-MARS",
        "name": "Mars Wrigley Confectionery Dist.",
        "email": "orders@mars-dist.example.com",
        "lead_time_days": 5,
        "moq": 24,
        "pack_size": 12,
    },
    {
        "supplier_id": "SUP-CAMP",
        "name": "Campbell's Pantry & Broth Supply",
        "email": "supply@campbells-dist.example.com",
        "lead_time_days": 7,
        "moq": 18,
        "pack_size": 6,
    },
    {
        "supplier_id": "SUP-BEV",
        "name": "Metro Beverage & Hospitality Co.",
        "email": "dispatch@metrobev.example.com",
        "lead_time_days": 4,
        "moq": 20,
        "pack_size": 10,
    },
    {
        "supplier_id": "SUP-AIT",
        "name": "AIT Worldwide ColdChain Fresh",
        "email": "coldchain@ait-fresh.example.com",
        "lead_time_days": 3,
        "moq": 12,
        "pack_size": 6,
    },
]

SAMPLE_PRODUCTS = [
    # High Stockout Risk + Event Uplift SKUs
    {"product_id": "SKU-CHOC-001", "name": "Galaxy & M&M's Party Mix Pack (500g)", "category": "Confectionery", "unit_cost": 4.20, "unit_price": 7.99, "supplier_id": "SUP-MARS", "pack_size": 12, "moq": 24, "on_hand": 32, "reserved": 8, "safety_stock": 25, "confirmed_incoming": 0},
    {"product_id": "SKU-CHOC-002", "name": "Snickers Fun Size Celebration Bag", "category": "Confectionery", "unit_cost": 3.50, "unit_price": 6.49, "supplier_id": "SUP-MARS", "pack_size": 12, "moq": 24, "on_hand": 45, "reserved": 5, "safety_stock": 20, "confirmed_incoming": 0},
    {"product_id": "SKU-SOUP-101", "name": "Campbell's Chunky Classic Chicken Soup", "category": "Pantry & Soups", "unit_cost": 1.85, "unit_price": 3.49, "supplier_id": "SUP-CAMP", "pack_size": 6, "moq": 18, "on_hand": 28, "reserved": 4, "safety_stock": 30, "confirmed_incoming": 0},
    {"product_id": "SKU-BEV-201", "name": "ElectroSpark Hydration 12-Pack", "category": "Beverages", "unit_cost": 6.80, "unit_price": 12.99, "supplier_id": "SUP-BEV", "pack_size": 10, "moq": 20, "on_hand": 22, "reserved": 4, "safety_stock": 20, "confirmed_incoming": 0},
    {"product_id": "SKU-HOSP-301", "name": "Marriott Guest Gourmet Snack Box", "category": "Hospitality Packs", "unit_cost": 5.40, "unit_price": 10.50, "supplier_id": "SUP-MARS", "pack_size": 12, "moq": 24, "on_hand": 18, "reserved": 2, "safety_stock": 18, "confirmed_incoming": 0},

    # Medium Priority Reorder SKUs
    {"product_id": "SKU-SOUP-102", "name": "Campbell's Tomato & Basil Bisque (6-Pack)", "category": "Pantry & Soups", "unit_cost": 4.10, "unit_price": 7.49, "supplier_id": "SUP-CAMP", "pack_size": 6, "moq": 18, "on_hand": 95, "reserved": 5, "safety_stock": 24, "confirmed_incoming": 12},
    {"product_id": "SKU-BEV-202", "name": "Artisan Cold Brew Coffee Can (250ml)", "category": "Beverages", "unit_cost": 1.60, "unit_price": 3.29, "supplier_id": "SUP-BEV", "pack_size": 10, "moq": 20, "on_hand": 115, "reserved": 10, "safety_stock": 25, "confirmed_incoming": 0},
    {"product_id": "SKU-DAIR-401", "name": "FreshChain Greek Protein Yogurt Cup", "category": "Dairy & Chilled", "unit_cost": 1.15, "unit_price": 2.49, "supplier_id": "SUP-AIT", "pack_size": 6, "moq": 12, "on_hand": 72, "reserved": 6, "safety_stock": 20, "confirmed_incoming": 0},

    # Overstock / Clearance Review SKUs
    {"product_id": "SKU-SOUP-103", "name": "Seasonal Pumpkin Spice Broth Carton", "category": "Pantry & Soups", "unit_cost": 2.30, "unit_price": 4.49, "supplier_id": "SUP-CAMP", "pack_size": 6, "moq": 18, "on_hand": 310, "reserved": 5, "safety_stock": 15, "confirmed_incoming": 48},
    {"product_id": "SKU-BEV-203", "name": "Summer Citrus Botanical Cooler (6-Pack)", "category": "Beverages", "unit_cost": 3.90, "unit_price": 7.29, "supplier_id": "SUP-BEV", "pack_size": 10, "moq": 20, "on_hand": 290, "reserved": 10, "safety_stock": 15, "confirmed_incoming": 20},
    {"product_id": "SKU-CHOC-003", "name": "Mint Dark Chocolate Bar (100g)", "category": "Confectionery", "unit_cost": 1.40, "unit_price": 2.99, "supplier_id": "SUP-MARS", "pack_size": 12, "moq": 24, "on_hand": 340, "reserved": 0, "safety_stock": 20, "confirmed_incoming": 0},

    # Healthy Stock SKUs
    {"product_id": "SKU-DAIR-402", "name": "Chilled Oat Barista Blend (1L)", "category": "Dairy & Chilled", "unit_cost": 2.10, "unit_price": 4.29, "supplier_id": "SUP-AIT", "pack_size": 6, "moq": 12, "on_hand": 135, "reserved": 5, "safety_stock": 20, "confirmed_incoming": 24},
    {"product_id": "SKU-HOSP-302", "name": "Executive Lounge Roasted Nut Jar", "category": "Hospitality Packs", "unit_cost": 3.80, "unit_price": 7.49, "supplier_id": "SUP-AIT", "pack_size": 6, "moq": 12, "on_hand": 105, "reserved": 5, "safety_stock": 15, "confirmed_incoming": 0},

    # Low History Fallback SKU (< 4 weeks history)
    {"product_id": "SKU-CHOC-004", "name": "Limited Reserve Truffle Gift Tin", "category": "Confectionery", "unit_cost": 8.50, "unit_price": 16.99, "supplier_id": "SUP-MARS", "pack_size": 12, "moq": 12, "on_hand": 10, "reserved": 2, "safety_stock": 10, "confirmed_incoming": 0},
]


def seed_base_data(db):
    """Idempotently seed users, system config, suppliers, products, and initial inventory snapshots."""
    if db.query(User).count() == 0:
        demo_users = [
            User(user_id="USR-ADMIN", username="admin", full_name="Alex Rivera (Admin)", email="admin@demandsense.local", password_hash=hash_password("admin123"), role="admin"),
            User(user_id="USR-MGR", username="manager", full_name="Priya Nair (Store Manager)", email="manager@demandsense.local", password_hash=hash_password("manager123"), role="manager"),
            User(user_id="USR-BUYER", username="buyer", full_name="Sarah Jenkins (Store Buyer)", email="buyer@demandsense-retail.local", password_hash=hash_password("buyer123"), role="buyer"),
            User(user_id="USR-AUD", username="auditor", full_name="Marcus Vance (System Auditor)", email="auditor@demandsense.local", password_hash=hash_password("auditor123"), role="auditor"),
        ]
        db.add_all(demo_users)

    config_descriptions = {
        "review_buffer_days": "Planning review/buffer days added to supplier lead time for Target Stock.",
        "overstock_surplus_min_units": "Minimum surplus units above Target Stock to trigger clearance review.",
        "overstock_surplus_min_pct": "Minimum surplus ratio (e.g. 0.25 = 25%) above Target Stock for clearance.",
        "stale_snapshot_hours": "Hours before an inventory snapshot triggers a stale-data warning.",
        "weight_stockout": "Priority score weight for stockout severity (0-1).",
        "weight_lead_time": "Priority score weight for supplier lead-time urgency (0-1).",
        "weight_demand": "Priority score weight for SKU demand importance (0-1).",
        "weight_confidence": "Priority score weight for forecast data confidence (0-1).",
    }
    for k, v in DEFAULT_CONFIG.items():
        if not db.query(SystemConfig).filter(SystemConfig.key == k).first():
            db.add(SystemConfig(key=k, value=str(v), description=config_descriptions.get(k, "")))

    for sup_data in SAMPLE_SUPPLIERS:
        if not db.query(Supplier).filter(Supplier.supplier_id == sup_data["supplier_id"]).first():
            db.add(Supplier(**sup_data))

    db.flush()

    now_utc = datetime.now(timezone.utc)
    for p_data in SAMPLE_PRODUCTS:
        if not db.query(Product).filter(Product.product_id == p_data["product_id"]).first():
            prod = Product(
                product_id=p_data["product_id"],
                name=p_data["name"],
                category=p_data["category"],
                unit_cost=p_data["unit_cost"],
                unit_price=p_data["unit_price"],
                supplier_id=p_data["supplier_id"],
                pack_size=p_data["pack_size"],
                moq=p_data["moq"],
            )
            db.add(prod)
            db.flush()
            db.add(
                InventorySnapshot(
                    snapshot_id=f"SNP-{uuid.uuid4().hex[:8].upper()}",
                    product_id=prod.product_id,
                    captured_at=now_utc - timedelta(hours=2),
                    on_hand=p_data["on_hand"],
                    reserved=p_data["reserved"],
                    safety_stock=p_data["safety_stock"],
                    confirmed_incoming=p_data["confirmed_incoming"],
                )
            )

    db.commit()


def refresh_demo_snapshots(db, actor_id: str = "system", actor_role: str = "admin"):
    """Refresh inventory snapshots to current timestamp for demo runs."""
    now_utc = datetime.now(timezone.utc)
    for p_data in SAMPLE_PRODUCTS:
        db.add(
            InventorySnapshot(
                snapshot_id=f"SNP-{uuid.uuid4().hex[:8].upper()}",
                product_id=p_data["product_id"],
                captured_at=now_utc,
                on_hand=p_data["on_hand"],
                reserved=p_data["reserved"],
                safety_stock=p_data["safety_stock"],
                confirmed_incoming=p_data["confirmed_incoming"],
            )
        )
    db.add(
        ApprovalAudit(
            audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
            actor_id=actor_id,
            actor_role=actor_role,
            action="SNAPSHOT_REFRESH",
            comment="Refreshed inventory snapshots for all catalog SKUs.",
        )
    )
    db.commit()
