"""Kiln batch recall: returns, affected deliveries, halts and fresh clearance.

A fired batch of clay stoppers is suspected of cracking.  Everything that shipped
with a stopper from that batch comes back into the workshop.  The recall never
touches the original matched-set receipt (``matched_sets``) or its three recorded
confirmation clips; a return is a separate ticket keyed by the set number, so a
retried registration overwrites the same ticket instead of opening a second one.

While an alert is live no new bench may open for that batch, every open bench on
it is halted, and a halted bench only resumes after three *new* confirmation
trials measured at the original body and original stopper depth.  Clips recorded
before the alert never count towards that clearance.
"""
from hashlib import sha256
import json

from pydantic import BaseModel, Field

from core.errors import DomainError
from domain.inventory import Ref, stopper

class BatchInput(BaseModel):
    batch_ref: Ref
    kiln: str = Field(min_length=2, max_length=80)
    fired_on: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    note: str | None = Field(default=None, max_length=300)


class AlertInput(BaseModel):
    alert_ref: Ref
    reason: str = Field(min_length=2, max_length=300)


class LegacyPolicyInput(BaseModel):
    policy: str = Field(pattern=r"^(include|exclude)$")
    note: str | None = Field(default=None, max_length=300)


class ReturnInput(BaseModel):
    reason: str = Field(min_length=2, max_length=300)
    condition: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=300)


def add_batch(conn, form):
    existing = conn.execute("SELECT * FROM stopper_batches WHERE batch_ref=%s", (form.batch_ref,)).fetchone()
    if existing is not None:
        return existing
    return conn.execute(
        "INSERT INTO stopper_batches(batch_ref,kiln,fired_on,note) VALUES (%s,%s,%s,%s) RETURNING *",
        (form.batch_ref, form.kiln, form.fired_on, form.note),
    ).fetchone()


def batch(conn, batch_ref):
    row = conn.execute("SELECT * FROM stopper_batches WHERE batch_ref=%s", (batch_ref,)).fetchone()
    if row is None:
        raise DomainError(404, "Stopper batch not found")
    return row


def alert(conn, alert_ref):
    row = conn.execute("SELECT * FROM batch_alerts WHERE alert_ref=%s", (alert_ref,)).fetchone()
    if row is None:
        raise DomainError(404, "Batch alert not found")
    return row


def live_alert(conn, batch_ref):
    return conn.execute(
        "SELECT * FROM batch_alerts WHERE batch_ref=%s AND cleared_at IS NULL "
        "ORDER BY raised_at DESC LIMIT 1", (batch_ref,)
    ).fetchone()


def live_alert_for_stopper(conn, stopper_code):
    return conn.execute(
        "SELECT a.* FROM batch_alerts a JOIN tuning_stoppers s ON s.batch_ref=a.batch_ref "
        "WHERE s.code=%s AND a.cleared_at IS NULL ORDER BY a.raised_at DESC LIMIT 1",
        (stopper_code,),
    ).fetchone()


def raise_alert(conn, batch_ref, form, actor):
    batch(conn, batch_ref)
    existing = conn.execute("SELECT * FROM batch_alerts WHERE alert_ref=%s", (form.alert_ref,)).fetchone()
    if existing is not None:
        if existing["cleared_at"] is not None:
            raise DomainError(409, "Alert was already cleared; raise a new alert reference")
        # A retried raise returns the original alert instead of opening a second one.
        return existing
    if live_alert(conn, batch_ref) is not None:
        raise DomainError(409, "This batch already has a live alert")
    return conn.execute(
        "INSERT INTO batch_alerts(alert_ref,batch_ref,reason,raised_by) "
        "VALUES (%s,%s,%s,%s) RETURNING *",
        (form.alert_ref, batch_ref, form.reason, actor),
    ).fetchone()


def decide_legacy(conn, alert_ref, form, actor):
    found = alert(conn, alert_ref)
    if found["cleared_at"] is not None:
        raise DomainError(409, "A cleared alert no longer governs legacy stock")
    return conn.execute(
        "UPDATE batch_alerts SET legacy_policy=%s, legacy_decided_at=now(), legacy_decided_by=%s "
        "WHERE alert_ref=%s RETURNING *",
        (form.policy, actor, alert_ref),
    ).fetchone()


def clear_alert(conn, alert_ref, actor):
    found = alert(conn, alert_ref)
    if found["cleared_at"] is not None:
        return found
    return conn.execute(
        "UPDATE batch_alerts SET cleared_at=now(), cleared_by=%s WHERE alert_ref=%s RETURNING *",
        (actor, alert_ref),
    ).fetchone()


