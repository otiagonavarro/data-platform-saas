import sqlite3
import subprocess
from pathlib import Path

ADMIN = {"name": "Maria Admin", "email": "maria@acme.com.br", "password": "SenhaForte#2026"}
TOKEN_HEADER = {"X-Setup-Token": "token-de-setup-do-cliente"}
STATE: dict = {}


def h():
    return {"Authorization": f"Bearer {STATE['token']}"}


def sql(client, text, headers=None):
    return client.post("/api/sql/execute", json={"sql": text}, headers=headers or h())


def test_01_fresh_install_requires_setup(client):
    st = client.get("/api/setup/status").json()
    assert st["needs_setup"] is True and st["requires_token"] is True
    presets = client.get("/api/setup/presets").json()
    assert set(presets["targets"]) == {"on_premise", "aws", "azure", "gcp"}
    assert "bedrock" in presets["targets"]["aws"]["ai_providers"]
    assert client.get("/api/home").status_code == 401


def _setup_body(root: Path):
    return {
        "organization": {"name": "ACME Varejo", "domain": "acme.com.br"},
        "admin": ADMIN,
        "deployment": {"target": "aws", "region": "sa-east-1", "environment": "production"},
        "storage_path": str(root / "ebs-volume"),
        "catalog": {"name": "acme", "medallion": True},
        "ai": {"provider": "bedrock", "region": "sa-east-1"},
    }


def test_02_setup_needs_token_and_valid_input(client, root):
    assert client.post("/api/setup", json=_setup_body(root)).status_code == 403
    weak = {**_setup_body(root), "admin": {**ADMIN, "password": "curta"}}
    assert client.post("/api/setup", json=weak, headers=TOKEN_HEADER).status_code == 400
    other_domain = {**_setup_body(root), "admin": {**ADMIN, "email": "maria@gmail.com"}}
    assert client.post("/api/setup", json=other_domain, headers=TOKEN_HEADER).status_code == 400


def test_03_setup_configures_platform(client, root):
    r = client.post("/api/setup", json=_setup_body(root), headers=TOKEN_HEADER)
    assert r.status_code == 200, r.text
    STATE["token"] = r.json()["token"]
    assert client.post("/api/setup", json=_setup_body(root), headers=TOKEN_HEADER).status_code == 409
    assert (root / "ebs-volume" / "catalogs" / "acme.duckdb").exists()
    tree = client.get("/api/catalog/tree", headers=h()).json()
    acme = next(c for c in tree if c["name"] == "acme")
    assert {s["name"] for s in acme["schemas"]} >= {"bronze", "silver", "gold"}
    assert "landing" in next(s for s in acme["schemas"] if s["name"] == "bronze")["volumes"]
    assert all(c["name"] != "demo" for c in tree)
    cfg = client.get("/api/admin/config", headers=h()).json()["settings"]
    assert cfg["deployment"]["target"] == "aws"
    assert cfg["ai"]["provider"] == "bedrock" and cfg["ai"]["model"] == "anthropic.claude-opus-5-5"
    assert cfg["organization"]["setup_completed"] is True
    clusters = client.get("/api/compute/clusters", headers=h()).json()
    assert [c["kind"] for c in clusters] == ["sql_warehouse"]
    assert sql(client, "CREATE TABLE acme.silver.t AS SELECT 1 AS a").status_code == 200


def test_04_second_managed_location_and_catalog_placement(client, root):
    r = client.post("/api/admin/locations", headers=h(), json={
        "name": "ssd-rapido", "purpose": "managed", "type": "local", "url": str(root / "nvme")})
    assert r.status_code == 200, r.text
    assert sql(client, "CREATE CATALOG financeiro MANAGED LOCATION 'ssd-rapido'").status_code == 200
    assert (root / "nvme" / "catalogs" / "financeiro.duckdb").exists()
    bad = client.post("/api/admin/locations", headers=h(), json={"name": "x", "purpose": "managed", "type": "s3", "url": "s3://b"})
    assert bad.status_code == 400
    # recarregar o motor mantém os catálogos em locais diferentes
    reloaded = client.post("/api/admin/engine/reload", headers=h()).json()
    assert {"acme", "financeiro"} <= set(reloaded["catalogs"])


