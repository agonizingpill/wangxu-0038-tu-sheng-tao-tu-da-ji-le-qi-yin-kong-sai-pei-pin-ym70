"""Expose fitting sessions scoped to two physical serial numbers."""
from fastapi import APIRouter, Depends
from core.access import allow
from core.db import transaction
from domain.sessions import SessionInput, open_bench, session

router = APIRouter(tags=["Tuning bench"])


@router.post("/sessions", status_code=201)
def open_session(body: SessionInput, actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return open_bench(conn, body, actor["username"])


@router.get("/sessions/{code}")
def inspect(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        return session(conn, code)
