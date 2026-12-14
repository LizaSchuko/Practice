
from __future__ import annotations

import math

from datetime import datetime, timezone
from typing import Any, Optional


# вспомогательные функции

def parse_data(value: Any) -> Optional[datetime]:
    """Парсит ISO-строку в aware datetime (UTC)."""
    if value is None or value == "":
        return None

    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        s = value
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"

        try:
            dt = datetime.fromisoformat(s)
        except ValueError as exc:
            raise ValueError(f"Некорректная дата: {value!r}") from exc
    else:
        raise ValueError(f"Недопустимый тип даты: {type(value).__name__}")

    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"Дата должна содержать часовой пояс: {value!r}")

    return dt.astimezone(timezone.utc)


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


def resolve_actor(
        mr: Optional[dict],
        warnings: list,
        prefix: str,
) -> tuple[Any, str, Optional[str]]:
    """
    Возвращает (actor_id, actor_type, actor_role).
    Использует нормализованные поля MR.
    """
    if not mr:
        return None, "unknown", None

    actor_id = mr.get("author_id")
    actor_type = mr.get("actor_type")
    actor_role = mr.get("actor_role")

    if actor_id is not None and (
            not isinstance(actor_id, int)
            or isinstance(actor_id, bool)
    ):
        warnings.append(
            f"{prefix}: некорректный author_id"
        )
        actor_id = None

    if actor_id is None:
        warnings.append(
            f"{prefix}: отсутствует author_id"
        )

    if actor_type not in ("human", "ai_agent", "unknown"):
        actor_type = "unknown"

    return actor_id, actor_type, actor_role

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


def mr_merged(
        mr: Optional[dict],
        as_of: datetime,
) -> bool:
    """Проверяет, был ли MR смержен на дату анализа."""
    if not mr:
        return False

    merged_at = mr_merged_at(mr)

    return merged_at is not None and merged_at <= as_of


def mr_closed_without_merge(
        mr: Optional[dict],
        as_of: datetime,
) -> bool:
    """Проверяет, был ли MR закрыт без мержа на дату анализа."""
    if not mr:
        return False

    if mr_merged(mr, as_of):
        return False

    closed_at = parse_data(mr.get("closed_at"))

    if closed_at is not None:
        return closed_at <= as_of

    # Если state указывает на закрытие, но дата неизвестна,
    # считаем MR закрытым без мержа.
    return mr.get("state") == "closed"

def mr_is_open(
        mr: Optional[dict],
        as_of: datetime,
) -> bool:
    """Проверяет, был ли MR открыт на дату анализа."""
    if not mr:
        return False

    return (
            not mr_merged(mr, as_of)
            and not mr_closed_without_merge(mr, as_of)
    )


def mr_end_at(mr: Optional[dict]) -> Optional[datetime]:
    """Возвращает известную дату завершения MR."""
    if not mr:
        return None

    return min_known(
        parse_data(mr.get("merged_at")),
        parse_data(mr.get("closed_at"))
    )

def mr_has_unknown_terminal_date(mr: Optional[dict]) -> bool:
    """Проверяет, что MR завершён по state, но дата события неизвестна."""
    if not mr:
        return False

    state = mr.get("state")

    if state == "merged" and not mr.get("merged_at"):
        return True

    if state == "closed" and not mr.get("closed_at"):
        return True

    return False

def time_basis_priority(value: str) -> int:
    """Чем меньше значение, тем выше доверие к источнику времени."""
    return {
        "note_timestamp": 0,
        "creation_time_estimate": 1,
        "unknown": 2,
    }.get(value, 2)

def dependency_sort_key(dep: dict) -> tuple:
    """Числовая сортировка ID с детерминированной обработкой других типов."""

    def id_key(value: Any) -> tuple:
        if isinstance(value, int) and not isinstance(value, bool):
            return (0, value)

        return (1, type(value).__name__, repr(value))

    return (
        id_key(dep.get("source")),
        id_key(dep.get("target")),
    )



# основная функция


