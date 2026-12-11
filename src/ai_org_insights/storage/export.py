"""CSV and optional Parquet writers."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from ai_org_insights.errors import ExportError


def write_csv(path: Path, headers: list[str], rows: list[list[object]], *, bom: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(headers)
    writer.writerows(rows)
    text = buffer.getvalue()
    data = text.encode("utf-8")
    if bom:
        data = b"\xef\xbb\xbf" + data
    path.write_bytes(data)


def csv_text(headers: list[str], rows: list[list[object]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(headers)
    writer.writerows(rows)
    return buffer.getvalue()


def write_parquet(path: Path, headers: list[str], rows: list[list[object]]) -> None:
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise ExportError(
            "Parquet export needs the parquet extra: pip install 'ai-org-insights[parquet]'"
        ) from exc
    columns = {
        header: [row[index] if index < len(row) else None for row in rows]
        for index, header in enumerate(headers)
    }
    table = pa.table(columns)
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, path)
