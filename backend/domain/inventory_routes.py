"""Expose pottery body and interchangeable unsold stopper records."""
from fastapi import APIRouter, Depends
from core.access import allow
from core.db import transaction
from domain.inventory import BodyInput, StopperInput, add_body, add_stopper, body, stopper

router = APIRouter(tags=["Clay instruments"])


@router.post("/bodies", status_code=201)
def register_body(form: BodyInput, _actor=Depends(allow("admin"))):
    with transaction() as conn:
        return add_body(conn, form)


@router.post("/stoppers", status_code=201)
def register_stopper(form: StopperInput, _actor=Depends(allow("admin"))):
    with transaction() as conn:
        return add_stopper(conn, form)


@router.get("/bodies/{code}")
def inspect_body(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        return body(conn, code)


@router.get("/stoppers/{code}")
def inspect_stopper(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        return stopper(conn, code)
