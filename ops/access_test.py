"""Runs against the isolated Compose project created by verify.py."""
import json
from movie_test import exercise_movies
from cloud_quote_test import exercise_cloud_quotes
from integration_test import exercise_integration
from governance_lifecycle_test import lifecycle
from governance_race_test import race
from governance_test import exercise_governance
from work_order_test import exercise_work_orders
from judiciary_test import exercise_judiciary
from trace_test import exercise_trace
from dashboard_test import exercise_dashboard
from legislation_terms_test import exercise_terms
from legislation_test import exercise_legislation
from journal_test import exercise_journal
from protection_test import exercise_protection
from recipe_test import exercise_recipes
from board_test import exercise_board
from issue_test import exercise_issues
import time
from datetime import datetime, timezone, timedelta
from urllib.request import Request, urlopen
from urllib.error import HTTPError


def project_api(compose, port, tls):
    def key(name, action="create", failure=False):
        return compose("exec", "-T", "web", "dotnet", "Demiglace.dll", "user",
                       "create-admin" if name=="owner" and action=="create" else action, name, failure=failure)

    def call(token, path="", method="GET", body=None, expect=200, partial=False):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        if partial:
            headers["Range"] = "bytes=1-2"
        req = Request(f"https://127.0.0.1:{port}/api/projects" + path,
                      json.dumps(body).encode() if body else None, headers, method=method)
        try:
            response = urlopen(req, timeout=10, context=tls)
        except HTTPError as error:
            response = error
        with response:
            assert response.status == expect, (method, path, response.status, expect)
            data = response.read()
            if data:
                return json.loads(data) if response.headers.get_content_type() == "application/json" else data

    return key,call


def exercise(compose, port, tls, review=None, *, archive=None):
    key,call=project_api(compose,port,tls)
    if review is not None:
        return exercise_review(review,compose,port,tls,key,call,archive)
    owner, guest = key("owner"), key("guest")
    call(None, expect=401)
    call(guest + "x", expect=401)
    a, b = ["/" + call(owner, "", "POST", {"name": name})["id"] for name in ["開発", "B"]]
    from documents_test import exercise_documents
    check_documents=exercise_documents(call,key,owner,port,tls)
    from drill_test import exercise_drill
    check_drill=exercise_drill(call,key,owner,port)
    from effort_test import exercise_effort
    check_effort=exercise_effort(call,key,owner,port)
    from procedure_test import exercise_procedure
    check_procedure=exercise_procedure(call,key,owner,port)
    from assignment_test import exercise_assignments
    check_assignment=exercise_assignments(call,owner,port,tls)
    from translation_test import exercise_translation
    from participation_test import exercise_participation,exercise_publication
    check_participation=exercise_participation(call,key,owner,port,tls)
    check_publication=exercise_publication(call,key,owner,port,tls)
    from handoff_test import exercise_handoffs
    check_handoffs=exercise_handoffs(call,key,owner,port,tls)
    check_translation=exercise_translation(call,key,owner,port,tls)
    audit_project="/"+call(owner,"","POST",{"name":"監査"})["id"]
    exercise_journal(call,owner,key("reviewer"),audit_project,a)
    check_movies=exercise_movies(call,owner,key("movieguest"),compose)
    check_quotes=exercise_cloud_quotes(call,key,owner,port,tls)
    exercise_integration(call,compose,owner,key("api_reader"),key("api_auditor"),audit_project,port,tls)
    check_roles=lifecycle(call,owner,key("g02super"),key("g02judge"),key("g02audit"),port,tls)
    check_findings=race(call,key,owner,port,tls,compose)
    exercise_work_orders(call,key,owner,port,tls)
    exercise_judiciary(call,key,owner,port,tls,compose)
    check_trace=exercise_trace(call,key,owner,port,tls)
    exercise_dashboard(call,key,owner,port,tls)
    check_governance=exercise_governance(call,compose,owner,key("dg_reader"),key("dg_auditor"),key("dg_other"),port,tls)
    check_terms=exercise_terms(call,key,owner)
    check_legislation=exercise_legislation(call,key,owner)
    members = a + "/members"
    call(guest, members, expect=404)
    assert not call(guest)["projects"]

    def update(name, roles, revision, sensitive=None, until=None, expect=204):
        call(owner, members + "/" + name, "PUT", dict(roles=roles, revision=revision,
             sensitive=sensitive or [], until=until), expect)

    update("owner", ["read"], 1, expect=409)
    key("owner", "disable", failure=True)
    update("guest", ["bogus"], 1, expect=400)
    update("guest", ["read"], 1)
    call(guest, a+"/permissions/read", expect=404)
    call(owner, members+"/guest?revision=2", "DELETE", expect=204)
    call(guest, a+"/accept?revision=2", "POST", expect=404)
    update("guest", ["read"], 3)
    call(guest, a+"/accept?revision=4", "POST", expect=204)
    update("guest", ["manage"], 4, expect=409)
    call(guest, members, expect=403)
    call(guest, b+"/permissions/read", expect=404)
    normal, secret = ["/attachments/" + call(owner, a+"/attachments", "POST",
                      {"kind": kind, "data": "YWJjZA=="})["id"] for kind in ["normal", "log"]]
    call(owner, b+normal, expect=404)
    call(guest, a+"/attachments", "POST", {"kind":"normal","data":"YWJjZA=="},403)
    check_issues = exercise_issues(call, owner, guest, a, b)
    check_board = exercise_board(call, owner, guest, a, b)
    check_recipes = exercise_recipes(compose,call, owner, guest, a, b)
    check_protection = exercise_protection(call, compose, owner, guest, a)
    actions = ["read","write","run","approve","environment","manage"]
    revision = 5
    for role in actions:
        update("guest", [role], revision)
        revision += 1
        for action in actions:
            allowed = action == role or (action == "read" and role in actions[:4])
            call(guest, a+"/permissions/"+action, expect=204 if allowed else 403)
        call(guest, a+normal, expect=206 if role in actions[:4] else 403, partial=True)
        call(guest, a+secret, expect=403)
    update("guest", ["read","run"], revision, ["video"])
    call(guest, a+secret, expect=403)
    update("guest", ["read","run"], revision+1, ["log"])
    assert call(guest, a+secret, expect=206, partial=True) == b"bc"
    assert call(owner, a+"/audit/13")["action"] == "change"
    call(guest, a+"/audit/13", expect=403)
    old, guest = guest, key("guest", "rotate")
    call(old, expect=401)
    assert call(guest, a+normal) == b"abcd"
    expires = datetime.now(timezone.utc) + timedelta(seconds=2)
    update("guest", ["read"], 13, until=expires.isoformat())
    time.sleep(2.1)
    call(guest, a+normal, expect=404, partial=True)
    update("guest", ["read"], 14)
    call(guest, a+"/accept?revision=15", "POST", expect=204)
    call(owner, members+"/guest?revision=16", "DELETE", expect=204)
    call(guest, a+normal, expect=404, partial=True)
    call(guest, a+"/notifications", expect=404)
    key("guest", "disable")
    call(guest, expect=401)
    print("PASS six roles, invitations, audit, revocation, key rotation and attachment Range", flush=True)

    def persisted():
        check_assignment()
        check_participation()
        check_publication()
        check_handoffs()
        check_translation()
        check_documents()
        check_drill()
        check_effort()
        check_procedure()
        check_findings()
        check_trace()
        check_legislation()
        check_terms()
        check_governance()
        check_roles()
        check_movies()
        check_quotes()
        check_protection()
        check_recipes()
        check_board()
        check_issues()
        assert call(owner, a+normal) == b"abcd"
        assert call(owner, a+"/audit/17")["action"] == "revoke"
        assert len(call(owner, members)["members"]) == 1
        print("PASS permissions and files after restart", flush=True)
    return persisted