def _batch_delivered(conn, batch_ref):
    return conn.execute(
        "SELECT m.set_no, m.session_code, m.body_code, m.stopper_code, m.fit_id, "
        "       m.check_trials, m.checked_by, m.matched_at "
        "  FROM matched_sets m JOIN tuning_stoppers s ON s.code = m.stopper_code "
        " WHERE s.batch_ref = %s ORDER BY m.set_no", (batch_ref,)
    ).fetchall()


def legacy_live_alert(conn):
    """Live alert whose workshop decision counts legacy stock as the same batch."""
    return conn.execute(
        "SELECT * FROM batch_alerts WHERE cleared_at IS NULL AND legacy_policy='include' "
        "ORDER BY raised_at DESC LIMIT 1"
    ).fetchone()


def legacy_undetermined_alert(conn):
    return conn.execute(
        "SELECT * FROM batch_alerts WHERE cleared_at IS NULL AND legacy_policy IS NULL "
        "ORDER BY raised_at DESC LIMIT 1"
    ).fetchone()


def applicable_alert(conn, stopper_row):
    """The live alert that governs this stopper, if any.

    A stopper recorded with a batch is governed by that batch's alert.  An older
    stopper without a batch record is governed only once the workshop decides to
    include legacy stock; until it decides, the stopper stays out of the recall.
    """
    if stopper_row["batch_ref"]:
        return live_alert(conn, stopper_row["batch_ref"])
    return legacy_live_alert(conn)


def _legacy_delivered(conn):
    """Delivered sets whose stopper predates batch records (no ``batch_ref``)."""
    return conn.execute(
        "SELECT m.set_no, m.session_code, m.body_code, m.stopper_code, m.fit_id, "
        "       m.check_trials, m.checked_by, m.matched_at "
        "  FROM matched_sets m JOIN tuning_stoppers s ON s.code = m.stopper_code "
        " WHERE s.batch_ref IS NULL ORDER BY m.set_no"
    ).fetchall()


def affected_sets(conn, alert_ref):
    """All delivered sets that shipped with stoppers from the alerted batch.

    Sets whose three original confirmation clips passed are listed exactly like
    any other delivery.  Older stoppers without a batch record are reported
    separately until the workshop decides whether they count as the same batch.
    """
    found = alert(conn, alert_ref)
    delivered = _batch_delivered(conn, found["batch_ref"])
    legacy = _legacy_delivered(conn)
    if found["legacy_policy"] == "include":
        included, undetermined, affected = legacy, [], delivered + legacy
    elif found["legacy_policy"] == "exclude":
        included, undetermined, affected = [], [], delivered
    else:
        included, undetermined, affected = [], legacy, delivered
    return {"alert_ref": alert_ref, "batch_ref": found["batch_ref"],
            "delivered": delivered, "delivered_count": len(delivered),
            "legacy_policy": found["legacy_policy"],
            "legacy_included": included, "legacy_undetermined": undetermined,
            "affected": affected, "affected_count": len(affected)}


def _open_sessions(conn, batch_ref=None, legacy=False):
    clause = "s.batch_ref IS NULL" if legacy else "s.batch_ref = %s"
    params = () if legacy else (batch_ref,)
    return conn.execute(
        "SELECT fs.code, fs.body_code, fs.stopper_code, fs.opened_by, fs.hold_cleared_at "
        "  FROM fitting_sessions fs JOIN tuning_stoppers s ON s.code = fs.stopper_code "
        " WHERE " + clause + " "
        "   AND NOT EXISTS (SELECT 1 FROM matched_sets m WHERE m.session_code = fs.code) "
        " ORDER BY fs.code", params
    ).fetchall()


def halted_sessions(conn, alert_ref):
    """Open benches stopped by this alert, split like the affected-set list."""
    found = alert(conn, alert_ref)
    halted = [dict(row) for row in _open_sessions(conn, found["batch_ref"])]
    legacy = [dict(row) for row in _open_sessions(conn, legacy=True)]
    for row in halted:
        row["legacy"] = False
    if found["legacy_policy"] == "include":
        for row in legacy:
            row["legacy"] = True
        halted.extend(legacy)
        undetermined = []
    elif found["legacy_policy"] is None:
        undetermined = legacy
    else:
        undetermined = []
    return {"alert_ref": alert_ref, "halted": halted, "legacy_undetermined": undetermined}


def alert_detail(conn, alert_ref):
    found = alert(conn, alert_ref)
    return {"alert": found, "sets": affected_sets(conn, alert_ref),
            "sessions": halted_sessions(conn, alert_ref),
            "returns": returns_for_alert(conn, alert_ref)}


