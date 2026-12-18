"""Generate UC-47 sample CSV/XLSX datasets and formatted PRD & SAD PDF documents."""
import csv
from datetime import date, timedelta
from pathlib import Path
import random
import sys

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from fpdf import FPDF
from backend.seed import SAMPLE_PRODUCTS
from backend.utils.xlsx_io import write_xlsx_bytes


def generate_sample_spreadsheets(reference_date: date | None = None):
    ref = reference_date or date.today()
    # Align to recent Monday
    last_week = ref - timedelta(days=ref.weekday() + 7)
    sample_dir = BASE_DIR / "sample_data"
    sample_dir.mkdir(parents=True, exist_ok=True)

    # Weekly baseline targets per SKU so demo shows High Stockout, Medium, Overstock, Healthy, and Fallback
    sku_profiles = {
        "SKU-CHOC-001": (52, 6, 14),   # high demand + low stock -> HIGH stockout risk
        "SKU-CHOC-002": (46, 5, 14),
        "SKU-SOUP-101": (58, 7, 14),
        "SKU-BEV-201": (42, 5, 14),
        "SKU-HOSP-301": (36, 4, 14),
        "SKU-SOUP-102": (34, 4, 14),   # medium reorder
        "SKU-BEV-202": (44, 5, 14),
        "SKU-DAIR-401": (38, 4, 14),
        "SKU-SOUP-103": (12, 2, 14),   # slow mover + high stock -> OVERSTOCK
        "SKU-BEV-203": (10, 2, 14),
        "SKU-CHOC-003": (14, 2, 14),
        "SKU-DAIR-402": (32, 3, 14),   # healthy
        "SKU-HOSP-302": (24, 3, 14),
        "SKU-CHOC-004": (28, 3, 2),    # <4 weeks -> LOW_CONFIDENCE_FALLBACK
    }

    rng = random.Random(47)
    sales_headers = ["product_id", "product_name", "week_date", "units_sold", "net_sales", "stockout_flag"]
    sales_rows = []

    for prod in SAMPLE_PRODUCTS:
        pid = prod["product_id"]
        mean_u, spread, weeks = sku_profiles[pid]
        for w in range(weeks - 1, -1, -1):
            wk_date = last_week - timedelta(weeks=w)
            trend = (weeks - w) * 0.4 if pid in ("SKU-CHOC-001", "SKU-SOUP-101", "SKU-BEV-201") else 0
            units = max(1, int(round(mean_u + trend + rng.randint(-spread, spread))))
            net = round(units * prod["unit_price"], 2)
            stockout_flag = "true" if (pid == "SKU-CHOC-001" and w == 0) else "false"
            sales_rows.append([pid, prod["name"], wk_date.isoformat(), units, net, stockout_flag])

    with open(sample_dir / "weekly_sales.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(sales_headers)
        w.writerows(sales_rows)
    (sample_dir / "weekly_sales.xlsx").write_bytes(write_xlsx_bytes(sales_headers, sales_rows, "WeeklySales"))

    events_headers = [
        "event_name", "date", "location", "event_type",
        "relevant_category", "relevant_product_id", "impact_factor", "source",
    ]
    events_rows = [
        ["Festive Holiday Market Weekend", (ref + timedelta(days=4)).isoformat(), "Downtown & Retail District", "Holiday", "Confectionery", "", 0.35, "Local Chamber Calendar"],
        ["Winter Hospitality & Hotel Expo", (ref + timedelta(days=7)).isoformat(), "Convention Center", "Hospitality Event", "Hospitality Packs", "", 0.40, "Marriott Area Bureau"],
        ["City Marathon & Stadium Match", (ref + timedelta(days=9)).isoformat(), "Metro Arena", "Sports Event", "Beverages", "", 0.25, "Municipal Events Feed"],
        ["Cold Front & Winter Soup Week", (ref + timedelta(days=11)).isoformat(), "All Stores", "Seasonal", "Pantry & Soups", "", 0.20, "Regional Weather & Retail Desk"],
        ["Spring Food Festival", (ref + timedelta(days=45)).isoformat(), "City Park", "Festival", "All", "", 0.30, "City Events Registry"],
    ]

    with open(sample_dir / "upcoming_events.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(events_headers)
        w.writerows(events_rows)
    (sample_dir / "upcoming_events.xlsx").write_bytes(write_xlsx_bytes(events_headers, events_rows, "UpcomingEvents"))


class DocPDF(FPDF):
    def header(self):
        if self.page_no() > 1:
            self.set_font("Helvetica", "I", 8)
            self.set_text_color(100, 116, 139)
            self.cell(0, 8, "UC-47: DemandSense AI Inventory Optimizer  |  Project Documentation", 0, 1, "R")

    def footer(self):
        self.set_y(-15)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(100, 116, 139)
        self.cell(0, 10, f"AI-Powered Retail Inventory Forecasting  -  Page {self.page_no()}", 0, 0, "C")


def _clean_pdf_text(txt: str) -> str:
    replacements = {
        "\u2014": "-", "\u2013": "-", "\u2018": "'", "\u2019": "'",
        "\u201c": '"', "\u201d": '"', "\u2022": "*", "\u2192": "->",
        "\u2265": ">=", "\u2264": "<=", "\u00d7": "x", "\u2212": "-",
        "\u25bc": "v", "\u2502": "|", "\u251c": "+", "\u2514": "+",
        "\u2500": "-", "\u25ba": ">",
    }
    for k, v in replacements.items():
        txt = txt.replace(k, v)
    return txt.encode("latin-1", "replace").decode("latin-1")


def markdown_to_pdf(md_path: Path, pdf_path: Path, doc_title: str, doc_id: str):
    pdf = DocPDF()
    pdf.set_auto_page_break(auto=True, margin=18)

    # Cover Page
    pdf.add_page()
    pdf.set_fill_color(15, 23, 42)
    pdf.rect(0, 0, 210, 60, "F")
    pdf.set_y(18)
    pdf.set_font("Helvetica", "B", 11)
    pdf.set_text_color(96, 165, 250)
    pdf.cell(0, 8, "UC-47: DEMAND SENSING & INVENTORY OPTIMIZATION AGENT", 0, 1, "C")
    pdf.set_font("Helvetica", "B", 19)
    pdf.set_text_color(255, 255, 255)
    pdf.multi_cell(0, 10, _clean_pdf_text(doc_title), 0, "C")

    pdf.set_y(78)
    pdf.set_text_color(15, 23, 42)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 9, f"Document ID: {doc_id}", 0, 1, "C")
    pdf.set_font("Helvetica", "", 11)
    pdf.cell(0, 8, "Version 1.0  |  FMCG / Retail / Supply Chain & Logistics (Data + AI)", 0, 1, "C")
    pdf.cell(0, 8, "Reference Industry Context: Mars, The Campbell's Company, Marriott International, AIT Worldwide", 0, 1, "C")

    pdf.add_page()
    lines = md_path.read_text(encoding="utf-8").splitlines()
    for line in lines:
        s = line.strip()
        if not s or s.startswith("---") or s.startswith("| :---") or s.startswith("|---"):
            continue
        if s.startswith("# "):
            pdf.set_font("Helvetica", "B", 15)
            pdf.set_text_color(15, 23, 42)
            pdf.ln(3)
            pdf.multi_cell(0, 8, _clean_pdf_text(s[2:]))
        elif s.startswith("## "):
            pdf.set_font("Helvetica", "B", 13)
            pdf.set_text_color(30, 64, 175)
            pdf.ln(3)
            pdf.multi_cell(0, 7, _clean_pdf_text(s[3:]))
        elif s.startswith("### "):
            pdf.set_font("Helvetica", "B", 11)
            pdf.set_text_color(15, 23, 42)
            pdf.ln(2)
            pdf.multi_cell(0, 6, _clean_pdf_text(s[4:]))
        elif s.startswith("```"):
            continue
        else:
            clean = _clean_pdf_text(s.replace("**", "").replace("`", ""))
            pdf.set_font("Helvetica", "", 9.5)
            pdf.set_text_color(30, 41, 59)
            pdf.multi_cell(0, 5.5, clean)

    pdf.output(str(pdf_path))


if __name__ == "__main__":
    generate_sample_spreadsheets()
    markdown_to_pdf(
        BASE_DIR / "docs" / "PRD.md",
        BASE_DIR / "docs" / "UC47_PRD.pdf",
        "AI-Powered Retail Inventory Forecasting & Smart PO Automation\nProduct Requirements Document (PRD)",
        "INV-AI-PRD-001",
    )
    markdown_to_pdf(
        BASE_DIR / "docs" / "SAD.md",
        BASE_DIR / "docs" / "UC47_SAD.pdf",
        "AI-Powered Retail Inventory Forecasting & Smart PO Automation\nSoftware Architecture Document (SAD)",
        "INV-AI-SAD-001",
    )
    print("Generated sample_data/* and docs/UC47_PRD.pdf + docs/UC47_SAD.pdf successfully.")
