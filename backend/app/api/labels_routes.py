"""Batch labels (QR code + Code 128 barcode, printable PDF) and scan look-up.

The code on a label is simply the batch number, so any scanner (USB "keyboard" scanners, phones, handhelds) can read it and
labels stay valid whatever the server address is. The label also prints the QC status *as of printing*; the scan look-up
always returns the *current* status, which is what people must trust.
"""
import io
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import audit, require
from app.api.routes import commit
from app.db.session import get_db
from app.models import Inspection, MaterialBatch, StorageLocation, User, Warehouse
from app.services import find_batch_by_code, get_setting_int, reserved_by_batch

router = APIRouter(prefix="/api", tags=["labels"])
MAX_LABELS = 200


# ---------------------------------------------------------------- scan look-up
@router.get("/scan")
def scan_lookup(code: str = Query(min_length=1, max_length=80), db: Session = Depends(get_db),
                _: User = Depends(require("inventory:read"))):
    """Look a scanned code up. Returns the batch with its CURRENT status and plain-language warnings."""
    b = find_batch_by_code(db, code, allow_supplier_batch=True)
    if not b:
        raise HTTPException(404, f"No batch found for code '{code.strip()}'")
    today = date.today()
    near = get_setting_int(db, "near_expiry_days")
    held = reserved_by_batch(db).get(b.id, 0)
    days = (b.expiry_date - today).days if b.expiry_date else None
    expired = days is not None and days <= 0
    wh = db.get(Warehouse, b.warehouse_id)
    loc = db.get(StorageLocation, b.location_id) if b.location_id else None
    parent = db.get(MaterialBatch, b.parent_batch_id) if b.parent_batch_id else None
    open_insp = bool(db.scalar(select(Inspection.id).where(Inspection.batch_id == b.id, Inspection.status.in_(("pending", "tested")))))
    warnings = []
    if b.status == "quarantine":
        warnings.append("Quarantined - not released by QC. Do not use or dispatch.")
    if b.status == "rejected":
        warnings.append("REJECTED by QC. Do not use or dispatch.")
    if b.status == "recalled":
        warnings.append("RECALLED - this batch is under a product recall. Do not use, sell or dispatch; keep it on hold.")
    if expired:
        warnings.append("EXPIRED. Do not use or dispatch.")
    elif days is not None and days <= near:
        warnings.append(f"Near expiry ({days} days left).")
    if b.quantity <= 0:
        warnings.append("No stock left in this batch.")
    if held > 1e-9:
        warnings.append(f"{held:g} {b.material.unit} is reserved (production or dispatch).")
    if open_insp:
        warnings.append("A QC inspection is open for this batch.")
    return {
        "id": b.id, "batch_number": b.batch_number, "status": b.status, "quantity": b.quantity, "unit": b.material.unit,
        "reserved": held, "free": b.quantity - held, "material_code": b.material.code, "material_name": b.material.name,
        "is_finished_product": b.material.is_finished_product, "mfg_date": b.mfg_date, "expiry_date": b.expiry_date,
        "days_to_expiry": days, "expired": expired, "supplier_batch_no": b.supplier_batch_no,
        "warehouse": f"{wh.code} - {wh.name}" if wh else None, "location": loc.code if loc else None,
        "parent_batch_number": parent.batch_number if parent else None,
        "usable": b.status == "released" and not expired and b.quantity > 0,
        "warnings": warnings,
    }


# ---------------------------------------------------------------- label PDF
LABEL_W_MM, LABEL_H_MM = 100, 60
STATUS_STYLE = {"released": ("RELEASED", (0.05, 0.45, 0.25)), "recalled": ("RECALLED - DO NOT USE", (0.55, 0.05, 0.05)), "quarantine": ("QUARANTINE - NOT RELEASED", (0.80, 0.50, 0.02)),
                "rejected": ("REJECTED - DO NOT USE", (0.75, 0.12, 0.12))}