# ---------------------------------------------------------------------------
# Returns
# ---------------------------------------------------------------------------
def _digest(form):
    return sha256(json.dumps(form.model_dump(), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _return_scope(conn, set_no):
    row = conn.execute(
        "SELECT m.set_no, m.body_code, m.stopper_code, s.batch_ref "
        "  FROM matched_sets m JOIN tuning_stoppers s ON s.code = m.stopper_code "
        " WHERE m.set_no = %s", (set_no,)
    ).fetchone()
    if row is None:
        raise DomainError(404, "Physical instrument pair not found")
    live = applicable_alert(conn, row)
    undetermined = live is None and not row["batch_ref"] and legacy_undetermined_alert(conn) is not None
    return {**row, "alert_ref": live["alert_ref"] if live else None,
            "legacy_undetermined": undetermined}


def register_return(conn, set_no, form, actor):
    """Register (or overwrite) the return ticket for one delivered set.

    Keyed by ``set_no`` so a retried registration updates the same ticket.  The
    previous content is replaced in place and is not recoverable; the original
    matched-set receipt and its three confirmation clips remain queryable.
    """
    scope = _return_scope(conn, set_no)
    digest = _digest(form)
    existing = conn.execute("SELECT * FROM set_returns WHERE set_no=%s", (set_no,)).fetchone()
    if existing is None:
        row = conn.execute(
            "INSERT INTO set_returns(set_no,alert_ref,batch_ref,legacy_undetermined,reason,"
            "condition,note,content_digest,returned_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
            (set_no, scope["alert_ref"], scope["batch_ref"], scope["legacy_undetermined"],
             form.reason, form.condition, form.note, digest, actor),
        ).fetchone()
        return {**row, "duplicate": False}
    # An identical retry replays the existing ticket instead of rebuilding it.
    # Scope fields are refreshed so a later legacy-policy decision is reflected.
    same_content = existing["content_digest"] == digest
    same_scope = (existing["alert_ref"] == scope["alert_ref"]
                  and existing["batch_ref"] == scope["batch_ref"]
                  and existing["legacy_undetermined"] == scope["legacy_undetermined"])
    if same_content and same_scope:
        return {**existing, "duplicate": True}
    row = conn.execute(
        "UPDATE set_returns SET alert_ref=%s, batch_ref=%s, legacy_undetermined=%s, reason=%s, "
        "condition=%s, note=%s, content_digest=%s, updated_at=now() "
        "WHERE set_no=%s RETURNING *",
        (scope["alert_ref"], scope["batch_ref"], scope["legacy_undetermined"], form.reason,
         form.condition, form.note, digest, set_no),
    ).fetchone()
    return {**row, "duplicate": False}


def return_ticket(conn, set_no):
    """The return ticket plus where the batch actually went (by set number)."""
    row = conn.execute(
        "SELECT r.*, m.body_code, m.stopper_code, m.session_code, m.fit_id, m.check_trials, "
        "       m.checked_by, m.matched_at, s.batch_ref AS stopper_batch_ref "
        "  FROM set_returns r "
        "  JOIN matched_sets m ON m.set_no = r.set_no "
        "  JOIN tuning_stoppers s ON s.code = m.stopper_code "
        " WHERE r.set_no = %s", (set_no,)
    ).fetchone()
    if row is None:
        raise DomainError(404, "Return ticket not found")
    return row


def batch_destinations(conn, batch_ref):
    """Delivered sets that shipped with stoppers recorded under this batch."""
    return _batch_delivered(conn, batch_ref)


def returns_for_alert(conn, alert_ref):
    return conn.execute(
        "SELECT * FROM set_returns WHERE alert_ref=%s ORDER BY set_no", (alert_ref,)
    ).fetchall()


def returns_for_batch(conn, batch_ref):
    return conn.execute(
        "SELECT * FROM set_returns WHERE batch_ref=%s ORDER BY set_no", (batch_ref,)
    ).fetchall()


# ---------------------------------------------------------------------------
# Halting and clearance
# ---------------------------------------------------------------------------
def _halt(conn, session_row):
    """Return the live alert that currently halts this bench, if any."""
    plug = stopper(conn, session_row["stopper_code"])
    live = applicable_alert(conn, plug)
    if live is None:
        return None
    cleared = session_row["hold_cleared_at"]
    if cleared is not None and cleared >= live["raised_at"]:
        return None
    return live


def assert_open_allowed(conn, stopper_code):
    live = applicable_alert(conn, stopper(conn, stopper_code))
    if live is not None:
        raise DomainError(409, "A live batch alert halts new benches for this stopper")


def assert_tone_allowed(conn, session_row, kind, depth_mm):
    live = _halt(conn, session_row)
    if live is None:
        return
    # Only fresh confirmation trials at the original stopper depth may be
    # recorded; sweeping more probes while halted would let the old curve
    # creep back in, and a trial at another depth is not part of the clearance.
    if kind != "check":
        raise DomainError(409, "The bench is halted by a live batch alert; only new confirmation trials may be recorded")
    original = _original_depth(conn, session_row["code"], live["raised_at"])
    if original is not None and abs(depth_mm - original) > .20:
        raise DomainError(409, "A halted bench only accepts confirmation trials at the original stopper depth")


def assert_fit_allowed(conn, session_row):
    if _halt(conn, session_row) is not None:
        raise DomainError(409, "The bench is halted by a live batch alert; clearance is required before fitting")


def assert_handoff_allowed(conn, session_row):
    if _halt(conn, session_row) is not None:
        raise DomainError(409, "The bench is halted by a live batch alert; clearance is required before delivery")


def _original_depth(conn, session_code, raised_at):
    """The stopper depth that was set before the alert.

    A pre-alert confirmation clip records the depth the stopper was actually
    left at; failing that, the latest fitted recommendation is the setting.
    The sweep probes themselves only span depths and are not a setting.
    """
    row = conn.execute(
        "SELECT depth_mm FROM bench_tones WHERE session_code=%s AND kind='check' "
        "AND recorded_at < %s ORDER BY try_no DESC LIMIT 1", (session_code, raised_at)
    ).fetchone()
    if row is not None:
        return float(row["depth_mm"])
    fit = conn.execute(
        "SELECT recommended_depth FROM harmonic_fits WHERE session_code=%s "
        "ORDER BY id DESC LIMIT 1", (session_code,)
    ).fetchone()
    return float(fit["recommended_depth"]) if fit is not None else None


def _post_alert_checks(conn, session_code, raised_at):
    return conn.execute(
        "SELECT * FROM bench_tones WHERE session_code=%s AND recorded_at > %s ORDER BY try_no",
        (session_code, raised_at),
    ).fetchall()


def _fundamental(row):
    from statistics import median

    peaks = (row["f1"], row["f2"] / 2, row["f3"] / 3)
    return median(peaks), max(peaks) - min(peaks)


def clear_hold(conn, session_code, actor):
    """Lift one bench's halt after three fresh post-alert confirmation trials."""
    from domain.sessions import session

    found = session(conn, session_code)
    if conn.execute("SELECT 1 FROM matched_sets WHERE session_code=%s", (session_code,)).fetchone():
        raise DomainError(409, "A delivered set cannot clear its bench hold")
    live = _halt(conn, found)
    if live is None:
        raise DomainError(409, "No live batch alert halts this bench")

    original = _original_depth(conn, session_code, live["raised_at"])
    if original is None:
        raise DomainError(409, "The original stopper depth cannot be established from pre-alert trials")
    frame = conn.execute("SELECT * FROM clay_bodies WHERE code=%s", (found["body_code"],)).fetchone()

    rows = _post_alert_checks(conn, session_code, live["raised_at"])[-3:]
    if len(rows) != 3 or any(row["kind"] != "check" for row in rows):
        raise DomainError(409, "Three consecutive confirmation trials after the alert are required")
    fundamentals = []
    for row in rows:
        if abs(row["depth_mm"] - original) > .20:
            raise DomainError(409, "Confirmation depth differs from the original stopper depth")
        hz, spread = _fundamental(row)
        if abs(hz - frame["target_hz"]) > frame["tolerance_hz"] or spread > 6:
            raise DomainError(409, "Actual tune or harmonic consistency exceeds the instrument tolerance")
        fundamentals.append(hz)
    if max(fundamentals) - min(fundamentals) > 4:
        raise DomainError(409, "Three tuning clips are not repeatable")

    return conn.execute(
        "UPDATE fitting_sessions SET hold_cleared_at=now(), hold_cleared_by=%s "
        "WHERE code=%s RETURNING *", (actor, session_code)
    ).fetchone()


def session_status(conn, session_code):
    """Report a halted bench, its live alert and the clips required to clear."""
    from domain.sessions import session

    found = session(conn, session_code)
    live = _halt(conn, found)
    if live is None:
        return {"session_code": session_code, "halted": False}
    original = _original_depth(conn, session_code, live["raised_at"])
    rows = _post_alert_checks(conn, session_code, live["raised_at"])
    rows = rows[-3:]
    return {"session_code": session_code, "halted": True, "alert_ref": live["alert_ref"],
            "batch_ref": live["batch_ref"], "original_depth_mm": original,
            "post_alert_trials": [{"try_no": row["try_no"], "kind": row["kind"],
                                   "depth_mm": row["depth_mm"]} for row in rows],
            "clearance_ready": original is not None and len(rows) == 3
            and all(row["kind"] == "check" and abs(row["depth_mm"] - original) <= .20 for row in rows)}
