"""Independent black-box API acceptance test for G01 A16 requirements legislation."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import time
import uuid


def exercise_legislation(call, key, owner):
    def uid():
        return str(uuid.uuid4())

    def status_of(token, path, method="GET", body=None):
        try:
            call(token, path, method, body, expect=200)
            return 200
        except AssertionError as exc:
            if exc.args and isinstance(exc.args[0], tuple) and len(exc.args[0]) >= 3:
                return exc.args[0][2]
            raise

    def expect_one_of(allowed, token, path, method="GET", body=None):
        first = allowed[0]
        try:
            return call(token, path, method, body, expect=first)
        except AssertionError as exc:
            if exc.args and isinstance(exc.args[0], tuple) and len(exc.args[0]) >= 3:
                actual = exc.args[0][2]
                assert actual in allowed, (method, path, actual, allowed)
                return None
            raise

    def issue_ids(items):
        return [x["id"] if isinstance(x, dict) else x for x in items]

    def members_doc(proj):
        return call(owner, f"{proj}/members")

    def member_id(proj, username):
        members = members_doc(proj)["members"]
        return next(k for k, v in members.items() if v["name"] == username)

    def set_member(proj, username, roles, token=None, accept=False, until=None, expect=204):
        rev = members_doc(proj)["revision"]
        call(owner, f"{proj}/members/{username}", "PUT",
             dict(roles=roles, sensitive=[], revision=rev, until=until), expect)
        if expect == 204 and accept:
            call(token, f"{proj}/accept?revision={rev + 1}", "POST", expect=204)

    def remove_member(proj, username, expect=204):
        rev = members_doc(proj)["revision"]
        call(owner, f"{proj}/members/{username}?revision={rev}", "DELETE", expect=expect)

    # New projects start with the existing 6 roles only (no 'legislate' yet).
    project = "/" + call(owner, "", "POST", dict(name="立法統治"))["id"]
    other_project = "/" + call(owner, "", "POST", dict(name="外部立法"))["id"]

    initial_members = members_doc(project)["members"]
    assert len(initial_members) == 1
    owner_id, owner_info = next(iter(initial_members.items()))
    owner_name = owner_info["name"]
    base_six_roles = {"read", "write", "run", "approve", "environment", "manage"}
    assert set(owner_info["roles"]) == base_six_roles
    assert "legislate" not in owner_info["roles"]

    tag = uuid.uuid4().hex[:6]
    n_v1 = f"a16_v1_{tag}"
    n_v2 = f"a16_v2_{tag}"
    n_v3 = f"a16_v3_{tag}"
    n_temp = f"a16_temp_{tag}"
    n_drop = f"a16_drop_{tag}"
    n_gone = f"a16_gone_{tag}"
    n_solo = f"a16_solo_{tag}"
    n_unacc = f"a16_unacc_{tag}"
    n_dis = f"a16_dis_{tag}"
    n_admin = f"a16_admin_{tag}"
    n_reader = f"a16_reader_{tag}"
    n_audit = f"a16_audit_{tag}"
    n_out = f"a16_out_{tag}"

    v1 = key(n_v1)
    v2 = key(n_v2)
    v3 = key(n_v3)
    temp_voter = key(n_temp)
    drop_voter = key(n_drop)
    gone_voter = key(n_gone)
    solo_voter = key(n_solo)
    unaccepted = key(n_unacc)
    disabled_voter = key(n_dis)
    admin_only = key(n_admin)
    reader = key(n_reader)
    auditor = key(n_audit)
    outsider = key(n_out)

    # Concurrent audit + legislate role assignment must be rejected (403/400).
    expect_one_of(
        (403, 400), owner, f"{project}/members/{n_audit}", "PUT",
        dict(roles=["audit", "legislate"], sensitive=[], revision=members_doc(project)["revision"]),
    )
    expect_one_of(
        (403, 400), owner, f"{project}/members/{owner_name}", "PUT",
        dict(roles=list(owner_info["roles"]) + ["legislate", "audit"],
             sensitive=[], revision=members_doc(project)["revision"]),
    )

    for uname, tok, roles in [
        (n_v1, v1, ["legislate"]),
        (n_v2, v2, ["legislate"]),
        (n_v3, v3, ["legislate"]),
        (n_temp, temp_voter, ["legislate"]),
        (n_drop, drop_voter, ["legislate"]),
        (n_gone, gone_voter, ["legislate"]),
        (n_solo, solo_voter, ["legislate"]),
        (n_admin, admin_only, ["read", "write", "run", "approve", "environment", "manage"]),
        (n_reader, reader, ["read"]),
        (n_audit, auditor, ["audit"]),
    ]:
        set_member(project, uname, roles, token=tok, accept=True)

    # Dual-hatting audit on already-accepted auditor or legislator must also be rejected.
    expect_one_of(
        (403, 400), owner, f"{project}/members/{n_audit}", "PUT",
        dict(roles=["audit", "legislate"], sensitive=[], revision=members_doc(project)["revision"]),
    )
    expect_one_of(
        (403, 400), owner, f"{project}/members/{n_v1}", "PUT",
        dict(roles=["legislate", "audit"], sensitive=[], revision=members_doc(project)["revision"]),
    )

    # Unaccepted legislator invitation is neither allowed to access nor listed in active voters.
    set_member(project, n_unacc, ["legislate"], accept=False)
    req_root = f"{project}/requirements"
    other_req_root = f"{other_project}/requirements"
    call(unaccepted, req_root, expect=404)

    # Before adding 'legislate' to owner, owner is not an eligible voter.
    before_owner_leg = call(v1, req_root)
    assert owner_id not in {x["id"] for x in before_owner_leg["voters"]}
    assert n_unacc not in {x["name"] for x in before_owner_leg["voters"]}
    remove_member(project, n_unacc)

    # Add 'legislate' to owner's existing roles (including manage) on both projects.
    set_member(project, owner_name, list(owner_info["roles"]) + ["legislate"])
    other_owner_info = next(iter(members_doc(other_project)["members"].values()))
    set_member(other_project, owner_name, list(other_owner_info["roles"]) + ["legislate"])
    set_member(other_project, n_out, ["legislate"], token=outsider, accept=True)

    v1_id = member_id(project, n_v1)
    v2_id = member_id(project, n_v2)
    v3_id = member_id(project, n_v3)
    temp_id = member_id(project, n_temp)
    drop_id = member_id(project, n_drop)
    gone_id = member_id(project, n_gone)
    solo_id = member_id(project, n_solo)
    admin_id = member_id(project, n_admin)
    reader_id = member_id(project, n_reader)
    auditor_id = member_id(project, n_audit)
    outsider_id = member_id(other_project, n_out)

    # Dedicated 'legislate' cannot perform issue write, member manage, or audit journal reads.
    call(v1, f"{project}/members", expect=403)
    call(v1, f"{project}/journal", expect=403)
    call(v1, f"{project}/issues", "POST", dict(fields=dict(title="議員による課題作成不可")), 403)

    # Disabled account token is rejected with 401.
    key(n_dis, "disable")
    call(disabled_voter, req_root, expect=401)

    listing0 = call(owner, req_root)
    assert listing0 == call(v1, req_root)
    assert listing0["items"] == []
    voter_map = {v["id"]: v["name"] for v in listing0["voters"]}
    expected_active = {
        owner_id: owner_name,
        v1_id: n_v1,
        v2_id: n_v2,
        v3_id: n_v3,
        temp_id: n_temp,
        drop_id: n_drop,
        gone_id: n_gone,
        solo_id: n_solo,
    }
    assert voter_map == expected_active, (voter_map, expected_active)
    for excluded_id in (admin_id, reader_id, auditor_id, outsider_id):
        assert excluded_id not in voter_map, (excluded_id, voter_map)

    secret_issue_text = "confidential-issue-" + uid()
    issue1 = call(owner, f"{project}/issues", "POST",
                  dict(fields=dict(title="要件対象課題1", body=secret_issue_text)))["id"]
    issue2 = call(owner, f"{project}/issues", "POST",
                  dict(fields=dict(title="要件対象課題2")))["id"]
    foreign_issue = call(owner, f"{other_project}/issues", "POST",
                         dict(fields=dict(title="外部課題")))["id"]

    secret_req_body = "confidential-requirement-body-" + uid()
    secret_vote_reason = "confidential-vote-reason-" + uid()

    def payload(
        title="基本要件",
        body=None,
        acceptance="全受入基準を満たすこと",
        reason="新規立法提案",
        issues=None,
        voters=None,
        quorum=2,
        required_yes=2,
        vetoes=None,
        conflict=False,
        revision=0,
    ):
        return dict(
            title=title,
            body=secret_req_body if body is None else body,
            acceptance=acceptance,
            reason=reason,
            issues=[issue1] if issues is None else issues,
            voters=[v1_id, v2_id] if voters is None else voters,
            quorum=quorum,
            requiredYes=required_yes,
            vetoes=[] if vetoes is None else vetoes,
            conflict=conflict,
            revision=revision,
        )

    def assert_req_shape(doc, expected_rev, expected_status, yes=0, no=0, hold=0, objections=0,
                         issues=None, ballot_counts=None):
        assert isinstance(doc["id"], str) and doc["id"]
        assert doc["revision"] == expected_rev, doc
        assert doc["status"] == expected_status, doc
        assert doc["yes"] == yes and doc["no"] == no, doc
        assert doc["hold"] == hold and doc["objections"] == objections, doc
        assert isinstance(doc["ballots"], list), doc
        expected_ballots = (yes + no + hold + objections,) if ballot_counts is None else ballot_counts
        assert len(doc["ballots"]) in expected_ballots, (len(doc["ballots"]), expected_ballots, doc)
        if issues is not None:
            assert issue_ids(doc["issues"]) == issues, doc

    def vote(token, req_id, revision, choice, reason="投票理由", expect=200, root=req_root):
        return call(
            token,
            f"{root}/{req_id}/votes",
            "POST",
            dict(revision=revision, choice=choice, reason=reason),
            expect,
        )

    # Authentication (401), role/audit separation (403), cross-project (404), validation (400).
    call(None, req_root, expect=401)
    call(owner + "x", req_root, expect=401)
    call(None, req_root, "POST", payload(), 401)

    call(auditor, req_root, expect=403)
    call(auditor, req_root, "POST", payload(), 403)
    call(reader, req_root, "POST", payload(), 403)

    call(outsider, req_root, expect=404)
    call(outsider, req_root, "POST", payload(), 404)
    call(owner, f"{req_root}/{uid()}", expect=404)
    call(owner, f"{req_root}/{uid()}", "PUT", payload(revision=1), 404)
    vote(v1, uid(), 1, "yes", expect=404)

    # Cross-project issue or voter -> 404.
    call(owner, req_root, "POST", payload(issues=[foreign_issue]), 404)
    call(owner, req_root, "POST", payload(issues=[uid()]), 404)
    expect_one_of((404, 403, 422), owner, req_root, "POST", payload(voters=[v1_id, outsider_id]))

    # Ineligible project members (auditor / admin-only / reader) in voters -> 403 (or 400).
    expect_one_of((403, 400), owner, req_root, "POST", payload(voters=[v1_id, auditor_id]))
    expect_one_of((403, 400), owner, req_root, "POST", payload(voters=[v1_id, admin_id]))
    expect_one_of((403, 400), owner, req_root, "POST", payload(voters=[v1_id, reader_id]))

    # Minimum 2 legislators & no duplicates -> 400.
    call(owner, req_root, "POST", payload(voters=[]), 400)
    call(owner, req_root, "POST", payload(voters=[v1_id]), 400)
    call(owner, req_root, "POST", payload(voters=[v1_id, v1_id]), 400)
    call(owner, req_root, "POST", payload(voters=[v1_id, v2_id, v1_id]), 400)
    call(owner, req_root, "POST", payload(voters=[v1_id, v2_id], vetoes=[v1_id, v1_id]), 400)
    call(owner, req_root, "POST", payload(issues=[issue1, issue1]), 400)
    expect_one_of((400, 422), owner, req_root, "POST", payload(voters=[v1_id, v2_id], vetoes=[v3_id]))
    call(owner, req_root, "POST", payload(title="   "), 400)
    call(owner, req_root, "POST", payload(voters=[v1_id, v2_id], quorum=0, required_yes=2), 400)
    call(owner, req_root, "POST", payload(voters=[v1_id, v2_id], quorum=3, required_yes=2), 400)
    call(owner, req_root, "POST", payload(voters=[v1_id, v2_id], quorum=2, required_yes=0), 400)
    call(owner, req_root, "POST", payload(voters=[v1_id, v2_id], quorum=2, required_yes=3), 400)
    expect_one_of((409, 400), owner, req_root, "POST", payload(revision=1))

    # 1) Quorum & 'hold' ballot: quorum=3, requiredYes=2 across 3 voters.
    req_quorum = call(
        owner, req_root, "POST",
        payload(title="定足数と保留試験", voters=[owner_id, v1_id, v2_id], quorum=3, required_yes=2),
    )
    qid = req_quorum["id"]
    assert_req_shape(req_quorum, 1, "pending", issues=[issue1])
    assert call(v1, f"{req_root}/{qid}") == req_quorum

    # Unauthorized & cross-project checks against an existing requirement.
    call(auditor, f"{req_root}/{qid}", expect=403)
    call(auditor, f"{req_root}/{qid}", "PUT", payload(revision=1), 403)
    vote(auditor, qid, 1, "yes", expect=403)
    call(reader, f"{req_root}/{qid}", "PUT", payload(revision=1), 403)
    vote(reader, qid, 1, "yes", expect=403)
    # Administrator-only (has manage/write/approve/etc. without legislate) cannot vote -> 403.
    vote(admin_only, qid, 1, "yes", expect=403)
    # Project legislator who is NOT designated in this requirement's voters cannot vote -> 403.
    vote(v3, qid, 1, "yes", expect=403)
    # Cross-project access to existing requirement ID -> 404.
    call(outsider, f"{req_root}/{qid}", expect=404)
    vote(outsider, qid, 1, "yes", expect=404)
    call(owner, f"{other_req_root}/{qid}", expect=404)
    call(owner, f"{other_req_root}/{qid}?revision=1", expect=404)
    call(owner, f"{other_req_root}/{qid}", "PUT", payload(revision=1, issues=[foreign_issue], voters=[owner_id, outsider_id]), 404)
    vote(owner, qid, 1, "yes", expect=404, root=other_req_root)

    # Invalid vote choice & wrong revision on vote -> 400 / 409.
    vote(owner, qid, 1, "invalid", expect=400)
    vote(owner, qid, 0, "yes", expect=409)
    vote(owner, qid, 2, "yes", expect=409)

    step = vote(owner, qid, 1, "yes", reason=secret_vote_reason)
    assert_req_shape(step, 1, "pending", yes=1, issues=[issue1])
    # Duplicate vote by same voter (same choice or changed choice) -> 409.
    vote(owner, qid, 1, "yes", reason="重複賛成", expect=409)
    vote(owner, qid, 1, "no", reason="票変更不可", expect=409)

    # 2nd 'yes' satisfies requiredYes(2) and majority(2>1), but quorum(3) is not yet reached -> pending.
    step = vote(v1, qid, 1, "yes")
    assert_req_shape(step, 1, "pending", yes=2, issues=[issue1])
    # 3rd voter casts 'hold' -> quorum(3) reached, yes=2 > 1 -> approved.
    step = vote(v2, qid, 1, "hold", reason="保留だが定足数到達")
    assert_req_shape(step, 1, "approved", yes=2, hold=1, issues=[issue1])
    assert call(owner, f"{req_root}/{qid}") == step

    # 2) requiredYes enforcement: identical 3 voters & quorum=3, but requiredYes=3.
    req_reqyes = call(
        owner, req_root, "POST",
        payload(title="必要賛成数試験", voters=[owner_id, v1_id, v2_id], quorum=3, required_yes=3),
    )
    ryid = req_reqyes["id"]
    vote(owner, ryid, 1, "yes")
    vote(v1, ryid, 1, "yes")
    # 2 'yes' + 1 'hold' meets quorum=3 and majority(2>1), but yes(2) < requiredYes(3) -> pending.
    ry_step = vote(v2, ryid, 1, "hold")
    assert_req_shape(ry_step, 1, "pending", yes=2, hold=1, issues=[issue1])
    # Revise to revision=2 and collect all 3 'yes' votes -> approved.
    ry_rev2 = call(
        owner, f"{req_root}/{ryid}", "PUT",
        payload(title="必要賛成数試験-第2版", voters=[owner_id, v1_id, v2_id], quorum=3, required_yes=3, revision=1),
    )
    assert_req_shape(ry_rev2, 2, "pending", issues=[issue1])
    vote(owner, ryid, 2, "yes")
    vote(v1, ryid, 2, "yes")
    ry_done = vote(v2, ryid, 2, "yes")
    assert_req_shape(ry_done, 2, "approved", yes=3, issues=[issue1])

    # 3) Majority even if all remaining vote against: 4 voters, quorum=2, requiredYes=2.
    req_maj = call(
        owner, req_root, "POST",
        payload(title="残票反対想定過半試験", voters=[owner_id, v1_id, v2_id, v3_id], quorum=2, required_yes=2),
    )
    mid = req_maj["id"]
    vote(owner, mid, 1, "yes")
    # 2 'yes' out of 4 meets quorum(2) and requiredYes(2), but remaining 2 voting 'no' would tie 2-2 -> pending.
    maj_step = vote(v1, mid, 1, "yes")
    assert_req_shape(maj_step, 1, "pending", yes=2, issues=[issue1])
    # 3rd 'yes' makes 3 > 1 even if v3 voted 'no' -> approved immediately.
    maj_done = vote(v2, mid, 1, "yes")
    assert_req_shape(maj_done, 1, "approved", yes=3, issues=[issue1])

    # 4) Veto holder must have voted before approval: 3 voters, quorum=2, requiredYes=2, vetoes=[v2_id].
    req_veto_wait = call(
        owner, req_root, "POST",
        payload(title="拒否権者投票待ち試験", voters=[owner_id, v1_id, v2_id],
                quorum=2, required_yes=2, vetoes=[v2_id]),
    )
    vwid = req_veto_wait["id"]
    vote(owner, vwid, 1, "yes")
    # Quorum(2), requiredYes(2), and majority(2>1) are all satisfied, but veto holder v2 has not voted -> pending.
    vw_step = vote(v1, vwid, 1, "yes")
    assert_req_shape(vw_step, 1, "pending", yes=2, issues=[issue1])
    vw_done = vote(v2, vwid, 1, "yes")
    assert_req_shape(vw_done, 1, "approved", yes=3, issues=[issue1])

    # 5) Veto holder voting 'no' -> rejected.
    req_veto_no = call(
        owner, req_root, "POST",
        payload(title="拒否権否決試験", voters=[owner_id, v1_id, v2_id],
                quorum=2, required_yes=2, vetoes=[v1_id]),
    )
    vnid = req_veto_no["id"]
    vote(owner, vnid, 1, "yes")
    vn_done = vote(v1, vnid, 1, "no", reason="拒否権行使")
    assert_req_shape(vn_done, 1, "rejected", yes=1, no=1, issues=[issue1])

    # 6) Tie without veto -> pending (even when all 4 voters have voted and quorum/requiredYes are met).
    req_tie = call(
        owner, req_root, "POST",
        payload(title="同数保留試験", voters=[owner_id, v1_id, v2_id, v3_id], quorum=2, required_yes=2),
    )
    tid = req_tie["id"]
    vote(owner, tid, 1, "yes")
    vote(v1, tid, 1, "yes")
    assert vote(v2, tid, 1, "no")["status"] == "pending"
    tie_done = vote(v3, tid, 1, "no")
    assert_req_shape(tie_done, 1, "pending", yes=2, no=2, issues=[issue1])

    # 7) Objection ('object') -> pending (even when quorum, requiredYes, and strict majority 2>1 are met).
    req_obj = call(
        owner, req_root, "POST",
        payload(title="異議保留試験", voters=[owner_id, v1_id, v2_id], quorum=2, required_yes=2),
    )
    oid = req_obj["id"]
    vote(owner, oid, 1, "yes")
    obj_mid = vote(v1, oid, 1, "object", reason="仕様の曖昧さに異議")
    assert_req_shape(obj_mid, 1, "pending", yes=1, objections=1, issues=[issue1])
    obj_done = vote(v2, oid, 1, "yes")
    assert_req_shape(obj_done, 1, "pending", yes=2, objections=1, issues=[issue1])

    # 8) Conflict (conflict=True) -> pending, PUT revision -> old revision 'superseded' via ?revision=1,
    # stale writes 409, concurrent races [200, 409], and approval after resolving conflict.
    req_conf = call(
        owner, req_root, "POST",
        payload(title="矛盾改版試験-初版", voters=[v1_id, v2_id],
                quorum=2, required_yes=2, vetoes=[v1_id], conflict=True),
    )
    cid = req_conf["id"]
    # Concurrent duplicate vote race by v1 on revision 1 -> [200, 409].
    with ThreadPoolExecutor(2) as pool:
        vote_race = sorted(pool.map(
            lambda _: status_of(v1, f"{req_root}/{cid}/votes", "POST",
                                dict(revision=1, choice="yes", reason="競合投票")),
            range(2),
        ))
    assert vote_race == [200, 409], vote_race
    conf_step = vote(v2, cid, 1, "yes")
    # All votes & veto yes are in, but conflict=True keeps status 'pending'.
    assert_req_shape(conf_step, 1, "pending", yes=2, issues=[issue1])

    # Validation & stale revision checks on PUT.
    call(owner, f"{req_root}/{cid}", "PUT", payload(voters=[v1_id], revision=1), 400)
    call(owner, f"{req_root}/{cid}", "PUT", payload(voters=[v1_id, v1_id], revision=1), 400)
    call(owner, f"{req_root}/{cid}", "PUT", payload(issues=[foreign_issue], revision=1), 404)
    expect_one_of((404, 403, 422), owner, f"{req_root}/{cid}", "PUT", payload(voters=[v1_id, outsider_id], revision=1))
    call(owner, f"{req_root}/{cid}", "PUT", payload(revision=0), 409)
    call(owner, f"{req_root}/{cid}", "PUT", payload(revision=2), 409)

    # Concurrent PUT revision race with revision=1 -> [200, 409].
    rev2_body = payload(
        title="矛盾改版試験-第2版",
        body="矛盾解消後の本文",
        acceptance="矛盾解消を確認",
        reason="矛盾解消のため改版",
        issues=[issue1, issue2],
        voters=[owner_id, v1_id, v2_id],
        quorum=2,
        required_yes=2,
        vetoes=[v1_id],
        conflict=False,
        revision=1,
    )
    with ThreadPoolExecutor(2) as pool:
        put_race = sorted(pool.map(
            lambda _: status_of(owner, f"{req_root}/{cid}", "PUT", rev2_body),
            range(2),
        ))
    assert put_race == [200, 409], put_race

    cur_conf = call(owner, f"{req_root}/{cid}")
    assert_req_shape(cur_conf, 2, "pending", issues=[issue1, issue2])
    assert call(v1, f"{req_root}/{cid}?revision=2") == cur_conf

    # Old revision lookup via ?revision=1 shows 'superseded' and preserves revision 1 ballots/issues.
    old_conf = call(v1, f"{req_root}/{cid}?revision=1")
    assert old_conf["id"] == cid
    assert_req_shape(old_conf, 1, "superseded", yes=2, issues=[issue1])
    if "title" in old_conf:
        assert old_conf["title"] == "矛盾改版試験-初版"
    if "title" in cur_conf:
        assert cur_conf["title"] == "矛盾改版試験-第2版"
    call(owner, f"{req_root}/{cid}?revision=99", expect=404)
    expect_one_of((400, 404), owner, f"{req_root}/{cid}?revision=0")

    # Writing or voting against superseded revision=1 (even by owner who didn't vote on rev 1) -> 409.
    call(owner, f"{req_root}/{cid}", "PUT", rev2_body, 409)
    vote(owner, cid, 1, "yes", reason="旧版への投票", expect=409)
    vote(v1, cid, 1, "yes", reason="旧版への再投票", expect=409)

    # Voting on revision=2 succeeds and approves once conflict=False.
    vote(v1, cid, 2, "yes")
    conf_approved = vote(v2, cid, 2, "yes")
    assert_req_shape(conf_approved, 2, "approved", yes=2, issues=[issue1, issue2])

    # 9) Exclusion of invalidated voters (失効除外):
    # - leg_temp expires via 'until' after casting an 'object' ballot
    # - leg_drop loses 'legislate' (downgraded to admin/manage roles without 'legislate')
    # - leg_gone is deleted from project after casting an 'object' ballot
    expires_at = (datetime.now(timezone.utc) + timedelta(seconds=2.5)).isoformat()
    set_member(project, n_temp, ["legislate"], until=expires_at)

    req_expire = call(
        owner, req_root, "POST",
        payload(title="失効除外試験-期限と権限変更", voters=[v1_id, v2_id, temp_id, drop_id],
                quorum=2, required_yes=2),
    )
    exid = req_expire["id"]
    vote(temp_voter, exid, 1, "object", reason="失効前の異議")
    ex_mid = vote(v1, exid, 1, "yes")
    assert_req_shape(ex_mid, 1, "pending", yes=1, objections=1, issues=[issue1])

    req_deleted = call(
        owner, req_root, "POST",
        payload(title="失効除外試験-除名", voters=[v1_id, v2_id, gone_id],
                quorum=2, required_yes=2),
    )
    del_id = req_deleted["id"]
    vote(gone_voter, del_id, 1, "object", reason="除名前異議")
    vote(v1, del_id, 1, "yes")

    req_under_min = call(
        owner, req_root, "POST",
        payload(title="失効後定員割れ保留試験", voters=[v1_id, solo_id],
                quorum=2, required_yes=2),
    )
    umid = req_under_min["id"]
    vote(v1, umid, 1, "yes")

    time.sleep(2.7)
    # Downgrade n_drop to manage/read/write without 'legislate'; delete n_gone and n_solo.
    set_member(project, n_drop, ["read", "write", "manage"])
    remove_member(project, n_gone)
    remove_member(project, n_solo)

    # Expired/deleted members get 404; manage-only former legislator gets 403 when trying to vote.
    call(temp_voter, req_root, expect=404)
    vote(temp_voter, exid, 1, "yes", expect=404)
    call(gone_voter, req_root, expect=404)
    vote(drop_voter, exid, 1, "yes", expect=403)

    active_after = {v["id"] for v in call(owner, req_root)["voters"]}
    assert active_after == {owner_id, v1_id, v2_id, v3_id}

    # With leg_temp (expired 'object') and leg_drop (lost 'legislate') excluded,
    # v2's 'yes' makes 2/2 active 'yes' with 0 active objections -> approved!
    ex_done = vote(v2, exid, 1, "yes")
    assert_req_shape(ex_done, 1, "approved", yes=2, objections=0, issues=[issue1], ballot_counts=(2, 3))

    # With leg_gone (deleted 'object') excluded, v2's 'yes' makes 2/2 active 'yes' -> approved!
    del_done = vote(v2, del_id, 1, "yes")
    assert_req_shape(del_done, 1, "approved", yes=2, objections=0, issues=[issue1], ballot_counts=(2, 3))

    for bill_id, excluded, reason in [(exid, {temp_id, drop_id}, "失効前の異議"),
                                      (del_id, {gone_id}, "除名前異議")]:
        readback = call(v1, f"{req_root}/{bill_id}")
        assert set(readback["invalid"]) == excluded == set(readback["voters"]) - active_after
        ballots = readback["ballots"]
        assert len({b["voter"] for b in ballots}) == len(ballots) == 3
        assert all(datetime.fromisoformat(b["at"]).tzinfo and b["reason"] for b in ballots)
        invalid, = [b for b in ballots if b["voter"] in excluded]
        assert invalid["reason"] == reason and invalid["choice"] == "object" and not invalid["valid"]
        valid = [b for b in ballots if b["voter"] in active_after]
        assert len(valid) >= readback["quorum"]
        assert all(b["valid"] and b["choice"] == "yes" for b in valid)
        assert len(valid) == readback["yes"] == readback["requiredYes"] == 2
        assert readback["status"] == "approved" and readback["basis"] == "承認条件を充足"
    print("PASS A16 legislator recount by active roster with original objection, reason and timestamp")

    # With leg_solo deleted, only 1 active voter remains (< quorum 2 and < minimum 2) -> stays pending.
    assert call(owner, f"{req_root}/{umid}")["status"] == "pending"

    # 10) Requirement left mid-vote before restart to verify full persistence & post-restart voting.
    req_restart = call(
        owner, req_root, "POST",
        payload(title="再起動後継続投票試験", issues=[issue1, issue2],
                voters=[v1_id, v2_id], quorum=2, required_yes=2, vetoes=[v2_id]),
    )
    rsid = req_restart["id"]
    rs_mid = vote(v1, rsid, 1, "yes")
    assert_req_shape(rs_mid, 1, "pending", yes=1, issues=[issue1, issue2])

    # Collection endpoint reflects latest revisions and statuses.
    all_items = {x["id"]: x for x in call(owner, req_root)["items"]}
    assert all_items[qid]["status"] == "approved" and all_items[qid]["revision"] == 1
    assert all_items[ryid]["status"] == "approved" and all_items[ryid]["revision"] == 2
    assert all_items[mid]["status"] == "approved"
    assert all_items[vwid]["status"] == "approved"
    assert all_items[vnid]["status"] == "rejected"
    assert all_items[tid]["status"] == "pending"
    assert all_items[oid]["status"] == "pending"
    assert all_items[cid]["status"] == "approved" and all_items[cid]["revision"] == 2
    assert all_items[exid]["status"] == "approved"
    assert all_items[del_id]["status"] == "approved"
    assert all_items[umid]["status"] == "pending"
    assert all_items[rsid]["status"] == "pending"

    # Audit journal integrity & confidentiality (no token or requirement/vote content leakage).
    call(owner, f"{project}/journal", expect=403)
    export = call(auditor, f"{project}/journal/export", "POST")
    rows = export["rows"]
    assert rows and all(a["entry"]["previous"] == b["digest"] for a, b in zip(rows, rows[1:]))
    dumped = json.dumps(export, ensure_ascii=False)
    for secret in (owner, v1, v2, auditor, secret_issue_text, secret_req_body, secret_vote_reason, "dg1."):
        assert secret not in dumped
    assert "access.denied" in {r["entry"]["action"] for r in rows}

    print("PASS G01 A16 legislation roles, quorum/veto/majority/tie/objection/conflict, revisions, revocation exclusion and audit", flush=True)

    def persisted():
        listing = call(owner, req_root)
        assert {v["id"] for v in listing["voters"]} == {owner_id, v1_id, v2_id, v3_id}
        items = {x["id"]: x for x in listing["items"]}
        assert items[qid]["status"] == "approved"
        assert items[vnid]["status"] == "rejected"
        assert items[tid]["status"] == "pending"
        assert items[oid]["status"] == "pending"
        assert items[cid]["status"] == "approved" and items[cid]["revision"] == 2
        assert items[exid]["status"] == "approved"
        assert items[umid]["status"] == "pending"
        assert_req_shape(call(owner, f"{req_root}/{exid}"), 1, "approved",
                         yes=2, objections=0, issues=[issue1], ballot_counts=(2, 3))

        # Old revision via ?revision=1 and current revision=2 both survive restart intact.
        old_after = call(v1, f"{req_root}/{cid}?revision=1")
        assert_req_shape(old_after, 1, "superseded", yes=2, issues=[issue1])
        cur_after = call(v1, f"{req_root}/{cid}")
        assert_req_shape(cur_after, 2, "approved", yes=2, issues=[issue1, issue2])

        # Stale revision, duplicate vote, role separation, and cross-project blocks persist after restart.
        call(auditor, req_root, expect=403)
        vote(admin_only, rsid, 1, "yes", expect=403)
        vote(drop_voter, rsid, 1, "yes", expect=403)
        call(temp_voter, req_root, expect=404)
        call(owner, f"{other_req_root}/{rsid}", expect=404)
        vote(v1, rsid, 1, "yes", expect=409)
        vote(owner, cid, 1, "yes", expect=409)

        # Complete the in-flight pending requirement after restart.
        before_finish = call(v2, f"{req_root}/{rsid}")
        assert_req_shape(before_finish, 1, "pending", yes=1, issues=[issue1, issue2])
        finished = vote(v2, rsid, 1, "yes", reason="再起動後の承認票")
        assert_req_shape(finished, 1, "approved", yes=2, issues=[issue1, issue2])
        print("PASS G01 A16 legislation state, revision history and voting after restart", flush=True)

    return persisted
