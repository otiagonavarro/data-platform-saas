export type Layer = "bronze" | "silver" | "gold" | null;

export interface User {
  id: number;
  email: string;
  name: string;
  role: "admin" | "engineer" | "analyst";
  active: boolean;
  created_at: string;
  last_login_at: string | null;
}

export interface Column {
  name: string;
  type: string;
}

export interface ResultSet {
  columns: Column[];
  rows: unknown[][];
  row_count: number;
  truncated: boolean;
  statement_type: string;
  duration_ms?: number;
  error?: string;
}

export interface TableRef {
  name: string;
  full_name: string;
  type: "TABLE" | "VIEW";
  layer: Layer;
  comment: string;
  estimated_rows: number | null;
  column_count: number;
}

export interface SchemaNode {
  name: string;
  full_name: string;
  tables: TableRef[];
  volumes: string[];
  layer: Layer;
  comment: string;
}

export interface CatalogNode {
  name: string;
  comment: string;
  owner: string | null;
  schemas: SchemaNode[];
}

export interface Cluster {
  id: number;
  name: string;
  kind: "all_purpose" | "sql_warehouse" | "job";
  size: string;
  state: "RUNNING" | "STARTING" | "TERMINATED" | "TERMINATING";
  autoterminate_minutes: number;
  created_by: string;
  started_at: string | null;
  last_activity_at: string | null;
  dbu_per_hour: number;
  uptime_seconds: number;
  attached_notebooks: number;
  active_kernels: number;
  runtime_version: string;
}

export interface CellOutput {
  type: "stream" | "text" | "table" | "error" | "markdown";
  text?: string;
  columns?: Column[];
  rows?: unknown[][];
  row_count?: number;
  truncated?: boolean;
  ename?: string;
  evalue?: string;
  traceback?: string;
}

export interface Cell {
  id: number;
  position: number;
  language: "python" | "sql" | "markdown";
  source: string;
  outputs: CellOutput[];
  status: "success" | "error" | null;
  exec_count: number | null;
  duration_ms: number | null;
  last_run_at: string | null;
}

export interface Notebook {
  id: number;
  name: string;
  folder: string;
  owner: string;
  default_language: string;
  cluster_id: number | null;
  updated_at: string;
  cell_count: number;
  cells?: Cell[];
}

export interface JobTask {
  id?: number;
  key: string;
  type: "notebook" | "sql" | "quality" | "ingest";
  notebook_id: number | null;
  config?: Record<string, any> | null;
  sql: string | null;
  quality_table: string | null;
  depends_on: string[];
  max_retries: number;
}

export interface TaskRun {
  id: number;
  task_key: string;
  status: string;
  attempt: number;
  started_at: string | null;
  ended_at: string | null;
  log: string;
  error: string | null;
}

export interface JobRun {
  id: number;
  job_id: number;
  job_name?: string;
  trigger: string;
  status: string;
  triggered_by: string;
  started_at: string;
  ended_at: string | null;
  duration_ms: number | null;
  task_runs?: TaskRun[];
}

export interface Job {
  id: number;
  name: string;
  description: string;
  owner: string;
  cluster_id: number | null;
  schedule_cron: string | null;
  schedule_enabled: boolean;
  next_run_at: string | null;
  tags: Record<string, string>;
  tasks: JobTask[];
  last_run: JobRun | null;
  runs?: JobRun[];
  stats?: { total_runs: number; success_rate: number | null };
}
