"""Recall tests on an in-memory connection: returns, halts, clearance, legacy stock.

The real service runs on PostgreSQL (migrations/050_batch_recall.sql); these
tests reproduce only the SQL shapes the recall code emits so the rules can be
checked without a database server.
"""
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DATABASE_URL", "postgresql://test")
os.environ.setdefault("REDIS_URL", "redis://test")
os.environ.setdefault("PROJECT_ID", "test-project")
os.environ.setdefault("JWT_SECRET", "x" * 32)

from core.errors import DomainError  # noqa: E402
from domain.recalls import (  # noqa: E402
    AlertInput,
    BatchInput,
    LegacyPolicyInput,
    ReturnInput,
    add_batch,
    affected_sets,
    alert_detail,
    clear_alert,
    clear_hold,
    decide_legacy,
    raise_alert,
    register_return,
    return_ticket,
    session_status,
)

T0 = datetime(2026, 11, 1, tzinfo=timezone.utc)


def at(seconds):
    return T0 + timedelta(seconds=seconds)


class Result:
    def __init__(self, rows=None, rowcount=0):
        self._rows = rows or []
        self.rowcount = rowcount

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows


class FakeConn:
    """Minimal in-memory stand-in for the recall SQL."""

    def __init__(self):
        self.batches = {}
        self.alerts = {}
        self.stoppers = {}
        self.bodies = {"BODY-A": {"code": "BODY-A", "target_hz": 435.0, "tolerance_hz": 4.0}}
        self.sessions = {}
        self.sets = {}
        self.tones = []
        self.fits = []
        self.returns = {}

    # -- tiny SQL dispatcher ------------------------------------------------
    def execute(self, sql, params=None):
        p = tuple(params or ())
        s = " ".join(sql.split())

        if s.startswith("INSERT INTO stopper_batches"):
            row = {"batch_ref": p[0], "kiln": p[1], "fired_on": p[2], "note": p[3]}
            self.batches[p[0]] = row
            return Result([row])
        if "FROM stopper_batches WHERE batch_ref=%s" in s:
            return Result([self.batches[p[0]]] if p[0] in self.batches else [])

        if s.startswith("INSERT INTO batch_alerts"):
            row = {"alert_ref": p[0], "batch_ref": p[1], "reason": p[2], "raised_by": p[3],
                   "raised_at": at(100), "legacy_policy": None, "legacy_decided_at": None,
                   "legacy_decided_by": None, "cleared_at": None, "cleared_by": None}
            self.alerts[p[0]] = row
            return Result([row])
        if "FROM batch_alerts WHERE alert_ref=%s" in s:
            return Result([self.alerts[p[0]]] if p[0] in self.alerts else [])
        if "FROM batch_alerts WHERE batch_ref=%s AND cleared_at IS NULL" in s:
            live = [a for a in self.alerts.values()
                    if a["batch_ref"] == p[0] and a["cleared_at"] is None]
            return Result(sorted(live, key=lambda a: a["raised_at"], reverse=True))
        if "FROM batch_alerts WHERE cleared_at IS NULL AND legacy_policy='include'" in s:
            live = [a for a in self.alerts.values()
                    if a["cleared_at"] is None and a["legacy_policy"] == "include"]
            return Result(sorted(live, key=lambda a: a["raised_at"], reverse=True))
        if "FROM batch_alerts WHERE cleared_at IS NULL AND legacy_policy IS NULL" in s:
            live = [a for a in self.alerts.values()
                    if a["cleared_at"] is None and a["legacy_policy"] is None]
            return Result(sorted(live, key=lambda a: a["raised_at"], reverse=True))
        if "FROM batch_alerts a JOIN tuning_stoppers s" in s:
            code = p[0]
            batch = self.stoppers.get(code, {}).get("batch_ref")
            live = [a for a in self.alerts.values()
                    if a["batch_ref"] == batch and a["cleared_at"] is None]
            return Result(sorted(live, key=lambda a: a["raised_at"], reverse=True))
        if s.startswith("UPDATE batch_alerts SET legacy_policy"):
            row = self.alerts[p[2]]
            row.update(legacy_policy=p[0], legacy_decided_by=p[1],
                       legacy_decided_at=at(200))
            return Result([row])
        if s.startswith("UPDATE batch_alerts SET cleared_at=now()"):
            row = self.alerts[p[1]]
            row.update(cleared_at=at(300), cleared_by=p[0])
            return Result([row])

        if "FROM tuning_stoppers WHERE code=%s" in s:
            return Result([self.stoppers[p[0]]] if p[0] in self.stoppers else [])
        if "FROM clay_bodies WHERE code=%s" in s:
            return Result([self.bodies[p[0]]] if p[0] in self.bodies else [])
        if "FROM fitting_sessions WHERE code=%s" in s:
            return Result([self.sessions[p[0]]] if p[0] in self.sessions else [])
        if "UPDATE fitting_sessions SET hold_cleared_at=now()" in s:
            row = self.sessions[p[1]]
            row.update(hold_cleared_at=at(250), hold_cleared_by=p[0])
            return Result([row])
        if "FROM matched_sets WHERE session_code=%s" in s:
            hit = [m for m in self.sets.values() if m["session_code"] == p[0]]
            return Result(hit[:1])
        if "SELECT 1 FROM matched_sets WHERE session_code=%s" in s:
            hit = [m for m in self.sets.values() if m["session_code"] == p[0]]
            return Result(hit[:1])

        if s.startswith("INSERT INTO matched_sets"):
            row = {"set_no": p[0], "session_code": p[1], "body_code": p[2],
                   "stopper_code": p[3], "fit_id": p[4], "check_trials": p[5], "checked_by": p[6]}
            self.sets[p[0]] = row
            return Result([row])
        if "FROM matched_sets m JOIN tuning_stoppers s ON s.code = m.stopper_code WHERE s.batch_ref = %s" in s:
            hit = [self._set_row(m) for m in self.sets.values()
                   if self.stoppers[m["stopper_code"]].get("batch_ref") == p[0]]
            return Result(sorted(hit, key=lambda m: m["set_no"]))
        if "FROM matched_sets m JOIN tuning_stoppers s ON s.code = m.stopper_code WHERE s.batch_ref IS NULL" in s:
            hit = [self._set_row(m) for m in self.sets.values()
                   if not self.stoppers[m["stopper_code"]].get("batch_ref")]
            return Result(sorted(hit, key=lambda m: m["set_no"]))
        if "FROM matched_sets m JOIN tuning_stoppers s ON s.code = m.stopper_code WHERE m.set_no = %s" in s:
            m = self.sets.get(p[0])
            if not m:
                return Result([])
            return Result([{"set_no": m["set_no"], "body_code": m["body_code"],
                            "stopper_code": m["stopper_code"],
                            "batch_ref": self.stoppers[m["stopper_code"]].get("batch_ref")}])

        if "FROM fitting_sessions fs JOIN tuning_stoppers s ON s.code = fs.stopper_code" in s:
            if "s.batch_ref IS NULL" in s:
                hit = [self._session_row(s_) for s_ in self.sessions.values()
                       if not self.stoppers[s_["stopper_code"]].get("batch_ref")
                       and s_["code"] not in {m["session_code"] for m in self.sets.values()}]
            else:
                hit = [self._session_row(s_) for s_ in self.sessions.values()
                       if self.stoppers[s_["stopper_code"]].get("batch_ref") == p[0]
                       and s_["code"] not in {m["session_code"] for m in self.sets.values()}]
            return Result(sorted(hit, key=lambda s_: s_["code"]))

        if "FROM bench_tones WHERE session_code=%s AND kind='check' AND recorded_at < %s" in s:
            hit = [t for t in self.tones if t["session_code"] == p[0] and t["kind"] == "check"
                   and t["recorded_at"] < p[1]]
            return Result(sorted(hit, key=lambda t: t["try_no"], reverse=True))
        if "FROM harmonic_fits WHERE session_code=%s ORDER BY id DESC" in s:
            hit = [f for f in self.fits if f["session_code"] == p[0]]
            return Result(sorted(hit, key=lambda f: f["id"], reverse=True))
        if "FROM bench_tones WHERE session_code=%s AND recorded_at > %s" in s:
            hit = [t for t in self.tones if t["session_code"] == p[0] and t["recorded_at"] > p[1]]
            return Result(sorted(hit, key=lambda t: t["try_no"]))

        if s.startswith("INSERT INTO set_returns"):
            row = {"set_no": p[0], "alert_ref": p[1], "batch_ref": p[2],
                   "legacy_undetermined": p[3], "reason": p[4], "condition": p[5],
                   "note": p[6], "content_digest": p[7], "returned_by": p[8],
                   "returned_at": at(400), "updated_at": at(400)}
            self.returns[p[0]] = row
            return Result([row])
        if s.startswith("UPDATE set_returns SET alert_ref"):
            row = self.returns[p[7]]
            row.update(alert_ref=p[0], batch_ref=p[1], legacy_undetermined=p[2], reason=p[3],
                       condition=p[4], note=p[5], content_digest=p[6], updated_at=at(450))
            return Result([row])
        if "FROM set_returns WHERE set_no=%s" in s:
            return Result([self.returns[p[0]]] if p[0] in self.returns else [])
        if "FROM set_returns WHERE alert_ref=%s" in s:
            return Result([r for r in self.returns.values() if r["alert_ref"] == p[0]])
        if "FROM set_returns WHERE batch_ref=%s" in s:
            return Result([r for r in self.returns.values() if r["batch_ref"] == p[0]])
        if "FROM set_returns r JOIN matched_sets m" in s:
            r = self.returns.get(p[0])
            if not r:
                return Result([])
            m = self.sets[r["set_no"]]
            return Result([{**r, **{k: m[k] for k in
                             ("body_code", "stopper_code", "session_code", "fit_id",
                              "check_trials", "checked_by")},
                            "stopper_batch_ref": self.stoppers[m["stopper_code"]].get("batch_ref")}])

        raise AssertionError(f"Unhandled SQL: {s}")

    # -- helpers -----------------------------------------------------------
    @staticmethod
    def _set_row(m):
        return {k: m[k] for k in ("set_no", "session_code", "body_code", "stopper_code",
                                  "fit_id", "check_trials", "checked_by")}

    @staticmethod
    def _session_row(s_):
        return {k: s_[k] for k in ("code", "body_code", "stopper_code", "opened_by",
                                   "hold_cleared_at")}


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture()
def conn():
    db = FakeConn()
    add_batch(db, BatchInput(batch_ref="KILN-K1", kiln="南窑", fired_on="2026-11-20"))
    for code, batch in (("STOP-A", "KILN-K1"), ("STOP-B", "KILN-K1"),
                        ("STOP-C", "KILN-K1"), ("STOP-OLD", None)):
        db.stoppers[code] = {"code": code, "diameter_mm": 12.2, "stroke_mm": 10.0,
                             "batch_ref": batch}
    db.bodies["BODY-B"] = {"code": "BODY-B", "target_hz": 440.0, "tolerance_hz": 4.0}
    db.bodies["BODY-C"] = {"code": "BODY-C", "target_hz": 445.0, "tolerance_hz": 4.0}
    db.bodies["BODY-D"] = {"code": "BODY-D", "target_hz": 450.0, "tolerance_hz": 4.0}
    return db


