"""Compute a robust fit from chronological sweep trials and pin their revision."""
from hashlib import sha256
import json

from psycopg.types.json import Jsonb
from core.errors import DomainError
from core.jobs import enqueue
from domain.harmonic_fit import fit
from domain.recalls import assert_fit_allowed
from domain.sessions import working
from domain.tones import TrialKind, list_tones


def queue(conn, code):
    found, _, _ = working(conn, code)
    assert_fit_allowed(conn, found)
    return enqueue(conn, "fit_harmonics", {"code": code})


def record(conn, code, fit_id):
    row = conn.execute("SELECT * FROM harmonic_fits WHERE session_code=%s AND id=%s", (code, fit_id)).fetchone()
    if not row:
        raise DomainError(404, "Harmonic fit not found for this bench")
    return row


def calculate(conn, code):
    found, frame, _ = working(conn, code)
    assert_fit_allowed(conn, found)
    rows = [row for row in list_tones(conn, code) if row["kind"] == TrialKind.PROBE]
    depth, hz, metrics = fit(rows, frame["target_hz"])
    digest = sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()
    return conn.execute(
        "INSERT INTO harmonic_fits(session_code,target_hz,recommended_depth,predicted_hz,training_digest,metrics,last_probe) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *",
        (code, frame["target_hz"], depth, hz, digest, Jsonb(metrics), rows[-1]["try_no"]),
    ).fetchone()
