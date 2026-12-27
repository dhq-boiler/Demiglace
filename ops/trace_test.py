"""Independent black-box trace graph test across project REST and MCP."""
from concurrent.futures import ThreadPoolExecutor
import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import uuid


def exercise_trace(call, key, owner, port, tls):
    def uid():
        return str(uuid.uuid4())

    def raw_project(token, path, method="GET", body=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        req = Request(
            f"https://127.0.0.1:{port}/api/projects" + path,
            json.dumps(body).encode() if body is not None else None,
            headers,
            method=method,
        )
        try:
            res = urlopen(req, timeout=10, context=tls)
        except HTTPError as err:
            res = err
        with res:
            raw = res.read()
            parsed = (
                json.loads(raw)
                if raw and res.headers.get_content_type() == "application/json"
                else None
            )
            return res.status, parsed

    def expect_any(allowed, token, path, method="GET", body=None):
        status, parsed = raw_project(token, path, method, body)
        assert status in allowed, (method, path, status, allowed, parsed)
        return parsed

    def mcp_rpc(token, method, params=None, expect=200):
        msg = dict(jsonrpc="2.0", method=method, params=params or {})
        if not method.startswith("notifications/"):
            msg["id"] = 1
        headers = {
            "Content-Type": "application/json",
            "Authorization": "Bearer " + token,
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": "2025-06-18",
        }
        req = Request(f"https://127.0.0.1:{port}/mcp", json.dumps(msg).encode(), headers)
        try:
            res = urlopen(req, timeout=10, context=tls)
        except HTTPError as err:
            res = err
        with res:
            assert res.status == expect, (method, res.status, expect)
            raw = res.read().decode()
            if not raw:
                return None
            line = next((s[6:] for s in raw.splitlines() if s.startswith("data: ")), raw)
            return json.loads(line)

    def mcp_tool(token, name, arguments, expect=200):
        allowed = expect if isinstance(expect, tuple) else (expect,)
        want_err = 200 not in allowed
        msg = mcp_rpc(token, "tools/call", dict(name=name, arguments=arguments))
        if "error" in msg:
            assert want_err, (name, arguments, msg["error"])
            return msg["error"]
        reply = msg["result"]
        body = json.loads(reply["content"][0]["text"])
        is_err = bool(reply.get("isError"))
        assert is_err == want_err, (name, arguments, is_err, allowed, body)
        if want_err and isinstance(body, dict) and isinstance(body.get("status"), int):
            assert body["status"] in allowed, (name, arguments, body["status"], allowed)
        return body

    def seat(project, handle, token, roles, accept=True):
        rev = call(owner, f"{project}/members")["revision"]
        call(
            owner,
            f"{project}/members/{handle}",
            "PUT",
            dict(roles=roles, sensitive=[], revision=rev),
            204,
        )
        if accept:
            call(token, f"{project}/accept?revision={rev + 1}", "POST", expect=204)

    def assert_trace_shape(doc, restricted=False):
        assert isinstance(doc, dict), doc
        for field in ("nodes", "links", "truncated"):
            assert field in doc, (field, doc)
        assert isinstance(doc["nodes"], list) and isinstance(doc["links"], list), doc
        assert isinstance(doc["truncated"], bool), doc
        node_ids = [n["id"] for n in doc["nodes"]]
        assert len(node_ids) == len(set(node_ids)), ("duplicate nodes", node_ids)
        node_set = set(node_ids)
        for node in doc["nodes"]:
            assert node.get("type") == "issue", node
            uuid.UUID(node["id"])
            avail = node.get("availability")
            assert isinstance(avail, str) and avail, node
            if restricted:
                assert avail == "restricted", node
                assert not node.get("title") and not node.get("body"), node
            else:
                assert avail != "restricted", node
                if node.get("title") is not None:
                    assert node["title"] == titles[node["id"]], (node, titles.get(node["id"]))
        link_ids = [l["id"] for l in doc["links"]]
        assert len(link_ids) == len(set(link_ids)), ("duplicate links", link_ids)
        for link in doc["links"]:
            uuid.UUID(link["id"])
            assert link.get("relation") == "related", link
            for end in ("from", "to"):
                ep = link.get(end)
                assert isinstance(ep, dict) and ep.get("type") == "issue", link
                uuid.UUID(ep["id"])
                assert ep["id"] in node_set, ("dangling endpoint", link, node_set)
        return node_set, set(link_ids)

    # 1. New isolated projects and dedicated role-separated users.
    proj = "/" + call(owner, "", "POST", dict(name="追跡試験"))["id"]
    other_proj = "/" + call(owner, "", "POST", dict(name="外部追跡"))["id"]

    tag = uuid.uuid4().hex[:6]
    handles = {
        "admin": f"tr_admin_{tag}",
        "reader": f"tr_reader_{tag}",
        "writer": f"tr_writer_{tag}",
        "approver": f"tr_approve_{tag}",
        "auditor": f"tr_audit_{tag}",
        "env": f"tr_env_{tag}",
        "leg": f"tr_leg_{tag}",
        "unacc": f"tr_unacc_{tag}",
        "outsider": f"tr_out_{tag}",
    }
    users = {k: key(v) for k, v in handles.items()}

    seat(proj, handles["admin"], users["admin"], ["read", "write", "run", "approve", "environment", "manage"])
    seat(proj, handles["reader"], users["reader"], ["read"])
    seat(proj, handles["writer"], users["writer"], ["write"])
    seat(proj, handles["approver"], users["approver"], ["approve"])
    seat(proj, handles["auditor"], users["auditor"], ["audit"])
    seat(proj, handles["env"], users["env"], ["environment"])
    seat(proj, handles["leg"], users["leg"], ["legislate"])
    seat(proj, handles["unacc"], users["unacc"], ["read"], accept=False)
    seat(other_proj, handles["outsider"], users["outsider"], ["read", "write", "manage"])

    admin = users["admin"]
    reader = users["reader"]
    writer = users["writer"]
    approver = users["approver"]
    auditor = users["auditor"]
    env_only = users["env"]
    legislator = users["leg"]
    unaccepted = users["unacc"]
    outsider = users["outsider"]

    secrets = []
    titles = {}

    def make_issue(project, label):
        title = f"秘匿題名-{label}-{uid()}"
        body = f"秘匿本文-{label}-{uid()}"
        secrets.extend([title, body])
        created = call(owner, f"{project}/issues", "POST", dict(fields=dict(title=title, body=body)))
        titles[created["id"]] = title
        return created["id"]

    def trace_get(token, issue_id, depth=1, direction="both", expect=200, project=proj):
        return call(
            token,
            f"{project}/trace/issue/{issue_id}?direction={direction}&depth={depth}",
            expect=expect,
        )

    def link_body(src, dst, relation="related", src_type="issue", dst_type="issue"):
        return {
            "from": {"type": src_type, "id": src},
            "to": {"type": dst_type, "id": dst},
            "relation": relation,
        }

    # 2. Automatic trace node registration upon issue creation & GET access controls.
    solo = make_issue(proj, "solo")
    secret_comment = f"秘匿コメント-{uid()}"
    secrets.append(secret_comment)
    annotated = make_issue(proj, 'annotated')
    call(owner, f"{proj}/issues/{annotated}/comments", "POST", dict(text=secret_comment))
    minutes = trace_get(auditor, annotated)
    assert {n["type"] for n in minutes["nodes"]} == {"issue","minutes"}
    assert all(n["availability"]=="restricted" for n in minutes["nodes"])
    assert secret_comment not in json.dumps(minutes,ensure_ascii=False)

    for viewer in (owner, admin, reader, writer, approver):
        doc = trace_get(viewer, solo, depth=1)
        nset, lset = assert_trace_shape(doc, restricted=False)
        assert nset == {solo} and lset == set() and doc["truncated"] is False

    solo_audit = trace_get(auditor, solo, depth=1)
    nset, lset = assert_trace_shape(solo_audit, restricted=True)
    assert nset == {solo} and lset == set() and solo_audit["truncated"] is False
    assert all(s not in json.dumps(solo_audit, ensure_ascii=False) for s in secrets)

    trace_get(None, solo, expect=401)
    trace_get(reader + "x", solo, expect=401)
    trace_get(outsider, solo, expect=404)
    trace_get(unaccepted, solo, expect=404)
    trace_get(env_only, solo, expect=403)
    trace_get(legislator, solo, expect=403)
    trace_get(reader, uid(), expect=404)
    for bad_depth in (0, 5, -1):
        trace_get(reader, solo, depth=bad_depth, expect=400)
    trace_get(reader, solo, direction="invalid", expect=400)

    # 3. Link creation permissions, self-loop 400, cross-project/missing 404, duplicate 409.
    chain = [make_issue(proj, f"chain{i}") for i in range(6)]
    foreign1 = make_issue(other_proj, "foreign1")
    foreign2 = make_issue(other_proj, "foreign2")

    links_url = f"{proj}/trace/links"
    call(None, links_url, "POST", link_body(chain[0], chain[1]), 401)
    call(reader + "x", links_url, "POST", link_body(chain[0], chain[1]), 401)
    call(outsider, links_url, "POST", link_body(chain[0], chain[1]), 404)
    call(unaccepted, links_url, "POST", link_body(chain[0], chain[1]), 404)
    for non_admin in (reader, writer, approver, auditor, env_only, legislator):
        call(non_admin, links_url, "POST", link_body(chain[0], chain[1]), 403)

    # Self-loop -> 400; invalid type/relation rejected.
    call(owner, links_url, "POST", link_body(chain[0], chain[0]), 400)
    expect_any((400, 422), owner, links_url, "POST", link_body(chain[0], chain[1], relation=""))
    expect_any((400, 404, 422), owner, links_url, "POST", link_body(chain[0], chain[1], src_type="unknown"))

    # Cross-project & non-existent endpoints -> 404 (even for owner of both projects).
    call(owner, links_url, "POST", link_body(chain[0], foreign1), 404)
    call(owner, links_url, "POST", link_body(foreign1, chain[0]), 404)
    call(owner, links_url, "POST", link_body(foreign1, foreign2), 404)
    call(owner, links_url, "POST", link_body(chain[0], uid()), 404)
    call(owner, links_url, "POST", link_body(uid(), chain[0]), 404)
    call(owner, links_url, "POST", link_body(uid(), uid()), 404)
    trace_get(owner, foreign1, project=proj, expect=404)
    trace_get(owner, chain[0], project=other_proj, expect=404)

    # Admin link creation (owner & dedicated admin) + sequential and concurrent duplicate 409.
    chain_links = []
    for idx in range(4):
        actor = owner if idx % 2 == 0 else admin
        created = call(actor, links_url, "POST", link_body(chain[idx], chain[idx + 1]))
        uuid.UUID(created["id"])
        if "from" in created:
            assert created["from"]["type"] == "issue" and created["from"]["id"] == chain[idx]
        if "to" in created:
            assert created["to"]["type"] == "issue" and created["to"]["id"] == chain[idx + 1]
        if "relation" in created:
            assert created["relation"] == "related"
        chain_links.append(created["id"])

    call(owner, links_url, "POST", link_body(chain[0], chain[1]), 409)
    call(admin, links_url, "POST", link_body(chain[1], chain[2]), 409)

    with ThreadPoolExecutor(2) as pool:
        race_results = list(
            pool.map(
                lambda _: raw_project(owner, links_url, "POST", link_body(chain[4], chain[5])),
                range(2),
            )
        )
    assert sorted(code for code, _ in race_results) == [200, 409], race_results
    last_link = next(body["id"] for code, body in race_results if code == 200)
    uuid.UUID(last_link)
    chain_links.append(last_link)

    other_link = call(owner, f"{other_proj}/trace/links", "POST", link_body(foreign1, foreign2))
    uuid.UUID(other_link["id"])

    # 4. Depth 1..4, truncation, and bidirectional (outgoing + incoming) traversal on 6-node chain.
    for d in (1, 2, 3, 4):
        fwd = trace_get(reader, chain[0], depth=d)
        nset, lset = assert_trace_shape(fwd)
        assert nset == set(chain[: d + 1]), (d, nset)
        assert lset == set(chain_links[:d]), (d, lset)
        assert fwd["truncated"] is True, (d, fwd)

        bwd = trace_get(reader, chain[5], depth=d)
        nset_b, lset_b = assert_trace_shape(bwd)
        assert nset_b == set(chain[5 - d :]), (d, nset_b)
        assert lset_b == set(chain_links[5 - d :]), (d, lset_b)
        assert bwd["truncated"] is True, (d, bwd)

    mid1 = trace_get(reader, chain[2], depth=1)
    assert assert_trace_shape(mid1) == ({chain[1], chain[2], chain[3]}, {chain_links[1], chain_links[2]})
    assert mid1["truncated"] is True

    mid2 = trace_get(reader, chain[2], depth=2)
    assert assert_trace_shape(mid2) == (set(chain[:5]), set(chain_links[:4]))
    assert mid2["truncated"] is True

    for d in (3, 4):
        mid_full = trace_get(reader, chain[2], depth=d)
        assert assert_trace_shape(mid_full) == (set(chain), set(chain_links))
        assert mid_full["truncated"] is False

    # Verify link endpoint directionality is preserved regardless of traversal direction.
    by_id = {l["id"]: (l["from"]["id"], l["to"]["id"]) for l in trace_get(reader, chain[5], depth=4)["links"]}
    for idx in range(1, 5):
        assert by_id[chain_links[idx]] == (chain[idx], chain[idx + 1])

    # 5. Cycle handling: 4-node directed cycle c0 -> c1 -> c2 -> c3 -> c0.
    cyc = [make_issue(proj, f"cycle{i}") for i in range(4)]
    cyc_links = [
        call(owner, links_url, "POST", link_body(cyc[i], cyc[(i + 1) % 4]))["id"]
        for i in range(4)
    ]

    cyc_d1 = trace_get(reader, cyc[0], depth=1)
    assert assert_trace_shape(cyc_d1) == ({cyc[0], cyc[1], cyc[3]}, {cyc_links[0], cyc_links[3]})
    assert cyc_d1["truncated"] is True

    cyc_d2 = trace_get(reader, cyc[0], depth=2)
    nset_c2, lset_c2 = assert_trace_shape(cyc_d2)
    assert nset_c2 == set(cyc) and {cyc_links[0], cyc_links[3]} <= lset_c2 <= set(cyc_links)

    for d in (3, 4):
        cyc_full = trace_get(reader, cyc[0], depth=d)
        assert assert_trace_shape(cyc_full) == (set(cyc), set(cyc_links))
        assert cyc_full["truncated"] is False

    # 6. Unlink: admin-only 204, non-admin 403, cross-project/missing 404, blank reason 400, disconnection.
    u0, u1, u2 = [make_issue(proj, f"unlink{i}") for i in range(3)]
    lu01 = call(owner, links_url, "POST", link_body(u0, u1))["id"]
    lu12 = call(owner, links_url, "POST", link_body(u1, u2))["id"]
    assert assert_trace_shape(trace_get(reader, u0, depth=2)) == ({u0, u1, u2}, {lu01, lu12})

    unlink_url = f"{proj}/trace/links/{lu01}/unlink"
    secret_unlink_reason = f"秘匿解除理由-{uid()}"
    secrets.append(secret_unlink_reason)

    call(None, unlink_url, "POST", dict(reason="無認証"), 401)
    call(reader + "x", unlink_url, "POST", dict(reason="不正鍵"), 401)
    call(outsider, unlink_url, "POST", dict(reason="部外者"), 404)
    call(unaccepted, unlink_url, "POST", dict(reason="未承認"), 404)
    for non_admin in (reader, writer, approver, auditor, env_only, legislator):
        call(non_admin, unlink_url, "POST", dict(reason="権限不足"), 403)

    call(owner, unlink_url, "POST", {}, 400)
    call(owner, unlink_url, "POST", dict(reason="   "), 400)
    call(owner, f"{proj}/trace/links/{uid()}/unlink", "POST", dict(reason="存在なし"), 404)
    call(owner, f"{proj}/trace/links/{other_link['id']}/unlink", "POST", dict(reason="他案件"), 404)
    assert assert_trace_shape(trace_get(owner, foreign1, depth=1, project=other_proj)) == (
        {foreign1, foreign2},
        {other_link["id"]},
    )

    call(admin, unlink_url, "POST", dict(reason=secret_unlink_reason), 204)
    assert call(admin, links_url+"/"+lu01)["reason"]==secret_unlink_reason
    call(auditor, links_url+"/"+lu01, expect=403)
    expect_any((404, 409), owner, unlink_url, "POST", dict(reason="二重解除"))

    after_u0 = trace_get(reader, u0, depth=4)
    assert assert_trace_shape(after_u0) == ({u0}, set()) and after_u0["truncated"] is False
    after_u1 = trace_get(reader, u1, depth=4)
    assert assert_trace_shape(after_u1) == ({u1, u2}, {lu12}) and after_u1["truncated"] is False

    # 7. MCP get_trace parity with read scope, scope isolation, and revocation.
    call(auditor, f"{proj}/clients", "POST", dict(name="audit-ro", minutes=30, scopes=["read"]), 403)
    ro_main = call(reader, f"{proj}/clients", "POST", dict(name="trace-ro", minutes=30, scopes=["read"]))
    ro_tok = ro_main["token"]
    ro_temp = call(reader, f"{proj}/clients", "POST", dict(name="trace-temp", minutes=30, scopes=["read"]))
    gov_client = call(
        owner,
        f"{proj}/clients",
        "POST",
        dict(name="trace-gov", minutes=30, scopes=["govern"], model="test-v1", issue=solo),
    )

    # Token boundary isolation between /api/projects and /mcp.
    mcp_rpc(owner, "tools/list", expect=401)
    mcp_rpc(reader, "tools/list", expect=401)
    trace_get(ro_tok, solo, expect=401)
    call(ro_tok, links_url, "POST", link_body(u0, u2), 401)
    call(ro_tok, f"{proj}/trace/links/{lu12}/unlink", "POST", dict(reason="client不可"), 401)

    init = mcp_rpc(
        ro_tok,
        "initialize",
        dict(protocolVersion="2025-06-18", capabilities={}, clientInfo=dict(name="trace-test", version="1")),
    )["result"]
    assert "tools" in init["capabilities"]
    mcp_rpc(ro_tok, "notifications/initialized", expect=202)

    ro_tools = {t["name"]: t for t in mcp_rpc(ro_tok, "tools/list")["result"]["tools"]}
    assert "get_trace" in ro_tools, list(ro_tools)
    gov_tools = {t["name"] for t in mcp_rpc(gov_client["token"], "tools/list")["result"]["tools"]}
    assert "get_trace" not in gov_tools
    mcp_tool(gov_client["token"], "get_trace", dict(type="issue", id=solo, depth=1, direction="both"), 403)

    for target in (solo, chain[0], chain[2], chain[5], cyc[0], u0, u1):
        rest_d1 = trace_get(reader, target, depth=1, direction="both")
        mcp_d1 = mcp_tool(ro_tok, "get_trace", dict(type="issue", id=target, depth=1, direction="both"))
        assert mcp_d1 == rest_d1, (target, mcp_d1, rest_d1)

    for d in (2, 3, 4):
        for target in (chain[0], chain[2], cyc[0]):
            assert mcp_tool(
                ro_tok, "get_trace", dict(type="issue", id=target, depth=d, direction="both")
            ) == trace_get(reader, target, depth=d, direction="both")

    # If single-direction values are advertised on get_trace's inputSchema, verify directional filtering & parity.
    dir_enum = (
        ro_tools["get_trace"]
        .get("inputSchema", {})
        .get("properties", {})
        .get("direction", {})
        .get("enum")
    )
    if isinstance(dir_enum, list) and "both" in dir_enum and len(dir_enum) == 3:
        single_dirs = [d for d in dir_enum if d != "both"]
        dir_sets = []
        for d_name in single_dirs:
            r_dir = trace_get(reader, chain[2], depth=1, direction=d_name)
            m_dir = mcp_tool(ro_tok, "get_trace", dict(type="issue", id=chain[2], depth=1, direction=d_name))
            assert m_dir == r_dir
            nset_dir, _ = assert_trace_shape(r_dir)
            dir_sets.append(frozenset(nset_dir))
        assert set(dir_sets) == {
            frozenset({chain[2], chain[3]}),
            frozenset({chain[1], chain[2]}),
        }, (single_dirs, dir_sets)

    mcp_tool(ro_tok, "get_trace", dict(type="issue", id=foreign1, depth=1, direction="both"), 404)
    mcp_tool(ro_tok, "get_trace", dict(type="issue", id=uid(), depth=1, direction="both"), 404)
    mcp_tool(ro_tok, "get_trace", dict(type="issue", id=solo, depth=0, direction="both"), 400)
    mcp_tool(ro_tok, "get_trace", dict(type="issue", id=solo, depth=5, direction="both"), 400)
    mcp_tool(ro_tok, "get_trace", dict(type="issue", id=solo, depth=1, direction="invalid"), 400)
    mcp_tool(ro_tok, "get_trace", dict(type="unknown", id=solo, depth=1, direction="both"), (400, 404))

    call(reader, f"{proj}/clients/{ro_temp['client']['id']}", "DELETE", expect=204)
    mcp_rpc(ro_temp["token"], "tools/list", expect=401)

    # 8. Audit confidentiality on /trace/issue/{id} and tamper-evident journal export.
    call(auditor, f"{proj}/issues", expect=403)
    call(auditor, f"{proj}/issues/{chain[2]}", expect=403)

    for target, depth in [(solo, 1), (chain[0], 4), (chain[2], 1), (chain[2], 3), (cyc[0], 3), (u0, 2), (u1, 2)]:
        read_doc = trace_get(reader, target, depth=depth)
        audit_doc = trace_get(auditor, target, depth=depth)
        read_nodes, read_links = assert_trace_shape(read_doc, restricted=False)
        audit_nodes, audit_links = assert_trace_shape(audit_doc, restricted=True)
        assert audit_nodes == read_nodes and audit_links == read_links
        assert audit_doc["truncated"] == read_doc["truncated"]
        assert sorted(audit_doc["links"], key=lambda x: x["id"]) == sorted(
            read_doc["links"], key=lambda x: x["id"]
        )
        read_by_id = {n["id"]: n for n in read_doc["nodes"]}
        for an in audit_doc["nodes"]:
            rn = read_by_id[an["id"]]
            r_extra = {k for k, v in rn.items() if v is not None} - {"type", "id", "availability"}
            a_extra = {k for k, v in an.items() if v is not None} - {"type", "id", "availability"}
            assert not a_extra or a_extra < r_extra, (an, rn)
        audit_dump = json.dumps(audit_doc, ensure_ascii=False)
        for secret in secrets:
            assert secret not in audit_dump, secret

    export = call(auditor, f"{proj}/journal/export", "POST")
    rows = export["rows"]
    assert rows and all(a["entry"]["previous"] == b["digest"] for a, b in zip(rows, rows[1:]))
    export_dump = json.dumps(export, ensure_ascii=False)
    for secret in (*secrets, owner, admin, reader, auditor, ro_tok, ro_temp["token"], gov_client["token"]):
        assert secret not in export_dump

    print(
        "PASS trace auto-registration, links, unlink, depth 1..4, bidirectional, cycle, cross-project, roles, audit restriction and MCP parity",
        flush=True,
    )

    def persisted():
        rest_chain = trace_get(reader, chain[2], depth=3)
        assert assert_trace_shape(rest_chain) == (set(chain), set(chain_links))
        assert rest_chain["truncated"] is False
        assert mcp_tool(
            ro_tok, "get_trace", dict(type="issue", id=chain[2], depth=1, direction="both")
        ) == trace_get(reader, chain[2], depth=1)

        audit_after = trace_get(auditor, cyc[0], depth=3)
        assert assert_trace_shape(audit_after, restricted=True) == (set(cyc), set(cyc_links))
        audit_dump_after = json.dumps(audit_after, ensure_ascii=False)
        assert all(s not in audit_dump_after for s in secrets)

        assert assert_trace_shape(trace_get(reader, u0, depth=4)) == ({u0}, set())
        call(writer, links_url, "POST", link_body(u0, u1), 403)
        trace_get(owner, foreign1, project=proj, expect=404)
        print("PASS trace graph, unlink, audit restriction and MCP parity after restart", flush=True)

    return persisted