def add_session(db, code, body, stopper, opened_at=None):
    db.sessions[code] = {"code": code, "body_code": body, "stopper_code": stopper,
                         "opened_by": "operator", "hold_cleared_at": None}
    return db.sessions[code]


def add_delivered(db, set_no, session, body, stopper):
    db.sets[set_no] = {"set_no": set_no, "session_code": session, "body_code": body,
                       "stopper_code": stopper, "fit_id": 1,
                       "check_trials": [{"trial": 1, "clip_ref": f"{set_no}-C1", "fundamental": 435,
                                         "depth_mm": 5.0}],
                       "checked_by": "admin"}


def add_check(db, session, depth, hz, try_no, recorded_at):
    db.tones.append({"session_code": session, "try_no": try_no, "kind": "check",
                     "depth_mm": depth, "f1": hz, "f2": hz * 2, "f3": hz * 3,
                     "clip_ref": f"{session}-{try_no}", "recorded_at": recorded_at})


# ---------------------------------------------------------------------------
# Raising the alert and listing affected deliveries
# ---------------------------------------------------------------------------
def test_affected_sets_lists_every_delivery_including_passing_ones(conn):
    add_delivered(conn, "SET-A", "S-A", "BODY-A", "STOP-A")
    add_delivered(conn, "SET-B", "S-B", "BODY-B", "STOP-B")  # its checks passed
    raise_alert(conn, "KILN-K1", AlertInput(alert_ref="ALERT-1", reason="可能开裂"), "admin")
    sets = affected_sets(conn, "ALERT-1")
    assert [s["set_no"] for s in sets["delivered"]] == ["SET-A", "SET-B"]
    assert sets["delivered_count"] == 2
    assert all(s["check_trials"] for s in sets["delivered"])