def test_05_external_location_ingestion(client, root):
    share = root / "nfs-share" / "vendas"
    share.mkdir(parents=True)
    (share / "jan.csv").write_text("pedido,valor\n1,10.5\n2,20\n")
    (share / "fev.csv").write_text("pedido,valor\n3,7\n")
    loc = client.post("/api/admin/locations", headers=h(), json={
        "name": "nfs-erp", "purpose": "external", "type": "local", "url": str(root / "nfs-share")}).json()
    tested = client.post(f"/api/admin/locations/{loc['id']}/test", headers=h()).json()
    assert tested["last_test_ok"] is True, tested
    objs = client.get("/api/ingest/browse", params={"location_id": loc["id"]}, headers=h()).json()["objects"]
    assert {o["path"] for o in objs} == {"vendas/jan.csv", "vendas/fev.csv"}
    src = {"source": "storage", "location_id": loc["id"], "object": "vendas/*.csv"}
    prev = client.post("/api/ingest/external/preview", headers=h(), json=src).json()
    assert [c["name"] for c in prev["schema"]] == ["pedido", "valor"]
    ran = client.post("/api/ingest/external/run", headers=h(), json={**src, "target": "acme.bronze.vendas"}).json()
    assert ran["rows_loaded"] == 3 and ran["row_count"] == 3
    lineage = client.get("/api/catalog/lineage", params={"table": "acme.bronze.vendas"}, headers=h()).json()
    assert lineage["edges"][0]["source"] == "external:storage:nfs-erp/vendas/*.csv"
    assert client.post("/api/ingest/external/preview", headers=h(), json={**src, "object": "../../etc/passwd"}).status_code == 400
    STATE["loc"] = loc["id"]


def test_06_scheduled_ingestion_job(client):
    r = client.post("/api/ingest/external/schedule", headers=h(), json={
        "source": "storage", "location_id": STATE["loc"], "object": "vendas/*.csv", "target": "acme.bronze.vendas_agendadas",
        "job_name": "Ingestão diária de vendas", "cron": "0 5 * * *"})
    assert r.status_code == 200, r.text
    job_id = r.json()["job_id"]
    run_id = client.post(f"/api/jobs/{job_id}/run", headers=h()).json()["run_id"]
    import time

    for _ in range(60):
        run = client.get(f"/api/runs/{run_id}", headers=h()).json()
        if run["status"] in ("SUCCESS", "FAILED"):
            break
        time.sleep(0.3)
    assert run["status"] == "SUCCESS", run["task_runs"]  # pyright: ignore[reportPossiblyUnboundVariable]
    assert "3 linhas extraídas" in run["task_runs"][0]["log"]  # pyright: ignore[reportPossiblyUnboundVariable]


def test_07_postgres_connection_incremental(client, postgres):
    conn = client.post(
        "/api/admin/connections",
        headers=h(),
        json={
            "name": "erp-postgres",
            "type": "postgres",
            "options": dict(postgres.items()),
            "password": "nao-usada",
        },
    ).json()
    tested = client.post(f"/api/admin/connections/{conn['id']}/test", headers=h()).json()
    assert tested["last_test_ok"] is True, tested["last_test_message"]
    tables = client.get("/api/ingest/tables", params={"connection_id": conn["id"]}, headers=h()).json()["tables"]
    assert "public.clientes" in tables
    base = {"source": "connection", "connection_id": conn["id"], "object": "public.clientes", "target": "acme.bronze.clientes"}
    first = client.post("/api/ingest/external/run", headers=h(), json=base).json()
    assert first["rows_loaded"] == 3, first
    subprocess.run(["psql", "-h", "localhost", "-p", str(postgres["port"]), "-U", "lf", "-d", "postgres", "-c",
                    "INSERT INTO clientes VALUES (4,'Diego','2026-02-01')"], check=True, capture_output=True)
    inc = client.post("/api/ingest/external/run", headers=h(), json={**base, "mode": "append", "incremental_column": "atualizado_em"}).json()
    assert inc["rows_loaded"] == 1 and inc["row_count"] == 4, inc
    raw = client.get("/api/admin/connections", headers=h()).json()[0]
    assert "credentials" not in raw and raw["credential_fields"] == ["password"]


def test_08_security_policy_and_users(client):
    assert client.post("/api/admin/users", headers=h(), json={
        "email": "joao@outra.com", "name": "João", "password": "SenhaForte#2026", "role": "engineer"}).status_code == 400
    r = client.post("/api/admin/users", headers=h(), json={
        "email": "joao@acme.com.br", "name": "João", "password": "SenhaForte#2026", "role": "engineer"})
    assert r.status_code == 200, r.text
    client.post("/api/admin/users", headers=h(), json={
        "email": "bia@acme.com.br", "name": "Bia", "password": "SenhaForte#2026", "role": "analyst"})
    login = client.post("/api/auth/login", json={"email": "joao@acme.com.br", "password": "SenhaForte#2026"}).json()
    STATE["eng"] = {"Authorization": f"Bearer {login['token']}"}
    login = client.post("/api/auth/login", json={"email": "bia@acme.com.br", "password": "SenhaForte#2026"}).json()
    STATE["analyst"] = {"Authorization": f"Bearer {login['token']}"}


def test_09_compute_policy(client):
    r = client.put("/api/admin/config/compute_policy", headers=h(), json={"allowed_sizes": ["XS", "S"], "max_clusters_per_user": 1})
    assert r.status_code == 200, r.text
    eng = STATE["eng"]
    assert client.post("/api/compute/clusters", headers=eng, json={"name": "grande", "size": "L", "start": False}).status_code == 403
    ok = client.post("/api/compute/clusters", headers=eng, json={"name": "pequeno", "size": "S", "start": False})
    assert ok.status_code == 200 and ok.json()["autoterminate_minutes"] == 60
    assert client.post("/api/compute/clusters", headers=eng, json={"name": "outro", "size": "S", "start": False}).status_code == 403
    assert client.post("/api/compute/clusters", headers=STATE["analyst"], json={"name": "a", "size": "S", "start": False}).status_code == 403


