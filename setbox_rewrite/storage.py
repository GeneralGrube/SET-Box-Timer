from __future__ import annotations

import json
import math
import os
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

import pandas as pd

from .domain import MAX_HIGHSCORES, format_time

SHEET_COLUMNS = ["Player", "Semester", "StudyID", "Time", "Puzzle", "Recorded", "Mode"]


class StorageError(RuntimeError):
    """A storage operation failed and must be shown to the operator."""


def select_storage_mode(deployment: str, sheets_configured: bool) -> str:
    if deployment not in {"local", "online"}:
        raise ValueError(f"Unsupported deployment mode: {deployment}")
    if sheets_configured:
        return "sheets"
    return "local" if deployment == "local" else "session"


def highscores_by_puzzle(
    scores: list[dict[str, Any]],
    limit: int = MAX_HIGHSCORES,
) -> dict[int, list[dict[str, Any]]]:
    grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for score in scores:
        try:
            puzzle_id = int(score["puzzle_id"])
            seconds = float(score["time_seconds"])
            if puzzle_id < 1 or puzzle_id > 7 or not math.isfinite(seconds) or seconds < 0:
                continue
            normalized = dict(score)
            normalized["puzzle_id"] = puzzle_id
            normalized["time_seconds"] = seconds
            normalized.setdefault("player", "Anonymous")
            normalized.setdefault("time_str", format_time(seconds))
            normalized.setdefault("timestamp", "")
            grouped[puzzle_id].append(normalized)
        except (KeyError, TypeError, ValueError):
            continue
    return {
        puzzle_id: sorted(rows, key=lambda row: (row["time_seconds"], row["timestamp"]))[:limit]
        for puzzle_id, rows in grouped.items()
    }


def invalid_score_count(scores: list[dict[str, Any]]) -> int:
    invalid = 0
    for score in scores:
        try:
            puzzle_id = int(score["puzzle_id"])
            seconds = float(score["time_seconds"])
            if not 1 <= puzzle_id <= 7 or not math.isfinite(seconds) or seconds < 0:
                invalid += 1
        except (KeyError, TypeError, ValueError):
            invalid += 1
    return invalid


def load_local_scores(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        with path.open(encoding="utf-8") as source:
            data = json.load(source)
    except (OSError, json.JSONDecodeError) as error:
        raise StorageError(f"Could not read local high scores from {path}: {error}") from error

    if isinstance(data, dict) and isinstance(data.get("scores"), list):
        return data["scores"]
    if isinstance(data, dict):
        migrated: list[dict[str, Any]] = []
        for puzzle_label, entries in data.items():
            if not isinstance(entries, list):
                continue
            try:
                puzzle_id = int(str(puzzle_label).split(maxsplit=1)[0])
            except ValueError:
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                try:
                    elapsed = float(entry.get("time_seconds", entry.get("time", 0)))
                except (TypeError, ValueError):
                    continue
                migrated.append(
                    {
                        **entry,
                        "puzzle_id": puzzle_id,
                        "player": entry.get("player", "Anonymous"),
                        "time_seconds": elapsed,
                        "time_str": entry.get("time_str", format_time(elapsed)),
                        "timestamp": entry.get("timestamp", ""),
                    }
                )
        return migrated
    if isinstance(data, list):
        return [entry for entry in data if isinstance(entry, dict)]
    raise StorageError(f"Unsupported local high-score format in {path}.")


def check_local_storage_writable(path: Path) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=path.parent,
            prefix=".setbox-write-check-",
            delete=True,
        ):
            pass
    except OSError as error:
        raise StorageError(
            f"Local high-score directory is not writable: {path.parent}: {error}"
        ) from error