def test_legacy_stock_is_undetermined_until_the_workshop_decides(conn):
    add_delivered(conn, "SET-OLD", "S-OLD", "BODY-D", "STOP-OLD")
    raise_alert(conn, "KILN-K1", AlertInput(alert_ref="ALERT-1", reason="可能开裂"), "admin")
    sets = affected_sets(conn, "ALERT-1")
    assert sets["legacy_policy"] is None
    assert [s["set_no"] for s in sets["legacy_undetermined"]] == ["SET-OLD"]
    assert sets["legacy_included"] == []
    assert [s["set_no"] for s in sets["affected"]] == []  # nothing in the batch shipped

    decide_legacy(conn, "ALERT-1", LegacyPolicyInput(policy="include"), "admin")
    sets = affected_sets(conn, "ALERT-1")
    assert sets["legacy_policy"] == "include"
    assert [s["set_no"] for s in sets["legacy_included"]] == ["SET-OLD"]
    assert [s["set_no"] for s in sets["affected"]] == ["SET-OLD"]

    decide_legacy(conn, "ALERT-1", LegacyPolicyInput(policy="exclude"), "admin")
    sets = affected_sets(conn, "ALERT-1")
    assert sets["legacy_included"] == [] and sets["legacy_undetermined"] == []


def test_alert_raise_is_idempotent_but_one_live_alert_per_batch(conn):
    first = raise_alert(conn, "KILN-K1", AlertInput(alert_ref="ALERT-1", reason="x1"), "admin")
    again = raise_alert(conn, "KILN-K1", AlertInput(alert_ref="ALERT-1", reason="x1"), "admin")
    assert first is again
    with pytest.raises(DomainError) as exc:
        raise_alert(conn, "KILN-K1", AlertInput(alert_ref="ALERT-2", reason="x2"), "admin")
    assert exc.value.status == 409


