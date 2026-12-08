"""Record acoustic targets and one-to-one physical stopper inventory."""
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints
from core.errors import DomainError

Ref = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Z0-9-]{3,36}$")]


class BodyInput(BaseModel):
    code: Ref
    label: str = Field(min_length=2, max_length=100)
    bore_mm: float = Field(ge=4, le=40)
    target_hz: float = Field(ge=70, le=1300)
    tolerance_hz: float = Field(ge=1, le=30)


class StopperInput(BaseModel):
    code: Ref
    diameter_mm: float = Field(ge=4, le=40)
    stroke_mm: float = Field(ge=1, le=30)
    compound: str = Field(min_length=2, max_length=56)
    # Older stock entered before batch bookkeeping leaves this empty.
    batch_ref: Ref | None = None


def body(conn, code, *, lock=False):
    sql = "SELECT * FROM clay_bodies WHERE code=%s"
    row = conn.execute(sql + (" FOR UPDATE" if lock else ""), (code,)).fetchone()
    if not row:
        raise DomainError(404, "Clay body not found")
    return row


def stopper(conn, code, *, lock=False):
    sql = "SELECT * FROM tuning_stoppers WHERE code=%s"
    row = conn.execute(sql + (" FOR UPDATE" if lock else ""), (code,)).fetchone()
    if not row:
        raise DomainError(404, "Physical stopper not found")
    return row


def add_body(conn, form):
    return conn.execute("INSERT INTO clay_bodies VALUES (%s,%s,%s,%s,%s) RETURNING *",
                        (form.code, form.label, form.bore_mm, form.target_hz, form.tolerance_hz)).fetchone()


def add_stopper(conn, form):
    return conn.execute(
        "INSERT INTO tuning_stoppers(code,diameter_mm,stroke_mm,compound,batch_ref) "
        "VALUES (%s,%s,%s,%s,%s) RETURNING *",
        (form.code, form.diameter_mm, form.stroke_mm, form.compound, form.batch_ref)).fetchone()
