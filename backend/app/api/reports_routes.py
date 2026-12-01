import io
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.api.trace_routes import trace_batch
from app.db.session import get_db
from app.models import (
    AuditLog, Deviation, DispatchOrder, Inspection, ManufacturingOrder, Material, MaterialBatch, PurchaseOrder,
    StorageLocation, User, Warehouse,
)
from app.services import get_setting_int, reserved_by_batch

router = APIRouter(prefix="/api/reports", tags=["reports"])
MAX_ROWS = 5000


def _fmt(v):
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M") if v.tzinfo else v.strftime("%Y-%m-%d %H:%M")
    if isinstance(v, float):
        return round(v, 3)
    return v


def _in_range(dt, df, dto):
    if dt is None:
        return df is None and dto is None
    d = dt.date() if isinstance(dt, datetime) else dt
    return (df is None or d >= df) and (dto is None or d <= dto)


# Each report: (title, permission needed, builder(db, df, dto, batch_id, user_id) -> (columns, rows))
def r_inventory(db, df, dto, **_):
    from app.api.inventory_routes import stock_summary
    rows = stock_summary(db=db, _=None)
    return (["Code", "Material", "Unit", "Available", "Reserved", "Quarantine", "Rejected", "Expired", "Reorder level", "Low stock"],
            [[x["code"], x["name"], x["unit"], x["available"], x["reserved"], x["quarantine"], x["rejected"], x["expired"],
              x["reorder_level"], "YES" if x["low_stock"] else ""] for x in rows])


def r_expiry(db, df, dto, **_):
    today = date.today()
    horizon = today + timedelta(days=get_setting_int(db, "near_expiry_days"))
    bs = db.scalars(select(MaterialBatch).where(MaterialBatch.quantity > 0, MaterialBatch.expiry_date <= horizon)
                    .order_by(MaterialBatch.expiry_date)).all()
    return (["Batch", "Material", "Qty", "Unit", "Status", "Expiry", "Days left"],
            [[b.batch_number, f"{b.material.code} {b.material.name}", b.quantity, b.material.unit, b.status, b.expiry_date,
              (b.expiry_date - today).days] for b in bs])


def r_warehouse(db, df, dto, **_):
    wh = {w.id: w.code for w in db.scalars(select(Warehouse))}
    loc = {l.id: l.code for l in db.scalars(select(StorageLocation))}
    reserved = reserved_by_batch(db)
    bs = db.scalars(select(MaterialBatch).where(MaterialBatch.quantity > 0).order_by(MaterialBatch.warehouse_id, MaterialBatch.location_id,
                                                                                    MaterialBatch.expiry_date)).all()
    return (["Warehouse", "Location", "Batch", "Material", "Qty", "Reserved", "Status", "Expiry"],
            [[wh.get(b.warehouse_id), loc.get(b.location_id, ""), b.batch_number, f"{b.material.code} {b.material.name}", b.quantity,
              reserved.get(b.id, 0), b.status, b.expiry_date] for b in bs])


def r_procurement(db, df, dto, **_):
    pos = [p for p in db.scalars(select(PurchaseOrder).order_by(PurchaseOrder.id.desc())) if _in_range(p.created_at, df, dto)]
    return (["PO", "Supplier", "Status", "Created", "Lines", "Ordered value", "Received %"],
            [[p.po_number, p.supplier.name, p.status, p.created_at, len(p.items), round(sum(i.quantity * i.unit_price for i in p.items), 2),
              round(100 * sum(i.received_qty for i in p.items) / max(sum(i.quantity for i in p.items), 1e-9), 1)] for p in pos])


def r_production(db, df, dto, **_):
    mos = [m for m in db.scalars(select(ManufacturingOrder).order_by(ManufacturingOrder.id.desc())) if _in_range(m.created_at, df, dto)]
    return (["MO", "Product", "Status", "Planned", "Produced", "Rejected", "Reworked", "Yield %", "Started", "Completed"],
            [[m.mo_number, m.product.name, m.status, m.planned_qty, m.quantity_produced, m.quantity_rejected, m.quantity_reworked,
              round(100 * m.quantity_produced / m.planned_qty, 1) if m.quantity_produced else "", m.started_at, m.completed_at] for m in mos])


