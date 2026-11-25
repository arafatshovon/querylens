from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid4, uuid5

import pandas as pd
from sqlalchemy import Numeric, create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.dialects.mssql import NVARCHAR

from .config import Settings
from .data_processing import prepare_dataframe_preview
from .repository import Repository, to_json


logger = logging.getLogger(__name__)
IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@dataclass(frozen=True)
class ReportTable:
    key: str
    title: str
    procedure: str
    table_name: str
    description: str


REPORT_TABLES = (
    ReportTable("current_stock", "Current Stock", "usp_RptCurrentStock", "tbl_current_stock", "Current inventory, stock value, and sales velocity."),
    ReportTable("customer_list", "Customer List", "usp_LoadCustomerExport", "tbl_customer_list", "Customer and outlet export."),
    ReportTable("order_vs_ims", "Online Order vs IMS", "usp_RptOLOrderVsIMS", "tbl_OLOrderVsIMS", "Online order and delivered sales comparison for the current month."),
    ReportTable("target_vs_ach", "Target vs Achievement", "usp_RptTargetVsAch", "tbl_TargetVsAch", "Monthly sales targets and achievements."),
)
REPORT_BY_KEY = {report.key: report for report in REPORT_TABLES}
LINKED_SERVER_REPORT_KEYS = {"order_vs_ims", "target_vs_ach"}


