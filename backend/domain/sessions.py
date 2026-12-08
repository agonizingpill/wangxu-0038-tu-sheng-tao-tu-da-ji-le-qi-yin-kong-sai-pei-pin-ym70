"""Start fitting only when physical geometry and inventory are compatible."""
from pydantic import BaseModel

from core.errors import DomainError
from domain.inventory import Ref, body, stopper
from domain.recalls import assert_open_allowed


class SessionInput(BaseModel):
    code: Ref
    body_code: Ref
    stopper_code: Ref


def session(conn, code):
    row = conn.execute("SELECT * FROM fitting_sessions WHERE code=%s", (code,)).fetchone()
    if not row:
        raise DomainError(404, "Fitting session not found")
    return row


def check_stock(conn, body_code, stopper_code):
    plug = stopper(conn, stopper_code, lock=True)
    frame = body(conn, body_code, lock=True)
    if abs(frame["bore_mm"]-plug["diameter_mm"]) > .35:
        raise DomainError(409, "Stopper diameter mismatches the measured body bore")
    if conn.execute("SELECT 1 FROM matched_sets WHERE stopper_code=%s OR body_code=%s",
                    (stopper_code, body_code)).fetchone():
        raise DomainError(409, "Stopper or body is already bound to a different physical set")
    return frame, plug


def working(conn, code):
    found = session(conn, code)
    return (found, *check_stock(conn, found["body_code"], found["stopper_code"]))


def open_bench(conn, form, actor):
    check_stock(conn, form.body_code, form.stopper_code)
    assert_open_allowed(conn, form.stopper_code)
    return conn.execute("INSERT INTO fitting_sessions VALUES (%s,%s,%s,%s) RETURNING *",
                        (form.code, form.body_code, form.stopper_code, actor)).fetchone()
