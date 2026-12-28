# Blueprint de implantação do Lakeforge

Guia para o time que implanta o Lakeforge num cliente. O produto é o mesmo em todos os clientes; o que muda — destino, armazenamento, origens de dados, provedor do Claude, políticas e backups — o administrador do cliente configura pela própria plataforma, sem alterar código.

## 1. Escolha do destino

| | On-premise | AWS | Azure | Google Cloud |
|---|---|---|---|---|
| Como implantar | `deploy/on-premise` (VM + Docker) ou Helm em Kubernetes interno | Helm em EKS (`values-aws.yaml`) | Helm em AKS (`values-azure.yaml`) | Helm em GKE (`values-gcp.yaml`) |
| Armazenamento gerenciado (catálogos e volumes) | Disco local, SAN ou NFS | EBS gp3 | Managed Disk Premium SSD | Persistent Disk (`premium-rwo`) |
| Origens de dados | Compartilhamentos montados; MinIO/Ceph via S3 | S3 (chaves ou role IAM via IRSA) | Blob/ADLS (connection string ou identidade gerenciada) | GCS (chave HMAC) |
| Claude | Claude API (se houver saída para a internet) ou desativado | Amazon Bedrock (recomendado) ou Claude API | Microsoft Foundry (recomendado) ou Claude API | Vertex AI (recomendado) ou Claude API |
| Identidade da aplicação | — | IRSA (`eks.amazonaws.com/role-arn`) | Workload Identity (`azure.workload.identity/client-id`) | Workload Identity (`iam.gke.io/gcp-service-account`) |

O motor de consultas (DuckDB) roda dentro do processo da aplicação: **uma réplica, um disco de bloco dedicado (ReadWriteOnce)**. Escala-se verticalmente.

## 2. Dimensionamento de partida

| Porte | Dados no lakehouse | vCPU | Memória | Disco gerenciado |
|---|---|---|---|---|
| P | até 50 GB | 4 | 16 GB | 200 GB |
| M | até 300 GB | 8 | 64 GB | 1 TB |
| G | até 1 TB | 16–32 | 128–256 GB | 3 TB |

Defina o limite de memória do motor em Administração → Organização e plataforma → Motor (ex.: 75% da memória do contêiner). O disco precisa de folga de ~2× o tamanho dos dados para reescritas (`CREATE OR REPLACE`) e staging de ingestão.

## 3. Roteiro

### 3.1 Descoberta (com o cliente)
- Destino (nuvem/região ou datacenter) e se há saída para a internet.
- Domínio de e-mail corporativo e quem serão os administradores (no mínimo dois).
- Origens de dados: buckets/prefixos, compartilhamentos de rede, bancos (host, porta, database, usuário **somente leitura**).
- Provedor do Claude permitido pela política do cliente, ou se o assistente fica desativado.
- Destino dos backups (fora do disco principal) e retenção exigida.
- Cofre de segredos onde `LF_SECRET_KEY` será guardada.

### 3.2 Provisionamento

**AWS**
- EKS com o driver EBS CSI e a storage class `gp3`; AWS Load Balancer Controller para o ALB; certificado no ACM.
- Role IAM para a service account (IRSA) com:
  - leitura nos buckets de origem (`s3:ListBucket` no bucket e `s3:GetObject` nos prefixos);
  - permissão de invocação do Claude no Bedrock na região escolhida (família `bedrock:InvokeModel*`) e acesso ao modelo habilitado no console do Bedrock.

**Azure**
- AKS com Workload Identity habilitado; storage class `managed-csi-premium`.
- Identidade gerenciada federada com a service account, com leitura de blobs nas contas de origem.
- Recurso do Microsoft Foundry com o modelo Claude implantado; a chave do recurso é informada em Administração → Assistente de IA.

**Google Cloud**
- GKE com Workload Identity; storage class `premium-rwo`; IP estático e certificado gerenciado.
- Service account do Google vinculada à do Kubernetes, com leitura nos buckets e permissão de uso do Vertex AI no projeto; modelo Claude habilitado no Model Garden.
- Para ler GCS pela plataforma, gere uma chave HMAC da service account (o conector de GCS usa HMAC).

**On-premise**
- VM com Docker (ou cluster Kubernetes interno), disco dedicado montado em `/srv/lakeforge`, DNS interno e certificado (CA corporativa ou CA interna do Caddy).
- Sem internet: a imagem já traz as extensões do DuckDB (S3/MinIO, Azure, PostgreSQL, MySQL). Se precisar de outras, configure um espelho em Administração → Motor → Repositório de extensões.

### 3.3 Implantação

Kubernetes (todas as nuvens e on-premise com Kubernetes):

```bash
helm upgrade --install lakeforge deploy/helm/lakeforge -n lakeforge --create-namespace \
  -f deploy/helm/lakeforge/values-aws.yaml \
  --set image.repository=<registry>/lakeforge --set image.tag=0.1.0 \
  --set publicUrl=https://dados.cliente.com.br --set ingress.host=dados.cliente.com.br
```

O chart gera `LF_SECRET_KEY` e `LF_SETUP_TOKEN` uma única vez, preserva-os em upgrades e não apaga o Secret no `helm uninstall`. Para usar o cofre do cliente, crie o Secret por fora (ex.: External Secrets) e passe `secrets.existingSecret`. As instruções exibidas ao final do `helm install` mostram como ler o token de setup.

