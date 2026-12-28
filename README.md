<div align="center">
  <img src="./assets/logo.svg" alt="forge" width="200" />
    <h1>Lakeforge</h1>
</div>

Plataforma de dados unificada no estilo Databricks: tudo o que é preciso para operar um lakehouse em um só lugar — catálogo governado, ingestão, notebooks, editor SQL, workflows, compute, qualidade de dados, dashboards, rastreamento de ML e administração.

## Blueprint para clientes

O Lakeforge é implantado em cada cliente a partir do mesmo código. Na primeira execução, o administrador do cliente configura tudo por um assistente e depois em **Administração**:

- **Onde roda**: on-premise, AWS, Azure ou Google Cloud, com recomendações específicas de cada destino.
- **Armazenamento**: discos gerenciados para os catálogos, e buckets ou compartilhamentos (S3/MinIO, Azure Blob/ADLS, GCS, diretórios montados) como origens.
- **Ingestão**: conexões PostgreSQL/MySQL, ingestão completa ou incremental, agendável como workflow.
- **Qual Claude**: API da Anthropic, Amazon Bedrock, Google Vertex AI ou Microsoft Foundry (ou desativado).
- **Políticas**: compute (tamanhos, cotas, auto-desligamento), senha, sessão e domínios de e-mail.
- **Backups** agendados, com retenção, e um **checklist de prontidão** para produção.

Para implantar: [`docs/BLUEPRINT.md`](docs/BLUEPRINT.md) (runbook), [`deploy/helm/lakeforge`](deploy/helm/lakeforge) (Kubernetes, com perfis por nuvem) e [`deploy/on-premise`](deploy/on-premise) (VM com Docker e HTTPS).

## Desenvolvimento

```bash
make install        # uv sync + npm install
make backend        # API limpa em http://localhost:8000 → abre o assistente de setup
make demo           # ou: API já configurada com dados de demonstração
make frontend       # UI em http://localhost:5173
```

No modo `make demo`, as contas usam a senha `lakeforge123`:

| Conta | Papel |
|---|---|
| `admin@lakeforge.dev` | Administrador |
| `engenharia@lakeforge.dev` | Engenharia — `ALL PRIVILEGES` nos catálogos `demo` e `workspace` |
| `analista@lakeforge.dev` | Análise — `SELECT` em `demo.silver` e `demo.gold`, sandbox em `workspace.default` |

## O que tem dentro

| Módulo | Equivalente Databricks | O que faz |
|---|---|---|
| **Catálogo** | Unity Catalog | Namespace `catálogo.schema.tabela`, volumes de arquivos, donos, descrições, tags, camada medallion, amostra, perfil estatístico, histórico de versões, linhagem e permissões herdadas |
| **Ingestão** | Auto Loader / Add data | Upload ou download por URL para um volume, pré-visualização com inferência de tipos e carga em tabela (substituir/acrescentar) com colunas de auditoria |
| **Notebooks** | Notebooks | Células Python, SQL e Markdown; mágicas `%sql`/`%md`; helper `lf`/`spark` (`lf.sql`, `lf.table`, `lf.write_table`, `display`, `lf.secret`); export/import no formato `# COMMAND ----------` |
| **Editor SQL** | SQL Editor | Autocomplete pelo catálogo, cancelamento, consultas salvas, visualizações e assistente de IA |
| **Workflows** | Jobs / Workflows | DAG de tarefas (notebook, SQL, qualidade) com dependências, retentativas, cron, cluster de job efêmero, matriz de execuções e logs por tarefa |
| **Compute** | Clusters / SQL Warehouses | Liga sob demanda, desliga por inatividade, redimensiona, eventos e consumo em DBU |
| **Qualidade** | DLT Expectations / Lakehouse Monitoring | Regras de nulos, unicidade, intervalo, valores aceitos, volume, atualização e SQL livre, com severidade aviso/falha e histórico |
| **Dashboards** | AI/BI Dashboards | Contadores, barras, linhas, áreas, pizza e tabelas sobre SQL |
| **ML** | MLflow | Experimentos, runs com parâmetros/métricas (inclusive de notebooks) e registro de modelos com estágios |
| **Administração** | Admin console | Usuários e papéis, auditoria, segredos, tokens pessoais (PAT) e estado do servidor |

