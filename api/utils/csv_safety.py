"""
Neutralise spreadsheet formulas in CSV cells.

Excel, LibreOffice and Google Sheets treat a cell that starts with =, +, -
or @ as a formula, and a leading tab or carriage return can hide one. A
member-written value (a log comment, say) could otherwise run HYPERLINK,
IMAGE or DDE in the spreadsheet of whoever opens the export. Prefixing such
a value with a single quote makes the spreadsheet show it as text.

Only strings are changed: numbers (negative longitudes, for example) are
written as numbers.
"""

from typing import Any

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value: Any) -> Any:
    """Return a string cell with a leading quote if it could be read as a formula."""
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        return "'" + value
    return value


def csv_safe_row(row: dict[str, Any]) -> dict[str, Any]:
    """Apply csv_safe to every cell of a csv.DictWriter row."""
    return {key: csv_safe(value) for key, value in row.items()}
