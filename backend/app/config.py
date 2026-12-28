import os
import secrets
from pathlib import Path


class Settings:
    def __init__(self) -> None:
        default_data = Path(__file__).resolve().parents[1] / "data"
        self.data_dir = Path(os.getenv("LF_DATA_DIR", default_data))
        self.secret_key = os.getenv("LF_SECRET_KEY") or self._local_secret()
        self.token_ttl_hours = int(os.getenv("LF_TOKEN_TTL_HOURS", "12"))
        self.scheduler_enabled = os.getenv("LF_SCHEDULER", "1") == "1"
        self.seed_demo = os.getenv("LF_SEED_DEMO", "0") == "1"
        self.setup_token = os.getenv("LF_SETUP_TOKEN", "")
        self.secret_from_env = bool(os.getenv("LF_SECRET_KEY"))
        self.result_row_limit = int(os.getenv("LF_RESULT_ROW_LIMIT", "10000"))
        self.assistant_model = os.getenv("LF_ASSISTANT_MODEL", "claude-opus-5-5")
        self.cors_origins = os.getenv("LF_CORS_ORIGINS", "http://localhost:5173").split(",")

    def _local_secret(self) -> str:
        """Sem LF_SECRET_KEY, gera uma chave aleatória por instalação e a guarda no diretório de dados."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        path = self.data_dir / ".secret_key"
        if not path.exists():
            path.write_text(secrets.token_urlsafe(48))
            path.chmod(0o600)
        return path.read_text().strip()

    # Raízes de armazenamento gerenciado: definidas pelo administrador no setup (local gerenciado padrão).
    catalogs_override: Path | None = None
    volumes_override: Path | None = None

    @property
    def catalogs_dir(self) -> Path:
        return self.catalogs_override or self.data_dir / "catalogs"

    @property
    def volumes_dir(self) -> Path:
        return self.volumes_override or self.data_dir / "volumes"

    @property
    def metastore_url(self) -> str:
        return f"sqlite:///{self.data_dir / 'metastore.db'}"


settings = Settings()
