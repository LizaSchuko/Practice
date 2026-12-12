from modules.conflicts import find_conflicts

AS_OF = "2026-05-01T00:00:00Z"


def test_overlapping_mr_same_project_different_authors_active():
    dataset = {
        "merge_requests": [
            {
                "id": 102,
                "project_id": 3,
                "author_id": 20,
                "created_at": "2026-04-10T12:00:00Z",
                "merged_at": None,
                "closed_at": None,
                "changed_files": ["src/auth.py", "src/api.py"],
            },
            {
                "id": 101,
                "project_id": 3,
                "author_id": 10,
                "created_at": "2026-04-09T00:00:00Z",
                "merged_at": None,
                "closed_at": None,
                "changed_files": ["src/auth.py", "src/database.py"],
            },
        ]
    }

    result = find_conflicts(dataset, "2026-04-13T12:00:00Z")

    assert result == {
        "conflicts": [
            {
                "mr_a_id": 101,
                "mr_b_id": 102,
                "project_id": 3,
                "shared_files": ["src/auth.py"],
                "shared_file_count": 1,
                "overlap_started_at": "2026-04-10T12:00:00Z",
                "overlap_ended_at": None,
                "overlap_hours": 72.0,
                "is_active": True,
            }
        ],
        "metrics": {
            "total_conflicts": 1,
            "active_conflicts": 1,
            "conflicting_mr_count": 2,
        },
    }


def test_no_shared_files_or_basename_only():
    dataset = {
        "merge_requests": [
            {
                "id": 1,
                "project_id": 10,
                "author_id": 100,
                "created_at": "2026-04-01T00:00:00Z",
                "merged_at": None,
                "closed_at": None,
                "changed_files": ["app/auth.py"],
            },
            {
                "id": 2,
                "project_id": 10,
                "author_id": 200,
                "created_at": "2026-04-02T00:00:00Z",
                "merged_at": None,
                "closed_at": None,
                "changed_files": ["tests/auth.py"],
            },
        ]
    }

    result = find_conflicts(dataset, AS_OF)
    assert result["conflicts"] == []
    assert result["metrics"]["total_conflicts"] == 0


def test_no_time_overlap_and_touching_boundaries():
    dataset = {
        "merge_requests": [
            {
                "id": 1,
                "project_id": 10,
                "author_id": 100,
                "created_at": "2026-04-01T00:00:00Z",
                "merged_at": "2026-04-05T00:00:00Z",
                "closed_at": None,
                "changed_files": ["src/a.py"],
            },
            {
                "id": 2,
                "project_id": 10,
                "author_id": 200,
                "created_at": "2026-04-05T00:00:00Z",
                "merged_at": None,
                "closed_at": None,
                "changed_files": ["src/a.py"],
            },
        ]
    }

    result = find_conflicts(dataset, AS_OF)
    assert result["conflicts"] == []


def test_different_projects_and_same_author():
    dataset = {
        "merge_requests": [
            {
                "id": 1,
                "project_id": 10,
                "author_id": 100,
                "created_at": "2026-04-01T00:00:00Z",
                "merged_at": None,
                "closed_at": None,
                "changed_files": ["src/a.py"],
            },
            {
                "id": 2,
                "project_id": 20,
                "author_id": 200,
                "created_at": "2026-04-01T00:00:00Z",
                "merged_at": None,
                "closed_at": None,
                "changed_files": ["src/a.py"],
            },
            {
                "id": 3,
                "project_id": 10,
                "author_id": 100,
                "created_at": "2026-04-01T00:00:00Z",
                "merged_at": None,
                "closed_at": None,
                "changed_files": ["src/a.py"],
            },
        ]
    }

    result = find_conflicts(dataset, AS_OF)
    assert result["conflicts"] == []


def test_multiple_shared_files_closed_conflict_and_deduplication():
    dataset = {
        "merge_requests": [
            {
                "id": 10,
                "project_id": 5,
                "author": {"id": 1},
                "created_at": "2026-04-01T00:00:00Z",
                "merged_at": "2026-04-04T00:00:00Z",
                "closed_at": None,
                "files": ["b.py", "a.py", "c.py"],
            },
            {
                "id": 10,
                "project_id": 5,
                "author": {"id": 1},
                "created_at": "2026-04-01T00:00:00Z",
                "merged_at": "2026-04-04T00:00:00Z",
                "closed_at": None,
                "files": ["b.py", "a.py", "c.py"],
            },
            {
                "id": 20,
                "project_id": 5,
                "author": {"id": 2},
                "created_at": "2026-04-02T00:00:00Z",
                "merged_at": "2026-04-03T00:00:00Z",
                "closed_at": None,
                "files": ["c.py", "a.py"],
            },
        ]
    }

    result = find_conflicts(dataset, AS_OF)
    assert len(result["conflicts"]) == 1
    conflict = result["conflicts"][0]
    assert conflict["shared_files"] == ["a.py", "c.py"]
    assert conflict["shared_file_count"] == 2
    assert conflict["overlap_started_at"] == "2026-04-02T00:00:00Z"
    assert conflict["overlap_ended_at"] == "2026-04-03T00:00:00Z"
    assert conflict["overlap_hours"] == 24.0
    assert conflict["is_active"] is False
    assert result["metrics"] == {
        "total_conflicts": 1,
        "active_conflicts": 0,
        "conflicting_mr_count": 2,
    }


def test_excludes_future_mr_and_handles_empty_dataset():
    dataset = {
        "merge_requests": [
            {
                "id": 1,
                "project_id": 5,
                "author_id": 1,
                "created_at": "2026-04-01T00:00:00Z",
                "merged_at": None,
                "closed_at": None,
                "changed_files": ["a.py"],
            },
            {
                "id": 2,
                "project_id": 5,
                "author_id": 2,
                "created_at": "2026-06-01T00:00:00Z",
                "merged_at": None,
                "closed_at": None,
                "changed_files": ["a.py"],
            },
        ]
    }

    assert find_conflicts(dataset, AS_OF)["conflicts"] == []
    assert find_conflicts({"merge_requests": []}, AS_OF) == {
        "conflicts": [],
        "metrics": {
            "total_conflicts": 0,
            "active_conflicts": 0,
            "conflicting_mr_count": 0,
        },
    }