def exercise_review(number,compose,port,tls,key,call,archive=None):
    owner=key("owner")
    after=[]
    if number==121:
        from procedure_test import exercise_procedure
        after.append(exercise_procedure(call,key,owner,port))
    if number==122:
        from effort_test import exercise_effort
        after.append(exercise_effort(call,key,owner,port))
    if number==123:
        from drill_test import exercise_drill
        after.append(exercise_drill(call,key,owner,port))
    if number in (126,127):
        from participation_test import exercise_participation,exercise_publication
        after.append((exercise_participation if number==126 else exercise_publication)(call,key,owner,port,tls))
    if number in (134,135):
        from handoff_test import exercise_handoffs
        after.append(exercise_handoffs(call,key,owner,port,tls))
    if number==130:
        from translation_test import exercise_translation
        after.append(exercise_translation(call,key,owner,port,tls))
    if number==125:
        from assignment_test import exercise_assignments
        after.append(exercise_assignments(call,owner,port,tls))
    if number==102:
        from self_thread_test import exercise_project
        exercise_project(compose,key,call,owner)
    if number==103:
        from documents_test import exercise_documents
        after.append(exercise_documents(call,key,owner,port,tls))
    if number==67:
        from tags_test import exercise_tags
        after.append(exercise_tags(call,key,owner,port))
    if number==66:
        from hours_review_test import exercise_hours
        after.append(exercise_hours(compose,call,owner,key("hours_reader"),port))
    if number==95:
        other="/"+call(owner,"","POST",dict(name="Separate"))["id"]
        exercise_integration(call,compose,owner,key("api_reader"),key("api_auditor"),other,port,tls)
    if number in (5,94,95):
        after.append(lifecycle(call,owner,key("g02super"),key("g02judge"),key("g02audit"),port,tls))
        after.append(exercise_governance(call,compose,owner,key("dg_reader"),key("dg_auditor"),key("dg_other"),port,tls))
    if number in (6,11):
        after.extend([exercise_terms(call,key,owner),exercise_legislation(call,key,owner)])
    if number in (7,11,97):
        exercise_work_orders(call,key,owner,port,tls)
    if number in (8,9,10,11,94,95,97):
        # This fixture builds the signed submission, court checks and appeal used by G04-G08.
        after.append(race(call,key,owner,port,tls,compose,fixture_only=number!=11))
    if number in (8,9,11,94,95,97):
        snapshot = exercise_judiciary(call,key,owner,port,tls,compose)
        if archive:
            archive(*snapshot)
    if number in (10,11):
        exercise_dashboard(call,key,owner,port,tls)
    if number in (9,11):
        after.append(exercise_trace(call,key,owner,port,tls))
        guest=key("guest")
        a,b=["/"+call(owner,"","POST",dict(name=name))["id"] for name in ("開発","B")]
        call(owner,a+"/members/guest","PUT",dict(roles=["read"],sensitive=[],revision=1),204)
        call(guest,a+"/accept?revision=2","POST",expect=204)
        after.append(exercise_recipes(compose,call,owner,guest,a,b))
        after.append(exercise_protection(call,compose,owner,guest,a))
    return after