# ---------------------------------------------------------------------------
# Halting
# ---------------------------------------------------------------------------
def _raise(conn):
    raise_alert(conn, "KILN-K1", AlertInput(alert_ref="ALERT-1", reason="可能开裂"), "admin")
    return conn.alerts["ALERT-1"]


def test_open_benches_on_the_batch_are_halted(conn):
    add_session(conn, "S-OPEN", "BODY-C", "STOP-C")
    add_delivered(conn, "SET-A", "S-DONE", "BODY-A", "STOP-A")
    _raise(conn)
    listing = alert_detail(conn, "ALERT-1")["sessions"]
    assert [s["code"] for s in listing["halted"]] == ["S-OPEN"]


def test_clearance_needs_three_new_trials_at_the_original_depth(conn):
    add_session(conn, "S-1", "BODY-C", "STOP-C")
    conn.tones.append({"session_code": "S-1", "try_no": 20, "kind": "check",
                       "depth_mm": 5.0, "f1": 445, "f2": 890, "f3": 1335,
                       "clip_ref": "PRE", "recorded_at": at(0)})
    _raise(conn)  # raised at at(100)
    # Old pre-alert confirmation clips never count.
    with pytest.raises(DomainError) as exc:
        clear_hold(conn, "S-1", "operator")
    assert "Three consecutive" in exc.value.detail

    for i, hz in enumerate((445.0, 445.3, 444.7), start=1):
        add_check(conn, "S-1", 5.0, hz, 21 + i, at(100 + i * 10))
    cleared = clear_hold(conn, "S-1", "operator")
    assert cleared["hold_cleared_at"] is not None
    assert session_status(conn, "S-1")["halted"] is False


def test_clearance_depth_must_match_the_original_setting(conn):
    add_session(conn, "S-1", "BODY-C", "STOP-C")
    _raise(conn)
    for i, hz in enumerate((445.0, 445.1, 445.2), start=1):
        add_check(conn, "S-1", 6.5, hz, 30 + i, at(100 + i * 10))  # wrong depth
    with pytest.raises(DomainError) as exc:
        clear_hold(conn, "S-1", "operator")
    assert "original stopper depth" in exc.value.detail


def test_clearance_falls_back_to_the_fitted_recommendation(conn):
    add_session(conn, "S-1", "BODY-C", "STOP-C")
    conn.fits.append({"id": 1, "session_code": "S-1", "recommended_depth": 4.5})
    _raise(conn)
    for i, hz in enumerate((445.0, 445.4, 444.6), start=1):
        add_check(conn, "S-1", 4.5, hz, 40 + i, at(100 + i * 10))
    assert clear_hold(conn, "S-1", "operator")["hold_cleared_at"] is not None


