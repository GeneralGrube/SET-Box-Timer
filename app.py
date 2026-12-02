from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

import pandas as pd
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

st.set_page_config(page_title="SET-Box", page_icon=":material/timer:", layout="centered")

from setbox_rewrite.domain import (  # noqa: E402
    DUEL_PUZZLE_IDS,
    MODE_IDS,
    PUZZLE_IDS,
    Player,
    ScheduledTask,
    balanced_team_rounds,
    calculate_rankings,
    format_time,
    game_setup,
    make_score,
    validate_player_names,
)
from setbox_rewrite.localization import load_translations, translate  # noqa: E402
from setbox_rewrite.storage import (  # noqa: E402
    SHEET_COLUMNS,
    StorageError,
    append_sheet_scores,
    check_local_storage_writable,
    highscores_by_puzzle,
    invalid_score_count,
    load_local_scores,
    read_sheet_scores,
    save_local_scores,
    select_storage_mode,
)
from setbox_rewrite.timer_component import timer_widget  # noqa: E402


PROJECT_ROOT = Path(__file__).resolve().parent
TRANSLATIONS = load_translations()
DATA_DIRECTORY = Path(os.environ.get("SETBOX_DATA_DIR", PROJECT_ROOT / "data"))
if not DATA_DIRECTORY.is_absolute():
    DATA_DIRECTORY = PROJECT_ROOT / DATA_DIRECTORY
LOCAL_SCORES_PATH = DATA_DIRECTORY / "highscores.json"
VIDEO_DIRECTORY = PROJECT_ROOT / "assets" / "videos"
SURVEY_QR_PATH = PROJECT_ROOT / "assets" / "survey_QR.svg"
REPOSITORY_URL = os.environ.get(
    "SETBOX_REPOSITORY_URL",
    "https://github.com/GeneralGrube/SET-Box-Timer",
).rstrip("/")
README_URL = os.environ.get(
    "SETBOX_README_URL",
    f"{REPOSITORY_URL}/blob/main/SET-Box_rewrite/README.md",
)


def tr(key: str, **values: object) -> str:
    return translate(TRANSLATIONS, st.session_state.get("language", "de"), key, **values)


def _sheet_configuration() -> Any | None:
    try:
        connections = st.secrets.get("connections", {})
    except StreamlitSecretNotFoundError:
        return None
    if not isinstance(connections, Mapping):
        return None
    return connections.get("gsheets")


def _survey_enabled() -> bool:
    return bool(st.session_state.get("session_survey_enabled", False))


