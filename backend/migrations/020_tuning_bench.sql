CREATE TABLE fitting_sessions(code text PRIMARY KEY, body_code text NOT NULL REFERENCES clay_bodies(code),
    stopper_code text NOT NULL REFERENCES tuning_stoppers(code), opened_by text NOT NULL REFERENCES users(username));
CREATE TABLE bench_tones(session_code text REFERENCES fitting_sessions(code), try_no integer CHECK(try_no>0),
    kind text NOT NULL CHECK(kind IN ('probe','check')), depth_mm float NOT NULL CHECK(depth_mm>=0),
    f1 float NOT NULL CHECK(f1>0), f2 float NOT NULL CHECK(f2>f1), f3 float NOT NULL CHECK(f3>f2),
    clip_ref text NOT NULL UNIQUE, PRIMARY KEY(session_code,try_no));
