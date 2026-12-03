from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    width: int
    height: int


def split_grid(
    area: Rect, count: int, columns: int, *, column_major: bool = False
) -> list[Rect]:
    """Split *area* into deterministic cells without losing remainder pixels."""
    if count <= 0:
        return []
    if columns <= 0:
        raise ValueError("columns must be positive")

    columns = min(columns, count)
    rows = math.ceil(count / columns)
    x_edges = [area.left + area.width * i // columns for i in range(columns + 1)]
    y_edges = [area.top + area.height * i // rows for i in range(rows + 1)]
    cells: list[Rect] = []
    for index in range(count):
        if column_major:
            column, row = divmod(index, rows)
        else:
            row, column = divmod(index, columns)
        cells.append(
            Rect(
                x_edges[column],
                y_edges[row],
                x_edges[column + 1] - x_edges[column],
                y_edges[row + 1] - y_edges[row],
            )
        )
    return cells


def columns_for_preset(preset: str, count: int) -> int:
    if preset == "vertical-6":
        return 1
    if preset == "vertical-6x2":
        return 6
    if preset == "columns-6":
        return 6
    if preset == "columns-12":
        return 12
    if preset == "grid-6":
        return 3
    if preset in {"grid-8", "grid-12"}:
        return 4
    if preset == "auto":
        return max(1, math.ceil(math.sqrt(max(1, count))))
    raise ValueError(f"unknown preset: {preset}")


def slots_for_preset(preset: str, count: int) -> int:
    """Return fixed preset capacity, while allowing overflow into extra rows."""
    if preset == "vertical-6":
        return max(6, count)
    if preset == "vertical-6x2":
        return max(12, count)
    if preset in {"columns-6", "grid-6"}:
        return max(6, count)
    if preset == "grid-8":
        return 8
    if preset in {"columns-12", "grid-12"}:
        return max(12, count)
    if preset == "auto":
        return count
    raise ValueError(f"unknown preset: {preset}")
