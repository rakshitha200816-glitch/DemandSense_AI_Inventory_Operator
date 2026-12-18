"""Pure-Python safe XLSX reader and writer using stdlib zipfile + ElementTree.
Never executes spreadsheet macros (VBA) or formulas, addressing SAD Section 12.
"""
import io
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from xml.sax.saxutils import escape

_MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _col_letters_to_index(col_ref: str) -> int:
    idx = 0
    for ch in col_ref:
        if ch.isalpha():
            idx = idx * 26 + (ord(ch.upper()) - ord("A") + 1)
    return max(0, idx - 1)


def _index_to_col_letters(idx: int) -> str:
    letters = ""
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def _excel_serial_to_iso(serial_val: float) -> str:
    base = datetime(1899, 12, 30)
    dt = base + timedelta(days=float(serial_val))
    return dt.strftime("%Y-%m-%d")


def read_xlsx_rows(file_bytes: bytes) -> list[dict]:
    """Read the first worksheet of an XLSX file into a list of dicts keyed by header row."""
    if not file_bytes or not file_bytes[:2] == b"PK":
        raise ValueError("Invalid XLSX archive signature.")

    with zipfile.ZipFile(io.BytesIO(file_bytes), "r") as zf:
        names = set(zf.namelist())
        if "xl/workbook.xml" not in names:
            raise ValueError("Corrupt XLSX file: missing xl/workbook.xml.")

        # Reject macro-enabled workbooks if requested or simply ignore VBA binaries
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.findall(f"{{{_MAIN_NS}}}si"):
                parts = [t.text or "" for t in si.iter(f"{{{_MAIN_NS}}}t")]
                shared_strings.append("".join(parts))

        # Find first sheet path via workbook + rels
        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        sheets_el = wb_root.find(f"{{{_MAIN_NS}}}sheets")
        if sheets_el is None or len(list(sheets_el)) == 0:
            raise ValueError("XLSX workbook contains no worksheets.")

        first_sheet = list(sheets_el)[0]
        rel_id = first_sheet.attrib.get(f"{{{_REL_NS}}}id")
        sheet_path = "xl/worksheets/sheet1.xml"

        if rel_id and "xl/_rels/workbook.xml.rels" in names:
            rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
            for rel in rels_root:
                if rel.attrib.get("Id") == rel_id:
                    target = rel.attrib.get("Target", "").lstrip("/")
                    sheet_path = target if target.startswith("xl/") else f"xl/{target}"
                    break

        if sheet_path not in names:
            candidates = sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            if not candidates:
                raise ValueError("No worksheet XML found in XLSX file.")
            sheet_path = candidates[0]

        # Collect date style indices if styles.xml exists
        date_style_indices: set[int] = set()
        if "xl/styles.xml" in names:
            styles_root = ET.fromstring(zf.read("xl/styles.xml"))
            custom_date_fmts: set[int] = set()
            num_fmts = styles_root.find(f"{{{_MAIN_NS}}}numFmts")
            if num_fmts is not None:
                for nf in num_fmts:
                    code = (nf.attrib.get("formatCode") or "").lower()
                    if any(tok in code for tok in ("yy", "mm", "dd")) and "h:mm" not in code:
                        try:
                            custom_date_fmts.add(int(nf.attrib.get("numFmtId", "-1")))
                        except ValueError:
                            pass
            builtin_date_fmts = {14, 15, 16, 17, 22}
            cell_xfs = styles_root.find(f"{{{_MAIN_NS}}}cellXfs")
            if cell_xfs is not None:
                for idx, xf in enumerate(cell_xfs):
                    try:
                        nfid = int(xf.attrib.get("numFmtId", "0"))
                        if nfid in builtin_date_fmts or nfid in custom_date_fmts:
                            date_style_indices.add(idx)
                    except ValueError:
                        pass

        sheet_root = ET.fromstring(zf.read(sheet_path))
        sheet_data = sheet_root.find(f"{{{_MAIN_NS}}}sheetData")
        if sheet_data is None:
            return []

        raw_rows: list[list[str]] = []
        for row_el in sheet_data.findall(f"{{{_MAIN_NS}}}row"):
            row_cells: dict[int, str] = {}
            max_col = -1
            for c_el in row_el.findall(f"{{{_MAIN_NS}}}c"):
                ref = c_el.attrib.get("r", "")
                col_idx = _col_letters_to_index(ref) if ref else (max_col + 1)
                max_col = max(max_col, col_idx)
                cell_type = c_el.attrib.get("t", "")
                style_idx = c_el.attrib.get("s")

                val = ""
                if cell_type == "inlineStr":
                    is_el = c_el.find(f"{{{_MAIN_NS}}}is")
                    if is_el is not None:
                        val = "".join(t.text or "" for t in is_el.iter(f"{{{_MAIN_NS}}}t"))
                else:
                    v_el = c_el.find(f"{{{_MAIN_NS}}}v")
                    if v_el is not None and v_el.text is not None:
                        raw_v = v_el.text
                        if cell_type == "s":
                            try:
                                val = shared_strings[int(raw_v)]
                            except (ValueError, IndexError):
                                val = raw_v
                        elif cell_type == "b":
                            val = "true" if raw_v == "1" else "false"
                        elif cell_type in ("str", "e"):
                            val = raw_v
                        else:
                            # Numeric or date serial
                            if style_idx is not None and style_idx.isdigit() and int(style_idx) in date_style_indices:
                                try:
                                    val = _excel_serial_to_iso(float(raw_v))
                                except ValueError:
                                    val = raw_v
                            else:
                                val = raw_v
                row_cells[col_idx] = val

            if max_col >= 0:
                raw_rows.append([row_cells.get(i, "") for i in range(max_col + 1)])

    if not raw_rows:
        return []

    headers = [str(h).strip() for h in raw_rows[0]]
    records: list[dict] = []
    for row in raw_rows[1:]:
        if all(str(cell).strip() == "" for cell in row):
            continue
        rec = {}
        for idx, h in enumerate(headers):
            if not h:
                continue
            rec[h] = row[idx] if idx < len(row) else ""
        records.append(rec)
    return records


def write_xlsx_bytes(headers: list[str], rows: list[list], sheet_name: str = "Sheet1") -> bytes:
    """Create a clean, macro-free XLSX file in memory."""
    all_rows = [headers] + rows
    sheet_rows_xml = []

    for r_idx, row in enumerate(all_rows, start=1):
        cells_xml = []
        for c_idx, val in enumerate(row):
            col_ref = f"{_index_to_col_letters(c_idx)}{r_idx}"
            if val is None or val == "":
                continue
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                cells_xml.append(f'<c r="{col_ref}"><v>{val}</v></c>')
            else:
                text = escape(str(val))
                cells_xml.append(f'<c r="{col_ref}" t="inlineStr"><is><t>{text}</t></is></c>')
        sheet_rows_xml.append(f'<row r="{r_idx}">{"".join(cells_xml)}</row>')

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<worksheet xmlns="{_MAIN_NS}">'
        f'<sheetData>{"".join(sheet_rows_xml)}</sheetData>'
        "</worksheet>"
    )

    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<workbook xmlns="{_MAIN_NS}" xmlns:r="{_REL_NS}">'
        f'<sheets><sheet name="{escape(sheet_name[:31])}" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )

    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>"
    )

    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )

    wb_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", root_rels_xml)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buf.getvalue()
