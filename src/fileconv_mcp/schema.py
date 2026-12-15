"""Deterministic schema sniffing and scalar type inference."""

from __future__ import annotations

import math
import re
from typing import Any

from fileconv_mcp.models import ColumnSchema, DataFormat, Dataset

_INT_RE = re.compile(r"^[+-]?(?:0|[1-9][0-9]*)$")
_FLOAT_RE = re.compile(
    r"^[+-]?(?:(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|[0-9]+[eE][+-]?[0-9]+)$"
)

UNTYPED_FORMATS: frozenset[DataFormat] = frozenset(
    {
        DataFormat.CSV,
        DataFormat.TSV,
        DataFormat.MARKDOWN,
        DataFormat.INI,
        DataFormat.XML,
    }
)


def classify_string_scalar(text: str, *, empty_as_null: bool = True) -> tuple[str, Any]:
    """Deterministically infer scalar type and parsed value for a string."""
    if text == "":
        return ("null", None) if empty_as_null else ("string", "")

    stripped = text.strip()
    if stripped == "":
        return ("string", text)

    low = stripped.lower()
    if low == "true":
        return ("bool", True)
    if low == "false":
        return ("bool", False)

    if _INT_RE.match(stripped):
        return ("int", int(stripped))

    if _FLOAT_RE.match(stripped):
        val = float(stripped)
        if math.isfinite(val):
            return ("float", val)

    return ("string", text)


def classify_value(value: Any, *, parse_strings: bool = True, empty_as_null: bool = True) -> str:
    """Return the inferred scalar/composite type name for a single cell value."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    if isinstance(value, str):
        if parse_strings:
            inferred_type, _ = classify_string_scalar(value, empty_as_null=empty_as_null)
            return inferred_type
        return "string"
    return "string"


def merge_column_types(observed_types: set[str]) -> str:
    """Resolve a set of observed non-null cell types to a single column type."""
    non_null = observed_types - {"null"}
    if not non_null:
        return "null"
    if len(non_null) == 1:
        return next(iter(non_null))
    if non_null == {"int", "float"}:
        return "float"
    if non_null <= {"object", "array"}:
        return "json"
    return "string"


def infer_dataset_schema(
    dataset: Dataset,
    *,
    sample_limit: int = 3,
) -> list[ColumnSchema]:
    """Compute deterministic schema metadata for every column in a dataset."""
    is_untyped = dataset.source_format in UNTYPED_FORMATS
    schemas: list[ColumnSchema] = []

    for col in dataset.columns:
        observed_types: set[str] = set()
        null_count = 0
        non_null_count = 0
        unique_keys: set[str] = set()
        samples: list[Any] = []

        for row in dataset.rows:
            val = row.get(col)
            cell_type = classify_value(
                val,
                parse_strings=is_untyped,
                empty_as_null=is_untyped,
            )
            if cell_type == "null":
                null_count += 1
                observed_types.add("null")
                continue

            non_null_count += 1
            observed_types.add(cell_type)
            key = f"{type(val).__name__}:{val!r}"
            if key not in unique_keys:
                unique_keys.add(key)
                if len(samples) < sample_limit:
                    samples.append(val)

        inferred_type = merge_column_types(observed_types)
        schemas.append(
            ColumnSchema(
                name=col,
                inferred_type=inferred_type,
                nullable=null_count > 0,
                null_count=null_count,
                non_null_count=non_null_count,
                unique_count=len(unique_keys),
                sample_values=samples,
            )
        )

    return schemas


def coerce_dataset_types(dataset: Dataset) -> tuple[Dataset, list[str]]:
    """Coerce string values to their column-consistent inferred scalar types.

    Each column is promoted uniformly: e.g. if a column contains only ints and
    floats, every non-null value becomes a float; if any non-null value is an
    arbitrary string, the entire column remains strings so schemas stay uniform.
    """
    schemas = infer_dataset_schema(dataset)
    schema_by_col = {col.name: col.inferred_type for col in schemas}
    is_untyped = dataset.source_format in UNTYPED_FORMATS
    warnings: list[str] = []

    coerced_rows: list[dict[str, Any]] = []
    coerced_cols: set[str] = set()

    for row in dataset.rows:
        new_row: dict[str, Any] = {}
        for col in dataset.columns:
            val = row.get(col)
            target_type = schema_by_col.get(col, "string")

            if val is None or (is_untyped and val == ""):
                new_row[col] = None
                continue

            if not isinstance(val, str):
                if target_type == "float" and isinstance(val, int) and not isinstance(val, bool):
                    new_row[col] = float(val)
                else:
                    new_row[col] = val
                continue

            if target_type == "bool":
                _, parsed = classify_string_scalar(val, empty_as_null=is_untyped)
                new_row[col] = bool(parsed)
                coerced_cols.add(col)
            elif target_type == "int":
                _, parsed = classify_string_scalar(val, empty_as_null=is_untyped)
                new_row[col] = int(parsed)
                coerced_cols.add(col)
            elif target_type == "float":
                _, parsed = classify_string_scalar(val, empty_as_null=is_untyped)
                new_row[col] = float(parsed)
                coerced_cols.add(col)
            elif target_type == "null":
                new_row[col] = None
            else:
                new_row[col] = val
        coerced_rows.append(new_row)

    if coerced_cols:
        cols_list = ", ".join(col for col in dataset.columns if col in coerced_cols)
        warnings.append(f"Inferred scalar types applied to columns: {cols_list}")

    return (
        Dataset(
            columns=list(dataset.columns),
            rows=coerced_rows,
            source_format=dataset.source_format,
            metadata=dict(dataset.metadata),
        ),
        warnings,
    )
