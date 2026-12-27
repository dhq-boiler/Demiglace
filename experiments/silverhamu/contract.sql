CREATE TABLE issues (
    project_id int, issue_id int,
    PRIMARY KEY (project_id, issue_id)
);
CREATE TABLE recipe_versions (
    project_id int, issue_id int, revision int CHECK (revision > 0),
    PRIMARY KEY (project_id, issue_id, revision),
    FOREIGN KEY (project_id, issue_id) REFERENCES issues (project_id, issue_id)
);
CREATE TABLE batches (
    project_id int, issue_id int NOT NULL, revision int NOT NULL, batch_id int,
    actor_id int NOT NULL, request_id int NOT NULL, requested_count int NOT NULL CHECK (requested_count > 0),
    PRIMARY KEY (project_id, batch_id),
    FOREIGN KEY (project_id, issue_id, revision) REFERENCES recipe_versions (project_id, issue_id, revision)
);
CREATE UNIQUE INDEX ux_batches_0 ON batches (project_id, actor_id, request_id);
CREATE UNIQUE INDEX ux_batches_1 ON batches (project_id, issue_id, revision, batch_id);
CREATE TABLE runs (
    project_id int, issue_id int NOT NULL, revision int NOT NULL, batch_id int NOT NULL,
    run_id int, ordinal int NOT NULL CHECK (ordinal > 0),
    environment_key text NOT NULL, build_id text NOT NULL, recorded boolean NOT NULL,
    outcome text NOT NULL CHECK (outcome IN ('succeeded','failed','cancelled','blocked')),
    verdict text NOT NULL CHECK (verdict IN ('reproduced','normal','unknown')),
    cleanup text NOT NULL CHECK (cleanup IN ('pending','done','failed')),
    PRIMARY KEY (project_id, run_id),
    FOREIGN KEY (project_id, issue_id, revision, batch_id) REFERENCES batches (project_id, issue_id, revision, batch_id),
    CHECK (outcome = 'succeeded' OR verdict = 'unknown')
);
CREATE UNIQUE INDEX ux_runs_0 ON runs (project_id, batch_id, ordinal);
CREATE UNIQUE INDEX ux_runs_1 ON runs (project_id, issue_id, revision, run_id);
CREATE TABLE steps (
    project_id int, run_id int, step_no int CHECK (step_no > 0),
    PRIMARY KEY (project_id, run_id, step_no),
    FOREIGN KEY (project_id, run_id) REFERENCES runs (project_id, run_id)
);
CREATE TABLE evidence (
    project_id int, evidence_id int, run_id int NOT NULL, step_no int,
    PRIMARY KEY (project_id, evidence_id),
    FOREIGN KEY (project_id, run_id) REFERENCES runs (project_id, run_id),
    FOREIGN KEY (project_id, run_id, step_no) REFERENCES steps (project_id, run_id, step_no)
);
CREATE TABLE comparisons (
    project_id int, comparison_id int, issue_id int NOT NULL, revision int NOT NULL,
    baseline_id int NOT NULL, candidate_id int NOT NULL,
    PRIMARY KEY (project_id, comparison_id),
    CHECK (baseline_id <> candidate_id),
    FOREIGN KEY (project_id, issue_id, revision, baseline_id) REFERENCES runs (project_id, issue_id, revision, run_id),
    FOREIGN KEY (project_id, issue_id, revision, candidate_id) REFERENCES runs (project_id, issue_id, revision, run_id)
);
CREATE TABLE decisions (
    project_id int, comparison_id int, decision_id int,
    reviewer_id int NOT NULL, decided_at INSTANT NOT NULL,
    verdict text NOT NULL CHECK (verdict IN ('approve','return')),
    reason text NOT NULL CHECK (reason <> ''),
    PRIMARY KEY (project_id, decision_id),
    FOREIGN KEY (project_id, comparison_id) REFERENCES comparisons (project_id, comparison_id)
);
INSERT INTO issues VALUES (1,1), (1,2), (2,1);
INSERT INTO recipe_versions VALUES (1,1,1), (1,1,2), (1,2,1), (2,1,1);
INSERT INTO batches VALUES (1,1,1,1,1,1,10), (1,1,1,2,1,2,1), (1,1,2,3,1,3,1),
    (1,2,1,4,1,4,1), (2,1,1,1,1,1,1), (1,1,1,5,1,5,1);
INSERT INTO runs VALUES
(1,1,1,1,1,1,'local','A',true,'succeeded','reproduced','failed'),
(1,1,1,1,2,2,'local','A',true,'succeeded','normal','done'),
(1,1,1,1,10,10,'local','A',true,'cancelled','unknown','done');
INSERT INTO runs VALUES
    (1,1,1,2,11,1,'local','B',true,'succeeded','normal','done'),
    (1,1,2,3,12,1,'local','A',true,'succeeded','normal','done'),
    (1,2,1,4,13,1,'local','A',true,'succeeded','normal','done'),
    (2,1,1,1,14,1,'local','A',true,'succeeded','normal','done'),
    (1,1,1,5,15,1,'local','A',false,'blocked','unknown','pending');
INSERT INTO steps VALUES (1,1,1);
INSERT INTO evidence VALUES (1,1,1,1), (1,2,1,NULL);
INSERT INTO comparisons VALUES (1,1,1,1,1,11);
INSERT INTO decisions (project_id,comparison_id,decision_id,reviewer_id,decided_at,verdict,reason)
VALUES (1,1,1,2,'2026-12-26T00:00:00Z','return','追加試行が必要');



