"""
def calculate_blockings(data, dependencies, as_of):
     См. docs/CONTRACT.md и ТЗ участника.
     raise NotImplementedError("Модуль ещё не реализован")
"""



from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

DEFAULT_AS_OF = "2026-05-01T00:00:00Z"


# вспомогательные функции

def parse_data(value: Any) -> Optional[datetime]:
    """Парсит ISO-строку в aware datetime (UTC). Возвращает None, если пусто/бито."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        s = str(value)
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


def to_iso(dt: Optional[datetime]) -> Optional[str]:
    """Парсит UTC в ISO-строку. Если None - None"""
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def min_known(*values: Optional[datetime]) -> Optional[datetime]:
    """Откидывает None, возвращает минимум"""
    known = [v for v in values if v is not None]
    return min(known) if known else None


def max_known(*values: Optional[datetime]) -> Optional[datetime]:
    """Откидывает None, возвращает максимум"""
    known = [v for v in values if v is not None]
    return max(known) if known else None


def build_mr_index(dataset: dict) -> dict:
    """создаёт словарь id -> MR"""
    mr_by_id: dict = {}
    for mr in dataset.get("merge_requests", []) or []:
        mr_id = mr.get("id")
        if mr_id is None:
            continue
        mr_by_id[mr_id] = mr
    return mr_by_id


def build_users_index(dataset: dict) -> dict:
    """создаёт словарь id -> user"""
    users: dict = {}
    for u in dataset.get("users", []) or []:
        uid = u.get("id")
        if uid is not None:
            users[uid] = u
    return users


def resolve_actor(mr: Optional[dict], users: dict, warnings: list, prefix: str) -> Any:
    """Возвращает actor_id или строковый ключ unknown:mr:<id>."""
    if not mr:
        return None
    author = mr.get("author") or {}
    aid = author.get("id")
    mr_id = mr.get("id")
    if aid is None:
        key = f"unknown:mr:{mr_id}"
        warnings.append(f"{prefix}: у MR {mr_id} нет author.id, actor={key}")
        return key
    return aid


def mr_merged_at(mr: Optional[dict]) -> Optional[datetime]:
    """Возвращает дату слияния MR"""
    if not mr:
        return None
    return parse_data(mr.get("merged_at"))


def mr_created_at(mr: Optional[dict]) -> Optional[datetime]:
    """Возвращает дату создания MR"""
    if not mr:
        return None
    return parse_data(mr.get("created_at"))


def mr_closed_or_merged_at(mr: Optional[dict]) -> Optional[datetime]:
    """min(merged_at, closed_at) для зависимого MR."""
    if not mr:
        return None
    return min_known(parse_data(mr.get("merged_at")), parse_data(mr.get("closed_at")))


def mr_merged(mr: Optional[dict]) -> bool:
    """Возвращает True, если есть merge_at или state == 'merged'"'"""
    if not mr:
        return False
    return bool(mr.get("merged_at")) or mr.get("state") == "merged"


def mr_closed_without_merge(mr: Optional[dict]) -> bool:
    """Возвращает True, если MR не смёржен и закрыт"""
    if not mr:
        return False
    if mr_merged(mr):
        return False
    return mr.get("state") in ("closed", "closed_unmerged")


# основная функция

