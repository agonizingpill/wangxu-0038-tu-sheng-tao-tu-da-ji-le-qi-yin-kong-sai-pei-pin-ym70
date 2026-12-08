"""Expose worker-backed sweep analysis and fitted depth records."""
from fastapi import APIRouter, Depends
from core.access import allow
from core.db import transaction
from domain.fit_records import queue, record

router = APIRouter(tags=["Huber harmonic fit"])


@router.post("/sessions/{code}/fits", status_code=202)
def start(code: str, _actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return {"job": queue(conn, code)}


@router.get("/sessions/{code}/fits/{fit_id}")
def fitted(code: str, fit_id: int, _actor=Depends(allow())):
    with transaction() as conn:
        return record(conn, code, fit_id)
