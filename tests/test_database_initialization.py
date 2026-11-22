from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pandas as pd
import pytest
from sqlalchemy import Numeric
from sqlalchemy.dialects.mssql import NVARCHAR
from pandasai.exceptions import DatasetNotFound

from app import database_ingestion as ingestion_module
from app.config import get_settings
from app.database_ingestion import DatabaseIngestion, REPORT_TABLES
from app.pandasai_adapter import PandasAIAdapter
from sqlalchemy.engine import make_url


class FakeRepository:
    def __init__(self):
        self.datasets = {}
        self.progress = []

    def get_dataset(self, dataset_id):
        return self.datasets.get(dataset_id)

    def upsert_database_dataset(self, row):
        self.datasets[row["id"]] = row

    def update_job(self, job_id, progress):
        self.progress.append(progress)


class FakeEngine:
    def dispose(self):
        pass


def _initialize(monkeypatch, existing_table_names, source_sqlserver_url="mssql+pyodbc://source"):
    repo = FakeRepository()
    settings = SimpleNamespace(
        source_sqlserver_url=source_sqlserver_url,
        analytics_sqlserver_url="mssql+pyodbc://target",
        analytics_sqlserver_schema="dbo",
        database_history_months=24,
    )
    ingestion = DatabaseIngestion(settings, repo)
    loaded = []
    registered = []

    def mark_ready(report):
        ingestion._set_initialization_state(report, "ready", None)

    monkeypatch.setattr(ingestion_module, "create_engine", lambda *args, **kwargs: FakeEngine())
    monkeypatch.setattr(
        ingestion_module,
        "inspect",
        lambda engine: SimpleNamespace(
            get_table_names=lambda schema: existing_table_names
        ),
    )
    monkeypatch.setattr(
        ingestion,
        "_register_existing_table",
        lambda report: (registered.append(report.key), mark_ready(report)),
    )
    monkeypatch.setattr(
        ingestion,
        "_refresh_report",
        lambda report: (loaded.append(report.key), mark_ready(report)),
    )

    result = ingestion.initialize_missing_tables("init-job")
    return result, repo, registered, loaded


def test_startup_registers_existing_tables_without_loading_procedures(monkeypatch):
    result, repo, registered, loaded = _initialize(
        monkeypatch,
        [report.table_name for report in REPORT_TABLES],
        source_sqlserver_url=None,
    )

    assert registered == [report.key for report in REPORT_TABLES]
    assert loaded == []
    assert all(row["status"] == "ready" for row in result["tables"])
    assert len(repo.datasets) == len(REPORT_TABLES)
    assert all(row["status"] == "ready" for row in repo.datasets.values())


def test_startup_loads_only_missing_tables(monkeypatch):
    existing = [REPORT_TABLES[0].table_name, REPORT_TABLES[2].table_name]
    _, _, registered, loaded = _initialize(monkeypatch, existing)

    assert registered == [REPORT_TABLES[0].key, REPORT_TABLES[2].key]
    assert loaded == [REPORT_TABLES[1].key, REPORT_TABLES[3].key]


def test_startup_loads_all_tables_when_none_exist(monkeypatch):
    _, _, registered, loaded = _initialize(monkeypatch, [])

    assert registered == []
    assert loaded == [report.key for report in REPORT_TABLES]


def test_sqlserver_urls_use_existing_env_variables_and_encode_passwords(monkeypatch):
    env = {
        "SOURCE_SQLSERVER_URL": "",
        "ANALYTICS_SQLSERVER_URL": "",
        "DB2_USERNAME": "source_user",
        "DB2_PASSWORD": "source:@/password",
        "DB2_HOST": "192.168.100.56",
        "DB2_PORT": "1433",
        "DB2_DATABASE": "BoomHP",
        "USERNAME": "target_user",
        "PASSWORD": "target:@/password",
        "PORT": "1433",
        "ANALYTICS_SQLSERVER_HOST": "192.168.100.129",
        "ANALYTICS_SQLSERVER_DATABASE": "AIDataset",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    try:
        settings = get_settings()
    finally:
        get_settings.cache_clear()

    source = make_url(settings.source_sqlserver_url)
    target = make_url(settings.analytics_sqlserver_url)
    assert (source.host, source.port, source.database, source.password) == (
        "192.168.100.56", 1433, "BoomHP", "source:@/password"
    )
    assert (target.host, target.port, target.database, target.password) == (
        "192.168.100.129", 1433, "AIDataset", "target:@/password"
    )


def test_target_inspection_failure_is_visible_for_each_report(monkeypatch):
    repo = FakeRepository()
    settings = SimpleNamespace(
        source_sqlserver_url="mssql+pyodbc://source",
        analytics_sqlserver_url="mssql+pyodbc://target",
        analytics_sqlserver_schema="dbo",
    )
    ingestion = DatabaseIngestion(settings, repo)
    monkeypatch.setattr(ingestion_module, "create_engine", lambda *args, **kwargs: FakeEngine())

    def fail_inspection(engine):
        raise ConnectionError("target is unavailable")

    monkeypatch.setattr(ingestion_module, "inspect", fail_inspection)
    with pytest.raises(ConnectionError, match="target is unavailable"):
        ingestion.initialize_missing_tables("init-job")

    assert len(repo.datasets) == len(REPORT_TABLES)
    assert all(row["status"] == "failed" for row in repo.datasets.values())


def test_decimal_columns_keep_precision_and_disable_fast_executemany():
    frame = pd.DataFrame({
        "unitprice": [Decimal("9.8555"), Decimal("549.9990")],
        "latitude": [Decimal("23.82050130"), None],
        "customernamebangla": ["বাংলা নাম", None],
    })

    dtypes = DatabaseIngestion._sql_dtypes(frame)

    assert isinstance(dtypes["unitprice"], Numeric)
    assert (dtypes["unitprice"].precision, dtypes["unitprice"].scale) == (7, 4)
    assert isinstance(dtypes["latitude"], Numeric)
    assert (dtypes["latitude"].precision, dtypes["latitude"].scale) == (10, 8)
    assert isinstance(dtypes["customernamebangla"], NVARCHAR)
    assert DatabaseIngestion._has_decimal_sql_types(dtypes)


def test_text_only_frames_can_keep_fast_executemany():
    dtypes = DatabaseIngestion._sql_dtypes(pd.DataFrame({"name": ["outlet", "shop"]}))

    assert isinstance(dtypes["name"], NVARCHAR)
    assert not DatabaseIngestion._has_decimal_sql_types(dtypes)


def test_pandasai_dataset_path_uses_hyphens_for_report_keys(monkeypatch):
    monkeypatch.delenv("QUERYLENS_ANALYTICS_DB_USERNAME", raising=False)
    monkeypatch.delenv("QUERYLENS_ANALYTICS_DB_PASSWORD", raising=False)

    class FakePandasAI:
        def load(self, path):
            raise DatasetNotFound("not registered")

        def create(self, **kwargs):
            return kwargs

    adapter = PandasAIAdapter(
        SimpleNamespace(
            analytics_sqlserver_url="mssql+pyodbc://user:password@127.0.0.1:1433/AIDataset",
            analytics_sqlserver_schema="dbo",
        ),
        storage=None,
        repo=None,
    )

    result = adapter._sqlserver_dataset(FakePandasAI(), {"source_table": "current_stock"})

    assert result["path"] == "querylens/current-stock"
