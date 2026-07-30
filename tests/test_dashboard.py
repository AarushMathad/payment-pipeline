def test_dashboard_page(client):
    response = client.get("/dashboard")
    assert response.status_code == 200
    assert "Payment Pipeline" in response.text
    assert "/ops/snapshot" in response.text
    assert "/ops/demo/duplicate-key" in response.text


def test_ops_snapshot_shape(client):
    response = client.get("/ops/snapshot")
    assert response.status_code == 200
    data = response.json()
    assert set(data.keys()) == {"health", "faults", "diffs"}
    assert "status" in data["health"]
    assert "authorized_faults" in data["health"]
    assert isinstance(data["faults"], list)
    assert isinstance(data["diffs"], list)


def test_demo_duplicate_key_trace(client):
    response = client.post("/ops/demo/duplicate-key?n=20")
    assert response.status_code == 200
    data = response.json()
    assert data["demo"] == "duplicate_key"
    assert data["load"]["exactly_one_payment"] is True
    phases = [s["phase"] for s in data["steps"]]
    assert "idempotency" in phases
    assert "ledger" in phases
    assert "reconciliation" in phases
    assert data["snapshot"]["payment"]["state"] == "captured"
    assert len(data["snapshot"]["journal_lines"]) == 2


def test_demo_stuck_and_diagnose(client):
    stuck = client.post("/ops/demo/stuck").json()
    assert stuck["demo"] == "stuck"
    dropped = client.post("/ops/demo/dropped").json()
    assert dropped["demo"] == "dropped"

    snap = client.get("/ops/snapshot").json()
    assert snap["health"]["authorized_faults"] >= 2

    diag = client.post("/ops/demo/reconcile").json()
    assert diag["demo"] == "reconcile"
    assert diag["title"] == "Diagnose"
    assert len(diag["steps"][0]["data"]["faults"]) >= 2


def test_agent_fix_stream_emits_thoughts(client):
    client.post("/ops/demo/stuck")
    client.post("/ops/demo/dropped")

    with client.stream("GET", "/ops/agent/fix-stream") as response:
        assert response.status_code == 200
        body = "".join(response.iter_text())

    assert "event: thought" in body
    assert "event: action" in body
    assert "event: done" in body
    assert "get_system_health" in body

    after = client.get("/ops/snapshot").json()
    assert after["health"]["authorized_faults"] == 0

