CREATE TABLE harmonic_fits(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_code text NOT NULL REFERENCES fitting_sessions(code), target_hz float NOT NULL,
    recommended_depth float NOT NULL CHECK(recommended_depth>=0), predicted_hz float NOT NULL CHECK(predicted_hz>0),
    training_digest text NOT NULL CHECK(length(training_digest)=64), metrics jsonb NOT NULL,
    last_probe integer NOT NULL CHECK(last_probe>0), UNIQUE(session_code,id));
