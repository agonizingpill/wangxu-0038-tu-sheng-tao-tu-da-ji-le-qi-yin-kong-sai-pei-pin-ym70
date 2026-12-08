"""Capture ordered real tuning checks and three harmonic peaks."""
from enum import StrEnum

from pydantic import BaseModel, Field
from core.errors import DomainError
from domain.inventory import Ref
from domain.recalls import assert_tone_allowed
from domain.sessions import working


class TrialKind(StrEnum):
    PROBE = "probe"
    CHECK = "check"


class ToneInput(BaseModel):
    kind: TrialKind
    depth_mm: float = Field(ge=0, le=30)
    f1: float = Field(ge=55, le=1500)
    f2: float = Field(ge=90, le=3300)
    f3: float = Field(ge=120, le=5000)
    clip_ref: Ref


def list_tones(conn, code):
    return conn.execute("SELECT * FROM bench_tones WHERE session_code=%s ORDER BY try_no", (code,)).fetchall()


def record(conn, code, body):
    found, _, plug = working(conn, code)
    assert_tone_allowed(conn, found, body.kind.value, body.depth_mm)
    if body.depth_mm > plug["stroke_mm"]:
        raise DomainError(409, "Test insertion exceeds the stopper travel")
    if not body.f1 < body.f2 < body.f3:
        raise DomainError(422, "Harmonic peaks must increase in frequency")
    prior = conn.execute("SELECT coalesce(max(try_no),0) AS last FROM bench_tones WHERE session_code=%s", (code,)).fetchone()
    return conn.execute("INSERT INTO bench_tones VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
                        (code, prior["last"]+1, body.kind.value, body.depth_mm,
                         body.f1, body.f2, body.f3, body.clip_ref)).fetchone()
