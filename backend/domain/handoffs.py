"""Bind serials only after three final independent measured confirmation clips."""
from statistics import median

from pydantic import BaseModel, Field
from psycopg.types.json import Jsonb
from core.errors import DomainError
from domain.fit_records import record
from domain.inventory import Ref
from domain.recalls import assert_handoff_allowed
from domain.sessions import working
from domain.tones import TrialKind, list_tones


class HandoffInput(BaseModel):
    set_no: Ref
    fit_id: int = Field(gt=0)


def inspect(conn, code):
    row = conn.execute("SELECT * FROM matched_sets WHERE set_no=%s", (code,)).fetchone()
    if not row:
        raise DomainError(404, "Physical instrument pair not found")
    return row


def sign(conn, code, body, actor):
    session, frame, _ = working(conn, code)
    assert_handoff_allowed(conn, session)
    if session["opened_by"] == actor:
        raise DomainError(409, "A second workshop member must accept the tuning set")
    fit = record(conn, code, body.fit_id)
    rows = list_tones(conn, code)
    last = rows[-3:]
    if len(last) != 3 or any(row["kind"] != TrialKind.CHECK or row["try_no"] <= fit["last_probe"] for row in last):
        raise DomainError(409, "Three consecutive confirmation clips are required after the sweep")
    confirmed = []
    for row in last:
        if abs(row["depth_mm"] - fit["recommended_depth"]) > .20:
            raise DomainError(409, "Confirmation depth differs from the fitted stopper setting")
        ratios = [row["f1"], row["f2"]/2, row["f3"]/3]
        hz = median(ratios)
        if abs(hz-frame["target_hz"]) > frame["tolerance_hz"] or max(ratios)-min(ratios) > 6:
            raise DomainError(409, "Actual tune or harmonic consistency exceeds the instrument tolerance")
        confirmed.append({"trial": row["try_no"], "clip_ref": row["clip_ref"], "fundamental": hz,
                          "depth_mm": row["depth_mm"]})
    if max(read["fundamental"] for read in confirmed)-min(read["fundamental"] for read in confirmed) > 4:
        raise DomainError(409, "Three tuning clips are not repeatable")
    conn.execute("INSERT INTO matched_sets(set_no,session_code,body_code,stopper_code,fit_id,check_trials,checked_by) "
                 "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                 (body.set_no, code, frame["code"], session["stopper_code"], body.fit_id, Jsonb(confirmed), actor))
    return inspect(conn, body.set_no)