def test_new_alert_after_clearance_needs_fresh_trials(conn):
    add_session(conn, "S-1", "BODY-C", "STOP-C")
    add_check(conn, "S-1", 5.0, 445.0, 19, at(0))  # pre-alert setting
    _raise(conn)
    for i, hz in enumerate((445.0, 445.2, 445.1), start=1):
        add_check(conn, "S-1", 5.0, hz, 50 + i, at(100 + i * 10))
    clear_hold(conn, "S-1", "operator")
    clear_alert(conn, "ALERT-1", "admin")
    # A second alert on the same batch is newer than the old clearance.
    conn.alerts["ALERT-2"] = {"alert_ref": "ALERT-2", "batch_ref": "KILN-K1",
                              "reason": "复检", "raised_by": "admin", "raised_at": at(600),
                              "legacy_policy": None, "legacy_decided_at": None,
                              "legacy_decided_by": None, "cleared_at": None, "cleared_by": None}
    status = session_status(conn, "S-1")
    assert status["halted"] is True and status["alert_ref"] == "ALERT-2"
    assert status["clearance_ready"] is False


# ---------------------------------------------------------------------------
# Returns
# ---------------------------------------------------------------------------
def test_return_is_idempotent_and_overwrites_in_place(conn):
    add_delivered(conn, "SET-A", "S-A", "BODY-A", "STOP-A")
    _raise(conn)
    form = ReturnInput(reason="塞件开裂", condition="开裂", note="3mm 裂纹")
    first = register_return(conn, "SET-A", form, "admin")
    assert first["duplicate"] is False and first["alert_ref"] == "ALERT-1"
    retry = register_return(conn, "SET-A", form, "admin")
    assert retry["duplicate"] is True
    assert retry["returned_at"] == first["returned_at"]  # retry does not rebuild the ticket
    assert len(conn.returns) == 1

    changed = register_return(conn, "SET-A", ReturnInput(reason="塞件开裂", condition="已断"), "admin")
    assert changed["duplicate"] is False and changed["condition"] == "已断"
    assert len(conn.returns) == 1  # overwritten, never a second ticket
    # The original matched-set receipt is untouched and still queryable.
    assert conn.sets["SET-A"]["check_trials"]


def test_return_ticket_finds_the_batch_by_set_number(conn):
    add_delivered(conn, "SET-A", "S-A", "BODY-A", "STOP-A")
    _raise(conn)
    register_return(conn, "SET-A", ReturnInput(reason="塞件开裂"), "admin")
    ticket = return_ticket(conn, "SET-A")
    assert ticket["set_no"] == "SET-A"
    assert ticket["batch_ref"] == "KILN-K1"
    assert ticket["stopper_batch_ref"] == "KILN-K1"
    assert ticket["session_code"] == "S-A"


def test_return_of_unknown_set_is_rejected(conn):
    with pytest.raises(DomainError) as exc:
        register_return(conn, "SET-NOPE", ReturnInput(reason="塞件开裂"), "admin")
    assert exc.value.status == 404


def test_legacy_return_is_undetermined_until_policy_is_include(conn):
    add_delivered(conn, "SET-OLD", "S-OLD", "BODY-D", "STOP-OLD")
    _raise(conn)
    ticket = register_return(conn, "SET-OLD", ReturnInput(reason="老件退回"), "admin")
    assert ticket["legacy_undetermined"] is True and ticket["alert_ref"] is None
    decide_legacy(conn, "ALERT-1", LegacyPolicyInput(policy="include"), "admin")
    ticket = register_return(conn, "SET-OLD", ReturnInput(reason="老件退回"), "admin")
    assert ticket["legacy_undetermined"] is False and ticket["alert_ref"] == "ALERT-1"


def test_identical_retry_after_legacy_decision_refreshes_scope(conn):
    # The ticket is not rebuilt, but a legacy-policy decision made after the
    # first return must be reflected instead of replaying stale scope.
    add_delivered(conn, "SET-OLD", "S-OLD", "BODY-D", "STOP-OLD")
    _raise(conn)
    form = ReturnInput(reason="老件退回")
    first = register_return(conn, "SET-OLD", form, "admin")
    assert first["legacy_undetermined"] is True
    decide_legacy(conn, "ALERT-1", LegacyPolicyInput(policy="include"), "admin")
    again = register_return(conn, "SET-OLD", form, "admin")
    assert again["duplicate"] is False
    assert again["alert_ref"] == "ALERT-1" and again["legacy_undetermined"] is False
    assert len(conn.returns) == 1
