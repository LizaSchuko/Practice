
import pytest
import copy
import json

from datetime import datetime, timezone

from modules.blocking import find_blocking, dependency_sort_key


AS_OF = "2025-02-01T12:00:00Z"


def make_mr(mr_id, created_at, state="opened",
            merged_at=None, closed_at=None):
    return {
        "id": mr_id,
        "author_id": mr_id,
        "actor_type": "human",
        "actor_role": "developer",
        "created_at": created_at,
        "state": state,
        "merged_at": merged_at,
        "closed_at": closed_at,
    }


def make_dep(source=1, target=2,
             detected_at="2025-01-01T00:00:00Z",
             time_basis="note_timestamp",
             evidence=None):
    return {
        "source": source,
        "target": target,
        "detected_at": detected_at,
        "time_basis": time_basis,
        "evidence": evidence or [],
    }


def make_dataset(*mrs):
    return {"merge_requests": list(mrs)}


def run(dataset, dependencies):
    return find_blocking(
        dataset=dataset,
        dependency_result={"dependencies": dependencies},
        threshold_hours=24,
        as_of=AS_OF,
    )


def test_numeric_dependency_sort():
    deps = [
        {"source": 10, "target": 2},
        {"source": 2, "target": 10},
        {"source": 2, "target": 3},
        {"source": 100, "target": 1},
    ]

    result = sorted(deps, key=dependency_sort_key)

    assert [
               (d["source"], d["target"]) for d in result
           ] == [
               (2, 3),
               (2, 10),
               (10, 2),
               (100, 1),
           ]


def test_equal_dates_prefer_note_timestamp():
    dataset = make_dataset(
        make_mr(1, "2024-12-01T00:00:00Z"),
        make_mr(2, "2024-12-01T00:00:00Z"),
    )

    dependencies = [
        make_dep(
            time_basis="creation_time_estimate",
            evidence=["first"],
        ),
        make_dep(
            time_basis="note_timestamp",
            evidence=["second"],
        ),
    ]

    result = run(dataset, dependencies)

    assert len(result["blockings"]) == 1

    blocking = result["blockings"][0]

    assert blocking["time_basis"] == "note_timestamp"
    assert blocking["sources"] == [
        "first",
        "second",
        "dependencies",
    ]


def test_creation_time_estimate_does_not_override_note_timestamp():
    dataset = make_dataset(
        make_mr(1, "2024-12-01T00:00:00Z"),
        make_mr(2, "2024-12-01T00:00:00Z"),
    )

    dependencies = [
        make_dep(time_basis="note_timestamp"),
        make_dep(time_basis="creation_time_estimate"),
    ]

    result = run(dataset, dependencies)

    assert result["blockings"][0]["time_basis"] == "note_timestamp"


@pytest.mark.parametrize(
    "time_basis",
    [
        "unknown",
        "note_timestamp",
        "creation_time_estimate",
    ],
)
def test_unknown_start_is_not_counted_as_blocking(time_basis):
    dataset = make_dataset(
        make_mr(1, "2024-12-01T00:00:00Z"),
        make_mr(2, "2024-12-01T00:00:00Z"),
    )

    dependencies = [
        make_dep(
            detected_at=None,
            time_basis=time_basis,
        )
    ]

    result = run(dataset, dependencies)

    assert result["blockings"] == []
    assert result["metrics"]["total_blockings"] == 0
    assert result["metrics"]["active_blockings"] == 0
    assert result["metrics"]["blocked_mr_count"] == 0

    assert any(
        "не удалось установить начало блокировки"
        in warning.lower()
        for warning in result["warnings"]
    )


def test_future_blocker_creation_is_excluded():
    dataset = make_dataset(
        make_mr(1, "2025-03-01T00:00:00Z"),
        make_mr(2, "2024-12-01T00:00:00Z"),
    )

    dependencies = [
        make_dep(
            detected_at=None,
            time_basis="unknown",
        )
    ]

    result = run(dataset, dependencies)

    assert result["blockings"] == []
    assert result["metrics"]["total_blockings"] == 0


def test_future_blocked_creation_is_excluded():
    dataset = make_dataset(
        make_mr(1, "2024-12-01T00:00:00Z"),
        make_mr(2, "2025-03-01T00:00:00Z"),
    )

    dependencies = [
        make_dep(
            detected_at=None,
            time_basis="unknown",
        )
    ]

    result = run(dataset, dependencies)

    assert result["blockings"] == []
    assert result["metrics"]["total_blockings"] == 0


