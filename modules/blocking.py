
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
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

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

def resolve_actor(
        mr: Optional[dict],
        users: dict,
        warnings: list,
        prefix: str,
) -> tuple[Any, str, Optional[str]]:
    """
    Возвращает (actor_id, actor_type, actor_role).
    """
    if not mr:
        return None, "unknown", None
    author = mr.get("author") or {}
    aid = author.get("id")
    mr_id = mr.get("id")

    if aid is None:
        key = f"unknown:mr:{mr_id}"
        warnings.append(f"{prefix}: у MR {mr_id} нет author.id, actor={key}")
        return key, "unknown", None

    user = users.get(aid)
    if user is None:
        warnings.append(
            f"{prefix}: author.id={aid} отсутствует в users, actor_type=unknown"
        )
        return aid, "unknown", None

    actor_type = user.get("actor_type")
    if actor_type not in ("human", "ai_agent", "unknown"):
        actor_type = "unknown"

    actor_role = user.get("role")

    return aid, actor_type, actor_role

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
    """Возвращает True, если есть merge_at или state == 'merged'"""
    if not mr:
        return False
    return bool(mr.get("merged_at")) or mr.get("state") == "merged"


def mr_closed_without_merge(mr: Optional[dict]) -> bool:
    """Возвращает True, если MR закрыт без мержа."""
    if not mr:
        return False

    if mr_merged(mr):
        return False

    return (
            mr.get("state") in ("closed", "closed_unmerged")
            or bool(mr.get("closed_at"))
    )

def mr_is_open(mr: Optional[dict]) -> bool:
    """Проверяет, открыт ли MR."""
    if not mr:
        return False

    return not mr_merged(mr) and not mr_closed_without_merge(mr)


def mr_end_at(mr: Optional[dict]) -> Optional[datetime]:
    """Возвращает известную дату завершения MR."""
    if not mr:
        return None

    if mr_merged(mr):
        return mr_merged_at(mr)

    if mr_closed_without_merge(mr):
        return parse_data(mr.get("closed_at"))

    return None

def dep_signature(d: dict) -> tuple:
    """Строит сигнатуру зависимости (detected_at, evidence) для сравнения дублей."""
    ev = d.get("evidence")
    if isinstance(ev, (list, tuple)):
        ev_norm = tuple(sorted(str(x) for x in ev if x))
    elif ev is None:
        ev_norm = ()
    else:
        ev_norm = (str(ev),)
    dt = parse_data(d.get("detected_at"))
    return (dt, ev_norm)

# основная функция


