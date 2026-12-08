CREATE TABLE matched_sets(set_no text PRIMARY KEY, session_code text NOT NULL UNIQUE REFERENCES fitting_sessions(code),
    body_code text NOT NULL UNIQUE REFERENCES clay_bodies(code), stopper_code text NOT NULL UNIQUE REFERENCES tuning_stoppers(code),
    fit_id bigint NOT NULL, check_trials jsonb NOT NULL, checked_by text NOT NULL REFERENCES users(username),
    matched_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY(session_code,fit_id) REFERENCES harmonic_fits(session_code,id));
