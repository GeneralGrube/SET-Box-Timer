from __future__ import annotations

import random
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4


PUZZLE_IDS = tuple(range(1, 8))
DUEL_PUZZLE_IDS = tuple(range(1, 6))
MODE_IDS = ("open", "single_duel", "team_duel", "open_day")
MAX_HIGHSCORES = 10


@dataclass(frozen=True)
class Player:
    index: int
    name: str
    semester: int | None = None
    age: int | None = None
    anonymous: bool = False

    @property
    def display_name(self) -> str:
        if self.anonymous or not self.name.strip():
            return f"Participant {self.index + 1}"
        return self.name.strip()


@dataclass(frozen=True)
class ScheduledTask:
    player_index: int
    puzzle_id: int
    team_index: int | None = None


def format_time(seconds: float | None) -> str:
    if seconds is None:
        seconds = 0.0
    if not math.isfinite(seconds):
        seconds = 0.0
    tenths = round(max(0.0, seconds) * 10)
    minutes, remainder = divmod(tenths, 600)
    whole_seconds, tenth = divmod(remainder, 10)
    return f"{minutes:02d}:{whole_seconds:02d}.{tenth}"


def validate_player_names(names: list[str], *, allow_blank: bool = False) -> str | None:
    normalized = [name.strip().casefold() for name in names]
    if not allow_blank and any(not name for name in normalized):
        return "blank"
    named = [name for name in normalized if name]
    if len(named) != len(set(named)):
        return "duplicate"
    return None


