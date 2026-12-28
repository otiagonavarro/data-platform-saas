"""Suíte do blueprint: instalação limpa, sem demo, configurada pelo assistente de setup."""

import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="lakeforge-bp-"))
os.environ["LF_DATA_DIR"] = str(ROOT / "app-data")
os.environ["LF_SCHEDULER"] = "0"
os.environ["LF_SEED_DEMO"] = "0"
os.environ["LF_SETUP_TOKEN"] = "token-de-setup-do-cliente"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def postgres():
    """Sobe um PostgreSQL efêmero se os binários existirem; senão os testes de banco são pulados."""
    if not (shutil.which("initdb") and shutil.which("pg_ctl")):
        pytest.skip("PostgreSQL não disponível nesta máquina")
    data = ROOT / "pg"
    sock = Path(tempfile.mkdtemp(prefix="pgsock-"))
    port = "55439"
    init = subprocess.run(["initdb", "-D", str(data), "-U", "lf", "--auth=trust"], capture_output=True, text=True)
    if init.returncode:
        pytest.skip(f"initdb falhou nesta máquina: {init.stderr.strip().splitlines()[-1]}")
    subprocess.run(["pg_ctl", "-D", str(data), "-o", f"-p {port} -k {sock} -c listen_addresses=localhost", "-w", "start"],
                   check=True, capture_output=True)
    time.sleep(0.5)
    sql = """
    CREATE TABLE public.clientes (id int primary key, nome text, atualizado_em timestamp);
    INSERT INTO public.clientes VALUES (1,'Ana','2026-01-01'),(2,'Bruno','2026-01-02'),(3,'Carla','2026-01-03');
    """
    subprocess.run(["psql", "-h", "localhost", "-p", port, "-U", "lf", "-d", "postgres", "-c", sql], check=True, capture_output=True)
    yield {"host": "localhost", "port": int(port), "database": "postgres", "user": "lf"}
    subprocess.run(["pg_ctl", "-D", str(data), "-m", "immediate", "stop"], capture_output=True)