def test_10_volume_and_staging_permissions(client, root):
    analyst = STATE["analyst"]
    landing = root / "ebs-volume" / "volumes" / "acme" / "bronze" / "landing"
    (landing / "x.csv").write_text("a\n1\n")
    assert sql(client, "SELECT * FROM read_csv_auto('/Volumes/acme/bronze/landing/x.csv')", analyst).status_code == 403
    assert sql(client, "SELECT * FROM read_csv_auto('/Volumes/acme/bronze/landing/x.csv')").status_code == 200
    assert sql(client, "SELECT * FROM read_parquet('/Volumes/_staging/qualquer.parquet')").status_code == 403


def test_11_ai_settings_are_masked_and_encrypted(client, root):
    r = client.put("/api/admin/config/ai", headers=h(), json={"provider": "anthropic", "api_key": "sk-ant-teste-123"})
    assert r.status_code == 200 and r.json()["api_key"] == "" and r.json()["has_api_key"] is True
    raw = sqlite3.connect(root / "app-data" / "metastore.db").execute("SELECT value FROM platform_settings WHERE key='ai'").fetchone()[0]
    assert "sk-ant-teste-123" not in raw and "enc:" in raw
    keep = client.put("/api/admin/config/ai", headers=h(), json={"provider": "anthropic", "model": "claude-opus-5-5"}).json()
    assert keep["has_api_key"] is True  # campo vazio mantém a chave
    status = client.get("/api/assistant/status", headers=STATE["analyst"]).json()
    assert status == {"enabled": True, "provider": "anthropic", "model": "claude-opus-5-5", "provider_label": "Claude API (Anthropic)"}
    client.put("/api/admin/config/ai", headers=h(), json={"provider": "disabled"})
    assert client.post("/api/assistant/sql", headers=h(), json={"prompt": "x"}).status_code == 503
    client.put("/api/admin/secrets", headers=h(), json={"scope": "erp", "key": "token", "value": "segredo-123"})
    raw = sqlite3.connect(root / "app-data" / "metastore.db").execute("SELECT value FROM secrets").fetchone()[0]
    assert raw.startswith("enc:")


def test_12_backup(client, root):
    loc = client.post("/api/admin/locations", headers=h(), json={
        "name": "backup-nfs", "purpose": "external", "type": "local", "url": str(root / "backup-share")})
    (root / "backup-share").mkdir(exist_ok=True)
    lid = loc.json()["id"]
    assert client.put("/api/admin/config/backup", headers=h(), json={"enabled": True, "location_id": lid, "retain": 2}).status_code == 200
    for _ in range(3):
        r = client.post("/api/admin/backups", headers=h())
        assert r.status_code == 200, r.text
        import time
        time.sleep(1.1)
    dirs = sorted((root / "backup-share" / "lakeforge-backups").iterdir())
    assert len(dirs) == 2  # retenção
    latest = dirs[-1]
    assert (latest / "catalogs" / "acme.duckdb").exists() and (latest / "catalogs" / "financeiro.duckdb").exists()
    assert (latest / "metastore.db").exists() and (latest / "manifest.json").exists()
    import duckdb

    con = duckdb.connect(str(latest / "catalogs" / "acme.duckdb"), read_only=True)
    assert con.execute("SELECT count(*) FROM bronze.vendas").fetchone()[0] == 3  # pyright: ignore[reportOptionalSubscript]
    con.close()
    assert client.delete(f"/api/admin/locations/{lid}", headers=h()).status_code == 400


def test_13_readiness(client):
    data = client.get("/api/admin/readiness", headers=h()).json()
    by_id = {i["id"]: i for i in data["items"]}
    assert by_id["secret_key"]["status"] == "fail"  # produção sem LF_SECRET_KEY
    assert by_id["backup"]["status"] == "ok"
    assert by_id["domains"]["status"] == "ok"
    assert by_id["demo"]["status"] == "ok"
    assert client.get("/api/admin/readiness", headers=STATE["eng"]).status_code == 403


def test_14_connection_failure_is_reported(client):
    conn = client.post("/api/admin/connections", headers=h(), json={
        "name": "pg-indisponivel", "type": "postgres", "options": {"host": "127.0.0.1", "port": 1, "database": "x", "user": "y"},
        "password": "z"}).json()
    tested = client.post(f"/api/admin/connections/{conn['id']}/test", headers=h()).json()
    assert tested["last_test_ok"] is False and "Falha ao conectar" in tested["last_test_message"]
    assert client.get("/api/admin/connections", headers=STATE["eng"]).status_code == 403
    sources = client.get("/api/ingest/sources", headers=STATE["analyst"]).json()
    assert sources["locations"] == [] and sources["connections"] == []  # analistas não usam origens por padrão