def find_blocking(
        dataset: dict,
        dependency_result: dict,
        threshold_hours: float,
        as_of: str = DEFAULT_AS_OF,
) -> dict:
    warnings: list = []

    as_of_data = parse_data(as_of) or parse_data(DEFAULT_AS_OF)
    if as_of_data is None:
        warnings.append("as_of не распознан, использовано значение по умолчанию")

    try:
        threshold = float(threshold_hours)
    except (TypeError, ValueError):
        threshold = 24.0
        warnings.append("threshold_hours не число, использовано 24.0")

    mr_by_id = build_mr_index(dataset)
    users = build_users_index(dataset)

    dependencies = (dependency_result or {}).get("dependencies") or []

    seen_pairs = set()
    unique_deps = []
    for dep in dependencies:
        if not isinstance(dep, dict):
            warnings.append("Пропущена некорректная зависимость (не dict)")
            continue
        src = dep.get("source")
        tgt = dep.get("target")
        key = (src, tgt)
        if key in seen_pairs:
            continue
        seen_pairs.add(key)
        unique_deps.append(dep)

    blockings: list = []

    for dep in unique_deps:
        blocker_id = dep.get("source")
        blocked_id = dep.get("target")

        blocker = mr_by_id.get(blocker_id)
        blocked = mr_by_id.get(blocked_id)

        sources = []
        evidence = dep.get("evidence")
        if evidence:
            sources.append(str(evidence))
        sources.append("dependencies")

        blocker_actor = resolve_actor(blocker, users, warnings, f"blocker MR {blocker_id}")
        blocked_actor = resolve_actor(blocked, users, warnings, f"blocked MR {blocked_id}")

        detected_at = parse_data(dep.get("detected_at"))
        blocker_created = mr_created_at(blocker)
        blocked_created = mr_created_at(blocked)

        start_at = max_known(
            v for v in (detected_at, blocker_created, blocked_created) if v is not None
        ) if any(v is not None for v in (detected_at, blocker_created, blocked_created)) else None

        blocker_merged_at = mr_merged_at(blocker)
        blocked_end = mr_closed_or_merged_at(blocked)

        end_candidates = [as_of_data, blocker_merged_at, blocked_end]
        end_at = min_known(*[v for v in end_candidates if v is not None])

        status = "unknown"
        duration_hours: Optional[float] = None
        is_active = False
        threshold_exceeded: Optional[bool] = None

        if blocker is None or blocked is None:
            missing = []
            if blocker is None:
                missing.append(f"blocker MR {blocker_id}")
            if blocked is None:
                missing.append(f"blocked MR {blocked_id}")
            warnings.append(
                f"Неразрешённая ссылка: {', '.join(missing)}; status=unknown"
            )
            status = "unknown"
            duration_hours = None
            is_active = False
            threshold_exceeded = None
        elif start_at is None:
            warnings.append(
                f"Нет даты начала для пары {blocker_id}->{blocked_id}; status=unknown"
            )
            status = "unknown"
            duration_hours = None
            is_active = False
            threshold_exceeded = None
        else:
            if start_at > as_of_data:
                status = "inactive"
                duration_hours = 0.0
                is_active = False
                threshold_exceeded = False
                end_at = as_of_data
            else:
                if mr_closed_without_merge(blocker) and blocker_merged_at is None:
                    status = "closed_unmerged"
                    end_at = min_known(as_of_data, blocked_end) or as_of_data
                    # активна, если зависимый ещё открыт и as_of не позже начала
                    blocked_open = not blocked.get("closed_at") and not mr_merged(blocked)
                    is_active = blocked_open and start_at <= as_of_data
                else:
                    if blocker_merged_at is not None:
                        status = "inactive"
                    elif blocked_end is not None and blocked_end <= as_of_data:
                        status = "inactive"
                    elif start_at <= as_of_data:
                        status = "active"
                        is_active = True
                    else:
                        status = "inactive"

                end_at = min_known(*[v for v in (as_of_data, blocker_merged_at, blocked_end) if v is not None])
                if end_at is None:
                    end_at = as_of_data

                if blocker_merged_at is not None and blocker_merged_at > as_of_data:
                    if not mr_closed_without_merge(blocker):
                        is_active = True
                        status = "active"
                        end_at = as_of_data

                if end_at is not None and start_at is not None and end_at >= start_at:
                    duration_hours = (end_at - start_at).total_seconds() / 3600.0
                else:
                    duration_hours = 0.0

                if (
                        not blocked.get("closed_at")
                        and not mr_merged(blocked)
                        and blocker_merged_at is None
                        and start_at <= as_of_data
                ):
                    is_active = True
                    status = "active" if status != "closed_unmerged" else status

                threshold_exceeded = duration_hours > threshold if duration_hours is not None else None

                if duration_hours == 0.0 and not is_active:
                    warnings.append(
                        f"Нулевая длительность для {blocker_id}->{blocked_id}"
                    )

        if blocker_actor is not None and blocker_actor == blocked_actor:
            warnings.append(
                f"Самоблокировка: MR {blocker_id} и MR {blocked_id} принадлежат одному автору {blocker_actor}"
            )

        record = {
            "blocker_id": blocker_id,
            "blocked_id": blocked_id,
            "started_at": to_iso(start_at),
            "ended_at": to_iso(end_at),
            "duration_hours": duration_hours,
            "is_active": is_active,
            "threshold_exceeded": threshold_exceeded,
            "status": status,
            "blocker_actor_id": blocker_actor,
            "blocked_actor_id": blocked_actor,
            "sources": sources,
        }
        blockings.append(record)

    total_blockings = len(blockings)
    active_blockings = sum(1 for b in blockings if b["is_active"])
    blocked_mr_count = len({b["blocked_id"] for b in blockings if b["is_active"]})
    threshold_exceeded_count = sum(1 for b in blockings if b["threshold_exceeded"] is True)

    known_durations = [b["duration_hours"] for b in blockings if b["duration_hours"] is not None]
    if total_blockings == 0:
        max_duration_hours: Optional[float] = 0
    elif known_durations:
        max_duration_hours = max(known_durations)
    else:
        max_duration_hours = None

    metrics = {
        "total_blockings": total_blockings,
        "active_blockings": active_blockings,
        "blocked_mr_count": blocked_mr_count,
        "threshold_exceeded_count": threshold_exceeded_count,
        "max_duration_hours": max_duration_hours,
    }


    return {
        "blockings": blockings,
        "metrics": metrics,
        "warnings": warnings,
    }