VM on-premise:

```bash
cd deploy/on-premise && cp .env.example .env   # preencher domínio, caminhos, LF_SECRET_KEY e LF_SETUP_TOKEN
docker compose up -d
```

### 3.4 Assistente de setup (primeiro acesso)
Abra a URL pública. Enquanto não houver usuários, a plataforma mostra o assistente, que exige o `LF_SETUP_TOKEN`:
1. Organização, domínio de e-mail e ambiente.
2. Destino (on-premise/AWS/Azure/GCP) e região — define as recomendações seguintes.
3. Caminho do armazenamento gerenciado (o disco montado; `/data` no contêiner).
4. Catálogo principal, com schemas `bronze`/`silver`/`gold` e o volume `bronze.landing`. Os dados de demonstração são opcionais, só para treinamento.
5. Provedor do Claude.
6. Conta do administrador.

### 3.5 Configuração (Administração)
- **Armazenamento**: cadastre os locais externos (buckets, compartilhamentos) e teste cada um. Defina quais papéis podem usá-los. Se precisar de outro disco para catálogos, crie um disco gerenciado e use `CREATE CATALOG x MANAGED LOCATION 'nome'`.
- **Conexões de banco**: PostgreSQL e MySQL, sempre com usuário somente leitura. Teste antes de liberar.
- **Assistente de IA**: provedor, modelo e credenciais, e depois *Testar conexão*.
- **Política de compute**: tamanhos permitidos, auto-desligamento máximo e cota de clusters por pessoa.
- **Segurança**: senha mínima, duração da sessão e domínios permitidos.
- **Backups**: destino (diretório: outro disco, NFS, ou bucket montado com mountpoint-s3, blobfuse2 ou gcsfuse), cron e retenção. Rode um backup manual.

### 3.6 Governança inicial
- Um catálogo por domínio ou por ambiente (`vendas`, `financeiro`…), com schemas por camada.
- Permissões por papel ou pessoa, por SQL ou pela aba Permissões:
  ```sql
  GRANT ALL PRIVILEGES ON CATALOG vendas TO `role:engineer`;
  GRANT SELECT ON SCHEMA vendas.gold TO `role:analyst`;
  GRANT SELECT ON VOLUME vendas.bronze.landing TO `pessoa@cliente.com.br`;
  ```
- Ingestões recorrentes: Ingestão → origem → *Agendar como workflow* (com coluna incremental para bancos).
- Expectativas de qualidade nas tabelas silver; tarefa de qualidade no workflow antes da camada gold.

### 3.7 Validação e entrega
Administração → **Prontidão** deve estar sem itens vermelhos. Itens mínimos:
- `LF_SECRET_KEY` vinda do ambiente/cofre, com cópia guardada pelo cliente;
- dois administradores e domínio de e-mail restrito;
- backups ativos e um backup concluído; restauração ensaiada (seção 4);
- origens de dados testadas;
- sem o catálogo `demo` em produção.

## 4. Backup e restauração

Cada backup é uma pasta `lakeforge-backups/<timestamp>/` com:
- `catalogs/*.duckdb` — cópia consistente, feita após `CHECKPOINT` com as consultas pausadas;
- `metastore.db` — usuários, permissões, linhagem, workflows e configurações (credenciais cifradas);
- `volumes/` — opcional;
- `manifest.json` — caminho original de cada catálogo e a configuração de implantação.

Restauração:
1. Pare a aplicação (`docker compose stop lakeforge` ou `kubectl scale statefulset lakeforge --replicas=0`).
2. Copie `metastore.db` para `/data/metastore.db` e cada `catalogs/<nome>.duckdb` para o caminho indicado no `manifest.json`. Copie `volumes/` para o diretório de volumes.
3. Garanta que `LF_SECRET_KEY` é a mesma da época do backup.
4. Suba a aplicação e confira Administração → Prontidão.

## 5. Atualização de versão
1. Faça um backup manual.
2. `helm upgrade` com a nova tag (ou troque a imagem no `.env` e rode `docker compose up -d`).
3. Novas colunas do metastore são adicionadas automaticamente na inicialização. Mudanças incompatíveis serão documentadas nas notas da versão.

## 6. Segurança — o que o blueprint já faz
- Credenciais de buckets, bancos, Claude e segredos ficam cifradas no metastore (chave derivada de `LF_SECRET_KEY`) e nunca voltam pela API.
- Origens externas são lidas numa conexão isolada; o SQL dos usuários não tem acesso à rede nem a arquivos fora dos volumes.
- `ATTACH`, `INSTALL`, `SET` e afins são bloqueados; ler `/Volumes/...` exige permissão no volume.
- O setup só é aceito com `LF_SETUP_TOKEN` e apenas enquanto não existe nenhum usuário.
- Tudo o que muda configuração, permissões ou dados fica na trilha de auditoria.

## 7. Limites conhecidos
- Uma réplica por instalação (motor in-process). Para alta disponibilidade, use snapshots do disco e backups; o tempo de recuperação é o de subir o pod ou VM com o disco.
- O código Python dos notebooks roda no processo da aplicação. Restrinja notebooks Python a usuários confiáveis.
- Login local por e-mail e senha. SSO (OIDC/SAML) ainda não está implementado.
- Backups vão para diretórios. Para buckets, monte-os no servidor (mountpoint-s3, blobfuse2, gcsfuse).