def r_quality(db, df, dto, **_):
    ins = [i for i in db.scalars(select(Inspection).order_by(Inspection.id.desc())) if _in_range(i.created_at, df, dto)]
    rows = [[i.inspection_number, i.stage, i.batch.batch_number if i.batch else f"MO #{i.mo_id}", i.template.name, i.status,
             ", ".join(r.parameter.name for r in i.results if not r.passed), i.created_at, i.decided_at] for i in ins]
    devs = [d for d in db.scalars(select(Deviation).order_by(Deviation.id.desc())) if _in_range(d.created_at, df, dto)]
    rows += [[d.number, "deviation", "", d.title, d.status, f"severity: {d.severity}", d.created_at, d.closed_at] for d in devs]
    return (["Number", "Stage / type", "Subject", "Template / title", "Status", "Failed parameters / note", "Created", "Decided / closed"], rows)


def r_distribution(db, df, dto, **_):
    ds = [d for d in db.scalars(select(DispatchOrder).order_by(DispatchOrder.id.desc())) if _in_range(d.created_at, df, dto)]
    return (["Dispatch", "Customer", "Status", "Batches (qty)", "Total qty", "Created", "Dispatched", "Delivered"],
            [[d.dispatch_number, d.customer.name, d.status, "; ".join(f"{i.batch.batch_number} ({i.quantity:g})" for i in d.items),
              sum(i.quantity for i in d.items), d.created_at, d.dispatched_at, d.delivered_at] for d in ds])


def r_activity(db, df, dto, user_id=None, **_):
    stmt = select(AuditLog).order_by(AuditLog.id.desc()).limit(MAX_ROWS)
    if user_id:
        stmt = stmt.where(AuditLog.user_id == user_id)
    rows = [a for a in db.scalars(stmt) if _in_range(a.timestamp, df, dto)]
    names = {u.id: f"{u.full_name} ({u.employee_code})" for u in db.scalars(select(User))}
    return (["Time", "User", "Action", "Entity", "Entity id", "Before", "After"],
            [[a.timestamp, names.get(a.user_id, ""), a.action, a.entity, a.entity_id,
              str(a.old_values) if a.old_values else "", str(a.new_values) if a.new_values else ""] for a in rows])


def r_trace(db, df, dto, batch_id=None, **_):
    if not batch_id:
        raise HTTPException(400, "batch_id is required for the traceability report")
    t = trace_batch(batch_id, db, None)
    who = lambda i: t["people"].get(i, "") if i else ""
    b = t["batch"]
    rows = [["Batch", b["batch_number"], f"{b['material_code']} {b['material_name']} | status {b['status']}", b["quantity"], b["expiry_date"]]]
    if t["receipt"]:
        r = t["receipt"]
        rows.append(["Origin: receipt", r["grn_number"], f"{r['supplier']} | {r['po_number']} | invoice {r['invoice_no'] or '-'}", "", r["received_at"]])
    if t["production"]:
        p = t["production"]
        rows.append(["Origin: production", p["mo_number"], f"produced {p['quantity_produced']}, rejected {p['quantity_rejected']}", p["quantity_produced"], p["completed_at"]])
        for i in p["inputs"]:
            rc = i["receipt"] or {}
            rows.append(["Input batch", i["batch"]["batch_number"], f"{i['batch']['material_name']} | {rc.get('supplier', '')} | {rc.get('po_number', '')}", i["consumed_qty"], ""])
    for u in t["used_in"]:
        rows.append(["Used in", u["mo_number"], f"finished batch {u['finished_batch']['batch_number'] if u['finished_batch'] else '-'}", u["consumed_qty"], ""])
    for i in t["inspections"]:
        rows.append(["Inspection", i["number"], f"{i['template']} | {i['status']} | by {who(i['decided_by'])}", "", i["decided_at"]])
    for d in t["dispatches"]:
        rows.append(["Dispatched", d["dispatch_number"], f"{d['customer']} | {d['status']}", d["quantity"], d["dispatched_at"]])
    for c in t["recall"]["customers"]:
        rows.append(["Recall: customer", c["customer_code"], f"{c['customer']} | {', '.join(c['dispatches'])}", c["quantity"], ""])
    for l in t["ledger"]:
        rows.append(["Stock movement", l["type"], f"{l['reference'] or ''} {l['reason'] or ''} | {who(l['user_id'])}", l["quantity"], l["created_at"]])
    return (["Section", "Item", "Detail", "Quantity", "When"], rows)


