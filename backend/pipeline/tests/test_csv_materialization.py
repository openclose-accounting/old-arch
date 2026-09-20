from __future__ import annotations

import openpyxl
import pytest

from pipeline.db_runner import _write_csv_as_xlsx


def test_csv_materialization_preserves_quoted_values_and_delimiters(tmp_path):
    destination = tmp_path / "converted.xlsx"

    _write_csv_as_xlsx(
        'Date,Description,Amount\n'
        '2026-02-01,"settlement, card",100.10\n'.encode(),
        destination,
    )

    workbook = openpyxl.load_workbook(destination, data_only=False)
    try:
        worksheet = workbook["CSV"]
        assert worksheet["A2"].value == "2026-02-01"
        assert worksheet["B2"].value == "settlement, card"
        assert worksheet["C2"].value == "100.10"
    finally:
        workbook.close()


@pytest.mark.parametrize("content", [b"", b"\n", b"\xff\xfe\xfd"])
def test_csv_materialization_rejects_empty_or_invalid_text(tmp_path, content):
    with pytest.raises(ValueError):
        _write_csv_as_xlsx(content, tmp_path / "converted.xlsx")
