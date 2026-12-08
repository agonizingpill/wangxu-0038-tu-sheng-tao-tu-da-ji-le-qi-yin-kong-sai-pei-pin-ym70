"""Expose kiln batch alerts, returns, affected-set listings and bench clearance."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain.recalls import (
    AlertInput,
    BatchInput,
    LegacyPolicyInput,
    ReturnInput,
    add_batch,
    affected_sets,
    alert_detail,
    batch_destinations,
    clear_alert,
    clear_hold,
    decide_legacy,
    raise_alert,
    register_return,
    return_ticket,
    session_status,
)

router = APIRouter(tags=["Batch recall"])


@router.post("/stopper-batches", status_code=201)
def open_batch(form: BatchInput, _actor=Depends(allow("admin"))):
    with transaction() as conn:
        return add_batch(conn, form)


@router.post("/stopper-batches/{batch_ref}/alerts", status_code=201)
def alert(batch_ref: str, form: AlertInput, actor=Depends(allow("admin"))):
    with transaction() as conn:
        return raise_alert(conn, batch_ref, form, actor["username"])


@router.get("/alerts/{alert_ref}")
def inspect_alert(alert_ref: str, _actor=Depends(allow())):
    with transaction() as conn:
        return alert_detail(conn, alert_ref)


@router.post("/alerts/{alert_ref}/legacy-policy")
def legacy_policy(alert_ref: str, form: LegacyPolicyInput, actor=Depends(allow("admin"))):
    with transaction() as conn:
        return decide_legacy(conn, alert_ref, form, actor["username"])


@router.post("/alerts/{alert_ref}/clear")
def clear(alert_ref: str, actor=Depends(allow("admin"))):
    with transaction() as conn:
        return clear_alert(conn, alert_ref, actor["username"])


@router.post("/sets/{set_no}/return", status_code=201)
def hand_back(set_no: str, form: ReturnInput, actor=Depends(allow("admin", "operator"))):
    with transaction() as conn:
        return register_return(conn, set_no, form, actor["username"])


@router.get("/sets/{set_no}/return")
def inspect_return(set_no: str, _actor=Depends(allow())):
    with transaction() as conn:
        ticket = return_ticket(conn, set_no)
        # Beside the ticket, show by set number where the rest of the batch went.
        if ticket["alert_ref"]:
            went = affected_sets(conn, ticket["alert_ref"])["affected"]
        elif ticket["batch_ref"]:
            went = batch_destinations(conn, ticket["batch_ref"])
        else:
            went = []
        return {**ticket, "batch_destinations": went}


@router.get("/sessions/{code}/recall")
def bench_recall(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        return session_status(conn, code)


@router.post("/sessions/{code}/recall/clear", status_code=200)
def clear_bench(code: str, actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return clear_hold(conn, code, actor["username"])