def test_future_detected_at_is_excluded():
    dataset = make_dataset(
        make_mr(1, "2024-12-01T00:00:00Z"),
        make_mr(2, "2024-12-01T00:00:00Z"),
    )

    dependencies = [
        make_dep(
            detected_at="2025-03-01T00:00:00Z",
        )
    ]

    result = run(dataset, dependencies)

    assert result["blockings"] == []
    assert result["metrics"]["total_blockings"] == 0


def test_valid_active_blocking_is_preserved():
    dataset = make_dataset(
        make_mr(1, "2024-12-01T00:00:00Z"),
        make_mr(2, "2024-12-02T00:00:00Z"),
    )

    dependencies = [
        make_dep(
            detected_at="2024-12-03T00:00:00Z",
        )
    ]

    result = run(dataset, dependencies)

    assert len(result["blockings"]) == 1

    blocking = result["blockings"][0]

    assert blocking["status"] == "active"
    assert blocking["is_active"] is True
    assert blocking["started_at"] == "2024-12-03T00:00:00Z"
    assert result["metrics"]["total_blockings"] == 1
    assert result["metrics"]["active_blockings"] == 1


def test_threshold_must_be_finite_and_nonnegative():
    dataset = make_dataset()

    for threshold in (-1, float("inf"), float("-inf"), float("nan"), True):
        with pytest.raises(ValueError):
            find_blocking(
                dataset,
                {"dependencies": []},
                threshold,
                AS_OF,
            )

def test_blocker_merged_ends_blocking():
    dataset = make_dataset(
        make_mr(
            1,
            "2024-12-01T00:00:00Z",
            state="merged",
            merged_at="2025-01-10T00:00:00Z",
        ),
        make_mr(2, "2024-12-02T00:00:00Z"),
    )

    result = run(dataset, [
        make_dep(detected_at="2024-12-03T00:00:00Z")
    ])

    blocking = result["blockings"][0]

    assert blocking["status"] == "inactive"
    assert blocking["is_active"] is False
    assert blocking["ended_at"] == "2025-01-10T00:00:00Z"


def test_blocked_mr_closed_ends_blocking():
    dataset = make_dataset(
        make_mr(1, "2024-12-01T00:00:00Z"),
        make_mr(
            2,
            "2024-12-02T00:00:00Z",
            state="closed",
            closed_at="2025-01-10T00:00:00Z",
        ),
    )

    result = run(dataset, [
        make_dep(detected_at="2024-12-03T00:00:00Z")
    ])

    blocking = result["blockings"][0]

    assert blocking["status"] == "inactive"
    assert blocking["is_active"] is False
    assert blocking["ended_at"] == "2025-01-10T00:00:00Z"


def test_blocker_merged_after_as_of_remains_active():
    dataset = make_dataset(
        make_mr(
            1,
            "2024-12-01T00:00:00Z",
            state="merged",
            merged_at="2025-03-01T00:00:00Z",
        ),
        make_mr(2, "2024-12-02T00:00:00Z"),
    )

    result = run(dataset, [
        make_dep(detected_at="2024-12-03T00:00:00Z")
    ])

    blocking = result["blockings"][0]

    assert blocking["status"] == "active"
    assert blocking["is_active"] is True
    assert blocking["ended_at"] is None


def test_blocked_mr_closed_after_as_of_remains_active():
    dataset = make_dataset(
        make_mr(1, "2024-12-01T00:00:00Z"),
        make_mr(
            2,
            "2024-12-02T00:00:00Z",
            state="closed",
            closed_at="2025-03-01T00:00:00Z",
        ),
    )

    result = run(dataset, [
        make_dep(detected_at="2024-12-03T00:00:00Z")
    ])

    blocking = result["blockings"][0]

    assert blocking["status"] == "active"
    assert blocking["is_active"] is True


def test_blocker_closed_without_merge():
    dataset = make_dataset(
        make_mr(
            1,
            "2024-12-01T00:00:00Z",
            state="closed",
            closed_at="2025-01-10T00:00:00Z",
        ),
        make_mr(2, "2024-12-02T00:00:00Z"),
    )

    result = run(dataset, [
        make_dep(detected_at="2024-12-03T00:00:00Z")
    ])

    blocking = result["blockings"][0]

    assert blocking["status"] == "closed_unmerged"
    assert blocking["is_active"] is True


