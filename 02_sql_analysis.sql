-- STEP 2 - Turn the raw event log into answers using SQL.
-- Three questions: (A) how long does each step take? (B) which cases had rework?
-- (C) how often does rework happen in each channel / loan size?

-- ---------------------------------------------------------------------------
-- A. STEP DURATIONS with LEAD().
--    LEAD looks at the NEXT row of the same case (ordered by time), so
--    "next timestamp - this timestamp" = how long the case spent at this step.
-- ---------------------------------------------------------------------------
DROP TABLE IF EXISTS event_steps;
CREATE TABLE event_steps AS
SELECT e.case_id, c.channel, c.loan_size,
       e.activity,
       LEAD(e.activity) OVER w AS next_activity,
       ROUND((julianday(LEAD(e.ts) OVER w) - julianday(e.ts)) * 24, 2) AS hours_in_step
FROM events e JOIN cases c USING (case_id)
WINDOW w AS (PARTITION BY e.case_id ORDER BY e.ts, e.event_id);

DROP TABLE IF EXISTS stage_durations;
CREATE TABLE stage_durations AS
SELECT activity, next_activity, COUNT(*) AS times_seen,
       ROUND(AVG(hours_in_step), 1) AS avg_hours,
       ROUND(MAX(hours_in_step), 1) AS max_hours
FROM event_steps
WHERE next_activity IS NOT NULL
GROUP BY activity, next_activity
ORDER BY times_seen DESC;

-- ---------------------------------------------------------------------------
-- B. ONE ROW PER CASE: collapse each case's many events into a summary.
--    rework_count = how many times "Request Additional Info" appears.
--    outcome      = how the case ended (or 'Open' if still in progress).
--    end_ts       = time of the decision (approved / rejected / withdrawn),
--                   or the data-export date if the case is still open.
-- ---------------------------------------------------------------------------
DROP TABLE IF EXISTS case_summary;
CREATE TABLE case_summary AS
SELECT c.case_id, c.channel, c.loan_amount, c.loan_size, c.submit_ts,
       COUNT(*) FILTER (WHERE e.activity = 'Request Additional Info')            AS rework_count,
       CASE WHEN COUNT(*) FILTER (WHERE e.activity = 'Request Additional Info') > 0
            THEN 1 ELSE 0 END                                                    AS has_rework,
       CASE WHEN COUNT(*) FILTER (WHERE e.activity = 'Loan Approved')      > 0 THEN 'Approved'
            WHEN COUNT(*) FILTER (WHERE e.activity = 'Loan Rejected')      > 0 THEN 'Rejected'
            WHEN COUNT(*) FILTER (WHERE e.activity = 'Application Withdrawn') > 0 THEN 'Withdrawn'
            ELSE 'Open' END                                                      AS outcome,
       COALESCE(MAX(e.ts) FILTER (WHERE e.activity IN
                ('Loan Approved','Loan Rejected','Application Withdrawn')),
                '2025-12-31 23:59:00')                                           AS end_ts
FROM cases c JOIN events e USING (case_id)
GROUP BY c.case_id;

ALTER TABLE case_summary ADD COLUMN cycle_days REAL;
UPDATE case_summary
SET cycle_days = ROUND(julianday(end_ts) - julianday(submit_ts), 3);

-- ---------------------------------------------------------------------------
-- C. REWORK BY SEGMENT, ranked with RANK() (1 = worst segment).
-- ---------------------------------------------------------------------------
DROP TABLE IF EXISTS rework_by_segment;
CREATE TABLE rework_by_segment AS
SELECT channel, loan_size,
       COUNT(*)                                             AS cases,
       SUM(has_rework)                                      AS rework_cases,
       ROUND(1.0 * SUM(has_rework) / COUNT(*), 3)           AS rework_rate,
       ROUND(AVG(cycle_days), 1)                            AS avg_cycle_days,
       ROUND(1.0 * SUM(outcome = 'Approved') /
             NULLIF(SUM(outcome IN ('Approved','Rejected','Withdrawn')), 0), 3) AS approval_rate,
       RANK() OVER (ORDER BY 1.0 * SUM(has_rework) / COUNT(*) DESC) AS rework_rank
FROM case_summary
GROUP BY channel, loan_size;