def save_local_scores(path: Path, scores: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = [
        row
        for puzzle_scores in highscores_by_puzzle(scores).values()
        for row in puzzle_scores
    ]
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as destination:
            temporary_path = Path(destination.name)
            json.dump({"version": 1, "scores": normalized}, destination, ensure_ascii=False, indent=2)
            destination.write("\n")
        os.replace(temporary_path, path)
    except OSError as error:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise StorageError(f"Could not save local high scores to {path}: {error}") from error


def _puzzle_id(raw: Any) -> int | None:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        try:
            numeric_value = float(raw)
        except (TypeError, ValueError):
            numeric_value = None
        if numeric_value is not None and numeric_value.is_integer():
            value = int(numeric_value)
        else:
            prefix = str(raw or "").strip().split(maxsplit=1)
            try:
                value = int(prefix[0])
            except (IndexError, ValueError):
                return None
    return value if 1 <= value <= 7 else None


def read_sheet_scores(connection: Any) -> tuple[list[dict[str, Any]], pd.DataFrame]:
    try:
        frame = connection.read()
    except Exception as error:
        raise StorageError(f"Google Sheets read failed: {error}") from error
    if not isinstance(frame, pd.DataFrame):
        raise StorageError("Google Sheets returned data in an unsupported format.")

    scores: list[dict[str, Any]] = []
    invalid_rows = 0
    for row in frame.to_dict(orient="records"):
        puzzle_id = _puzzle_id(row.get("Puzzle", row.get("puzzle")))
        raw_time = row.get("Time", row.get("time"))
        try:
            seconds = float(raw_time)
        except (TypeError, ValueError):
            value = str(raw_time or "").strip()
            try:
                minutes, remainder = value.split(":", maxsplit=1)
                seconds = int(minutes) * 60 + float(remainder)
            except (ValueError, TypeError):
                invalid_rows += 1
                continue
        if puzzle_id is None or not math.isfinite(seconds) or seconds < 0:
            invalid_rows += 1
            continue
        scores.append(
            {
                "player": str(row.get("Player", row.get("player", "")) or "Anonymous"),
                "semester": row.get("Semester", row.get("semester")),
                "study_id": row.get("StudyID", row.get("study_id")),
                "puzzle_id": puzzle_id,
                "time_seconds": seconds,
                "time_str": format_time(seconds),
                "timestamp": str(row.get("Recorded", row.get("recorded", "")) or ""),
                "mode": str(row.get("Mode", row.get("mode", "")) or ""),
            }
        )
    frame.attrs["invalid_rows"] = invalid_rows
    return scores, frame


def append_sheet_scores(connection: Any, existing: pd.DataFrame, scores: list[dict[str, Any]]) -> int:
    rows = []
    for score in scores:
        rows.append(
            {
                "Player": score["player"],
                "Semester": (
                    score.get("semester")
                    if score.get("semester") is not None
                    else score.get("age")
                ),
                "StudyID": score.get("study_id"),
                "Time": score.get("time_str", format_time(float(score["time_seconds"]))),
                "Puzzle": int(score["puzzle_id"]),
                "Recorded": score["timestamp"],
                "Mode": score["mode"],
            }
        )
    fresh = pd.DataFrame(rows, columns=SHEET_COLUMNS)
    column_names = {column.casefold(): column for column in SHEET_COLUMNS}
    old = existing.rename(
        columns={
            column: column_names[str(column).casefold()]
            for column in existing.columns
            if str(column).casefold() in column_names
        }
    ).reindex(columns=SHEET_COLUMNS).copy()
    def normalize(column: str, value: Any) -> str:
        if pd.isna(value):
            return ""
        if column == "Puzzle":
            try:
                return str(int(float(value)))
            except (TypeError, ValueError):
                return str(value).strip()
        if column == "Time":
            try:
                seconds = float(value)
            except (TypeError, ValueError):
                text = str(value).strip()
                try:
                    minutes, remainder = text.split(":", maxsplit=1)
                    seconds = int(minutes) * 60 + float(remainder)
                except (TypeError, ValueError):
                    return text
            return format_time(seconds)
        if column in {"Semester", "StudyID"}:
            try:
                return str(int(float(value)))
            except (TypeError, ValueError):
                return str(value).strip()
        return str(value).strip()

    known = {
        tuple(normalize(column, row.get(column)) for column in SHEET_COLUMNS)
        for row in old.to_dict(orient="records")
    }
    unique_rows = []
    for row in fresh.to_dict(orient="records"):
        signature = tuple(normalize(column, row.get(column)) for column in SHEET_COLUMNS)
        if signature not in known:
            known.add(signature)
            unique_rows.append(row)
    if not unique_rows:
        return 0
    combined = pd.concat([old, pd.DataFrame(unique_rows, columns=SHEET_COLUMNS)], ignore_index=True)
    combined = combined.astype(object).where(pd.notna(combined), None)
    try:
        connection.update(data=combined)
    except Exception as error:
        raise StorageError(f"Google Sheets write failed: {error}") from error
    return len(fresh)
