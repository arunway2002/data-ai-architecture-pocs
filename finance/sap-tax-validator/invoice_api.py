"""REST endpoints for the SAP load, the invoices and the reports."""
import csv
import io
from datetime import date
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response

import invoice_service as service
from sap_loader import load_folder

router = APIRouter()
Status = Literal["PASSED", "TAX_MISMATCH", "FAILED", "NEEDS_REVIEW"]


def filters(
    country: Optional[str] = Query(None, description="DE or US"),
    status: Optional[Status] = None,
    currency: Optional[str] = None,
    issue_code: Optional[str] = Query(None, description="For example TAX_RATE_MISMATCH"),
    vendor: Optional[str] = Query(None, description="Part of the vendor name"),
    search: Optional[str] = Query(None, description="Part of the invoice number, PO number or file name"),
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    min_variance: Optional[float] = Query(None, ge=0, allow_inf_nan=False, description="Smallest tax difference, over or under"),
    max_confidence: Optional[float] = Query(None, ge=0, le=1),
) -> dict:
    return dict(locals())


@router.post("/sap/load", tags=["SAP data"])
def load_sap_data(revalidate: bool = Query(False, description="Also validate all stored invoices again")):
    """Load every CSV in the sapinput folder into PostgreSQL."""
    report = load_folder()
    if revalidate:
        report["invoices_revalidated"] = service.revalidate_all()
    return report


@router.get("/sap/tables", tags=["SAP data"])
def sap_tables():
    """The loaded SAP tables with their columns and row counts."""
    return {"tables": service.sap_overview()}


@router.get("/sap/tables/{table}", tags=["SAP data"])
def sap_table_rows(table: str, search: Optional[str] = None, limit: int = Query(100, ge=1, le=500)):
    rows = service.sap_rows(table, search, limit)
    if rows is None:
        raise HTTPException(404, "Unknown SAP table")
    return {"table": table.upper(), "rows": rows}


@router.get("/sap/load-runs", tags=["SAP data"])
def sap_load_runs():
    return {"runs": service.sap_load_history()}


@router.post("/invoices/upload", tags=["Invoices"])
def upload_invoices(files: List[UploadFile] = File(..., description="One or more PDF files, 10 MB each")):
    """Save PDFs to input_invoice, then extract, score and validate them. Each file has its own result."""
    if len(files) > 20:
        raise HTTPException(422, "Upload at most 20 files at once")
    return {"results": [service.upload_invoice(f.file.read(service.MAX_PDF_BYTES + 1), f.filename or "") for f in files]}


@router.post("/invoices/process-folder", tags=["Invoices"])
def process_folder():
    """Process every new PDF in the input_invoice folder."""
    return {"results": service.process_folder()}


@router.get("/invoices", tags=["Invoices"])
def list_invoices(chosen: dict = Depends(filters), limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    return service.list_invoices(chosen, limit, offset)


@router.get("/invoices/export.csv", tags=["Reports"])
def export_invoices(chosen: dict = Depends(filters)):
    """The filtered invoice list as CSV, for Excel."""
    rows = service.list_invoices(chosen, 10000)["invoices"]
    columns = [c.strip() for c in service.LIST_COLUMNS.split(",")]
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(columns)
    for row in rows:
        cells = ["; ".join(v) if isinstance(v, list) else "" if v is None else str(v) if not isinstance(v, str) else _plain(v) for v in (row[c] for c in columns)]
        writer.writerow(cells)
    return Response("\ufeff" + buffer.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="invoices.csv"'})


def _plain(text: str) -> str:
    """Text from a PDF must not run as a formula when the CSV is opened in Excel."""
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _found(result):
    if result is None:
        raise HTTPException(404, "Invoice not found")
    return result


@router.get("/invoices/{invoice_id}", tags=["Invoices"])
def get_invoice(invoice_id: int):
    """Header, lines, confidence scores, issues and validation history."""
    return _found(service.get_invoice(invoice_id))


@router.get("/invoices/{invoice_id}/pdf", tags=["Invoices"])
def get_invoice_pdf(invoice_id: int):
    return FileResponse(_found(service.invoice_pdf_path(invoice_id)), media_type="application/pdf", content_disposition_type="inline")


@router.patch("/invoices/{invoice_id}/fields", tags=["Invoices"])
def correct_invoice_fields(invoice_id: int, changes: Dict[str, str]):
    """Correct header fields, for example {"invoice_number": "RE-1"}. The invoice is validated again."""
    try:
        return _found(service.correct_fields(invoice_id, changes))
    except ValueError as error:
        raise HTTPException(422, str(error))


@router.post("/invoices/{invoice_id}/validate", tags=["Invoices"])
def validate_stored_invoice(invoice_id: int):
    """Validate again with the current SAP data."""
    return _found(service.revalidate(invoice_id))


@router.get("/reports/summary", tags=["Reports"])
def report_summary(chosen: dict = Depends(filters)):
    """Counts by status, issue, country and vendor, and tax differences by currency."""
    return service.report_summary(chosen)