def balanced_team_rounds(num_players: int) -> tuple[int, ...]:
    """Return allowed Team Duel turn counts that divide evenly within both teams."""
    if not 4 <= num_players <= 8:
        raise ValueError("Invalid number of players for Team Duel.")
    team_sizes = (num_players // 2, (num_players + 1) // 2)
    interval = math.lcm(*team_sizes)
    maximum_rounds = min(team_sizes) * len(DUEL_PUZZLE_IDS)
    return tuple(range(interval, maximum_rounds + 1, interval))


def game_setup(
    mode: str,
    num_players: int,
    rounds: int,
    random_pairing: bool = False,
    seed: int | None = None,
) -> tuple[list[ScheduledTask], dict[int, list[int]]]:
    """Create a complete duel queue and its team roster when applicable.

    ``rounds`` is rounds per player for single duels and turns per team for
    team duels.
    """
    if mode not in ("single_duel", "team_duel"):
        raise ValueError(f"Unsupported scheduled mode: {mode}")
    valid_player_count = (
        2 <= num_players <= 8
        if mode == "single_duel"
        else 4 <= num_players <= 8
    )
    if not valid_player_count:
        raise ValueError("Invalid number of players for this game mode.")
    if rounds < 1:
        raise ValueError("At least one round is required.")

    rng = random.Random(seed)
    players = list(range(num_players))
    if random_pairing:
        rng.shuffle(players)

    if mode == "single_duel":
        if rounds > len(DUEL_PUZZLE_IDS):
            raise ValueError(f"At most {len(DUEL_PUZZLE_IDS)} rounds per player are supported.")
        shared_puzzles = rng.sample(DUEL_PUZZLE_IDS, k=rounds)
        first_occurrence_players = players.copy()
        rng.shuffle(first_occurrence_players)
        first_occurrences: dict[int, list[int]] = {
            player: [] for player in players
        }
        for index, puzzle_id in enumerate(shared_puzzles):
            player = first_occurrence_players[index % num_players]
            first_occurrences[player].append(puzzle_id)

        player_puzzles = {}
        for player in players:
            remaining = [
                puzzle_id
                for puzzle_id in shared_puzzles
                if puzzle_id not in first_occurrences[player]
            ]
            rng.shuffle(remaining)
            player_puzzles[player] = [*first_occurrences[player], *remaining]

        tasks: list[ScheduledTask] = []
        used_puzzles = {player: set() for player in players}
        seen_puzzles: set[int] = set()
        for round_index in range(rounds):
            new_puzzle_players = [
                player
                for player in players
                if round_index < len(first_occurrences[player])
            ]
            rng.shuffle(new_puzzle_players)
            round_players = players.copy()
            rng.shuffle(round_players)
            round_tasks: list[ScheduledTask] = []
            for player in new_puzzle_players:
                puzzle_id = player_puzzles[player][round_index]
                round_tasks.append(ScheduledTask(player, puzzle_id))
                used_puzzles[player].add(puzzle_id)
                seen_puzzles.add(puzzle_id)

            for player in round_players:
                if player in new_puzzle_players:
                    continue
                available = [
                    puzzle_id
                    for puzzle_id in player_puzzles[player]
                    if puzzle_id in seen_puzzles
                    and puzzle_id not in used_puzzles[player]
                ]
                if not available:
                    raise ValueError("Could not create a fair single-duel puzzle queue.")
                puzzle_id = rng.choice(available)
                round_tasks.append(ScheduledTask(player, puzzle_id))
                used_puzzles[player].add(puzzle_id)
            tasks.extend(round_tasks)
        return tasks, {}

    teams = {0: [], 1: []}
    for position, player in enumerate(players):
        teams[position % 2].append(player)
    if not teams[0] or not teams[1]:
        raise ValueError("Both teams must have at least one player.")
    if max(map(len, teams.values())) - min(map(len, teams.values())) > 1:
        raise ValueError("Team sizes must differ by at most one.")

    smallest_team_size = min(map(len, teams.values()))
    max_rounds = len(DUEL_PUZZLE_IDS) * smallest_team_size
    if rounds > max_rounds:
        raise ValueError(f"At most {max_rounds} tasks per team are supported.")

    if rounds < len(DUEL_PUZZLE_IDS):
        shared_puzzles = rng.sample(DUEL_PUZZLE_IDS, k=rounds)
        puzzle_counts = {puzzle_id: 1 for puzzle_id in shared_puzzles}
    else:
        puzzle_counts = {
            puzzle_id: rounds // len(DUEL_PUZZLE_IDS)
            for puzzle_id in DUEL_PUZZLE_IDS
        }
        extra_puzzles = rng.sample(
            DUEL_PUZZLE_IDS,
            k=rounds % len(DUEL_PUZZLE_IDS),
        )
        for puzzle_id in extra_puzzles:
            puzzle_counts[puzzle_id] += 1
        shared_puzzles = list(DUEL_PUZZLE_IDS)

    starting_team = rng.randrange(2)
    first_appearance_count = len(shared_puzzles)
    starting_team_quota = (first_appearance_count + 1) // 2
    first_appearance_puzzles = shared_puzzles.copy()
    rng.shuffle(first_appearance_puzzles)
    first_team_puzzles = {
        starting_team: first_appearance_puzzles[:starting_team_quota],
        1 - starting_team: first_appearance_puzzles[starting_team_quota:],
    }

    team_puzzles: dict[int, list[int]] = {}
    for team_index in teams:
        remaining_counts = dict(puzzle_counts)
        prefix = first_team_puzzles[team_index]
        for puzzle_id in prefix:
            remaining_counts[puzzle_id] -= 1
        remainder = [
            puzzle_id
            for puzzle_id, count in remaining_counts.items()
            for _ in range(count)
        ]
        rng.shuffle(remainder)
        team_puzzles[team_index] = [*prefix, *remainder]

    team_tasks: dict[int, list[ScheduledTask]] = {}
    for team_index, members in teams.items():
        member_order = members.copy()
        rng.shuffle(member_order)
        min_member_tasks, extra_member_tasks = divmod(rounds, len(members))
        member_task_capacity = {
            player: min_member_tasks for player in member_order
        }
        extra_task_members = member_order.copy()
        rng.shuffle(extra_task_members)
        for player in extra_task_members[:extra_member_tasks]:
            member_task_capacity[player] += 1

        puzzle_task_counts = {
            puzzle_id: team_puzzles[team_index].count(puzzle_id)
            for puzzle_id in shared_puzzles
        }
        puzzle_order = list(shared_puzzles)
        rng.shuffle(puzzle_order)
        puzzle_order.sort(
            key=lambda puzzle_id: puzzle_task_counts[puzzle_id],
            reverse=True,
        )
        members_by_puzzle: dict[int, list[int]] = {}
        remaining_capacity = member_task_capacity.copy()
        for puzzle_id in puzzle_order:
            available_members = [
                player for player in member_order if remaining_capacity[player] > 0
            ]
            rng.shuffle(available_members)
            available_members.sort(
                key=lambda player: remaining_capacity[player],
                reverse=True,
            )
            assigned_members = available_members[
                : puzzle_task_counts[puzzle_id]
            ]
            if len(assigned_members) != puzzle_task_counts[puzzle_id]:
                raise ValueError(
                    f"Could not assign puzzle {puzzle_id} to unique team members."
                )
            members_by_puzzle[puzzle_id] = assigned_members
            for player in assigned_members:
                remaining_capacity[player] -= 1

        if any(remaining_capacity.values()):
            raise ValueError("Could not balance task counts among team members.")

        team_tasks[team_index] = []
        for puzzle_id in team_puzzles[team_index]:
            if not members_by_puzzle[puzzle_id]:
                raise ValueError(
                    f"Could not assign puzzle {puzzle_id} to a unique team member."
                )
            player = members_by_puzzle[puzzle_id].pop()
            team_tasks[team_index].append(
                ScheduledTask(player, puzzle_id, team_index)
            )

    tasks = []
    for turn in range(rounds):
        for team_index in (starting_team, 1 - starting_team):
            tasks.append(team_tasks[team_index][turn])
    return tasks, teams


def calculate_rankings(
    mode: str,
    players: list[Player],
    scores: list[dict[str, Any]],
    teams: dict[int, list[int]] | None = None,
    team_names: dict[int, str] | None = None,
) -> list[dict[str, Any]]:
    recorded_by_player: dict[int, list[dict[str, Any]]] = {}
    for score in scores:
        recorded_by_player.setdefault(int(score["player_index"]), []).append(score)

    if mode == "single_duel":
        rows = []
        for player in players:
            recorded = recorded_by_player.get(player.index, [])
            if recorded:
                rows.append(
                    {
                        "name": player.display_name,
                        "total_seconds": sum(float(row["time_seconds"]) for row in recorded),
                        "tasks_completed": len(recorded),
                        "puzzles_completed": [
                            int(row["puzzle_id"]) for row in recorded
                        ],
                        "members": [player.display_name],
                    }
                )
    elif mode == "team_duel":
        rows = []
        for team_index, members in (teams or {}).items():
            team_scores = [
                score for score in scores if int(score["player_index"]) in members
            ]
            if team_scores:
                rows.append(
                    {
                        "name": (team_names or {}).get(team_index, f"Team {team_index + 1}"),
                        "total_seconds": sum(float(row["time_seconds"]) for row in team_scores),
                        "tasks_completed": len(team_scores),
                        "puzzles_completed": [
                            int(row["puzzle_id"]) for row in team_scores
                        ],
                        "members": [players[index].display_name for index in members],
                    }
                )
    else:
        return []
    return sorted(rows, key=lambda row: (row["total_seconds"], row["name"].casefold()))


def make_score(
    *,
    player: Player,
    puzzle_id: int,
    time_seconds: float,
    mode: str,
    session_id: str,
    team_index: int | None = None,
    survey_enabled: bool = False,
    study_id: int | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    if puzzle_id not in PUZZLE_IDS:
        raise ValueError(f"Unknown puzzle ID: {puzzle_id}")
    if not math.isfinite(time_seconds) or time_seconds < 0:
        raise ValueError("Elapsed time must be finite and non-negative.")
    if study_id is not None and not survey_enabled:
        raise ValueError("Study IDs are only allowed when the survey is enabled.")
    recorded_at = timestamp or datetime.now(timezone.utc).isoformat()
    return {
        "player_index": player.index,
        "player": player.display_name,
        "semester": player.semester,
        "age": player.age,
        "study_id": study_id if survey_enabled else None,
        "puzzle_id": puzzle_id,
        "time_seconds": round(float(time_seconds), 3),
        "time_str": format_time(time_seconds),
        "timestamp": recorded_at,
        "mode": mode,
        "session_id": session_id,
        "record_id": str(uuid4()),
        "team_index": team_index,
    }