### Comandos SQL da plataforma

Além do SQL do DuckDB, o editor entende:

```sql
SHOW CATALOGS;
CREATE CATALOG financeiro COMMENT 'Dados financeiros';
DROP CATALOG financeiro CASCADE;
DESCRIBE HISTORY demo.silver.orders;
GRANT SELECT ON SCHEMA demo.gold TO `role:analyst`;
REVOKE SELECT ON TABLE demo.gold.customer_ltv FROM `pessoa@empresa.com`;
SHOW GRANTS ON TABLE demo.gold.customer_ltv;
SELECT * FROM read_csv_auto('/Volumes/demo/bronze/landing/stores.csv');
```

## Arquitetura

```
frontend/  React 19 + Vite + Tailwind 4 + TanStack Query + CodeMirror + Recharts
backend/   FastAPI
  app/engine.py            motor lakehouse: uma instância DuckDB, cada catálogo é um arquivo anexado
  app/services/sql.py      execução governada: parse (sqlglot) → permissões → execução → histórico + linhagem
  app/services/governance  posse e GRANTs herdados catálogo → schema → tabela
  app/services/kernel.py   kernels Python por (cluster, notebook)
  app/services/jobs.py     orquestrador de DAGs com retentativas
  app/services/scheduler   cron dos jobs e auto-desligamento de clusters
  app/models.py            metastore (SQLite via SQLAlchemy)
```

- **Dados** ficam em `backend/data/catalogs/*.duckdb` (um arquivo por catálogo) e **arquivos** em `backend/data/volumes/`.
- Toda consulta — editor, notebook, job, dashboard, qualidade — passa pela mesma camada governada, então permissões, histórico de versões e linhagem valem para todas as origens.
- O DuckDB roda com `enable_external_access=false`: só os diretórios de catálogos e volumes são acessíveis; `ATTACH`, `INSTALL`, `SET` e afins são bloqueados.

### Assistente de IA

O editor SQL tem um assistente que gera, corrige e explica SQL usando o esquema das tabelas que o usuário pode ler, nunca os dados. O provedor do Claude é escolhido pelo administrador: API da Anthropic (`claude-opus-5-5`, com fallback de recusa no servidor), Amazon Bedrock (`anthropic.claude-opus-5-5`, via role IAM), Vertex AI ou Microsoft Foundry. Também pode ficar desativado; o resto da plataforma não depende dele.

## Configuração

| Variável | Padrão | Uso |
|---|---|---|
| `LF_DATA_DIR` | `backend/data` | Onde ficam metastore, catálogos e volumes |
| `LF_SECRET_KEY` | gerada e salva em `$LF_DATA_DIR/.secret_key` | Assina sessões e cifra credenciais. **Obrigatória em produção**, guardada no cofre do cliente |
| `LF_SETUP_TOKEN` | — | Se definida, o assistente de setup exige este token |
| `LF_SEED_DEMO` | `0` | `1` pula o setup e sobe com usuários e dados de demonstração |
| `LF_SCHEDULER` | `1` | Liga o agendador de jobs e o auto-desligamento |
| `LF_CORS_ORIGINS` | `http://localhost:5173` | Origens permitidas |

## Testes

```bash
make test        # 17 testes da plataforma + 14 do blueprint (setup, locais, ingestão, políticas, backups) + typecheck
make helm-lint   # lint e renderização do chart para os 4 destinos
```

## Limites conhecidos (MVP)

- O código Python dos notebooks roda **no processo da API**, sem sandbox; use apenas com usuários confiáveis. Um próximo passo é isolar kernels em processos/containers.
- Uma única instância (DuckDB é in-process); escalar horizontalmente exige trocar o motor (ex.: DuckLake/Spark/Trino) mantendo a camada governada.
- O "compute" controla ciclo de vida, kernels e consumo, mas todos compartilham o mesmo motor DuckDB.
