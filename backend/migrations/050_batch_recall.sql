-- Kiln batch recall: a fired batch of clay stoppers is suspected of cracking.
-- Existing physical sets that shipped with stoppers from that batch come back
-- into the workshop, while the original matched-set receipt stays untouched.
-- Stoppers from before batch bookkeeping have no batch_ref: whether they count
-- as the same batch is a workshop decision, recorded on the alert itself.

CREATE TABLE stopper_batches(
    batch_ref text PRIMARY KEY,
    kiln text NOT NULL,
    fired_on date NOT NULL,
    note text
);

ALTER TABLE tuning_stoppers ADD COLUMN batch_ref text REFERENCES stopper_batches(batch_ref);
CREATE INDEX tuning_stoppers_batch ON tuning_stoppers(batch_ref);

-- bench_tones are append-only; recorded_at lets an alert tell old confirmation
-- clips (which never count) from clips measured after the alert was raised.
ALTER TABLE bench_tones ADD COLUMN recorded_at timestamptz NOT NULL DEFAULT now();

CREATE TABLE batch_alerts(
    alert_ref text PRIMARY KEY,
    batch_ref text NOT NULL REFERENCES stopper_batches(batch_ref),
    reason text NOT NULL,
    raised_at timestamptz NOT NULL DEFAULT now(),
    raised_by text NOT NULL REFERENCES users(username),
    -- include / exclude applies to stock stoppers that predate batch records.
    -- NULL means the workshop has not decided yet; such sets are reported as
    -- undetermined instead of silently entering or leaving the recall.
    legacy_policy text CHECK (legacy_policy IN ('include', 'exclude')),
    legacy_decided_at timestamptz,
    legacy_decided_by text REFERENCES users(username),
    cleared_at timestamptz,
    cleared_by text REFERENCES users(username)
);
-- At most one live alert per batch.
CREATE UNIQUE INDEX batch_alerts_active ON batch_alerts(batch_ref) WHERE cleared_at IS NULL;

-- A cleared hold lets a halted bench resume after fresh confirmation clips.
-- hold_cleared_at is set only after three post-alert confirmation trials at the
-- original body and the original stopper depth. A later alert needs a new
-- clearance because its raised_at is newer than this timestamp.
ALTER TABLE fitting_sessions ADD COLUMN hold_cleared_at timestamptz;
ALTER TABLE fitting_sessions ADD COLUMN hold_cleared_by text REFERENCES users(username);

-- Returns are keyed by the delivered set: a retried registration reuses the
-- row instead of creating a second ticket. Corrected content overwrites the
-- mutable fields in place, and the previous values are not recoverable.
CREATE TABLE set_returns(
    set_no text PRIMARY KEY REFERENCES matched_sets(set_no),
    alert_ref text REFERENCES batch_alerts(alert_ref),
    batch_ref text REFERENCES stopper_batches(batch_ref),
    legacy_undetermined boolean NOT NULL DEFAULT false,
    reason text NOT NULL,
    condition text,
    note text,
    content_digest text NOT NULL CHECK (length(content_digest) = 64),
    returned_at timestamptz NOT NULL DEFAULT now(),
    returned_by text NOT NULL REFERENCES users(username),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX set_returns_alert ON set_returns(alert_ref);
CREATE INDEX set_returns_batch ON set_returns(batch_ref);
