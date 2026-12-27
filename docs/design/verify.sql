-- 本番のマイグレーションと混同しないよう、一時テーブルだけで境界を検証する。
BEGIN;
CREATE TEMP TABLE issues (
    project_id int, issue_id int,
    PRIMARY KEY (project_id, issue_id)
);
CREATE TEMP TABLE recipe_versions (
    project_id int, issue_id int, revision int CHECK (revision > 0),
    PRIMARY KEY (project_id, issue_id, revision),
    FOREIGN KEY (project_id, issue_id) REFERENCES issues
);
CREATE TEMP TABLE batches (
    project_id int, issue_id int NOT NULL, revision int NOT NULL, batch_id int,
    actor_id int NOT NULL, request_id int NOT NULL, requested_count int NOT NULL CHECK (requested_count > 0),
    PRIMARY KEY (project_id, batch_id),
    UNIQUE (project_id, actor_id, request_id),
    UNIQUE (project_id, issue_id, revision, batch_id),
    FOREIGN KEY (project_id, issue_id, revision) REFERENCES recipe_versions
);
CREATE TEMP TABLE runs (
    project_id int, issue_id int NOT NULL, revision int NOT NULL, batch_id int NOT NULL,
    run_id int, ordinal int NOT NULL CHECK (ordinal > 0),
    environment_key text NOT NULL, build_id text NOT NULL, recorded boolean NOT NULL,
    outcome text NOT NULL CHECK (outcome IN ('succeeded','failed','cancelled','blocked')),
    verdict text NOT NULL CHECK (verdict IN ('reproduced','normal','unknown')),
    cleanup text NOT NULL CHECK (cleanup IN ('pending','done','failed')),
    PRIMARY KEY (project_id, run_id),
    UNIQUE (project_id, batch_id, ordinal),
    UNIQUE (project_id, issue_id, revision, run_id),
    FOREIGN KEY (project_id, issue_id, revision, batch_id) REFERENCES batches (project_id, issue_id, revision, batch_id),
    CHECK (outcome = 'succeeded' OR verdict = 'unknown')
);
CREATE TEMP TABLE steps (
    project_id int, run_id int, step_no int CHECK (step_no > 0),
    PRIMARY KEY (project_id, run_id, step_no),
    FOREIGN KEY (project_id, run_id) REFERENCES runs
);
CREATE TEMP TABLE evidence (
    project_id int, evidence_id int, run_id int NOT NULL, step_no int,
    PRIMARY KEY (project_id, evidence_id),
    FOREIGN KEY (project_id, run_id) REFERENCES runs,
    FOREIGN KEY (project_id, run_id, step_no) REFERENCES steps
);
CREATE TEMP TABLE comparisons (
    project_id int, comparison_id int, issue_id int NOT NULL, revision int NOT NULL,
    baseline_id int NOT NULL, candidate_id int NOT NULL,
    PRIMARY KEY (project_id, comparison_id),
    CHECK (baseline_id <> candidate_id),
    FOREIGN KEY (project_id, issue_id, revision, baseline_id) REFERENCES runs (project_id, issue_id, revision, run_id),
    FOREIGN KEY (project_id, issue_id, revision, candidate_id) REFERENCES runs (project_id, issue_id, revision, run_id)
);
CREATE TEMP TABLE decisions (
    project_id int, comparison_id int, decision_id int,
    reviewer_id int NOT NULL, decided_at timestamptz NOT NULL DEFAULT now(),
    verdict text NOT NULL CHECK (verdict IN ('approve','return')),
    reason text NOT NULL CHECK (btrim(reason) <> ''),
    PRIMARY KEY (project_id, decision_id),
    FOREIGN KEY (project_id, comparison_id) REFERENCES comparisons
);
CREATE TEMP VIEW rates AS
SELECT project_id, issue_id, revision, environment_key, build_id, recorded,
       count(*) FILTER (WHERE verdict = 'unknown') AS excluded,
       count(*) FILTER (WHERE verdict = 'reproduced')::numeric /
           NULLIF(count(*) FILTER (WHERE verdict IN ('reproduced','normal')), 0) AS rate
