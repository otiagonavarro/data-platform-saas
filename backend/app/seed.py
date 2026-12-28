"""Ambiente de demonstração: um lakehouse medallion de e-commerce, pronto para explorar."""

import csv
import logging
import random
from datetime import timedelta

from sqlalchemy import func, select

from .config import settings
from .db import SessionLocal
from .engine import lakehouse  # pyright: ignore[reportMissingImports]
from .models import (
    StorageLocation,
    Cell,
    Cluster,
    Dashboard,
    Experiment,
    Grant,
    Job,
    JobTask,
    MLRun,
    ModelVersion,
    Notebook,
    QualityRule,
    RegisteredModel,
    SavedQuery,
    Secret,
    User,
    Widget,
    utcnow,
)
from .security import hash_password
from .services import compute, platform, quality  # pyright: ignore[reportMissingImports]
from .services import governance as gov  # pyright: ignore[reportMissingImports]
from .services.sql import run_sql  # pyright: ignore[reportMissingImports]

log = logging.getLogger("lakeforge.seed")

DEMO_PASSWORD = "lakeforge123"

BRONZE_SQL = """
SELECT setseed(0.42);
CREATE SCHEMA IF NOT EXISTS demo.bronze;
CREATE SCHEMA IF NOT EXISTS demo.silver;
CREATE SCHEMA IF NOT EXISTS demo.gold;
CREATE OR REPLACE TABLE demo.bronze.raw_customers AS
SELECT i AS customer_id,
       ['Ana','Bruno','Carla','Diego','Elisa','Fábio','Gabriela','Heitor','Iara','João','Karen','Lucas','Marina','Nuno','Olga','Paulo'][1 + (i % 16)]
         || ' ' || ['Silva','Souza','Lima','Costa','Rocha','Alves','Melo','Dias'][1 + ((i * 7) % 8)] AS name,
       'cliente' || i || '@example.com' AS email,
       ['SP','RJ','MG','RS','PR','BA','PE','SC'][1 + ((i * 3) % 8)] AS state,
       DATE '2024-01-01' + CAST(floor(random() * 600) AS INTEGER) AS signup_date,
       CASE WHEN i % 41 = 0 THEN NULL ELSE ['varejo','premium','corporativo'][1 + (i % 3)] END AS segment
FROM range(1, 801) t(i);
CREATE OR REPLACE TABLE demo.bronze.raw_products AS
SELECT i AS product_id,
       ['Fone','Teclado','Mouse','Monitor','Cadeira','Mesa','Luminária','Mochila','Webcam','Caixa de som'][1 + (i % 10)] || ' ' || chr(CAST(65 + (i % 26) AS INTEGER)) || i AS product_name,
       ['eletrônicos','periféricos','periféricos','eletrônicos','móveis','móveis','casa','acessórios','periféricos','eletrônicos'][1 + (i % 10)] AS category,
       round(29.9 + random() * 1800, 2) AS list_price
FROM range(1, 41) t(i);
CREATE OR REPLACE TABLE demo.bronze.raw_orders AS
SELECT i AS order_id,
       CASE WHEN i % 397 = 0 THEN NULL ELSE 1 + CAST(floor(random() * 800) AS INTEGER) END AS customer_id,
       1 + CAST(floor(random() * 40) AS INTEGER) AS product_id,
       1 + CAST(floor(random() * 4) AS INTEGER) AS quantity,
       CASE WHEN i % 811 = 0 THEN -1.0 ELSE round(19.9 + random() * 900, 2) END AS unit_price,
       CASE WHEN random() < 0.78 THEN 'delivered' WHEN random() < 0.5 THEN 'shipped'
            WHEN random() < 0.6 THEN 'canceled' ELSE 'returned' END
         || CASE WHEN i % 523 = 0 THEN ' ' ELSE '' END AS status,
       ['web','app','loja'][1 + CAST(floor(random() * 3) AS INTEGER)] AS channel,
       (now() - INTERVAL 1 MINUTE * CAST(floor(random() * 60 * 24 * 180) AS INTEGER))::TIMESTAMP AS order_ts
FROM range(1, 12001) t(i);
"""