def find_blocking(
        dataset: dict,
        dependency_result: dict,
        threshold_hours: float,
        as_of: str = DEFAULT_AS_OF,
) -> dict:
    warnings: list = []

    as_of_data = parse_data(as_of)
    if as_of_data is None:
        as_of_data = parse_data(DEFAULT_AS_OF)
        warnings.append("as_of не распознан, использовано значение по умолчанию")

    try:
        threshold = float(threshold_hours)
    except (TypeError, ValueError):
        threshold = 24.0
        warnings.append("threshold_hours не число, использовано 24.0")

    mr_by_id = build_mr_index(dataset)
    users = build_users_index(dataset)

    dependencies = (dependency_result or {}).get("dependencies") or []

    by_key: dict = {}
    conflicted_keys: set = set()

    # Удаление дубликатов и обработка противоречий
    for dep in dependencies:
        if not isinstance(dep, dict):
            warnings.append("Пропущена некорректная зависимость (не dict)")
            continue

        key = (dep.get("source"), dep.get("target"))
        prev = by_key.get(key)

        if prev is None:
            by_key[key] = dep
            continue

        if key in conflicted_keys:
            continue

        if dep_signature(prev) == dep_signature(dep):
            continue

        warnings.append(
            f"Противоречивые зависимости для {key}: "
            f"{dep_signature(prev)!r} vs {dep_signature(dep)!r}; "
            f"запись исключена"
        )

        conflicted_keys.add(key)

    unique_deps = [
        d for k, d in by_key.items()
        if k not in conflicted_keys
    ]

    blockings: list = []

    for dep in unique_deps:
        blocker_id = dep.get("source")
        blocked_id = dep.get("target")

        blocker = mr_by_id.get(blocker_id)
        blocked = mr_by_id.get(blocked_id)

        # Источники зависимости
        sources = []
        evidence = dep.get("evidence")

        if isinstance(evidence, (list, tuple)):
            sources.extend(str(e) for e in evidence if e)
        elif evidence:
            sources.append(str(evidence))

        sources.append("dependencies")

        # Определение авторов
        blocker_actor, blocker_actor_type, blocker_actor_role = resolve_actor(
            blocker, users, warnings, f"blocker MR {blocker_id}"
        )

        blocked_actor, blocked_actor_type, blocked_actor_role = resolve_actor(
            blocked, users, warnings, f"blocked MR {blocked_id}"
        )

        # Получение дат
        detected_at = parse_data(dep.get("detected_at"))

        blocker_created = mr_created_at(blocker)
        blocked_created = mr_created_at(blocked)

        blocker_merged_at = mr_merged_at(blocker)
        blocked_end = mr_end_at(blocked)

        # Начало требует наличия всех трёх дат
        if (
                detected_at is None
                or blocker_created is None
                or blocked_created is None
        ):
            start_at = None
        else:
            start_at = max(
                detected_at,
                blocker_created,
                blocked_created
            )

        # Начальные значения
        status = "unknown"
        end_at: Optional[datetime] = None
        duration_hours: Optional[float] = None
        is_active = False
        threshold_exceeded: Optional[bool] = None

        # Проверка существования обоих MR
        if blocker is None or blocked is None:
            missing = []

            if blocker is None:
                missing.append(f"blocker MR {blocker_id}")

            if blocked is None:
                missing.append(f"blocked MR {blocked_id}")

            warnings.append(
                f"Неразрешённая ссылка: {', '.join(missing)}; "
                f"status=unknown"
            )

        # Проверка необходимых дат начала
        elif start_at is None:
            warnings.append(
                f"Нет необходимой даты начала для пары "
                f"{blocker_id}->{blocked_id}; status=unknown"
            )

        else:
            blocker_merged = mr_merged(blocker)
            blocker_closed = mr_closed_without_merge(blocker)
            blocked_merged = mr_merged(blocked)
            blocked_closed = mr_closed_without_merge(blocked)

            # Событие ещё не наступило на дату снимка
            if start_at > as_of_data:
                status = "inactive"
                end_at = None
                duration_hours = 0.0
                is_active = False
                threshold_exceeded = False

            # Закрытый без мержа блокировщик
            elif blocker_closed and not blocker_merged:

                # Если зависимый MR завершён, дата завершения обязательна
                if (blocked_merged or blocked_closed) and blocked_end is None:
                    warnings.append(
                        f"Нет даты завершения зависимого MR "
                        f"{blocked_id}; status=unknown"
                    )

                else:
                    status = "closed_unmerged"

                    end_at = min_known(as_of_data, blocked_end)

                    # Зависимость сохраняется, пока зависимый MR открыт
                    is_active = mr_is_open(blocked)

                    if end_at is not None and end_at >= start_at:
                        duration_hours = (
                                                 end_at - start_at
                                         ).total_seconds() / 3600.0
                    else:
                        duration_hours = 0.0

                    if end_at is not None and end_at < start_at:
                        status = "inactive"
                        is_active = False

                    threshold_exceeded = duration_hours > threshold

                    if duration_hours == 0.0 and not is_active:
                        warnings.append(
                            f"Нулевая длительность для "
                            f"{blocker_id}->{blocked_id}"
                        )

            # Обычная логика блокировки
            else:
                unknown_end = False

                # Смёрженный блокировщик должен иметь дату мержа
                if blocker_merged and blocker_merged_at is None:
                    warnings.append(
                        f"У смёрженного blocker MR {blocker_id} "
                        f"отсутствует merged_at"
                    )
                    unknown_end = True

                # Завершённый зависимый MR должен иметь дату завершения
                if (blocked_merged or blocked_closed) and blocked_end is None:
                    warnings.append(
                        f"У завершённого blocked MR {blocked_id} "
                        f"отсутствует дата завершения"
                    )
                    unknown_end = True

                if unknown_end:
                    status = "unknown"
                    duration_hours = None
                    is_active = False
                    threshold_exceeded = None

                else:
                    # Конец = min(as_of, merged блокировщика,
                    #              merge/close зависимого MR)
                    end_at = min_known(
                        as_of_data,
                        blocker_merged_at,
                        blocked_end
                    )

                    if end_at is None:
                        end_at = as_of_data

                    if end_at < start_at:
                        status = "inactive"
                        is_active = False

                    elif blocker_merged or blocked_merged or blocked_closed:
                        status = "inactive"
                        is_active = False

                    else:
                        status = "active"
                        is_active = True

                    duration_hours = max(
                        0.0,
                        (end_at - start_at).total_seconds() / 3600.0
                    )

                    threshold_exceeded = duration_hours > threshold

                    if duration_hours == 0.0 and not is_active:
                        warnings.append(
                            f"Нулевая длительность для "
                            f"{blocker_id}->{blocked_id}"
                        )

        # Самоблокировка — только диагностика
        if (
                blocker_actor is not None
                and blocker_actor == blocked_actor
        ):
            warnings.append(
                f"Самоблокировка: MR {blocker_id} и MR {blocked_id} "
                f"принадлежат одному автору {blocker_actor}"
            )
            continue

        # Формирование результата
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
            "blocker_actor_type": blocker_actor_type,
            "blocked_actor_type": blocked_actor_type,
            "blocker_actor_role": blocker_actor_role,
            "blocked_actor_role": blocked_actor_role,
            "sources": sources,
        }

        blockings.append(record)

    # Подсчёт метрик
    total_blockings = len(blockings)

    active_blockings = sum(
        1 for b in blockings if b["is_active"]
    )

    blocked_mr_count = len({
        b["blocked_id"]
        for b in blockings if b["is_active"]
    })

    threshold_exceeded_count = sum(
        1 for b in blockings
        if b["threshold_exceeded"] is True
    )

    known_durations = [
        b["duration_hours"]
        for b in blockings
        if b["duration_hours"] is not None
    ]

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