def test_zero_duration_blocking():
    dataset = make_dataset(
        make_mr(
            1,
            "2024-12-01T00:00:00Z",
            state="merged",
            merged_at="2025-01-01T00:00:00Z",
        ),
        make_mr(2, "2024-12-02T00:00:00Z"),
    )

    result = find_blocking(
        dataset,
        {
            "dependencies": [
                make_dep(detected_at="2025-01-01T00:00:00Z")
            ]
        },
        24,
        "2025-02-01T12:00:00Z",
    )

    assert len(result["blockings"]) == 0


def test_missing_blocker_reference():
    dataset = make_dataset(
        make_mr(2, "2024-12-02T00:00:00Z")
    )

    result = run(dataset, [make_dep(source=999)])

    assert result["blockings"] == []
    assert any(
        "неразрешенная ссылка" in w.lower()
        or "неразрешённая ссылка" in w.lower()
        for w in result["warnings"]
    )


def test_missing_blocked_reference():
    dataset = make_dataset(
        make_mr(1, "2024-12-01T00:00:00Z")
    )

    result = run(dataset, [make_dep(target=999)])

    assert result["blockings"] == []
    assert any(
        "неразрешенная ссылка" in w.lower()
        or "неразрешённая ссылка" in w.lower()
        for w in result["warnings"]
    )


def test_missing_creation_date():
    dataset = make_dataset(
        make_mr(1, None),
        make_mr(2, "2024-12-02T00:00:00Z"),
    )

    result = run(dataset, [
        make_dep(detected_at="2024-12-03T00:00:00Z")
    ])

    assert result["blockings"] == []
    assert result["metrics"]["total_blockings"] == 0
    assert len(result["warnings"]) > 0


@pytest.mark.parametrize(
    ("duration", "expected"),
    [
        (48, True),
        (24, False),
        (12, False),
    ],
)
def test_threshold_boundaries(duration, expected):
    dataset = make_dataset(
        make_mr(1, "2024-12-01T00:00:00Z"),
        make_mr(2, "2024-12-01T00:00:00Z"),
    )

    detected_at = datetime(
        2025, 1, 31, 12, tzinfo=timezone.utc
    )

    as_of = detected_at.replace(
        hour=detected_at.hour
    )

    # Формируем интервал требуемой продолжительности.
    detected_at = as_of.replace(
        hour=12
    )

    from datetime import timedelta

    detected_at = as_of - timedelta(hours=duration)

    result = find_blocking(
        dataset,
        {
            "dependencies": [
                make_dep(detected_at=detected_at.isoformat())
            ]
        },
        24,
        as_of.isoformat(),
    )

    blocking = result["blockings"][0]

    assert blocking["threshold_exceeded"] is expected
    assert blocking["duration_hours"] == duration


def test_multiple_blockings_same_blocked_mr():
    dataset = make_dataset(
        make_mr(1, "2024-12-01T00:00:00Z"),
        make_mr(2, "2024-12-01T00:00:00Z"),
        make_mr(3, "2024-12-01T00:00:00Z"),
    )

    result = run(dataset, [
        make_dep(source=1, target=3),
        make_dep(source=2, target=3),
    ])

    assert len(result["blockings"]) == 2
    assert result["metrics"]["total_blockings"] == 2
    assert result["metrics"]["active_blockings"] == 2
    assert result["metrics"]["blocked_mr_count"] == 1


def test_no_dependencies():
    dataset = make_dataset(
        make_mr(1, "2024-12-01T00:00:00Z"),
        make_mr(2, "2024-12-02T00:00:00Z"),
    )

    result = run(dataset, [])

    assert result["blockings"] == []
    assert result["metrics"] == {
        "total_blockings": 0,
        "active_blockings": 0,
        "blocked_mr_count": 0,
        "threshold_exceeded_count": 0,
        "max_duration_hours": 0,
    }