SILVER_SQL = """CREATE OR REPLACE TABLE demo.silver.orders AS
SELECT o.order_id, o.customer_id, o.product_id, p.category, o.quantity, o.unit_price,
       round(o.quantity * o.unit_price, 2) AS amount, lower(trim(o.status)) AS status,
       o.channel, o.order_ts, CAST(o.order_ts AS DATE) AS order_date, c.state
FROM demo.bronze.raw_orders o
JOIN demo.bronze.raw_products p USING (product_id)
LEFT JOIN demo.bronze.raw_customers c USING (customer_id)
WHERE o.customer_id IS NOT NULL AND o.unit_price > 0;

CREATE OR REPLACE TABLE demo.silver.customers AS
SELECT customer_id, name, email, state, signup_date, coalesce(segment, 'desconhecido') AS segment
FROM demo.bronze.raw_customers;"""

GOLD_SQL = """CREATE OR REPLACE TABLE demo.gold.daily_revenue AS
SELECT order_date, count(*) AS orders, round(sum(amount), 2) AS revenue, round(avg(amount), 2) AS avg_ticket
FROM demo.silver.orders
WHERE status IN ('delivered', 'shipped')
GROUP BY order_date ORDER BY order_date;

CREATE OR REPLACE TABLE demo.gold.customer_ltv AS
SELECT c.customer_id, c.name, c.state, c.segment, count(o.order_id) AS orders,
       round(coalesce(sum(o.amount), 0), 2) AS lifetime_value, min(o.order_date) AS first_order, max(o.order_date) AS last_order
FROM demo.silver.customers c
LEFT JOIN demo.silver.orders o ON o.customer_id = c.customer_id AND o.status IN ('delivered', 'shipped')
GROUP BY ALL;

CREATE OR REPLACE TABLE demo.gold.category_performance AS
SELECT category, channel, count(*) AS orders, round(sum(amount), 2) AS revenue,
       round(100.0 * count(*) FILTER (WHERE status = 'returned') / count(*), 2) AS return_rate_pct
FROM demo.silver.orders
GROUP BY ALL ORDER BY revenue DESC;"""

STORES_LOAD_SQL = """CREATE OR REPLACE TABLE demo.bronze.raw_stores AS
SELECT *, now() AS _ingested_at FROM read_csv_auto('/Volumes/demo/bronze/landing/stores.csv')"""


