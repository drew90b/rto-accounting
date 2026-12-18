import os
from typing import Optional

from fastapi import APIRouter, HTTPException, Depends, Request, Form, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.auth import require_admin, require_user
from app.database import get_db
from app.models.user import User
from app.models.document import Document
from app.models.enums import LinkedRecordType
from app.models.purchase import Purchase
from app.services.document_service import save_uploaded_file
from app.services.purchase_service import amount_restricted

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


@router.get("/", response_class=HTMLResponse, dependencies=[Depends(require_admin)])
def list_documents(
    request: Request,
    db: Session = Depends(get_db),
    record_type: Optional[str] = None,
):
    query = db.query(Document)
    if record_type:
        query = query.filter(Document.linked_record_type == record_type)
    docs = query.order_by(Document.upload_timestamp.desc()).all()
    return templates.TemplateResponse("documents/list.html", {
        "request": request,
        "documents": docs,
        "record_type_filter": record_type or "",
        "record_types": [r.value for r in LinkedRecordType],
    })


@router.post("/upload", dependencies=[Depends(require_admin)])
async def upload_document(
    db: Session = Depends(get_db),
    linked_record_type: str = Form(...),
    linked_record_id: str = Form(...),
    uploaded_by: str = Form(""),
    notes: str = Form(""),
    file: UploadFile = File(...),
):
    record_id = int(linked_record_id)
    save_uploaded_file(
        linked_record_type=linked_record_type,
        record_id=record_id,
        file=file,
        uploaded_by=uploaded_by,
        notes=notes,
        db=db,
    )
    db.commit()
    return RedirectResponse(url="/documents/?msg=Document+uploaded", status_code=303)


@router.get("/{doc_id}/download")
def download_document(doc_id: int, db: Session = Depends(get_db), user: User = Depends(require_user)):
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc or not os.path.exists(doc.file_path):
        raise HTTPException(status_code=404, detail="Document not found.")
    # Employees may download receipts attached to purchases and nothing else (business_rules.md, Users and access).
    if not user.is_admin:
        if doc.linked_record_type != LinkedRecordType.purchase:
            raise HTTPException(status_code=403, detail="Administrator access required.")
        # Codex CQ-005 (V2-01C, REQ-SO-10): the receipt of a vehicle (auction) purchase shows that vehicle's cost, so
        # it is restricted to administrators like the amount itself. Decided at download time from the purchase's
        # current category, so receipts attached before this rule, and direct links, are covered. Fails closed when the
        # purchase is missing.
        purchase = db.query(Purchase).filter(Purchase.id == doc.linked_record_id).first()
        if purchase is None or amount_restricted(purchase, user):
            raise HTTPException(status_code=403, detail="This receipt shows a vehicle's cost: administrators only.")
    return FileResponse(doc.file_path, filename=doc.original_filename, headers={"Cache-Control": "private, no-store"})
