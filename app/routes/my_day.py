"""
My Day (D-APP-61, LSW-1): one personal page answering what is overdue, what is due today, what is blocking, what is done
(with the record that shows it), what is coming, and what is waiting on management. The work is done on the linked
pages; the only form here logs unplanned work (it posts to My Responsibilities).

Everything comes from standard_work_service.day(), which is built from My actions' own lists and the standard work
evaluations, so a person sees exactly what those pages would show them (permissions inherited).
"""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.auth import require_user
from app.database import get_db
from app.models.user import User
from app.services import standard_work_service as svc

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


@router.get("/", response_class=HTMLResponse)
def my_day(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    from app.services import lsw_service as ls
    return templates.TemplateResponse("my_day/index.html", {"request": request, "d": svc.day(db, user), "is_admin": user.is_admin,
                                                            "states": svc.STATES, "cats": ls.UNPLANNED_CATEGORIES,
                                                            "R": svc.RESPONSIBILITIES})