def _write_landing_file() -> None:
    root = settings.volumes_dir / "demo" / "bronze" / "landing"
    root.mkdir(parents=True, exist_ok=True)
    rng = random.Random(7)
    cities = [("São Paulo", "SP"), ("Rio de Janeiro", "RJ"), ("Belo Horizonte", "MG"), ("Porto Alegre", "RS"),
              ("Curitiba", "PR"), ("Salvador", "BA"), ("Recife", "PE"), ("Florianópolis", "SC")]
    with (root / "stores.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["store_id", "city", "state", "opened_at", "area_m2"])
        for i in range(1, 25):
            city, uf = cities[i % len(cities)]
            w.writerow([i, city, uf, f"20{18 + i % 6}-0{1 + i % 9}-15", rng.randint(80, 600)])


def _notebook(name: str, folder: str, owner: str, cluster_id: int, cells: list[tuple[str, str]]) -> Notebook:
    return Notebook(name=name, folder=folder, owner=owner, cluster_id=cluster_id,
                    cells=[Cell(position=i, language=lang, source=src.strip()) for i, (lang, src) in enumerate(cells)])


def seed_if_empty() -> None:
    """Modo desenvolvimento (LF_SEED_DEMO=1): pula o setup e sobe com usuários e dados de demonstração."""
    db = SessionLocal()
    try:
        if db.scalar(select(func.count()).select_from(User)):
            return
        log.info("Banco vazio: criando ambiente de demonstração")
        admin = User(email="admin@lakeforge.dev", name="Admin Lakeforge", role="admin", password_hash=hash_password(DEMO_PASSWORD))
        eng = User(email="engenharia@lakeforge.dev", name="Engenharia de Dados", role="engineer", password_hash=hash_password(DEMO_PASSWORD))
        analyst = User(email="analista@lakeforge.dev", name="Analista de BI", role="analyst", password_hash=hash_password(DEMO_PASSWORD))
        db.add_all([admin, eng, analyst])
        loc = StorageLocation(name="gerenciado-padrao", purpose="managed", type="local", url=str(settings.data_dir.resolve()),
                              comment="Diretório de dados da aplicação (modo demonstração)", created_by="sistema")
        db.add(loc)
        db.commit()
        platform.put(db, "storage", {"default_managed_location_id": loc.id}, "sistema", internal=True)
        platform.put(db, "organization", {"name": "Lakeforge Demo", "setup_completed": True}, "sistema", internal=True)
        platform.put(db, "deployment", {"environment": "development"}, "sistema", internal=True)
        seed_demo(db, admin, eng, analyst)
        log.info("Demo pronta. Logins: admin@ / engenharia@ / analista@lakeforge.dev — senha %s", DEMO_PASSWORD)
    finally:
        db.close()


def seed_demo(db, admin: User, eng: User | None = None, analyst: User | None = None) -> None:
    """Cria o catálogo 'demo' (e-commerce medallion) com notebooks, workflows, qualidade, dashboard e ML."""
    eng = eng or admin
    analyst = analyst or admin
    lh = lakehouse()
    for cat, comment in (("workspace", "Catálogo padrão e sandbox de análises"), ("demo", "E-commerce de demonstração em arquitetura medallion")):
        if not lh.has_catalog(cat):
            run_sql(db, admin, f"CREATE CATALOG {cat} COMMENT '{comment}'", source="seed", record_history=False)
    _write_landing_file()
    run_sql(db, admin, BRONZE_SQL, source="seed", record_history=False)
    gov.ensure_meta(db, "volume", "demo.bronze.landing", admin.email, "Arquivos brutos recebidos de sistemas de origem")
    run_sql(db, admin, STORES_LOAD_SQL, source="ingest", record_history=False)
    run_sql(db, admin, SILVER_SQL, source="seed", record_history=False)
    run_sql(db, admin, GOLD_SQL, source="seed", record_history=False)

    comments = {
        "demo.bronze.raw_orders": "Pedidos como chegam do ERP, sem tratamento",
        "demo.bronze.raw_customers": "Cadastro de clientes extraído do CRM",
        "demo.bronze.raw_products": "Catálogo de produtos",
        "demo.bronze.raw_stores": "Lojas físicas, carregadas do volume landing",
        "demo.silver.orders": "Pedidos limpos e enriquecidos com categoria e UF",
        "demo.silver.customers": "Clientes com segmento padronizado",
        "demo.gold.daily_revenue": "Receita diária de pedidos entregues ou enviados",
        "demo.gold.customer_ltv": "Valor de vida (LTV) por cliente",
        "demo.gold.category_performance": "Receita e devoluções por categoria e canal",
    }
    for full, comment in comments.items():
        meta = gov.ensure_meta(db, "table", full, eng.email)
        meta.comment = comment
        meta.owner = eng.email
    gold_ltv = gov.ensure_meta(db, "table", "demo.gold.customer_ltv", eng.email)
    gold_ltv.tags = {"pii": "nome", "dominio": "clientes"}
    gov.ensure_meta(db, "table", "demo.silver.orders", eng.email).column_comments = {
        "amount": "quantity × unit_price, em BRL", "status": "Normalizado em minúsculas, sem espaços",
    }
    for sch, layer in (("demo.bronze", "bronze"), ("demo.silver", "silver"), ("demo.gold", "gold")):
        m = gov.ensure_meta(db, "schema", sch, eng.email)
        m.layer = layer
    db.add_all([
        Grant(principal="role:engineer", securable_type="catalog", securable_name="demo", privilege="ALL PRIVILEGES", granted_by=admin.email),
        Grant(principal="role:engineer", securable_type="catalog", securable_name="workspace", privilege="ALL PRIVILEGES", granted_by=admin.email),
        Grant(principal="role:analyst", securable_type="schema", securable_name="demo.gold", privilege="SELECT", granted_by=admin.email),
        Grant(principal="role:analyst", securable_type="schema", securable_name="demo.silver", privilege="SELECT", granted_by=admin.email),
        Grant(principal="role:analyst", securable_type="schema", securable_name="workspace.default", privilege="ALL PRIVILEGES", granted_by=admin.email),
    ])
    db.commit()

    # compute
    warehouse = Cluster(name="Warehouse compartilhado", kind="sql_warehouse", size="S", autoterminate_minutes=30, created_by=admin.email)
    eng_cluster = Cluster(name="Cluster de engenharia", kind="all_purpose", size="M", autoterminate_minutes=60, created_by=eng.email)
    db.add_all([warehouse, eng_cluster])
    db.commit()
    for c in (warehouse, eng_cluster):
        compute.log_event(db, c.id, "CREATED", f"Criado por {c.created_by}")
    db.commit()
    compute.start(db, warehouse, admin.email, "Iniciado na configuração inicial")

    # notebooks
    nb_ingest = _notebook("01 · Ingestão bronze", "/Shared/pipelines", eng.email, eng_cluster.id, [
        ("markdown", "# Ingestão bronze\nCarrega arquivos que chegam no volume `landing` para tabelas bronze, sem transformação."),
        ("python", "arquivos = lf.ls('/Volumes/demo/bronze/landing')\nprint(arquivos)"),
        ("sql", "SELECT * FROM read_csv_auto('/Volumes/demo/bronze/landing/stores.csv') LIMIT 10"),
        ("sql", STORES_LOAD_SQL),
    ])
    nb_silver = _notebook("02 · Bronze → Silver", "/Shared/pipelines", eng.email, eng_cluster.id, [
        ("markdown", "# Bronze → Silver\nRemove pedidos sem cliente ou com preço inválido, normaliza status e enriquece com categoria e UF."),
        ("sql", SILVER_SQL),
        ("python", ("pedidos = lf.table('demo.silver.orders')\n"
                   "print(f'{len(pedidos):,} pedidos na silver')\n"
                   "pedidos.groupby('status').size().rename('pedidos').to_frame()")),
    ])
    nb_eda = _notebook("Análise exploratória de receita", "/Users/admin@lakeforge.dev", admin.email, eng_cluster.id, [
        ("markdown", "# Tendência de receita\nAjusta uma tendência linear à receita diária e registra o resultado como um run de ML."),
        ("python", ("import numpy as np\n\n"
                   "receita = lf.table('demo.gold.daily_revenue')\n"
                   "receita['dia'] = range(len(receita))\n"
                   "coef = np.polyfit(receita['dia'], receita['revenue'], 1)\n"
                   "previsto = np.polyval(coef, receita['dia'])\n"
                   "rmse = float(np.sqrt(((receita['revenue'] - previsto) ** 2).mean()))\n"
                   "print(f'inclinação: {coef[0]:.2f} BRL/dia · RMSE: {rmse:.2f}')")),
        ("python", ("lf.start_run('previsao-receita', 'tendencia-linear', modelo='polyfit', grau=1)\n"
                   "lf.log_metrics({'rmse': rmse, 'inclinacao': float(coef[0])})\n"
                   "lf.end_run()")),
        ("python", "display(receita.tail(14))"),
    ])
    db.add_all([nb_ingest, nb_silver, nb_eda])
    db.commit()

    # workflows
    job = Job(
        name="Refresh diário medallion", owner=eng.email, cluster_id=None, schedule_cron="0 6 * * *", schedule_enabled=True,
        description="Ingestão bronze → limpeza silver → agregados gold, com expectativas de qualidade na silver.",
        tags={"time": "engenharia", "criticidade": "alta"},
    )
    job.tasks = [
        JobTask(key="ingestao_bronze", type="notebook", notebook_id=nb_ingest.id),
        JobTask(key="bronze_para_silver", type="notebook", notebook_id=nb_silver.id, depends_on=["ingestao_bronze"]),
        JobTask(key="qualidade_silver", type="quality", quality_table="demo.silver.orders", depends_on=["bronze_para_silver"]),
        JobTask(key="agregados_gold", type="sql", sql=GOLD_SQL, depends_on=["qualidade_silver"], max_retries=1),
    ]
    job.next_run_at = utcnow().replace(hour=6, minute=0, second=0, microsecond=0) + timedelta(days=1)
    job2 = Job(name="Monitor de qualidade gold", owner=eng.email, schedule_cron="0 * * * *", schedule_enabled=False,
               description="Valida as tabelas gold a cada hora.", tags={"time": "engenharia"})
    job2.tasks = [JobTask(key="qualidade_receita", type="quality", quality_table="demo.gold.daily_revenue")]
    db.add_all([job, job2])

    # qualidade
    rules = [
        QualityRule(table_name="demo.silver.orders", name="order_id único", rule_type="unique", column="order_id", created_by=eng.email),
        QualityRule(table_name="demo.silver.orders", name="cliente obrigatório", rule_type="not_null", column="customer_id", created_by=eng.email),
        QualityRule(table_name="demo.silver.orders", name="valor não negativo", rule_type="range", column="amount", params={"min": 0}, created_by=eng.email),
        QualityRule(table_name="demo.silver.orders", name="status conhecido", rule_type="accepted_values", column="status",
                    params={"values": ["delivered", "shipped", "canceled", "returned"]}, created_by=eng.email),
        QualityRule(table_name="demo.silver.orders", name="dados das últimas 48 h", rule_type="freshness", column="order_ts",
                    params={"max_hours": 48}, severity="warn", created_by=eng.email),
        QualityRule(table_name="demo.bronze.raw_orders", name="cliente presente na origem", rule_type="not_null", column="customer_id",
                    severity="warn", created_by=eng.email),
        QualityRule(table_name="demo.bronze.raw_orders", name="preço positivo na origem", rule_type="range", column="unit_price",
                    params={"min": 0.01}, severity="warn", created_by=eng.email),
        QualityRule(table_name="demo.gold.daily_revenue", name="ao menos 90 dias", rule_type="row_count_min", params={"min": 90}, created_by=eng.email),
        QualityRule(table_name="demo.gold.daily_revenue", name="receita positiva", rule_type="custom_sql",
                    params={"sql": "SELECT count(*) FROM demo.gold.daily_revenue WHERE revenue <= 0"}, created_by=eng.email),
    ]
    db.add_all(rules)
    db.commit()
    for r in rules:
        quality.evaluate(db, admin, r)

    # SQL e dashboards
    db.add_all([
        SavedQuery(name="Top 10 clientes por LTV", owner=analyst.email,
                   sql="SELECT name, state, segment, orders, lifetime_value\nFROM demo.gold.customer_ltv\nORDER BY lifetime_value DESC\nLIMIT 10"),
        SavedQuery(name="Receita por UF (30 dias)", owner=analyst.email,
                   sql="SELECT state, round(sum(amount), 2) AS receita\nFROM demo.silver.orders\nWHERE order_date >= current_date - 30\n  AND status IN ('delivered', 'shipped')\nGROUP BY state\nORDER BY receita DESC"),
        SavedQuery(name="Taxa de devolução por categoria", owner=eng.email,
                   sql="SELECT category, sum(orders) AS pedidos, round(avg(return_rate_pct), 2) AS devolucao_pct\nFROM demo.gold.category_performance\nGROUP BY category\nORDER BY devolucao_pct DESC"),
    ])
    dash = Dashboard(name="Receita e operações", owner=analyst.email,
                     description="Visão diária de receita, mix de canais e clientes de maior valor.")
    dash.widgets = [
        Widget(position=0, width=1, viz="counter", title="Receita · 30 dias", config={"y": "receita", "format": "currency"},
               sql="SELECT round(sum(revenue), 2) AS receita FROM demo.gold.daily_revenue WHERE order_date >= current_date - 30"),
        Widget(position=1, width=1, viz="counter", title="Pedidos · 30 dias", config={"y": "pedidos"},
               sql="SELECT sum(orders) AS pedidos FROM demo.gold.daily_revenue WHERE order_date >= current_date - 30"),
        Widget(position=2, width=1, viz="counter", title="Ticket médio · 30 dias", config={"y": "ticket", "format": "currency"},
               sql="SELECT round(sum(revenue) / sum(orders), 2) AS ticket FROM demo.gold.daily_revenue WHERE order_date >= current_date - 30"),
        Widget(position=3, width=3, viz="area", title="Receita diária · 90 dias", config={"x": "order_date", "y": "revenue"},
               sql="SELECT order_date, revenue FROM demo.gold.daily_revenue WHERE order_date >= current_date - 90 ORDER BY order_date"),
        Widget(position=4, width=2, viz="bar", title="Receita por categoria", config={"x": "category", "y": "receita"},
               sql="SELECT category, round(sum(revenue), 2) AS receita FROM demo.gold.category_performance GROUP BY 1 ORDER BY 2 DESC"),
        Widget(position=5, width=1, viz="pie", title="Pedidos por canal", config={"x": "channel", "y": "pedidos"},
               sql="SELECT channel, sum(orders) AS pedidos FROM demo.gold.category_performance GROUP BY 1"),
        Widget(position=6, width=3, viz="table", title="Clientes de maior valor", config={},
               sql="SELECT name AS cliente, state AS uf, segment AS segmento, orders AS pedidos, lifetime_value AS ltv FROM demo.gold.customer_ltv ORDER BY ltv DESC LIMIT 10"),
    ]
    db.add(dash)

    # ML
    exp = Experiment(name="previsao-receita", owner=eng.email, description="Modelos de previsão da receita diária")
    db.add(exp)
    db.flush()
    rng = random.Random(3)
    runs = []
    for i, (model, params) in enumerate([
        ("ridge", {"alpha": 1.0}), ("ridge", {"alpha": 0.1}), ("gradient_boosting", {"n_estimators": 200, "max_depth": 3}),
        ("gradient_boosting", {"n_estimators": 400, "max_depth": 4}), ("prophet", {"seasonality": "weekly"}),
    ]):
        rmse = round(rng.uniform(900, 2200) - i * 140, 2)
        run = MLRun(experiment_id=exp.id, name=f"{model}-{i + 1}", status="FINISHED", user=eng.email,
                    params={"modelo": model, **params},
                    metrics={"rmse": rmse, "mae": round(rmse * 0.78, 2), "r2": round(0.55 + i * 0.07, 3)},
                    started_at=utcnow() - timedelta(days=12 - i * 2), ended_at=utcnow() - timedelta(days=12 - i * 2, minutes=-7))
        runs.append(run)
    db.add_all(runs)
    db.flush()
    reg = RegisteredModel(name="previsao_receita_diaria", owner=eng.email, description="Previsão de receita para o planejamento de estoque")
    reg.versions = [
        ModelVersion(version=1, run_id=runs[1].id, stage="Archived", created_by=eng.email),
        ModelVersion(version=2, run_id=runs[3].id, stage="Production", created_by=eng.email),
        ModelVersion(version=3, run_id=runs[4].id, stage="Staging", created_by=eng.email),
    ]
    db.add(reg)
    db.add(Secret(scope="erp", key="api_token", value="demo-token-nao-real", created_by=admin.email))
    db.commit()