def _deployment_mode() -> str:
    configured = os.environ.get("SETBOX_DEPLOYMENT", "auto").strip().casefold()
    if configured in {"local", "online"}:
        return configured
    if configured != "auto":
        raise ValueError("SETBOX_DEPLOYMENT must be 'auto', 'local', or 'online'.")

    cloud_flag = os.environ.get("IS_STREAMLIT_CLOUD", "").strip().casefold()
    if cloud_flag in {"1", "true", "yes", "on"}:
        return "online"
    hosting_markers = (
        "K_SERVICE",
        "WEBSITE_INSTANCE_ID",
        "DYNO",
        "RENDER",
        "FLY_APP_NAME",
        "RAILWAY_ENVIRONMENT",
        "VERCEL",
        "SPACE_ID",
        "REPL_ID",
        "REPLIT_DEPLOYMENT",
        "GITHUB_CODESPACE_TOKEN",
        "KUBERNETES_SERVICE_HOST",
    )
    codespaces_flag = os.environ.get("CODESPACES", "").strip().casefold()
    if codespaces_flag in {"1", "true", "yes", "on"} or any(
        os.environ.get(marker) for marker in hosting_markers
    ):
        return "online"
    access_url = st.context.url
    hostname = urlparse(access_url).hostname if access_url else None
    if hostname and hostname.casefold() not in {
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        return "online"
    return "local"


def _ensure_state() -> None:
    defaults: dict[str, Any] = {
        "language": "de",
        "deployment_mode": None,
        "phase": "idle",
        "storage_mode": None,
        "storage_error": None,
        "storage_loaded": False,
        "invalid_score_count": 0,
        "stored_scores": [],
        "session_scores": [],
        "session_id": None,
        "mode": "open",
        "players": [],
        "participant_roster": [
            {"name": "", "semester": None} for _ in range(10)
        ],
        "participant_count": 2,
        "active_count_mode": None,
        "schedule": [],
        "teams": {},
        "team_names": {},
        "team_preview_players": [],
        "team_preview_schedule": [],
        "team_preview_teams": {},
        "current_index": 0,
        "running": False,
        "started_at_epoch_ms": None,
        "timer_context": None,
        "last_elapsed": 0.0,
        "pending_score": None,
        "awaiting_next": False,
        "local_save_error": None,
        "local_save_success": False,
        "upload_error": None,
        "upload_success": None,
        "selected_survey_enabled": False,
        "session_survey_enabled": False,
        "study_ids": {},
        "open_day_attempt": 0,
        "confirm_restart": False,
        "draft": {},
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


def _init_storage() -> None:
    configuration = _sheet_configuration()
    mode = select_storage_mode(
        st.session_state.deployment_mode,
        sheets_configured=bool(configuration),
    )
    if st.session_state.storage_mode == mode and st.session_state.storage_loaded:
        return
    st.session_state.storage_mode = mode
    st.session_state.storage_error = None
    st.session_state.storage_loaded = False
    try:
        if mode == "session":
            scores = []
        elif mode == "local":
            if not LOCAL_SCORES_PATH.exists():
                legacy_path = PROJECT_ROOT.parent / "SET-Box" / "highscores.json"
                if legacy_path.is_file():
                    scores = load_local_scores(legacy_path)
                else:
                    scores = []
            else:
                scores = load_local_scores(LOCAL_SCORES_PATH)
            if not LOCAL_SCORES_PATH.exists() and scores:
                save_local_scores(LOCAL_SCORES_PATH, scores)
            check_local_storage_writable(LOCAL_SCORES_PATH)
        else:
            connection = st.connection("gsheets", type=_gsheets_connection_type())
            scores, frame = read_sheet_scores(connection)
            st.session_state.invalid_score_count = frame.attrs.get("invalid_rows", 0)
        if mode == "local":
            st.session_state.invalid_score_count = invalid_score_count(scores)
        st.session_state.stored_scores = scores
        st.session_state.storage_loaded = True
    except StorageError as error:
        st.session_state.stored_scores = []
        st.session_state.storage_error = str(error)
        st.session_state.invalid_score_count = 0
    except Exception as error:
        st.session_state.stored_scores = []
        st.session_state.storage_error = str(error)
        st.session_state.invalid_score_count = 0


def _gsheets_connection_type() -> type:
    from streamlit_gsheets import GSheetsConnection

    return GSheetsConnection


def _puzzle_name(puzzle_id: int) -> str:
    return tr(f"puzzle_{puzzle_id}")


def _mode_name(mode: str) -> str:
    return TRANSLATIONS[st.session_state.language]["modes"][mode]


def _mode_help(mode: str) -> str:
    return TRANSLATIONS[st.session_state.language]["mode_help"][mode]


def _puzzle_choices() -> dict[str, int]:
    return {
        f"{puzzle_id} — {_puzzle_name(puzzle_id)}": puzzle_id
        for puzzle_id in PUZZLE_IDS
    }


def _player_from_state(raw: dict[str, Any]) -> Player:
    return Player(
        index=int(raw["index"]),
        name=str(raw.get("name", "")),
        semester=raw.get("semester"),
        age=raw.get("age"),
        anonymous=bool(raw.get("anonymous", False)),
    )


def _task_from_state(raw: dict[str, Any]) -> ScheduledTask:
    return ScheduledTask(
        player_index=int(raw["player_index"]),
        puzzle_id=int(raw["puzzle_id"]),
        team_index=raw.get("team_index"),
    )


def _session_active() -> bool:
    return st.session_state.phase in {"participants", "playing", "results"}


def _new_game() -> None:
    st.session_state.phase = "settings"
    st.session_state.confirm_restart = False
    st.session_state.pending_score = None


def _reset_to_idle() -> None:
    st.session_state.phase = "idle"
    st.session_state.session_scores = []
    st.session_state.schedule = []
    st.session_state.players = []
    st.session_state.teams = {}
    st.session_state.running = False
    st.session_state.pending_score = None
    st.session_state.awaiting_next = False
    st.session_state.last_elapsed = 0.0
    st.session_state.confirm_restart = False
    st.session_state.session_survey_enabled = False
    st.session_state.study_ids = {}


def _record_score(score: dict[str, Any]) -> None:
    if any(row.get("record_id") == score["record_id"] for row in st.session_state.session_scores):
        return
    st.session_state.session_scores.append(score)
    st.session_state.pending_score = None
    st.session_state.local_save_error = None
    st.session_state.local_save_success = False
    st.session_state.last_elapsed = 0.0

    if st.session_state.mode in {"single_duel", "team_duel"}:
        if st.session_state.current_index >= len(st.session_state.schedule) - 1:
            st.session_state.phase = "results"
        else:
            st.session_state.awaiting_next = True


def _advance_task() -> None:
    st.session_state.current_index += 1
    st.session_state.awaiting_next = False
    st.session_state.last_elapsed = 0.0
    st.session_state.timer_context = None
    st.session_state.started_at_epoch_ms = None
    if st.session_state.current_index >= len(st.session_state.schedule):
        st.session_state.phase = "results"


def _results_table(scores: list[dict[str, Any]]) -> pd.DataFrame:
    rows = []
    for score in scores:
        metadata = score.get("semester")
        if metadata is None:
            metadata = score.get("age")
        row = {
            tr("player"): score.get("player", ""),
            tr("participant_metadata"): metadata if metadata is not None else "—",
            tr("puzzle"): _puzzle_name(int(score["puzzle_id"])),
            tr("recorded_time"): score.get("time_str", format_time(score["time_seconds"])),
            tr("mode"): _mode_name(score["mode"]),
            tr("recorded"): score.get("timestamp", ""),
        }
        if _survey_enabled():
            row[tr("study_id_column")] = score.get("study_id")
        rows.append(row)
    return pd.DataFrame(rows)


def _rankings_table() -> list[dict[str, Any]]:
    return calculate_rankings(
        st.session_state.mode,
        [_player_from_state(player) for player in st.session_state.players],
        st.session_state.session_scores,
        {
            int(team): [int(index) for index in members]
            for team, members in st.session_state.teams.items()
        },
        {int(team): name for team, name in st.session_state.team_names.items()},
    )

def _html_formatter(str: str, font_size: int = 48, align: str = "center", color: str ="black", font_weight: int = 700, span_only: bool = False) -> str:
    str = str.replace("\n","<br>")
    if span_only:
        return f'<span style="font-weight:{font_weight}; font-size:{font_size}px; color:{color}">{str}</span>'
    else:
        return f'<div style="text-align:{align};"><span style="font-weight:{font_weight}; font-size:{font_size}px; color:{color}">{str}</span></div>'

def _show_rankings() -> None:
    rankings = _rankings_table()
    if not rankings:
        st.info(tr("no_session_results"))
        return
    winner = rankings[0]["name"]
    st.balloons()
    st.markdown(_html_formatter(f"""And the winner is...\n🏆{winner}🏆"""), unsafe_allow_html=True)
    rows = []
    for rank, result in enumerate(rankings, start=1):
        rows.append(
            {
                tr("rank"): rank,
                tr("name"): result["name"],
                tr("total_time"): format_time(result["total_seconds"]),
                tr("tasks_completed"): ", ".join(
                    _puzzle_name(puzzle_id)
                    for puzzle_id in _ranking_puzzles(result)
                ),
                tr("team_members"): ", ".join(result["members"]),
            }
        )
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def _ranking_puzzles(result: dict[str, Any]) -> list[int]:
    puzzles = result.get("puzzles_completed")
    if puzzles is not None:
        return [int(puzzle_id) for puzzle_id in puzzles]

    member_names = set(result.get("members", []))
    member_indices = {
        int(player["index"])
        for player in st.session_state.players
        if _player_from_state(player).display_name in member_names
    }
    return [
        int(score["puzzle_id"])
        for score in st.session_state.session_scores
        if int(score["player_index"]) in member_indices
        and score.get("puzzle_id") is not None
    ]


def _study_ids_complete() -> bool:
    participant_ids = {
        str(score["player_index"])
        for score in st.session_state.session_scores
    }
    if not participant_ids:
        return False
    return all(
        type(st.session_state.study_ids.get(player_id)) is int
        and 1 <= st.session_state.study_ids[player_id] <= 500
        for player_id in participant_ids
    )


def _upload_session() -> None:
    if _survey_enabled() and not _study_ids_complete():
        st.session_state.upload_error = tr("study_id_required")
        st.session_state.upload_success = None
        return
    connection = st.connection("gsheets", type=_gsheets_connection_type())
    try:
        _, existing = read_sheet_scores(connection)
        scores = [dict(score) for score in st.session_state.session_scores]
        if _survey_enabled():
            for score in scores:
                score["study_id"] = st.session_state.study_ids.get(
                    str(score["player_index"]),
                    None,
                )
        else:
            for score in scores:
                score["study_id"] = None
        added = append_sheet_scores(connection, existing, scores)
        st.session_state.upload_success = added
        st.session_state.upload_error = None
        current, refreshed = read_sheet_scores(connection)
        st.session_state.stored_scores = current
        st.session_state.invalid_score_count = refreshed.attrs.get("invalid_rows", 0)
    except Exception as error:
        st.session_state.upload_error = str(error)
        st.session_state.upload_success = None


def _save_local_survey_ids() -> None:
    if not _study_ids_complete():
        st.session_state.local_save_error = tr("study_id_required")
        st.session_state.local_save_success = False
        return
    if not st.session_state.storage_loaded:
        st.session_state.local_save_error = (
            st.session_state.storage_error or "Local scores could not be loaded."
        )
        return
    for score in st.session_state.session_scores:
        score["study_id"] = st.session_state.study_ids.get(
            str(score["player_index"]),
            None,
        )
    session_by_id = {
        score.get("record_id"): score
        for score in st.session_state.session_scores
    }
    updated_scores = []
    for stored_score in st.session_state.stored_scores:
        record_id = stored_score.get("record_id")
        updated_scores.append(session_by_id.pop(record_id, stored_score))
    updated_scores.extend(session_by_id.values())
    try:
        save_local_scores(LOCAL_SCORES_PATH, updated_scores)
        st.session_state.stored_scores = updated_scores
        st.session_state.local_save_error = None
        st.session_state.local_save_success = True
    except StorageError as error:
        st.session_state.local_save_error = str(error)


def _show_upload_controls() -> None:
    st.subheader(tr("session_results"))
    if not st.session_state.session_scores:
        st.info(tr("no_session_results"))
        return

    if _survey_enabled():
        st.info(tr("survey_results_info"))
        st.caption(tr("survey_privacy"))
        if SURVEY_QR_PATH.is_file():
            st.image(str(SURVEY_QR_PATH), caption=tr("survey_qr_alt"), width=360)
        else:
            st.warning(tr("no_qr"))
        participant_names = {
            int(score["player_index"]): score["player"]
            for score in st.session_state.session_scores
        }
        study_ids: dict[str, int] = {}
        for player_index, name in sorted(participant_names.items()):
            key = str(player_index)
            widget_key = f"study_id_{st.session_state.session_id}_{player_index}"
            name_column, id_column = st.columns((1, 1))
            name_column.markdown(f"**{name}**")
            value = id_column.number_input(
                tr("study_id"),
                min_value=1,
                max_value=500,
                step=1,
                value=st.session_state.study_ids.get(key),
                key=widget_key,
            )
            if value is not None:
                study_ids[key] = int(value)
        st.session_state.study_ids = study_ids
        for score in st.session_state.session_scores:
            score["study_id"] = study_ids.get(str(score["player_index"]))
        if not _study_ids_complete():
            st.info(tr("study_id_required"))

    st.dataframe(
        _results_table(st.session_state.session_scores),
        hide_index=True,
        width="stretch",
    )
    if st.session_state.storage_mode == "session":
        st.info(tr("session_scores_only_details"))
        return
    if st.session_state.storage_mode == "local":
        if _survey_enabled() and st.button(
            tr("save"),
            key="save_local_survey_ids",
            disabled=not _study_ids_complete(),
            width="stretch",
        ):
            _save_local_survey_ids()
        if st.session_state.local_save_error:
            st.error(tr("local_save_error", error=st.session_state.local_save_error))
        elif st.session_state.local_save_success:
            st.success(tr("local_saved"))
        return
    if st.session_state.storage_error:
        st.error(tr("sheets_error"))
        st.caption(st.session_state.storage_error)
        return

    st.info(tr("upload_review"))
    if st.button(
        tr("upload_results"),
        type="primary",
        key="upload_session",
        disabled=_survey_enabled() and not _study_ids_complete(),
        width="stretch",
    ):
        _upload_session()
    if st.session_state.upload_error:
        st.error(tr("sheets_error"))
        st.caption(st.session_state.upload_error)
    elif st.session_state.upload_success is not None:
        if st.session_state.upload_success:
            st.success(tr("scores_saved"))
        else:
            st.info(tr("scores_already_saved"))


def _show_highscores(puzzle_id: int) -> None:
    if (
        st.session_state.storage_mode == "session"
        or not st.session_state.storage_loaded
    ):
        st.subheader(tr("session_scores_for", puzzle=_puzzle_name(puzzle_id)))
        scores = st.session_state.session_scores
    else:
        st.subheader(tr("highscores_for", puzzle=_puzzle_name(puzzle_id)))
        scores = st.session_state.stored_scores
    if st.session_state.storage_mode == "sheets":
        scores = [*scores, *st.session_state.session_scores]
    ranked = highscores_by_puzzle(scores).get(puzzle_id, [])
    if not ranked:
        st.info(tr("no_highscores"))
        return
    rows = [
        {
            tr("place"): index,
            tr("name"): score.get("player", "Anonymous"),
            tr("recorded_time"): score.get("time_str", format_time(score["time_seconds"])),
            tr("recorded"): score.get("timestamp", ""),
        }
        for index, score in enumerate(ranked, start=1)
    ]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def _retry_local_save() -> None:
    if _survey_enabled() and not _study_ids_complete():
        st.session_state.local_save_error = tr("study_id_required")
        st.session_state.local_save_success = False
        return
    try:
        latest_scores = load_local_scores(LOCAL_SCORES_PATH)
        session_scores = [dict(score) for score in st.session_state.session_scores]
        if _survey_enabled():
            for score in session_scores:
                score["study_id"] = st.session_state.study_ids[
                    str(score["player_index"])
                ]
        session_by_id = {
            score.get("record_id"): score for score in session_scores
        }
        updated_scores = []
        for stored_score in latest_scores:
            record_id = stored_score.get("record_id")
            updated_scores.append(
                session_by_id.pop(record_id, stored_score)
            )
        updated_scores.extend(session_by_id.values())
        save_local_scores(LOCAL_SCORES_PATH, updated_scores)
        st.session_state.stored_scores = updated_scores
        st.session_state.storage_loaded = True
        st.session_state.storage_error = None
        st.session_state.local_save_error = None
        st.session_state.local_save_success = True
    except StorageError as error:
        st.session_state.local_save_error = str(error)
        st.session_state.local_save_success = False


def _persist_completed_local_session() -> None:
    if (
        st.session_state.storage_mode != "local"
        or st.session_state.local_save_success
        or not st.session_state.session_scores
        or _survey_enabled()
    ):
        return
    _retry_local_save()


def _show_help(puzzle_id: int) -> None:
    with st.expander(tr("help")):
        choices = _puzzle_choices()
        labels = list(choices)
        selected_label = next(
            label for label, value in choices.items() if value == puzzle_id
        )
        help_key = f"help_puzzle_{st.session_state.language}"
        source = (
            st.session_state.get("session_id"),
            st.session_state.language,
            puzzle_id,
        )
        if st.session_state.get("help_puzzle_source") != source:
            st.session_state[help_key] = selected_label
            st.session_state.help_puzzle_source = source
        selected_label = st.selectbox(
            tr("select_puzzle_video"),
            options=labels,
            key=help_key,
        )
        selected = choices[selected_label]
        video_path = VIDEO_DIRECTORY / f"{selected}.mp4"
        if video_path.is_file():
            st.video(str(video_path))
        else:
            st.info(tr("no_video"))


def _begin_session(
    draft: dict[str, Any],
    players: list[Player],
    assignment: tuple[list[ScheduledTask], dict[int, list[int]]] | None = None,
) -> None:
    mode = draft["mode"]
    if assignment is None:
        schedule, teams = (
            game_setup(
                mode,
                num_players=len(players),
                rounds=int(draft["rounds"]),
                random_pairing=bool(draft.get("random_pairing", False)),
                seed=None,
            )
            if mode in {"single_duel", "team_duel"}
            else ([], {})
        )
    else:
        schedule, teams = assignment
    st.session_state.team_preview_players = []
    st.session_state.team_preview_schedule = []
    st.session_state.team_preview_teams = {}
    st.session_state.mode = mode
    st.session_state.draft = draft
    st.session_state.players = [
        {
            "index": player.index,
            "name": player.name,
            "semester": player.semester,
            "age": player.age,
            "anonymous": player.anonymous,
        }
        for player in players
    ]
    st.session_state.schedule = [
        {
            "player_index": task.player_index,
            "puzzle_id": task.puzzle_id,
            "team_index": task.team_index,
        }
        for task in schedule
    ]
    st.session_state.teams = teams
    st.session_state.team_names = {
        0: draft.get("team_a", tr("team_a_default")),
        1: draft.get("team_b", tr("team_b_default")),
    }
    st.session_state.session_survey_enabled = bool(
        st.session_state.selected_survey_enabled
    )
    st.session_state.current_index = 0
    st.session_state.selected_open_player = 0
    st.session_state.selected_open_puzzle = 1
    st.session_state.selected_open_day_puzzle = 1
    st.session_state.session_scores = []
    st.session_state.session_id = str(uuid4())
    st.session_state.study_ids = {}
    st.session_state.running = False
    st.session_state.started_at_epoch_ms = None
    st.session_state.timer_context = None
    st.session_state.pending_score = None
    st.session_state.awaiting_next = False
    st.session_state.last_elapsed = 0.0
    st.session_state.upload_error = None
    st.session_state.upload_success = None
    st.session_state.open_day_attempt = 0
    st.session_state.local_save_error = None
    st.session_state.local_save_success = False
    st.session_state.phase = "playing"


def _show_settings() -> None:
    st.header(tr("settings_title"))
    selected_mode = st.session_state.get("selected_setup_mode", "open")
    mode_names = TRANSLATIONS[st.session_state.language]["modes"]
    mode_options = {mode_names[mode]: mode for mode in MODE_IDS}
    mode_labels = list(mode_options)
    #mode_label = st.selectbox(
    #    tr("choose_mode"),
    #    options=mode_labels,
    #    index=MODE_IDS.index(selected_mode),
    #    key=f"setup_mode_{st.session_state.language}",
    #)
    mode_label = st.pills(
        tr("choose_mode"),
        options=mode_labels,
        selection_mode="single",
        default=mode_labels[MODE_IDS.index(selected_mode)],
        
        key=f"setup_mode_{st.session_state.language}",
        width="stretch",
    )
    mode = mode_options[mode_label]
    st.session_state.selected_setup_mode = mode
    st.caption(_mode_help(mode), text_alignment="center")

    if mode == "open_day":
        if st.button(tr("continue"), type="primary", key="settings_continue_open_day", width="stretch"):
            st.session_state.draft = {"mode": mode, "rounds": 0}
            _begin_session(st.session_state.draft, [])
            st.rerun()
        return

    if mode == "single_duel":
        min_players, max_players = 2, 8
    elif mode == "team_duel":
        min_players, max_players = 4, 8
    else:
        min_players, max_players = 1, 10
    count_key = f"players_{mode}"
    if st.session_state.active_count_mode != mode:
        st.session_state[count_key] = min(
            max_players,
            max(min_players, st.session_state.participant_count),
        )
        st.session_state.active_count_mode = mode
    num_players = st.slider(
        tr("number_of_players"),
        min_value=min_players,
        max_value=max_players,
        key=count_key,
    )

    with st.form(f"settings_{mode}"):
        draft: dict[str, Any] = {"mode": mode, "num_players": int(num_players)}
        if mode == "single_duel":
            draft["rounds"] = st.slider(
                tr("rounds_per_player"),
                min_value=1,
                max_value=5,
                value=1,
                key="single_rounds",
            )
        elif mode == "team_duel":
            smaller_team_size = int(num_players) // 2
            max_team_turns = smaller_team_size * len(DUEL_PUZZLE_IDS)
            preferred_rounds = ", ".join(
                str(round_count) for round_count in balanced_team_rounds(int(num_players))
            )
            st.info(tr("balanced_team_rounds", rounds=preferred_rounds))
            draft["rounds"] = st.slider(
                tr("rounds_per_team"),
                min_value=1,
                max_value=max_team_turns,
                value=min(max_team_turns, max(1, smaller_team_size * 2)),
                key=f"team_rounds_{num_players}",
            )
            draft["random_pairing"] = st.toggle(
                tr("random_assignment"),
                value=False,
                key="random_pairing",
            )
            col_a, col_b = st.columns(2)
            draft["team_a"] = col_a.text_input(
                tr("team_a"),
                value=tr("team_a_default"),
                key="draft_team_a",
            ).strip()
            draft["team_b"] = col_b.text_input(
                tr("team_b"),
                value=tr("team_b_default"),
                key="draft_team_b",
            ).strip()
        submitted = st.form_submit_button(tr("continue"), type="primary", width="stretch")

    if submitted:
        if mode == "team_duel" and (not draft["team_a"] or not draft["team_b"]):
            st.error(tr("setup_error"))
            return
        st.session_state.draft = draft
        st.session_state.participant_count = int(num_players)
        st.session_state.phase = "participants"
        st.rerun()


def _show_participants() -> None:
    draft = st.session_state.draft
    mode = draft["mode"]
    count = int(draft["num_players"])
    st.header(tr("participant_details"))
    with st.form("participant_details"):
        player_details: dict[int, tuple[str, int | None]] = {}
        if mode == "team_duel" and not draft.get("random_pairing", False):
            manual_teams = (
                (draft["team_a"], list(range(0, count, 2))),
                (draft["team_b"], list(range(1, count, 2))),
            )
            for team in manual_teams:
                team_name, indexes = team
                st.subheader(team_name)
                for index in indexes:
                    player_details[index] = _participant_fields(mode, index)
        else:
            for index in range(count):
                player_details[index] = _participant_fields(mode, index)

        submit_label = (
            tr("update_team_preview")
            if st.session_state.get("team_preview_schedule")
            else tr("continue")
        )
        submitted = st.form_submit_button(
            submit_label,
            type="primary",
            width="stretch",
        )
    if not submitted:
        if st.session_state.get("team_preview_schedule"):
            _show_team_preview(draft)
        return

    st.session_state.team_preview_players = []
    st.session_state.team_preview_schedule = []
    st.session_state.team_preview_teams = {}
    names = [player_details[index][0] for index in range(count)]
    issue = validate_player_names(names)
    if issue == "blank":
        st.error(tr("player_name_required"))
        return
    if issue == "duplicate":
        st.error(tr("duplicate_name"))
        return
    semesters: list[int | None] = []
    for _, semester in (player_details[index] for index in range(count)):
        if not semester:
            semesters.append(None)
            continue
        try:
            value = int(semester)
        except ValueError:
            st.error(tr("semester_invalid"))
            return
        if not 1 <= value <= 20:
            st.error(tr("semester_invalid"))
            return
        semesters.append(value)
    players = [
        Player(index=index, name=name, semester=semester or None)
        for index, (name, semester) in enumerate(zip(names, semesters, strict=True))
    ]
    roster = list(st.session_state.participant_roster)
    for player in players:
        roster[player.index] = {
            "name": player.name,
            "semester": player.semester,
        }
    st.session_state.participant_roster = roster
    st.session_state.participant_count = count
    try:
        if mode == "team_duel" and draft.get("random_pairing", False):
            schedule, teams = game_setup(
                mode,
                num_players=len(players),
                rounds=int(draft["rounds"]),
                random_pairing=True,
                seed=None,
            )
            st.session_state.team_preview_players = [
                {
                    "index": player.index,
                    "name": player.name,
                    "semester": player.semester,
                }
                for player in players
            ]
            st.session_state.team_preview_schedule = [
                {
                    "player_index": task.player_index,
                    "puzzle_id": task.puzzle_id,
                    "team_index": task.team_index,
                }
                for task in schedule
            ]
            st.session_state.team_preview_teams = teams
            st.rerun()
        _begin_session(draft, players)
    except ValueError as error:
        st.error(tr("setup_error"))
        st.caption(str(error))
        return
    st.rerun()


def _participant_fields(mode: str, index: int) -> tuple[str, int | None]:
    saved = st.session_state.participant_roster[index]
    name_column, semester_column = st.columns((2, 1))
    name = name_column.text_input(
        tr("player_name", number=index + 1),
        value=saved["name"],
        key=f"player_name_{index}",
    ).strip()
    semester = semester_column.number_input(
        f"{tr('semester')} — {index + 1}",
        key=f"semester_{index}",
        min_value=1,
        max_value=20,
        step=1,
        value=saved["semester"],
    )
    return name, semester


def _show_team_preview(draft: dict[str, Any]) -> None:
    st.subheader(tr("team_roster"))
    players = {
        int(player["index"]): player
        for player in st.session_state.team_preview_players
    }
    columns = st.columns(2)
    team_names = (draft["team_a"], draft["team_b"])
    for team_index, column in enumerate(columns):
        with column:
            st.markdown(f"**{team_names[team_index]}**")
            for player_index in st.session_state.team_preview_teams[team_index]:
                st.write(players[player_index]["name"])
    if st.button(
        tr("start_game"),
        type="primary",
        key="start_random_team_game",
        width="stretch",
    ):
        players_in_order = [
            Player(
                index=int(player["index"]),
                name=str(player["name"]),
                semester=player["semester"],
            )
            for player in st.session_state.team_preview_players
        ]
        schedule = [
            _task_from_state(task)
            for task in st.session_state.team_preview_schedule
        ]
        teams = {
            int(team): [int(index) for index in members]
            for team, members in st.session_state.team_preview_teams.items()
        }
        _begin_session(draft, players_in_order, (schedule, teams))
        st.rerun()


def _show_current_game() -> None:
    mode = st.session_state.mode
    scheduled = mode in {"single_duel", "team_duel"}
    task: ScheduledTask | None = None
    if scheduled:
        task = _task_from_state(st.session_state.schedule[st.session_state.current_index])
        player = _player_from_state(st.session_state.players[task.player_index])
        puzzle_id = task.puzzle_id
        total_tasks = len(st.session_state.schedule)
        st.progress(
            st.session_state.current_index / total_tasks,
            text=tr(
                "current_round",
                current=st.session_state.current_index + 1,
                total=total_tasks,
            ),
        )
    elif mode == "open":
        player_options = {
            f"{index + 1}. {_player_from_state(raw).display_name}": index
            for index, raw in enumerate(st.session_state.players)
        }
        player_labels = list(player_options)
        selected_label = st.pills(
            tr("choose_player"),
            options=player_labels,
            default=player_labels[
                st.session_state.get("selected_open_player", 0)
            ],
            selection_mode="single",
            wrap=True,
            width="stretch",
            key=f"open_player_{st.session_state.language}",
        )
        selected_index = player_options[selected_label]
        st.session_state.selected_open_player = selected_index
        player = _player_from_state(st.session_state.players[selected_index])
        puzzle_options = _puzzle_choices()
        puzzle_labels = list(puzzle_options)
        puzzle_label = st.pills(
            tr("choose_puzzle"),
            options=puzzle_labels,
            default=next(
                label
                for label, value in puzzle_options.items()
                if value == st.session_state.get("selected_open_puzzle", 1)
            ),
            selection_mode="single",
            wrap=True,
            width="stretch",
            key=f"open_puzzle_{st.session_state.language}",
        )
        puzzle_id = puzzle_options[puzzle_label]
        st.session_state.selected_open_puzzle = puzzle_id
    else:
        participant_key = f"{st.session_state.session_id}_{st.session_state.open_day_attempt}"
        anonymous = st.checkbox(
            tr("open_day_anonymous"),
            key=f"open_day_anonymous_{participant_key}",
        )
        name = st.text_input(
            tr("open_day_name"),
            key=f"open_day_name_{participant_key}",
            disabled=anonymous,
        ).strip()
        age_enabled = st.checkbox(
            tr("include_age"),
            key=f"open_day_age_enabled_{participant_key}",
        )
        age = None
        if age_enabled:
            age = st.slider(
                tr("open_day_age"),
                min_value=0,
                max_value=120,
                value=18,
                key=f"open_day_age_value_{participant_key}",
            )
        player = Player(
            index=int(st.session_state.open_day_attempt),
            name=name,
            age=age,
            anonymous=anonymous,
        )
        puzzle_options = _puzzle_choices()
        puzzle_labels = list(puzzle_options)
        puzzle_label = st.pills(
            tr("choose_puzzle"),
            options=puzzle_labels,
            default=next(
                label
                for label, value in puzzle_options.items()
                if value == st.session_state.get("selected_open_day_puzzle", 1)
            ),
            selection_mode="single",
            wrap=True,
            width="stretch",
            key=f"open_day_puzzle_{st.session_state.language}",
        )
        puzzle_id = puzzle_options[puzzle_label]
        st.session_state.selected_open_day_puzzle = puzzle_id

    if mode == "team_duel":
        st.markdown(
            f"**{tr('team')}:** {st.session_state.team_names[task.team_index]}  ·  "
            f"**{tr('player')}:** {player.display_name}  ·  "
            f"**{tr('puzzle')}:** {puzzle_id} — {_puzzle_name(puzzle_id)}",
            text_alignment="center",
        )
    else:
        st.markdown(
            f"**{tr('player')}:** {player.display_name}  ·  "
            f"**{tr('puzzle')}:** {puzzle_id} — {_puzzle_name(puzzle_id)}",
            text_alignment="center"
        )
    _show_help(puzzle_id)

    can_start = not st.session_state.pending_score and not st.session_state.awaiting_next
    if mode == "open_day" and not player.anonymous and not player.name:
        can_start = False
        st.warning(tr("open_day_name_required"))
    timer = timer_widget(
        running=st.session_state.running,
        elapsed_seconds=st.session_state.last_elapsed,
        start_label=tr("timer_start"),
        stop_label=tr("timer_stop"),
        disabled=not can_start,
        started_at_epoch_ms=st.session_state.started_at_epoch_ms,
        key=f"timer_{st.session_state.session_id}",
    )

    if timer.started is not None and not st.session_state.running:
        if mode == "open_day" and not player.anonymous and not player.name:
            st.warning(tr("open_day_name_required"))
        else:
            st.session_state.running = True
            st.session_state.local_save_success = False
            st.session_state.started_at_epoch_ms = float(timer.started)
            st.session_state.timer_context = {
                "player": {
                    "index": player.index,
                    "name": player.name,
                    "semester": player.semester,
                    "age": player.age,
                    "anonymous": player.anonymous,
                },
                "puzzle_id": puzzle_id,
                "team_index": task.team_index if task else None,
            }
            st.session_state.last_elapsed = 0.0

    if timer.stopped is not None and st.session_state.running:
        elapsed_seconds = float(timer.stopped) / 1000
        context = st.session_state.timer_context
        if context is not None:
            selected_player = _player_from_state(context["player"])
            score = make_score(
                player=selected_player,
                puzzle_id=int(context["puzzle_id"]),
                time_seconds=elapsed_seconds,
                mode=mode,
                session_id=st.session_state.session_id,
                team_index=context["team_index"],
                survey_enabled=_survey_enabled(),
            )
            st.session_state.pending_score = score
        st.session_state.running = False
        st.session_state.started_at_epoch_ms = None
        st.session_state.last_elapsed = elapsed_seconds

    if st.session_state.pending_score:
        pending = st.session_state.pending_score
        if float(pending["time_seconds"]) < 20:
            st.warning(tr("short_time_message"))
            col_keep, col_discard = st.columns(2)
            if col_keep.button(tr("keep_time"), type="primary", width="stretch"):
                _record_score(pending)
                if mode == "open_day":
                    st.session_state.open_day_attempt += 1
                st.rerun()
            if col_discard.button(tr("discard_time"), width="stretch"):
                st.session_state.pending_score = None
                st.session_state.last_elapsed = 0.0
                st.rerun()
        else:
            _record_score(pending)
            if mode == "open_day":
                st.session_state.open_day_attempt += 1
            st.rerun()

    if st.session_state.local_save_error:
        st.error(tr("local_save_error", error=st.session_state.local_save_error))
        if st.button(tr("retry_save"), key="retry_local_save"):
            _retry_local_save()
    elif st.session_state.local_save_success:
        st.success(tr("local_saved"))

    if st.session_state.awaiting_next:
        st.button(
            tr("next_task"),
            type="primary",
            on_click=_advance_task,
            key="next_task",
            width="stretch"
        )

    if st.session_state.session_scores:
        st.subheader(tr("session_results"))
        st.dataframe(
            _results_table(st.session_state.session_scores),
            hide_index=True,
            width="stretch",
        )

    if mode in {"open", "open_day"}:
        if st.button(tr("reset_session"), key="finish_open_session", width="stretch"):
            if st.session_state.running or st.session_state.pending_score:
                st.error(tr("timer_locked"))
            else:
                st.session_state.phase = "results"
                st.rerun()
    
    _show_highscores(puzzle_id)


def _show_results() -> None:
    _persist_completed_local_session()
    st.header(tr("results"), text_alignment="center")
    if st.session_state.mode in {"single_duel", "team_duel"}:
        _show_rankings()
    _show_upload_controls()
    if st.session_state.local_save_error:
        st.error(tr("local_save_error", error=st.session_state.local_save_error))
        if st.button(tr("retry_save"), key="retry_local_save_results"):
            _retry_local_save()
    if st.button(tr("reset_session"), type="primary", key="results_new_game", width="stretch"):
        _reset_to_idle()
        st.rerun()        


def _show_persistence_status() -> None:
    storage_mode = st.session_state.storage_mode
    storage_loaded = st.session_state.storage_loaded
    if storage_mode == "local" and storage_loaded:
        st.success(title=tr("storage_title"), body=tr("storage_local"))
    elif storage_mode == "sheets" and storage_loaded:
        st.success(title=tr("storage_title"), body=tr("storage_online"))
    else:
        st.warning(title=tr("storage_title"), body=tr("session_scores_only"))
        if storage_mode == "sheets":
            st.caption(tr("sheets_error"))
            if st.session_state.storage_error:
                st.caption(st.session_state.storage_error)
        elif storage_mode == "local" and st.session_state.storage_error:
            st.caption(
                tr("storage_local_unavailable", error=st.session_state.storage_error)
            )
        else:
            st.caption(tr("session_scores_only_details"))
    if st.session_state.invalid_score_count:
        st.warning(
            tr("invalid_scores_skipped", count=st.session_state.invalid_score_count)
        )


def _persistent_storage_available() -> bool:
    return bool(
        st.session_state.storage_loaded
        and st.session_state.storage_mode in {"local", "sheets"}
    )


def main() -> None:
    _ensure_state()
    if st.session_state.deployment_mode is None:
        st.session_state.deployment_mode = _deployment_mode()
    _init_storage()

    st.title(tr("app_title"), text_alignment="center")
    st.caption(tr("app_subtitle"), text_alignment="center")

    if st.session_state.phase == "idle":
        language = st.selectbox(
                    "Language / Sprache",
                    options=("de", "en"),
                    format_func=lambda code: "Deutsch" if code == "de" else "English",
                    key="language_choice",
                )
        st.session_state.language = language

        st.divider()
        st.markdown(tr("welcome"), text_alignment="center")
        
        st.divider()
        st.caption("Einstellungen / Settings")
       
        _show_persistence_status()
        st.markdown(
                    tr("persistence_info") +
                    f" [{tr('setup_readme')}]({README_URL}) · "
                    f"[{tr('github_repository')}]({REPOSITORY_URL})",
                    text_alignment="center",
                    )
        
        survey_available = _persistent_storage_available()
        if not survey_available:
            st.session_state.selected_survey_enabled = False
            st.session_state.survey_enabled = False
        st.session_state.setdefault(
            "survey_enabled",
            st.session_state.selected_survey_enabled,
        )
        st.toggle(
            tr("survey_enabled"),
            key="survey_enabled",
            help=tr("survey_idle_info"),
            disabled=not survey_available,
        )
        st.session_state.selected_survey_enabled = bool(
            st.session_state.survey_enabled
        )
        
        
        if st.button(tr("new_game"), type="primary", width="stretch"):
            _new_game()
            st.rerun()
    elif st.session_state.phase == "settings":
        _show_settings()
        if st.button(tr("back"), key="settings_back", width="stretch"):
            _reset_to_idle()
            st.rerun()
    elif st.session_state.phase == "participants":
        _show_participants()
        if st.button(tr("back"), key="participants_back", width="stretch"):
            st.session_state.phase = "settings"
            st.rerun()
    elif st.session_state.phase == "playing":
        st.header(_mode_name(st.session_state.mode), text_alignment="center")
        _show_current_game()
    elif st.session_state.phase == "results":
        _show_results()


_ensure_state()
main()
