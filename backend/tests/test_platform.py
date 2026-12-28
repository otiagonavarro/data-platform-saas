import time


def sql(client, headers, text, **extra):
    return client.post("/api/sql/execute", json={"sql": text, **extra}, headers=headers)


def test_login_rejects_bad_password(client):
    r = client.post("/api/auth/login", json={"email": "admin@lakeforge.dev", "password": "errada"})
    assert r.status_code == 401


def test_requires_auth(client):
    assert client.get("/api/home").status_code == 401


def test_catalog_tree_has_medallion(client, admin):
    tree = client.get("/api/catalog/tree", headers=admin).json()
    demo = next(c for c in tree if c["name"] == "demo")
    schemas = {s["name"]: s for s in demo["schemas"]}
    assert {"bronze", "silver", "gold"} <= set(schemas)
    assert schemas["gold"]["layer"] == "gold"
    assert "landing" in schemas["bronze"]["volumes"]


def test_analyst_permissions(client, analyst):
    assert sql(client, analyst, "SELECT count(*) FROM demo.gold.daily_revenue").status_code == 200
    denied = sql(client, analyst, "SELECT * FROM demo.bronze.raw_orders")
    assert denied.status_code == 403
    assert "SELECT" in denied.json()["detail"]
    # analista não escreve em gold, mas tem sandbox no workspace
    assert sql(client, analyst, "CREATE TABLE demo.gold.x AS SELECT 1 AS a").status_code == 403
    assert sql(client, analyst, "CREATE OR REPLACE TABLE workspace.default.minha AS SELECT * FROM demo.gold.daily_revenue LIMIT 5").status_code == 200


def test_analyst_tree_is_filtered(client, analyst):
    tree = client.get("/api/catalog/tree", headers=analyst).json()
    demo = next(c for c in tree if c["name"] == "demo")
    bronze = next(s for s in demo["schemas"] if s["name"] == "bronze")
    assert bronze["tables"] == []


def test_blocked_statements(client, admin):
    for stmt in ("ATTACH '/tmp/x.duckdb' AS x", "INSTALL httpfs", "SET threads = 1"):
        r = sql(client, admin, stmt)
        assert r.status_code in (400, 403), (stmt, r.text)
    r = sql(client, admin, "SELECT * FROM read_csv('/etc/passwd')")
    assert r.status_code == 400


def test_lineage_and_history_are_captured(client, engineer):
    r = sql(client, engineer, "CREATE OR REPLACE TABLE demo.gold.uf_revenue AS SELECT state, sum(amount) AS v FROM demo.silver.orders GROUP BY 1")
    assert r.status_code == 200, r.text
    sql(client, engineer, "INSERT INTO demo.gold.uf_revenue VALUES ('XX', 0)")
    lineage = client.get("/api/catalog/lineage", params={"table": "demo.gold.uf_revenue"}, headers=engineer).json()
    assert {"source": "demo.silver.orders", "target": "demo.gold.uf_revenue"}.items() <= lineage["edges"][0].items()
    hist = sql(client, engineer, "DESCRIBE HISTORY demo.gold.uf_revenue").json()
    ops = [row[3] for row in hist["rows"]]
    assert ops == ["INSERT", "CREATE OR REPLACE TABLE AS SELECT"]
    detail = client.get("/api/catalog/tables/demo.gold.uf_revenue", headers=engineer).json()
    assert detail["meta"]["owner"] == "engenharia@lakeforge.dev"
    assert detail["meta"]["layer"] == "gold"


def test_grant_via_sql(client, admin, analyst):
    assert sql(client, analyst, "SELECT * FROM demo.bronze.raw_products").status_code == 403
    assert sql(client, admin, "GRANT SELECT ON TABLE demo.bronze.raw_products TO `analista@lakeforge.dev`").status_code == 200
    assert sql(client, analyst, "SELECT * FROM demo.bronze.raw_products").status_code == 200
    grants = sql(client, admin, "SHOW GRANTS ON TABLE demo.bronze.raw_products").json()["rows"]
    assert any(g[0] == "analista@lakeforge.dev" for g in grants)
    sql(client, admin, "REVOKE SELECT ON TABLE demo.bronze.raw_products FROM `analista@lakeforge.dev`")
    assert sql(client, analyst, "SELECT * FROM demo.bronze.raw_products").status_code == 403


def test_create_and_drop_catalog(client, engineer):
    assert sql(client, engineer, "CREATE CATALOG finance").status_code == 200
    assert sql(client, engineer, "CREATE TABLE finance.default.t AS SELECT 1 AS a").status_code == 200
    assert sql(client, engineer, "DROP CATALOG finance").status_code == 400  # não vazio
    assert sql(client, engineer, "DROP CATALOG finance CASCADE").status_code == 200
    assert sql(client, engineer, "CREATE CATALOG main").status_code == 400  # reservado