FROM runs
GROUP BY project_id, issue_id, revision, environment_key, build_id, recorded;

INSERT INTO issues VALUES (1,1), (1,2), (2,1);
INSERT INTO recipe_versions VALUES (1,1,1), (1,1,2), (1,2,1), (2,1,1);
INSERT INTO batches VALUES (1,1,1,1,1,1,10), (1,1,1,2,1,2,1), (1,1,2,3,1,3,1),
    (1,2,1,4,1,4,1), (2,1,1,1,1,1,1), (1,1,1,5,1,5,1);
INSERT INTO runs
SELECT 1,1,1,1,n,n,'local','A',true,
       CASE WHEN n=10 THEN 'cancelled' ELSE 'succeeded' END,
       CASE WHEN n<=2 THEN 'reproduced' WHEN n<=8 THEN 'normal' ELSE 'unknown' END,
       CASE WHEN n=1 THEN 'failed' ELSE 'done' END
FROM generate_series(1,10) AS n;
INSERT INTO runs VALUES
    (1,1,1,2,11,1,'local','B',true,'succeeded','normal','done'),
    (1,1,2,3,12,1,'local','A',true,'succeeded','normal','done'),
    (1,2,1,4,13,1,'local','A',true,'succeeded','normal','done'),
    (2,1,1,1,14,1,'local','A',true,'succeeded','normal','done'),
    (1,1,1,5,15,1,'local','A',false,'blocked','unknown','pending');
INSERT INTO steps VALUES (1,1,1);
INSERT INTO evidence VALUES (1,1,1,1), (1,2,1,NULL);
INSERT INTO comparisons VALUES (1,1,1,1,1,11);
INSERT INTO decisions (project_id,comparison_id,decision_id,reviewer_id,verdict,reason)
VALUES (1,1,1,2,'return','追加試行が必要');

DO $test$
BEGIN
    IF NOT EXISTS (SELECT FROM rates WHERE project_id=1 AND issue_id=1 AND revision=1
            AND build_id='A' AND recorded AND rate=0.25 AND excluded=2)
        OR NOT EXISTS (SELECT FROM rates WHERE NOT recorded AND rate IS NULL)
        OR (SELECT count(*) FROM rates) <> 6 THEN RAISE EXCEPTION 'incorrect grouping'; END IF;
    BEGIN
        INSERT INTO batches VALUES (1,1,1,6,1,1,1);
        RAISE EXCEPTION 'duplicate request';
    EXCEPTION WHEN unique_violation THEN NULL; END;
    BEGIN
        UPDATE runs SET ordinal=1 WHERE run_id=2;
        RAISE EXCEPTION 'duplicate trial';
    EXCEPTION WHEN unique_violation THEN NULL; END;
    BEGIN
        UPDATE runs SET verdict='normal' WHERE run_id=10;
        RAISE EXCEPTION 'cancelled counted as normal';
    EXCEPTION WHEN check_violation THEN NULL; END;
    BEGIN
        INSERT INTO evidence VALUES (2,3,1,NULL);
        RAISE EXCEPTION 'cross-project evidence';
    EXCEPTION WHEN foreign_key_violation THEN NULL; END;
    BEGIN
        INSERT INTO evidence VALUES (1,3,2,1);
        RAISE EXCEPTION 'wrong step';
    EXCEPTION WHEN foreign_key_violation THEN NULL; END;
    BEGIN
        UPDATE comparisons SET candidate_id=12;
        RAISE EXCEPTION 'different revision';
    EXCEPTION WHEN foreign_key_violation THEN NULL; END;
    BEGIN
        UPDATE comparisons SET candidate_id=13;
        RAISE EXCEPTION 'different issue';
    EXCEPTION WHEN foreign_key_violation THEN NULL; END;
    BEGIN
        UPDATE comparisons SET candidate_id=1;
        RAISE EXCEPTION 'self comparison';
    EXCEPTION WHEN check_violation THEN NULL; END;
    BEGIN
        DELETE FROM comparisons WHERE comparison_id=1;
        RAISE EXCEPTION 'lost decision';
    EXCEPTION WHEN foreign_key_violation THEN NULL; END;
END
$test$;
ROLLBACK;
