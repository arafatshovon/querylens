import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from sqlalchemy.engine import URL


load_dotenv()


os.environ.setdefault("MPLBACKEND", "Agg")
os.environ.setdefault("MPLCONFIGDIR", str(Path("storage") / "matplotlib"))


@dataclass
class Settings:
    app_name: str = "QueryLens LIDA Service"
    storage_dir: Path = Path("storage")
    sqlite_path: Path = Path("storage/querylens.db")
    database_url: str | None = None
    redis_url: str = "redis://localhost:6379/0"
    job_lease_seconds: int = 900
    dispatcher_poll_seconds: float = 1.0
    max_upload_bytes: int = 100 * 1024 * 1024
    sample_rows: int = 50
    max_lida_rows: int = 5000
    lida_timeout_seconds: int = 120
    openai_api_key: str | None = None
    openai_model: str = "gpt-4.1-mini"
    lida_library: Literal["seaborn", "matplotlib", "plotly"] = "seaborn"
    pandasai_model: str = "gpt-4.1-mini"
    pandasai_temperature: float = 0.7
    pandasai_max_retries: int = 3
    pandasai_verbose: bool = False
    dataframe_preview_rows: int = 20
    context_history_pairs: int = 3
    context_resolver_model: str | None = None
    context_resolver_temperature: float = 0.0
    source_sqlserver_url: str | None = None
    analytics_sqlserver_url: str | None = None
    analytics_sqlserver_schema: str = "dbo"
    database_history_months: int = 24
    database_refresh_hour: int = 0
    database_refresh_minute: int = 0


@lru_cache
def get_settings() -> Settings:
    storage_dir = Path(os.getenv("STORAGE_DIR", "storage"))
    database_url = os.getenv("DATABASE_URL")
    if database_url and "://" not in database_url:
        database_url = None

    source_sqlserver_url = os.getenv("SOURCE_SQLSERVER_URL") or _build_sqlserver_url(
        username=os.getenv("DB2_USERNAME"),
        password=os.getenv("DB2_PASSWORD"),
        host=os.getenv("DB2_HOST", "192.168.100.56"),
        port=os.getenv("DB2_PORT", "1433"),
        database=os.getenv("DB2_DATABASE", "BoomHP"),
    )
    analytics_sqlserver_url = os.getenv("ANALYTICS_SQLSERVER_URL") or _build_sqlserver_url(
        username=os.getenv("USERNAME"),
        password=os.getenv("PASSWORD"),
        host=os.getenv("ANALYTICS_SQLSERVER_HOST", "192.168.100.129"),
        port=os.getenv("ANALYTICS_SQLSERVER_PORT") or os.getenv("PORT", "1433"),
        database=os.getenv("ANALYTICS_SQLSERVER_DATABASE", "AIDataset"),
    )
    return Settings(
        app_name=os.getenv("APP_NAME", "QueryLens LIDA Service"),
        storage_dir=storage_dir,
        sqlite_path=Path(os.getenv("SQLITE_PATH", str(storage_dir / "querylens.db"))),
        database_url=database_url,
        redis_url=os.getenv("REDIS_URL", "redis://localhost:6379/0"),
        job_lease_seconds=int(os.getenv("JOB_LEASE_SECONDS", "900")),
        dispatcher_poll_seconds=float(os.getenv("DISPATCHER_POLL_SECONDS", "1")),
        max_upload_bytes=int(os.getenv("MAX_UPLOAD_BYTES", str(100 * 1024 * 1024))),
        sample_rows=int(os.getenv("SAMPLE_ROWS", "50")),
        max_lida_rows=int(os.getenv("MAX_LIDA_ROWS", "5000")),
        lida_timeout_seconds=int(os.getenv("LIDA_TIMEOUT_SECONDS", "120")),
        openai_api_key=os.getenv("OPENAI_API_KEY"),
        openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        lida_library=os.getenv("LIDA_LIBRARY", "seaborn"),  # type: ignore[arg-type]
        pandasai_model=os.getenv("PANDASAI_MODEL", "gpt-4.1-mini"),
        pandasai_temperature=float(os.getenv("PANDASAI_TEMPERATURE", "0.3")),
        pandasai_max_retries=int(os.getenv("PANDASAI_MAX_RETRIES", "1")),
        pandasai_verbose=os.getenv("PANDASAI_VERBOSE", "false").lower() == "true",
        dataframe_preview_rows=int(os.getenv("DATAFRAME_PREVIEW_ROWS", "20")),
        context_history_pairs=int(os.getenv("CONTEXT_HISTORY_PAIRS", "3")),
        context_resolver_model=os.getenv("CONTEXT_RESOLVER_MODEL") or os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        context_resolver_temperature=float(os.getenv("CONTEXT_RESOLVER_TEMPERATURE", "0")),
        source_sqlserver_url=source_sqlserver_url,
        analytics_sqlserver_url=analytics_sqlserver_url,
        analytics_sqlserver_schema=os.getenv("ANALYTICS_SQLSERVER_SCHEMA", "dbo"),
        database_history_months=max(1, int(os.getenv("DATABASE_HISTORY_MONTHS", "24"))),
        database_refresh_hour=int(os.getenv("DATABASE_REFRESH_HOUR", "0")),
        database_refresh_minute=int(os.getenv("DATABASE_REFRESH_MINUTE", "0")),
    )


def _build_sqlserver_url(
    username: str | None,
    password: str | None,
    host: str,
    port: str,
    database: str,
) -> str | None:
    if not username or password is None:
        return None
    return URL.create(
        "mssql+pyodbc",
        username=username,
        password=password,
        host=host,
        port=int(port),
        database=database,
        query={
            "driver": os.getenv("SQLSERVER_ODBC_DRIVER", "ODBC Driver 18 for SQL Server"),
            "TrustServerCertificate": "yes",
        },
    ).render_as_string(hide_password=False)