def test_notebook_python_and_sql(client, engineer):
    nb = client.post("/api/notebooks", json={"name": "teste", "folder": "/Users/eng"}, headers=engineer).json()
    cells = client.put(f"/api/notebooks/{nb['id']}/cells", headers=engineer, json=[
        {"language": "python", "source": "x = 21\nprint('olá')\nx * 2"},
        {"language": "sql", "source": "SELECT 1 AS um"},
        {"language": "python", "source": "%sql\nSELECT 2 AS dois"},
        {"language": "python", "source": "df = lf.table('demo.gold.daily_revenue')\ndisplay(df.head(3))\nlen(_sqldf)"},
        {"language": "python", "source": "1/0"},
    ]).json()["cells"]
    run = lambda c: client.post(f"/api/notebooks/{nb['id']}/cells/{c['id']}/run", json={}, headers=engineer).json()
    first = run(cells[0])
    assert first["status"] == "success"
    assert first["outputs"][0] == {"type": "stream", "text": "olá\n"}
    assert first["outputs"][1] == {"type": "text", "text": "42"}
    assert run(cells[1])["outputs"][0]["rows"] == [[1]]
    assert run(cells[2])["outputs"][0]["columns"][0]["name"] == "dois"
    fourth = run(cells[3])
    assert fourth["outputs"][0]["type"] == "table" and fourth["outputs"][0]["row_count"] == 3
    assert fourth["outputs"][1]["text"] == "1"
    err = run(cells[4])
    assert err["status"] == "error" and err["outputs"][-1]["ename"] == "ZeroDivisionError"
    exported = client.get(f"/api/notebooks/{nb['id']}/export", headers=engineer).text
    assert "# COMMAND ----------" in exported and "# MAGIC %sql" in exported


def test_job_runs_dag(client, engineer):
    jobs = client.get("/api/jobs", headers=engineer).json()
    job = next(j for j in jobs if j["name"] == "Refresh diário medallion")
    run_id = client.post(f"/api/jobs/{job['id']}/run", headers=engineer).json()["run_id"]
    deadline = time.time() + 60
    while time.time() < deadline:
        run = client.get(f"/api/runs/{run_id}", headers=engineer).json()
# sourcery skip: no-conditionals-in-tests
        if run["status"] in ("SUCCESS", "FAILED", "CANCELED"):
            break
        time.sleep(0.5)
    assert run["status"] == "SUCCESS", [(t["task_key"], t["status"], t["error"], t["log"]) for t in run["task_runs"]]  # pyright: ignore[reportPossiblyUnboundVariable]
    assert {t["status"] for t in run["task_runs"]} == {"SUCCESS"}  # pyright: ignore[reportPossiblyUnboundVariable]
    clusters = client.get("/api/compute/clusters", params={"include_job": True}, headers=engineer).json()
    job_cluster = next(c for c in clusters if c["name"] == f"job-{job['id']}-run-{run_id}")
    assert job_cluster["state"] == "TERMINATED"


def test_job_rejects_cycle(client, engineer):
    r = client.post("/api/jobs", headers=engineer, json={"name": "ciclo", "tasks": [
        {"key": "a", "type": "sql", "sql": "SELECT 1", "depends_on": ["b"]},
        {"key": "b", "type": "sql", "sql": "SELECT 1", "depends_on": ["a"]},
    ]})
    assert r.status_code == 400 and "ciclo" in r.json()["detail"]


def test_quality_rule_detects_violation(client, engineer):
    r = client.post("/api/quality/rules", headers=engineer, json={
        "table_name": "demo.bronze.raw_orders", "name": "status limpo", "rule_type": "accepted_values",
        "column": "status", "params": {"values": ["delivered", "shipped", "canceled", "returned"]},
    })
    assert r.status_code == 200, r.text
    assert r.json()["latest"]["passed"] is False
    bad = client.post("/api/quality/rules", headers=engineer, json={
        "table_name": "demo.silver.orders", "name": "x", "rule_type": "not_null", "column": "nao_existe"})
    assert bad.status_code == 400


def test_volume_upload_and_ingest(client, engineer):
    csv = b"id,cidade\n1,Recife\n2,Natal\n"
    up = client.post("/api/catalog/volumes/demo/bronze/landing/files", headers=engineer,
                     files={"file": ("cidades.csv", csv, "text/csv")})
    assert up.status_code == 200, up.text
    path = up.json()["path"]
    preview = client.get("/api/ingest/preview", params={"path": path}, headers=engineer).json()
    assert [c["name"] for c in preview["schema"]] == ["id", "cidade"]
    loaded = client.post("/api/ingest/load", headers=engineer, json={"path": path, "table": "demo.bronze.cidades"}).json()
    assert loaded["row_count"] == 2
    cols = [c["name"] for c in client.get("/api/catalog/tables/demo.bronze.cidades", headers=engineer).json()["columns"]]
    assert cols == ["id", "cidade", "_source_file", "_ingested_at"]


def test_personal_access_token(client, engineer):
    tok = client.post("/api/auth/tokens", json={"name": "ci"}, headers=engineer).json()["token"]
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"})
    assert me.json()["email"] == "engenharia@lakeforge.dev"


def test_dashboard_widgets_return_data(client, analyst):
    dash = client.get("/api/dashboards", headers=analyst).json()[0]
    full = client.get(f"/api/dashboards/{dash['id']}", headers=analyst).json()
    for w in full["widgets"]:
        data = client.get(f"/api/dashboards/{dash['id']}/widgets/{w['id']}/data", headers=analyst).json()
        assert "error" not in data, (w["title"], data)
        assert data["rows"]


def test_admin_only_endpoints(client, analyst, admin):
    assert client.get("/api/admin/audit", headers=analyst).status_code == 403
    log = client.get("/api/admin/audit", headers=admin).json()
    assert any(e["action"] == "login" for e in log)