def test_full_metrics_on_nonempty_result():
    dataset = make_dataset(
        make_mr(1, "2024-12-01T00:00:00Z"),
        make_mr(2, "2024-12-01T00:00:00Z"),
        make_mr(3, "2024-12-01T00:00:00Z"),
    )

    result = run(dataset, [
        # 12 ч до AS_OF (2025-02-01T12:00:00Z) → 2025-02-01T00:00:00Z
        make_dep(source=1, target=3, detected_at="2025-02-01T00:00:00Z"),
        # 7 сут до AS_OF
        make_dep(source=2, target=3, detected_at="2025-01-25T12:00:00Z"),
    ])

    m = result["metrics"]
    assert m["total_blockings"] == 2
    assert m["active_blockings"] == 2
    assert m["blocked_mr_count"] == 1
    assert m["threshold_exceeded_count"] == 1   # только вторая > 24ч
    assert m["max_duration_hours"] == 168       # 7 суток


def test_same_author_blocking_is_preserved():
    blocker = make_mr(1, "2024-12-01T00:00:00Z")
    blocked = make_mr(2, "2024-12-02T00:00:00Z")

    blocker["author_id"] = 100
    blocked["author_id"] = 100

    result = run(
        make_dataset(blocker, blocked),
        [make_dep()],
    )

    assert len(result["blockings"]) == 1
    assert result["blockings"][0]["is_active"] is True


def test_unknown_actor_type():
    blocker = make_mr(1, "2024-12-01T00:00:00Z")
    blocked = make_mr(2, "2024-12-02T00:00:00Z")

    blocker["actor_type"] = "some_unknown_type"

    result = run(
        make_dataset(blocker, blocked),
        [make_dep()],
    )

    assert result["blockings"][0]["blocker_actor_type"] == "unknown"



def test_change_threshold_does_not_change_duration():
    dataset = make_dataset(
        make_mr(1, "2024-12-01T00:00:00Z"),
        make_mr(2, "2024-12-02T00:00:00Z"),
    )

    dependencies = [make_dep()]

    # Первый запуск
    result = find_blocking(
        dataset,
        {"dependencies": dependencies},
        0,
        AS_OF,
    )

    duration = result["blockings"][0]["duration_hours"]

    assert duration is not None
    assert duration > 0

    # Второй запуск: порог равен длительности
    result_equal = find_blocking(
        dataset,
        {"dependencies": dependencies},
        duration,
        AS_OF,
    )

    # Третий запуск: порог выше длительности
    result_higher = find_blocking(
        dataset,
        {"dependencies": dependencies},
        duration + 1,
        AS_OF,
        )

    b0 = result["blockings"][0]
    b_equal = result_equal["blockings"][0]
    b_higher = result_higher["blockings"][0]

    # Продолжительность не зависит от порога
    assert b0["duration_hours"] == b_equal["duration_hours"]
    assert b0["duration_hours"] == b_higher["duration_hours"]

    # Проверка превышения порога
    assert b0["threshold_exceeded"] is True

    # Равенство порогу не считается превышением
    assert b_equal["threshold_exceeded"] is False

    # Порог больше продолжительности
    assert b_higher["threshold_exceeded"] is False



def test_input_dataset_is_not_modified():
    dataset = make_dataset(
        make_mr(1, "2024-12-01T00:00:00Z"),
        make_mr(2, "2024-12-02T00:00:00Z"),
    )

    dependencies = [make_dep(evidence=["test"])]

    original_dataset = copy.deepcopy(dataset)
    original_dependencies = copy.deepcopy(dependencies)

    run(dataset, dependencies)

    assert dataset == original_dataset
    assert dependencies == original_dependencies


def test_repeated_run_is_deterministic():
    dataset = make_dataset(
        make_mr(1, "2024-12-01T00:00:00Z"),
        make_mr(2, "2024-12-02T00:00:00Z"),
    )

    dependencies = [
        make_dep(evidence=["first"]),
        make_dep(evidence=["second"]),
    ]

    first = run(dataset, dependencies)
    second = run(dataset, dependencies)

    assert first == second


def test_result_is_json_serializable():
    dataset = make_dataset(
        make_mr(1, "2024-12-01T00:00:00Z"),
        make_mr(2, "2024-12-02T00:00:00Z"),
    )

    result = run(dataset, [make_dep()])

    serialized = json.dumps(result, ensure_ascii=False)
    restored = json.loads(serialized)

    assert restored["metrics"]["total_blockings"] == 1


