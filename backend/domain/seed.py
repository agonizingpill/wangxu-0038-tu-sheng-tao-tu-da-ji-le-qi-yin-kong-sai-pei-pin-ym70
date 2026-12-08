"""Populate the Gui clay workshop with two bodies and matching trial stoppers."""
def seed(conn):
    conn.execute("INSERT INTO clay_bodies VALUES ('GUI-BODY-A','桂陶二号碰哨',12.3,435,4),"
                 "('GUI-BODY-B','桂陶练习哨',12.3,445,5) ON CONFLICT DO NOTHING")
    conn.execute("INSERT INTO tuning_stoppers VALUES ('GUI-STOP-A',12.2,10,'软木复合'),"
                 "('GUI-STOP-B',16,9,'火陶内衬') ON CONFLICT DO NOTHING")
