"""Expose ordered trial registration and physical sample reference reads."""
from fastapi import APIRouter, Depends
from core.access import allow
from core.db import transaction
from domain.sessions import session
from domain.tones import ToneInput, list_tones, record

router = APIRouter(tags=["Harmonic playback trials"])


@router.post("/sessions/{code}/tones", status_code=201)
def observe(code: str, body: ToneInput, _actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return record(conn, code, body)


@router.get("/sessions/{code}/tones")
def sheet(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        session(conn, code)
        return {"tones": list_tones(conn, code)}