def test_blocker_merged_before_dependency():
    dataset = make_dataset(
        make_mr(
            1,
            "2024-12-01T00:00:00Z",
            state="merged",
            merged_at="2024-12-10T00:00:00Z",
        ),
        make_mr(2, "2024-12-02T00:00:00Z"),
    )

    result = run(dataset, [
        make_dep(detected_at="2024-12-11T00:00:00Z")
    ])

    assert result["blockings"] == []
    assert result["metrics"]["total_blockings"] == 0


def test_invalid_actor_id():
    blocker = make_mr(1, "2024-12-01T00:00:00Z")
    blocked = make_mr(2, "2024-12-02T00:00:00Z")

    blocker["author_id"] = "invalid"

    result = run(
        make_dataset(blocker, blocked),
        [make_dep()],
    )

    assert result["blockings"][0]["blocker_actor_id"] is None
    assert any(
        "некорректный author_id" in w.lower()
        for w in result["warnings"]
    )

def test_duplicate_dependencies_are_handled():
    dataset = make_dataset(
        make_mr(1, "2024-12-01T00:00:00Z"),
        make_mr(2, "2024-12-02T00:00:00Z"),
    )

    dependencies = [
        make_dep(evidence=["first"]),
        make_dep(evidence=["second"]),
    ]

    result = run(dataset, dependencies)

    # Зафиксируйте согласованное правило: одна блокировка на пару
    # (source, target), evidence объединён/дедуплицирован.
    assert len(result["blockings"]) == 1
    assert result["metrics"]["total_blockings"] == 1
    assert result["metrics"]["active_blockings"] == 1
    assert result["metrics"]["blocked_mr_count"] == 1

    blocking = result["blockings"][0]
    assert "first" in blocking["sources"]
    assert "second" in blocking["sources"]

def test_dependency_sort_key_edge_cases():
    deps = [
        {"source": None, "target": 1},
        {"source": 2, "target": None},
        {"source": "10", "target": "2"},
    ]
    # Зафиксируйте согласованное поведение (не падает / стабильно).
    result = sorted(deps, key=dependency_sort_key)
    assert len(result) == 3

def test_blocker_closed_without_merge_and_unknown_close_date_stays_active():
    dataset = make_dataset(
        make_mr(
            1,
            "2024-12-01T00:00:00Z",
            state="closed",
            closed_at=None,          # дата закрытия неизвестна
            merged_at=None,          # и не смержен
        ),
        make_mr(2, "2024-12-02T00:00:00Z"),  # зависимый MR открыт
    )

    result = run(dataset, [
        make_dep(detected_at="2024-12-03T00:00:00Z")
    ])

    assert len(result["blockings"]) == 1
    blocking = result["blockings"][0]

    # Блокировка не должна завершаться только из-за state="closed"
    # без известной даты закрытия.
    assert blocking["is_active"] is True
    assert blocking["status"] == "closed_unmerged"
    assert blocking["ended_at"] is None

    # duration_hours должно считаться от started_at до as_of,
    # а не быть None.
    assert blocking["duration_hours"] is not None
    assert blocking["duration_hours"] > 0

    # Проверим, что длительность посчитана именно до AS_OF.
    from datetime import datetime, timezone
    started = datetime(2024, 12, 3, tzinfo=timezone.utc)
    as_of = datetime(2025, 2, 1, 12, tzinfo=timezone.utc)
    expected_hours = (as_of - started).total_seconds() / 3600
    assert blocking["duration_hours"] == pytest.approx(expected_hours)

def test_full_dataset_blocking_metrics():
    from modules.analysis_data import read_analysis_dataset
    from modules.dependencies import find_dependencies

    dataset = read_analysis_dataset()
    as_of = "2026-05-01T00:00:00Z"

    dependencies = find_dependencies(dataset, as_of)

    result = find_blocking(
        dataset,
        dependencies,
        48,
        as_of,
    )

    metrics = result["metrics"]

    assert len(dataset["merge_requests"]) == 240
    assert metrics["total_blockings"] == 47
    assert metrics["active_blockings"] == 7
    assert metrics["blocked_mr_count"] == 7
    assert metrics["threshold_exceeded_count"] == 18

    assert metrics["max_duration_hours"] == pytest.approx(
        881.5
    )