def _pdf(batches, info, layout: str, copies: int, printed_on: date) -> bytes:
    from reportlab.graphics import renderPDF
    from reportlab.graphics.barcode import code128
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.pdfgen import canvas

    def fit(text, font, size, width):
        text = str(text)
        if stringWidth(text, font, size) <= width:
            return text
        while text and stringWidth(text + "...", font, size) > width:
            text = text[:-1]
        return text + "..."

    def qr(c, value, x, y, size):
        w = QrCodeWidget(value, barLevel="M", barBorder=3)
        x0, y0, x1, y1 = w.getBounds()
        d = Drawing(size, size, transform=[size / (x1 - x0), 0, 0, size / (y1 - y0), 0, 0])
        d.add(w)
        renderPDF.draw(d, c, x, y)

    def label(c, b, x, y):
        W, H = LABEL_W_MM * mm, LABEL_H_MM * mm
        status, rgb = STATUS_STYLE.get(b.status, (b.status.upper(), (0.3, 0.3, 0.3)))
        if b.expiry_date and b.expiry_date <= printed_on:
            status, rgb = "EXPIRED - DO NOT USE", STATUS_STYLE["rejected"][1]
        c.saveState()
        c.translate(x, y)
        c.setLineWidth(0.6)
        c.setStrokeColor(colors.black)
        c.rect(0, 0, W, H)
        c.setFillColorRGB(*rgb)
        c.rect(0, H - 9 * mm, W, 9 * mm, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 11)
        c.drawString(3 * mm, H - 6.2 * mm, fit(status, "Helvetica-Bold", 11, 62 * mm))
        c.setFont("Helvetica-Bold", 8)
        c.drawRightString(W - 3 * mm, H - 4.2 * mm, "PharmaERP")
        c.setFont("Helvetica", 5.5)
        c.drawRightString(W - 3 * mm, H - 7.4 * mm, f"status as printed {printed_on}")
        c.setFillColor(colors.black)
        mi = info[b.id]
        left = 60 * mm
        c.setFont("Helvetica-Bold", 9.5)
        c.drawString(3 * mm, H - 14 * mm, fit(f"{b.material.code}  {b.material.name}", "Helvetica-Bold", 9.5, left))
        c.setFont("Helvetica-Bold", 15)
        c.drawString(3 * mm, H - 21.5 * mm, fit(b.batch_number, "Helvetica-Bold", 15, left))
        c.setFont("Helvetica", 8.5)
        lines = [f"Mfg: {b.mfg_date or '-'}     Exp: {b.expiry_date or '-'}",
                 f"Qty: {b.quantity:g} {b.material.unit}",
                 f"Supplier batch: {b.supplier_batch_no or '-'}",
                 f"Location: {mi['where']}"]
        if mi["parent"]:
            lines.append(f"Split/rework of: {mi['parent']}")
        yy = H - 26.8 * mm
        for ln in lines:
            c.drawString(3 * mm, yy, fit(ln, "Helvetica", 8.5, left))
            yy -= 4.0 * mm
        qr(c, b.batch_number, W - 35 * mm, H - 11 * mm - 32 * mm, 32 * mm)
        # Code 128 across the bottom; shrink the bar width if a long number would not fit
        avail = W - 6 * mm
        bar = 0.38 * mm
        bc = code128.Code128(b.batch_number, barWidth=bar, barHeight=8 * mm, humanReadable=True, quiet=False)
        if bc.width > avail:
            bc = code128.Code128(b.batch_number, barWidth=bar * avail / bc.width, barHeight=8 * mm, humanReadable=True, quiet=False)
        bc.drawOn(c, 3 * mm + (avail - bc.width) / 2, 4.2 * mm)
        c.restoreState()

    buf = io.BytesIO()
    items = [b for b in batches for _ in range(copies)]
    if layout == "label":
        c = canvas.Canvas(buf, pagesize=(LABEL_W_MM * mm, LABEL_H_MM * mm), pageCompression=0)
        for b in items:
            label(c, b, 0, 0)
            c.showPage()
    else:  # A4 sheet, 2 columns x 4 rows, labels at true size
        c = canvas.Canvas(buf, pagesize=A4, pageCompression=0)
        pw, ph = A4
        cw, chh, gap = LABEL_W_MM * mm, LABEL_H_MM * mm, 8 * mm
        x0 = (pw - cw * 2) / 2
        y0 = ph - (ph - (chh * 4 + gap * 3)) / 2 - chh
        for i, b in enumerate(items):
            slot = i % 8
            if i and slot == 0:
                c.showPage()
            label(c, b, x0 + (slot % 2) * cw, y0 - (slot // 2) * (chh + gap))
        # (rows are chh + gap apart; columns touch so a cutting line is shared)
    c.setTitle("Batch labels")
    c.save()
    return buf.getvalue()


@router.get("/labels/batches")
def batch_labels(ids: str = Query(min_length=1, max_length=2000), layout: str = Query("label", pattern="^(label|sheet)$"),
                 copies: int = Query(1, ge=1, le=20), db: Session = Depends(get_db), u: User = Depends(require("inventory:read"))):
    """PDF with a label (QR + barcode) for each batch id (comma-separated). layout=label -> one 100x60 mm label per page
    (label printers); layout=sheet -> A4 sheet, 8 labels per page. copies = labels per batch (e.g. one per drum)."""
    try:
        wanted = list(dict.fromkeys(int(x) for x in ids.split(",") if x.strip()))
    except ValueError:
        raise HTTPException(400, "ids must be comma-separated batch ids")
    if not wanted or len(wanted) * copies > MAX_LABELS:
        raise HTTPException(400, f"Choose between 1 and {MAX_LABELS} labels in total")
    found = {b.id: b for b in db.scalars(select(MaterialBatch).where(MaterialBatch.id.in_(wanted)))}
    missing = [i for i in wanted if i not in found]
    if missing:
        raise HTTPException(404, f"Batch not found: {', '.join(map(str, missing))}")
    batches = [found[i] for i in wanted]
    whs = {w.id: w for w in db.scalars(select(Warehouse))}
    locs = {l.id: l for l in db.scalars(select(StorageLocation))}
    info = {}
    for b in batches:
        w, l = whs.get(b.warehouse_id), locs.get(b.location_id)
        parent = db.get(MaterialBatch, b.parent_batch_id) if b.parent_batch_id else None
        info[b.id] = {"where": (f"{w.code}" if w else "-") + (f" / {l.code}" if l else ""), "parent": parent.batch_number if parent else None}
    pdf = _pdf(batches, info, layout, copies, date.today())
    audit(db, u, "print", "batch_label", batches[0].id, new={"batch_ids": wanted, "layout": layout, "copies": copies,
                                                            "batches": [b.batch_number for b in batches][:50]})
    commit(db)
    return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": 'inline; filename="batch-labels.pdf"'})
