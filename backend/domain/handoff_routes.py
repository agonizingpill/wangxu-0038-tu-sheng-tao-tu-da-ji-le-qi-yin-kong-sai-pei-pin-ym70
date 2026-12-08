"""Expose acceptance and immutable tuning pair receipt lookup."""
from fastapi import APIRouter, Depends
from core.access import allow
from core.db import transaction
from domain.handoffs import HandoffInput, inspect, sign

router = APIRouter(tags=["Matched set delivery"])


@router.post("/sessions/{code}/handoff", status_code=201)
def accept(code: str, body: HandoffInput, actor=Depends(allow("admin"))):
    with transaction() as conn:
        return sign(conn, code, body, actor["username"])


@router.get("/sets/{code}")
def matched(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        return inspect(conn, code)
