from __future__ import annotations

from functools import lru_cache
from typing import Any

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from .config import get_settings


@lru_cache(maxsize=2)
def _engine_for_url(url: str) -> Engine:
    return create_engine(url, pool_pre_ping=True)


def load_from_sqlserver(
    _connection_info: Any,
    query: str,
    params: list[Any] | tuple[Any, ...] | None = None,
) -> pd.DataFrame:
    """Execute a PandasAI-generated read query against the configured SQL Server."""
    settings = get_settings()
    if not settings.analytics_sqlserver_url:
        raise RuntimeError("ANALYTICS_SQLSERVER_URL is not configured.")

    # PandasAI's SQL loader uses the psycopg/MySQL `%s` placeholder convention
    # for parameterized SQL. pyodbc uses qmark placeholders instead.
    statement = query.replace("%s", "?")
    engine = _engine_for_url(settings.analytics_sqlserver_url)
    with engine.connect() as connection:
        result = connection.exec_driver_sql(statement, params or ())
        return pd.DataFrame.from_records(result.fetchall(), columns=result.keys())
