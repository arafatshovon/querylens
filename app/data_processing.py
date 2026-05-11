from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from .config import Settings


def prepare_dataset(file_path: Path, dataset_id: str, settings: Settings, sheet_name: str | None = None) -> dict[str, Any]:
    extension = file_path.suffix.lower()
    available_sheets: list[str] = []
    selected_sheet = sheet_name

    if extension == ".csv":
        df = pd.read_csv(file_path)
    elif extension in {".xlsx", ".xls"}:
        excel = pd.ExcelFile(file_path)
        available_sheets = list(excel.sheet_names)
        selected_sheet = sheet_name or available_sheets[0]
        df = pd.read_excel(file_path, sheet_name=selected_sheet)
    else:
        raise ValueError(f"Unsupported file type: {extension}")

    if df.empty:
        raise ValueError("Dataset has no rows.")

    dataset_dir = settings.storage_dir / "datasets" / dataset_id / "prepared"
    dataset_dir.mkdir(parents=True, exist_ok=True)
    prepared_path = dataset_dir / "data.csv"
    lida_path = dataset_dir / "lida_input.csv"

    df.to_csv(prepared_path, index=False)
    df.head(settings.max_lida_rows).to_csv(lida_path, index=False)

    return {
        "prepared_path": str(prepared_path),
        "lida_path": str(lida_path),
        "row_count": int(len(df)),
        "column_count": int(len(df.columns)),
        "columns": profile_columns(df),
        "sample_rows": clean_records(df.head(settings.sample_rows)),
        "available_sheets": available_sheets,
        "selected_sheet": selected_sheet,
    }


def profile_columns(df: pd.DataFrame) -> list[dict[str, Any]]:
    profiles: list[dict[str, Any]] = []
    for name in df.columns:
        series = df[name]
        non_null = series.dropna()
        minimum = None
        maximum = None
        if not non_null.empty and (pd.api.types.is_numeric_dtype(series) or pd.api.types.is_datetime64_any_dtype(series)):
            minimum = non_null.min()
            maximum = non_null.max()

        profiles.append(
            {
                "name": str(name),
                "dtype": str(series.dtype),
                "null_count": int(series.isna().sum()),
                "non_null_count": int(non_null.shape[0]),
                "cardinality": int(series.nunique(dropna=True)),
                "min": normalize_value(minimum),
                "max": normalize_value(maximum),
            }
        )
    return profiles


def clean_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    cleaned = df.where(pd.notnull(df), None)
    return [{str(key): normalize_value(value) for key, value in row.items()} for row in cleaned.to_dict(orient="records")]


def normalize_value(value: Any) -> Any:
    if value is None:
        return None
    if hasattr(value, "item"):
        value = value.item()
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value