def find_blocking(
        dataset: dict,
        dependency_result: dict,
        threshold_hours: float,
        as_of: str,
) -> dict:
    warnings: list = []

    if not isinstance(as_of, str):
        raise ValueError("as_of должен быть ISO-строкой с часовым поясом")

    as_of_data = parse_data(as_of)
    if as_of_data is None:
        raise ValueError("as_of не может быть пустым")

    if (
            isinstance(threshold_hours, bool)
            or not isinstance(threshold_hours, (int, float))
    ):
        raise ValueError(
            "threshold_hours должен быть конечным неотрицательным числом"
        )

    threshold = float(threshold_hours)

    if not math.isfinite(threshold) or threshold < 0:
        raise ValueError(
            "threshold_hours должен быть конечным неотрицательным числом"
        )

    mr_by_id = build_mr_index(dataset)


    dependencies = (dependency_result or {}).get("dependencies") or []

    by_key: dict = {}

    # Удаление дубликатов и объединение доказательств
    for dep in dependencies:
        if not isinstance(dep, dict):
            warnings.append("Пропущена некорректная зависимость (не dict)")
            continue

        key = (dep.get("source"), dep.get("target"))

        time_basis = dep.get("time_basis")

        if time_basis not in (
                "note_timestamp",
                "creation_time_estimate",
                "unknown",
        ):
            warnings.append(
                f"Некорректный time_basis для зависимости "
                f"{dep.get('source')}->{dep.get('target')}"
            )
            time_basis = "unknown"

        detected_at = parse_data(dep.get("detected_at"))

        if time_basis == "unknown":
            detected_at = None


        # Нормализация evidence
        evidence = dep.get("evidence")

        if isinstance(evidence, (list, tuple)):
            evidence_list = [str(e) for e in evidence if e]
        elif evidence:
            evidence_list = [str(evidence)]
        else:
            evidence_list = []

        # Первая запись зависимости
        if key not in by_key:
            merged_dep = dep.copy()
            merged_dep["evidence"] = sorted(set(evidence_list))
            merged_dep["detected_at"] = detected_at
            merged_dep["time_basis"] = time_basis

            by_key[key] = merged_dep
            continue

        # Повторная запись той же зависимости
        prev = by_key[key]

        # Объединяем доказательства
        prev_evidence = prev.get("evidence", [])
        prev["evidence"] = sorted(
            set(prev_evidence) | set(evidence_list)
        )

        # Выбираем наиболее раннюю известную дату
        prev_detected_at = prev.get("detected_at")

        if detected_at is not None and (
                prev_detected_at is None
                or detected_at < prev_detected_at
        ):
            prev["detected_at"] = detected_at
            prev["time_basis"] = time_basis


        elif detected_at is not None and detected_at == prev_detected_at:
            if time_basis_priority(time_basis) < time_basis_priority(
                    prev["time_basis"]
            ):
                prev["time_basis"] = time_basis

    # Получаем уникальные зависимости
    unique_deps = list(by_key.values())

    # Детерминированная сортировка
    unique_deps.sort(key=dependency_sort_key)


    blockings: list = []

    for dep in unique_deps:
        blocker_id = dep.get("source")
        blocked_id = dep.get("target")

        if blocker_id == blocked_id:
            warnings.append(
                f"Самоблокировка: MR {blocker_id} зависит от самого себя"
            )
            continue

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
            blocker, warnings, f"blocker MR {blocker_id}"
        )
        blocked_actor, blocked_actor_type, blocked_actor_role = resolve_actor(
            blocked, warnings, f"blocked MR {blocked_id}"
        )

        # Получение дат
        detected_at = parse_data(dep.get("detected_at"))

        blocker_created = mr_created_at(blocker)
        blocked_created = mr_created_at(blocked)

        blocker_merged_at = mr_merged_at(blocker)
        blocked_end = mr_end_at(blocked)

        blocker_merged = mr_merged(blocker, as_of_data)
        blocker_closed = mr_closed_without_merge(blocker, as_of_data)
        blocked_merged = mr_merged(blocked, as_of_data)
        blocked_closed = mr_closed_without_merge(blocked, as_of_data)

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

        # Проверка неизвестных дат завершения MR
        blocker_unknown_end = mr_has_unknown_terminal_date(blocker)
        blocked_unknown_end = mr_has_unknown_terminal_date(blocked)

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
            continue

        # Проверка известных дат относительно as_of
        known_start_dates = (
            detected_at,
            blocker_created,
            blocked_created,
        )

        if any(
                dt is not None and dt > as_of_data
                for dt in known_start_dates
        ):
            continue

        # Проверка необходимых дат начала
        if start_at is None:

            # Проверяем, подтверждается ли существование блокировки
            # на дату анализа.
            blocker_open = mr_is_open(blocker, as_of_data)
            blocked_open = mr_is_open(blocked, as_of_data)

            if (
                    detected_at is None
                    and dep.get("time_basis") in (
                            "note_timestamp",
                            "creation_time_estimate",
                    )
                    and blocker_open
                    and blocked_open
                    and blocker.get("state") == "opened"
                    and blocked.get("state") == "opened"
            ):
                status = "active"
                is_active = True
                duration_hours = None
                threshold_exceeded = None
                end_at = None

                warnings.append(
                    f"Подтверждена активная блокировка "
                    f"{blocker_id}->{blocked_id}, "
                    f"но неизвестна дата начала"
                )

                record = {
                    "blocker_id": blocker_id,
                    "blocked_id": blocked_id,
                    "started_at": None,
                    "ended_at": None,
                    "time_basis": dep["time_basis"],
                    "duration_hours": None,
                    "is_active": True,
                    "threshold_exceeded": None,
                    "status": "active",
                    "blocker_actor_id": blocker_actor,
                    "blocked_actor_id": blocked_actor,
                    "blocker_actor_type": blocker_actor_type,
                    "blocked_actor_type": blocked_actor_type,
                    "blocker_actor_role": blocker_actor_role,
                    "blocked_actor_role": blocked_actor_role,
                    "sources": sources,
                }

                blockings.append(record)

            else:
                warnings.append(
                    f"Не удалось установить начало блокировки "
                    f"{blocker_id}->{blocked_id}; "
                    f"зависимость исключена из статистики"
                )

            continue

        else:
            blocker_merged = mr_merged(blocker, as_of_data)
            blocker_closed = mr_closed_without_merge(blocker, as_of_data)
            blocked_merged = mr_merged(blocked, as_of_data)
            blocked_closed = mr_closed_without_merge(blocked, as_of_data)

            # Событие ещё не наступило на дату снимка
            if start_at > as_of_data:
                continue

            # Зависимый MR завершился до начала блокировки
            if blocked_end is not None and blocked_end <= start_at:
                warnings.append(
                    f"Зависимый MR {blocked_id} завершён до начала "
                    f"или в момент блокировки {blocker_id}->{blocked_id}"
                )
                continue

            # Блокирующий MR уже был смёржен к началу зависимости
            if blocker_merged_at is not None and blocker_merged_at <= start_at:
                warnings.append(
                    f"Блокирующий MR {blocker_id} уже смёржен "
                    f"к моменту начала зависимости {blocker_id}->{blocked_id}"
                )
                continue

            # Закрытый без мержа блокировщик
            if blocker_closed and not blocker_merged:

                if blocked_unknown_end:
                    warnings.append(
                        f"У blocked MR {blocked_id} неизвестна дата завершения"
                    )
                    status = "unknown"
                    duration_hours = None
                    is_active = False
                    threshold_exceeded = None

                else:

                    # Если зависимый MR завершён, дата завершения обязательна
                    if (blocked_merged or blocked_closed) and blocked_end is None:
                        warnings.append(
                            f"Нет даты завершения зависимого MR "
                            f"{blocked_id}; status=unknown"
                        )

                    else:
                        end_at = min_known(as_of_data, blocked_end)

                        # Зависимость сохраняется, пока зависимый MR открыт
                        is_active = mr_is_open(blocked, as_of_data)

                        if is_active:
                            status = "closed_unmerged"
                        else:
                            status = "inactive"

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
                unknown_end = blocker_unknown_end or blocked_unknown_end

                if blocker_unknown_end:
                    warnings.append(
                        f"У blocker MR {blocker_id} неизвестна дата завершения"
                    )

                if blocked_unknown_end:
                    warnings.append(
                        f"У blocked MR {blocked_id} неизвестна дата завершения"
                    )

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
                    duration_hours = None
                    threshold_exceeded = None

                    # Блокировщик закрыт без мержа,
                    # но дата закрытия неизвестна.
                    if (
                            blocker.get("state") == "closed"
                            and blocker.get("closed_at") is None
                            and not blocker_merged
                            and mr_is_open(blocked, as_of_data)
                    ):
                        status = "closed_unmerged"
                        is_active = True
                        end_at = None

                    else:
                        status = "unknown"
                        is_active = False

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

        # Формирование результата
        reported_end_at = None if is_active else end_at

        time_basis = dep["time_basis"]

        record = {
            "blocker_id": blocker_id,
            "blocked_id": blocked_id,
            "started_at": to_iso(start_at),
            "ended_at": to_iso(reported_end_at),
            "time_basis": time_basis,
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
