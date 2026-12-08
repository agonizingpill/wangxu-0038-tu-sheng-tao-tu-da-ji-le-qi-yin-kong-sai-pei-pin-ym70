CREATE TABLE clay_bodies(code text PRIMARY KEY, label text NOT NULL, bore_mm float NOT NULL CHECK(bore_mm BETWEEN 4 AND 40),
    target_hz float NOT NULL CHECK(target_hz BETWEEN 70 AND 1300), tolerance_hz float NOT NULL CHECK(tolerance_hz BETWEEN 1 AND 30));
CREATE TABLE tuning_stoppers(code text PRIMARY KEY, diameter_mm float NOT NULL CHECK(diameter_mm BETWEEN 4 AND 40),
    stroke_mm float NOT NULL CHECK(stroke_mm BETWEEN 1 AND 30), compound text NOT NULL);