class DatabaseIngestion:
    def __init__(self, settings: Settings, repo: Repository):
        self.settings = settings
        self.repo = repo

    def list_tables(self) -> list[dict[str, Any]]:
        known = {row.get("source_table"): row for row in self.repo.list_database_datasets()}
        rows = []
        for report in REPORT_TABLES:
            dataset = known.get(report.key)
            rows.append({
                "table_key": report.key,
                "title": report.title,
                "table_name": self._qualified_target_name(report),
                "status": dataset.get("status", "not_loaded") if dataset else "not_loaded",
                "row_count": dataset.get("row_count") if dataset else None,
                "column_count": dataset.get("column_count") if dataset else None,
                "last_refreshed": dataset.get("updated_at") if dataset else None,
                "sample_rows": self._json_value(dataset, "sample_rows_json", []),
                "columns": self._json_value(dataset, "columns_json", []),
                "error": dataset.get("error") if dataset else None,
            })
        return rows

    def refresh_all(self, job_id: str) -> dict[str, Any]:
        self._require_connections()
        results: list[dict[str, Any]] = []
        errors: list[str] = []
        for report in REPORT_TABLES:
            self.repo.update_job(job_id, progress=min(15 + len(results) * 20, 85))
            existing = self.repo.get_dataset(self._dataset_id(report.key))
            try:
                if report.key in LINKED_SERVER_REPORT_KEYS:
                    row_count = self._refresh_linked_server_report(report)
                    self._register_existing_table(report, row_count=row_count)
                    results.append({"table_key": report.key, "row_count": row_count, "status": "ready"})
                    continue

                frame = self._extract_report(report)
                if frame.empty and len(frame.columns) == 0:
                    raise RuntimeError(f"{report.procedure} returned no tabular result set.")
                if report.key == "current_stock":
                    frame.insert(0, "snapshot_date", date.today())
                    self._append_stock_snapshot(frame, report)
                else:
                    self._replace_target_table(frame, report)
                prepared = prepare_dataframe_preview(frame, self._dataset_id(report.key), self.settings)
                self.repo.upsert_database_dataset(self._dataset_row(report, frame, prepared, status="ready", error=None))
                results.append({"table_key": report.key, "row_count": int(len(frame)), "status": "ready"})
            except Exception as exc:
                logger.exception("Database report refresh failed. table=%s", report.key)
                prior_ready = existing and existing.get("status") == "ready"
                row = {
                    "id": self._dataset_id(report.key),
                    "filename": report.title,
                    "original_path": (existing or {}).get("original_path") or "",
                    "prepared_path": (existing or {}).get("prepared_path"),
                    "lida_path": (existing or {}).get("lida_path"),
                    "status": "ready" if prior_ready else "failed",
                    "source_table": report.key,
                    "row_count": (existing or {}).get("row_count"),
                    "column_count": (existing or {}).get("column_count"),
                    "columns_json": (existing or {}).get("columns_json", "[]"),
                    "sample_rows_json": (existing or {}).get("sample_rows_json", "[]"),
                    "error": f"Refresh failed: {exc.__class__.__name__}: {exc}",
                }
                self.repo.upsert_database_dataset(row)
                errors.append(f"{report.key}: {exc.__class__.__name__}: {exc}")
                results.append({"table_key": report.key, "status": "failed", "error": str(exc)})
        result = {"tables": results, "history_months": self.settings.database_history_months}
        if errors:
            raise RuntimeError("One or more report refreshes failed: " + "; ".join(errors))
        return result

    def initialize_missing_tables(self, job_id: str) -> dict[str, Any]:
        """Register target tables already present and load only missing reports."""
        self._validate_schema()
        for report in REPORT_TABLES:
            self._set_initialization_state(report, "not_loaded", None)

        engine: Engine | None = None
        try:
            engine = create_engine(self.settings.analytics_sqlserver_url, pool_pre_ping=True)
            existing_tables = set(
                inspect(engine).get_table_names(schema=self.settings.analytics_sqlserver_schema)
            )
        except Exception as exc:
            message = f"Could not inspect target SQL Server tables: {exc.__class__.__name__}: {exc}"
            for report in REPORT_TABLES:
                self._set_initialization_state(report, "failed", message)
            raise
        finally:
            if engine is not None:
                engine.dispose()

        results: list[dict[str, Any]] = []
        errors: list[str] = []
        for index, report in enumerate(REPORT_TABLES):
            self.repo.update_job(job_id, progress=min(10 + index * 20, 85))
            self._set_initialization_state(report, "initializing", None)
            try:
                if report.table_name in existing_tables:
                    self._register_existing_table(report)
                    action = "reused"
                else:
                    if not self.settings.source_sqlserver_url:
                        raise RuntimeError("SOURCE_SQLSERVER_URL is not configured.")
                    self._refresh_report(report)
                    action = "loaded"
                results.append({"table_key": report.key, "status": "ready", "action": action})
            except Exception as exc:
                logger.exception("Database report initialization failed. table=%s", report.key)
                message = f"Initialization failed: {exc.__class__.__name__}: {exc}"
                self._set_initialization_state(report, "failed", message)
                errors.append(f"{report.key}: {exc.__class__.__name__}: {exc}")
                results.append({"table_key": report.key, "status": "failed", "error": str(exc)})

        result = {"tables": results, "initialized_missing_only": True}
        if errors:
            raise RuntimeError("One or more report tables could not be initialized: " + "; ".join(errors))
        return result

    def _refresh_report(self, report: ReportTable) -> None:
        if report.key in LINKED_SERVER_REPORT_KEYS:
            row_count = self._refresh_linked_server_report(report)
            self._register_existing_table(report, row_count=row_count)
            return

        frame = self._extract_report(report)
        if frame.empty and len(frame.columns) == 0:
            raise RuntimeError(f"{report.procedure} returned no tabular result set.")
        if report.key == "current_stock":
            if "snapshot_date" in frame.columns:
                raise RuntimeError("Procedure output already contains a snapshot_date column.")
            frame.insert(0, "snapshot_date", date.today())
            self._append_stock_snapshot(frame, report)
        else:
            self._replace_target_table(frame, report)
        prepared = prepare_dataframe_preview(frame, self._dataset_id(report.key), self.settings)
        self.repo.upsert_database_dataset(
            self._dataset_row(report, frame, prepared, status="ready", error=None)
        )

    def _register_existing_table(self, report: ReportTable, row_count: int | None = None) -> None:
        frame = self._read_target_preview(report, self.settings.max_lida_rows)
        self._validate_schema()
        engine = create_engine(self.settings.analytics_sqlserver_url, pool_pre_ping=True)
        try:
            if row_count is None:
                schema_literal = self.settings.analytics_sqlserver_schema.replace("'", "''")
                table_literal = report.table_name.replace("'", "''")
                with engine.connect() as conn:
                    row_count = int(conn.execute(text(
                        "SELECT COALESCE(SUM(p.rows), 0) "
                        "FROM sys.partitions AS p "
                        "WHERE p.object_id = OBJECT_ID(:qualified_table) "
                        "AND p.index_id IN (0, 1)"
                    ), {"qualified_table": f"{schema_literal}.{table_literal}"}).scalar_one())
        finally:
            engine.dispose()
        prepared = prepare_dataframe_preview(frame, self._dataset_id(report.key), self.settings)
        row = self._dataset_row(report, frame, prepared, status="ready", error=None)
        row["row_count"] = row_count
        self.repo.upsert_database_dataset(row)

    def _refresh_linked_server_report(self, report: ReportTable) -> int:
        """Refresh linked-server reports inside AIDataset, without copying millions of rows through Python."""
        if report.key not in LINKED_SERVER_REPORT_KEYS:
            raise ValueError("This report is not configured for linked-server refresh.")
        if not self.settings.analytics_sqlserver_url:
            raise RuntimeError("ANALYTICS_SQLSERVER_URL is not configured.")
        self._validate_schema()

        engine = create_engine(self.settings.analytics_sqlserver_url, pool_pre_ping=True)
        try:
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                preparer = engine.dialect.identifier_preparer
                schema = preparer.quote_identifier(self.settings.analytics_sqlserver_schema)
                target = f"{schema}.{preparer.quote_identifier(report.table_name)}"
                if not inspect(conn).has_table(report.table_name, schema=self.settings.analytics_sqlserver_schema):
                    raise RuntimeError(
                        f"Target table {self._qualified_target_name(report)} is missing. "
                        "Create it using the supplied AIDataset table definition first."
                    )

                if report.key == "order_vs_ims":
                    sql = f"""
SET NOCOUNT ON;
DECLARE @MonthStart varchar(35) = CONVERT(varchar(10), DATEFROMPARTS(YEAR(GETDATE()), MONTH(GETDATE()), 1), 23);
DECLARE @Today varchar(35) = CONVERT(varchar(10), GETDATE(), 23);
TRUNCATE TABLE {target};
DECLARE @InsertedRows bigint;
DECLARE @HeaderRows bigint;
INSERT INTO {target}
EXEC (
    'EXEC [BOOMHP].[dbo].[usp_RptOLOrderVsIMS]
        @user_id = '''', @region = '''', @zone = '''',
        @FDate = ?, @TDate = ?, @Export = 1;',
    @MonthStart, @Today
) AT [BOOM_LINK];
SET @InsertedRows = @@ROWCOUNT;
DELETE FROM {target}
WHERE [Division] = 'Division' AND [Invoice No] = 'Invoice No';
SET @HeaderRows = @@ROWCOUNT;
SELECT CONVERT(bigint, @InsertedRows - @HeaderRows) AS row_count;
"""
                else:
                    period = str(conn.exec_driver_sql(
                        "SELECT CONVERT(char(6), GETDATE(), 112)"
                    ).scalar_one()).strip()
                    if not re.fullmatch(r"\d{6}", period):
                        raise RuntimeError("Target SQL Server returned an invalid current month period.")
                    remote_query = (
                        "EXEC [BOOMHP].[dbo].[usp_RptTargetVsAch] "
                        "@user_id = '', @TTYCode = '', @DistCode = '', @SRCode = '', "
                        f"@Period = '{period}' WITH RESULT SETS (("
                        "division VARCHAR(35), zone VARCHAR(35), area VARCHAR(50), "
                        "period VARCHAR(6), distributorcode VARCHAR(10), sdmscode VARCHAR(100), "
                        "distributorname VARCHAR(50), srcode VARCHAR(6), srname VARCHAR(50), "
                        "targetvalue NUMERIC(18, 2), achievement NUMERIC(18, 2), "
                        "percentage NUMERIC(18, 2), territorycode VARCHAR(5)))"
                    )
                    openquery = remote_query.replace("'", "''")
                    columns = (
                        "[division], [zone], [area], [period], [distributorcode], [sdmscode], "
                        "[distributorname], [srcode], [srname], [targetvalue], [achievement], "
                        "[percentage], [territorycode]"
                    )
                    sql = f"""
SET NOCOUNT ON;
TRUNCATE TABLE {target};
INSERT INTO {target} ({columns})
SELECT {columns}
FROM OPENQUERY([BOOM_LINK], '{openquery}');
SELECT CONVERT(bigint, @@ROWCOUNT) AS row_count;
"""

                count = conn.exec_driver_sql(sql).scalar_one()
                return int(count or 0)
        finally:
            engine.dispose()

    def _set_initialization_state(self, report: ReportTable, status: str, error: str | None) -> None:
        existing = self.repo.get_dataset(self._dataset_id(report.key))
        self.repo.upsert_database_dataset({
            "id": self._dataset_id(report.key),
            "filename": report.title,
            "original_path": (existing or {}).get("original_path") or "",
            "prepared_path": (existing or {}).get("prepared_path"),
            "lida_path": (existing or {}).get("lida_path"),
            "status": status,
            "source_table": report.key,
            "row_count": (existing or {}).get("row_count"),
            "column_count": (existing or {}).get("column_count"),
            "columns_json": (existing or {}).get("columns_json", "[]"),
            "sample_rows_json": (existing or {}).get("sample_rows_json", "[]"),
            "error": error,
        })

    def prepare_selected_dataset(self, table_key: str) -> dict[str, Any]:
        report = REPORT_BY_KEY.get(table_key)
        if not report:
            raise KeyError("Unknown database report table.")
        dataset = self.repo.get_dataset(self._dataset_id(table_key))
        if not dataset or dataset.get("status") != "ready":
            raise ValueError("This report table is not ready yet. Refresh the database reports first.")
        if not dataset.get("lida_path") or not Path(dataset["lida_path"]).exists():
            if not self.settings.analytics_sqlserver_url:
                raise RuntimeError("ANALYTICS_SQLSERVER_URL is not configured.")
            frame = self._read_target_preview(report, self.settings.max_lida_rows)
            prepared = prepare_dataframe_preview(frame, dataset["id"], self.settings)
            self.repo.update_dataset(dataset["id"],
                prepared_path=prepared["prepared_path"], lida_path=prepared["lida_path"],
                sample_rows_json=to_json(prepared["sample_rows"]),
            )
            dataset = self.repo.get_dataset(dataset["id"])
        return dataset

    def _extract_report(self, report: ReportTable) -> pd.DataFrame:
        if report.key == "current_stock":
            frame = self._execute_procedure(report, ["", "", "", ""])
            return frame
        if report.key == "customer_list":
            return self._execute_procedure(report, ["", "", "", 0, 0])
        if report.key in LINKED_SERVER_REPORT_KEYS:
            raise RuntimeError(f"{report.title} must be refreshed through the AIDataset linked server.")
        raise KeyError(f"No procedure parameter mapping exists for {report.key}.")

    def _execute_procedure(self, report: ReportTable, params: list[Any]) -> pd.DataFrame:
        engine = create_engine(self.settings.source_sqlserver_url, pool_pre_ping=True)
        raw = engine.raw_connection()
        cursor = raw.cursor()
        try:
            placeholders = ", ".join("?" for _ in params)
            cursor.execute(f"EXEC dbo.{report.procedure} {placeholders}", *params)
            # The supplied procedures return their actual report first, then a
            # second result set containing column-width hints for spreadsheet exports.
            while True:
                if cursor.description:
                    columns = [item[0] for item in cursor.description]
                    rows = cursor.fetchall()
                    return pd.DataFrame.from_records(rows, columns=columns)
                if not cursor.nextset():
                    break
            raise RuntimeError(f"{report.procedure} returned no tabular result set.")
        finally:
            cursor.close()
            raw.close()
            engine.dispose()

    def _replace_target_table(self, frame: pd.DataFrame, report: ReportTable) -> None:
        self._validate_schema()
        dtypes = self._sql_dtypes(frame)
        engine = create_engine(
            self.settings.analytics_sqlserver_url,
            pool_pre_ping=True,
            fast_executemany=not self._has_decimal_sql_types(dtypes),
        )
        stage = f"ql_stage_{report.key}_{uuid4().hex[:8]}"
        try:
            self._ensure_target_schema(engine)
            with engine.begin() as conn:
                frame.to_sql(stage, conn, schema=self.settings.analytics_sqlserver_schema,
                             if_exists="fail", index=False, chunksize=1000, method=None,
                             dtype=dtypes)
                preparer = engine.dialect.identifier_preparer
                schema = preparer.quote_identifier(self.settings.analytics_sqlserver_schema)
                target = preparer.quote_identifier(report.table_name)
                staging = preparer.quote_identifier(stage)
                conn.exec_driver_sql(f"DROP TABLE IF EXISTS {schema}.{target}")
                conn.exec_driver_sql(f"EXEC sys.sp_rename N'{self.settings.analytics_sqlserver_schema}.{stage}', N'{report.table_name}'")
        finally:
            engine.dispose()

    def _append_stock_snapshot(self, frame: pd.DataFrame, report: ReportTable) -> None:
        self._validate_schema()
        dtypes = self._sql_dtypes(frame)
        engine = create_engine(
            self.settings.analytics_sqlserver_url,
            pool_pre_ping=True,
            fast_executemany=not self._has_decimal_sql_types(dtypes),
        )
        stage = f"ql_stage_stock_{uuid4().hex[:8]}"
        try:
            self._ensure_target_schema(engine)
            with engine.begin() as conn:
                frame.to_sql(stage, conn, schema=self.settings.analytics_sqlserver_schema,
                             if_exists="fail", index=False, chunksize=1000, method=None,
                             dtype=dtypes)
                preparer = engine.dialect.identifier_preparer
                schema = preparer.quote_identifier(self.settings.analytics_sqlserver_schema)
                target = preparer.quote_identifier(report.table_name)
                staging = preparer.quote_identifier(stage)
                qualified_target = f"{schema}.{target}"
                qualified_stage = f"{schema}.{staging}"
                if not inspect(conn).has_table(report.table_name, schema=self.settings.analytics_sqlserver_schema):
                    conn.exec_driver_sql(f"EXEC sys.sp_rename N'{self.settings.analytics_sqlserver_schema}.{stage}', N'{report.table_name}'")
                else:
                    columns = [str(column) for column in frame.columns]
                    quoted_columns = ", ".join(preparer.quote_identifier(column) for column in columns)
                    conn.execute(text(f"DELETE FROM {qualified_target} WHERE snapshot_date = :snapshot_date"),
                                 {"snapshot_date": frame["snapshot_date"].iloc[0] if not frame.empty else date.today()})
                    if not frame.empty:
                        conn.exec_driver_sql(
                            f"INSERT INTO {qualified_target} ({quoted_columns}) SELECT {quoted_columns} FROM {qualified_stage}"
                        )
                    conn.exec_driver_sql(f"DROP TABLE {qualified_stage}")
                    conn.execute(text(f"DELETE FROM {qualified_target} WHERE snapshot_date < DATEADD(day, -730, CAST(GETDATE() AS date))"))
        finally:
            engine.dispose()

    def _read_target_preview(self, report: ReportTable, limit: int) -> pd.DataFrame:
        engine = create_engine(self.settings.analytics_sqlserver_url, pool_pre_ping=True)
        try:
            self._validate_schema()
            preparer = engine.dialect.identifier_preparer
            table = f"{preparer.quote_identifier(self.settings.analytics_sqlserver_schema)}.{preparer.quote_identifier(report.table_name)}"
            return pd.read_sql_query(text(f"SELECT TOP ({int(limit)}) * FROM {table}"), engine)
        finally:
            engine.dispose()

    def _ensure_target_schema(self, engine: Engine) -> None:
        schema = self.settings.analytics_sqlserver_schema
        with engine.begin() as conn:
            conn.exec_driver_sql(
                f"IF SCHEMA_ID(N'{schema}') IS NULL EXEC(N'CREATE SCHEMA [{schema}]')"
            )

    def _validate_schema(self) -> None:
        if not IDENTIFIER_RE.match(self.settings.analytics_sqlserver_schema):
            raise ValueError("ANALYTICS_SQLSERVER_SCHEMA must be a plain SQL identifier.")

    @staticmethod
    def _sql_dtypes(frame: pd.DataFrame) -> dict[str, Any]:
        """Preserve text as Unicode and give Decimal columns an exact SQL type."""
        dtypes: dict[str, Any] = {}
        for column in frame.select_dtypes(include=["object", "string"]).columns:
            values = frame[column].dropna()
            if values.empty or all(isinstance(value, str) for value in values):
                # Preserve Bangla and other Unicode values in report exports.
                dtypes[str(column)] = NVARCHAR(None)
                continue

            if all(
                isinstance(value, (Decimal, int)) and not isinstance(value, bool)
                for value in values
            ):
                decimals = [value if isinstance(value, Decimal) else Decimal(value) for value in values]
                if any(not value.is_finite() for value in decimals):
                    raise ValueError(f"Column {column!r} contains a non-finite decimal value.")
                scale = max(max(0, -value.as_tuple().exponent) for value in decimals)
                integer_digits = max(
                    1 if value.is_zero() else max(0, value.copy_abs().adjusted() + 1)
                    for value in decimals
                )
                precision = max(1, integer_digits + scale)
                if precision > 38:
                    raise ValueError(
                        f"Column {column!r} needs decimal precision {precision}; "
                        "SQL Server supports at most 38 digits."
                    )
                dtypes[str(column)] = Numeric(precision=precision, scale=scale)

        return dtypes

    @staticmethod
    def _has_decimal_sql_types(dtypes: dict[str, Any]) -> bool:
        return any(isinstance(sql_type, Numeric) for sql_type in dtypes.values())

    def _require_connections(self) -> None:
        if not self.settings.source_sqlserver_url:
            raise RuntimeError("SOURCE_SQLSERVER_URL is not configured.")
        if not self.settings.analytics_sqlserver_url:
            raise RuntimeError("ANALYTICS_SQLSERVER_URL is not configured.")

    def _qualified_target_name(self, report: ReportTable) -> str:
        return f"{self.settings.analytics_sqlserver_schema}.{report.table_name}"

    def _dataset_id(self, table_key: str) -> str:
        return uuid5(NAMESPACE_URL, f"querylens:database-table:{table_key}").hex

    def _dataset_row(self, report: ReportTable, frame: pd.DataFrame, prepared: dict[str, Any], status: str, error: str | None) -> dict[str, Any]:
        return {
            "id": self._dataset_id(report.key),
            "filename": report.title,
            "original_path": prepared["lida_path"],
            "prepared_path": prepared["prepared_path"],
            "lida_path": prepared["lida_path"],
            "status": status,
            "source_table": report.key,
            "row_count": int(len(frame)),
            "column_count": int(len(frame.columns)),
            "columns_json": to_json(prepared["columns"]),
            "sample_rows_json": to_json(prepared["sample_rows"]),
            "available_sheets_json": "[]",
            "summary_status": None,
            "summary_json": None,
            "error": error,
        }

    def _periods(self, months: int) -> list[str]:
        today = date.today()
        year, month = today.year, today.month
        periods = []
        for _ in range(months):
            periods.append(f"{year:04d}{month:02d}")
            month -= 1
            if month == 0:
                month, year = 12, year - 1
        return list(reversed(periods))

    @staticmethod
    def _month_start_months_ago(months: int) -> date:
        today = date.today()
        absolute_month = today.year * 12 + today.month - 1 - months
        year, month0 = divmod(absolute_month, 12)
        return date(year, month0 + 1, 1)

    @staticmethod
    def _json_value(dataset: dict[str, Any] | None, key: str, default: Any) -> Any:
        if not dataset:
            return default
        import json
        try:
            return json.loads(dataset.get(key) or "null") or default
        except (TypeError, ValueError):
            return default