REPORTS = {
    "inventory": ("Inventory Stock Report", "inventory:read", r_inventory),
    "expiry": ("Near-expiry and Expired Stock", "inventory:read", r_expiry),
    "warehouse": ("Warehouse Stock by Location", "inventory:read", r_warehouse),
    "procurement": ("Procurement Report", "po:read", r_procurement),
    "production": ("Production Report", "production:read", r_production),
    "quality": ("Quality Control Report", "quality:read", r_quality),
    "distribution": ("Distribution Report", "dispatch:read", r_distribution),
    "traceability": ("Batch Traceability Report", "trace:read", r_trace),
    "employee-activity": ("Employee Activity Report", "audit:read", r_activity),
}


def _allowed(user, perm):
    return user.is_superuser or perm in user.permission_codes


@router.get("")
def list_reports(user: User = Depends(current_user)):
    return [{"name": k, "title": v[0], "needs_batch": k == "traceability", "needs_user": k == "employee-activity"}
            for k, v in REPORTS.items() if _allowed(user, v[1])]


def _xlsx(title, cols, rows) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = title[:31]
    ws.append(cols)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="0F766E")
    for r in rows:
        ws.append([("'" + v if isinstance(v, str) and v[:1] in "=+-@" else v) for v in r])  # neutralise formula injection
    for i, col in enumerate(ws.columns, 1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = min(max(len(str(c.value or "")) for c in col) + 2, 60)
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _pdf(title, cols, rows, subtitle) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape
    ss = getSampleStyleSheet()
    cell = ss["BodyText"].clone("cell", fontSize=7, leading=8.5)
    head = ss["BodyText"].clone("head", fontSize=7.5, leading=9, textColor=colors.white, fontName="Helvetica-Bold")
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=10 * mm, rightMargin=10 * mm, topMargin=12 * mm, bottomMargin=12 * mm, title=title)
    data = [[Paragraph(escape(str(c)), head) for c in cols]] + [[Paragraph(escape(str(v)), cell) for v in r] for r in rows]
    t = Table(data, repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f766e")),
                           ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f1f5f9")]),
                           ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")), ("VALIGN", (0, 0), (-1, -1), "TOP")]))

    def footer(canvas, d):
        canvas.setFont("Helvetica", 7)
        canvas.drawString(10 * mm, 6 * mm, f"{title} - {subtitle}")
        canvas.drawRightString(landscape(A4)[0] - 10 * mm, 6 * mm, f"Page {d.page}")
    doc.build([Paragraph(escape(title), ss["Title"]), Paragraph(escape(subtitle), ss["Normal"]), Spacer(1, 4 * mm), t] if rows else
              [Paragraph(escape(title), ss["Title"]), Paragraph("No data for the selected filters.", ss["Normal"])],
              onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


@router.get("/{name}")
def run_report(name: str, format: str = "json", date_from: date | None = None, date_to: date | None = None,
               batch_id: int | None = None, user_id: int | None = None, db: Session = Depends(get_db),
               user: User = Depends(current_user)):
    if name not in REPORTS:
        raise HTTPException(404, "Unknown report")
    title, perm, fn = REPORTS[name]
    if not _allowed(user, perm):
        raise HTTPException(403, f"Missing permission: {perm}")
    if format not in ("json", "xlsx", "pdf"):
        raise HTTPException(400, "format must be json, xlsx or pdf")
    cols, rows = fn(db, date_from, date_to, batch_id=batch_id, user_id=user_id)
    truncated = len(rows) > MAX_ROWS
    rows = [[_fmt(v) for v in r] for r in rows[:MAX_ROWS]]
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    filt = (f" | from {date_from}" if date_from else "") + (f" to {date_to}" if date_to else "")
    sub = f"Generated {now} by {user.full_name}{filt}" + (f" | first {MAX_ROWS} rows only" if truncated else "")
    from app.api.deps import audit
    audit(db, user, "export" if format != "json" else "view", "report", name, new={"format": format, "rows": len(rows)})
    db.commit()
    if format == "json":
        return {"name": name, "title": title, "subtitle": sub, "columns": cols, "rows": rows, "truncated": truncated}
    fname = f"{name}_{date.today()}.{format}"
    if format == "xlsx":
        body, mt = _xlsx(title, cols, rows), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        body, mt = _pdf(title, cols, rows, sub), "application/pdf"
    return Response(body, media_type=mt, headers={"Content-Disposition": f'attachment; filename="{fname}"'})
