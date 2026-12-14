from copy import deepcopy

from modules.analysis_data import read_analysis_dataset
from modules.dependencies import find_dependencies

AS_OF = "2026-05-01T00:00:00Z"

def make_mr(
    mr_id,
    iid,
    project_id=1,
    description="",
    created_at="2026-04-01T00:00:00Z",
):
    return {
        "id": mr_id,
        "iid": iid,
        "project_id": project_id,
        "description": description,
        "created_at": created_at,
    }

def analyze(*mrs):
    return find_dependencies(
        {"merge_requests": list(mrs)},
        AS_OF,
    )

def pairs(result):
    return {
        (edge["source"], edge["target"])
        for edge in result["dependencies"]
    }

def test_single_dependency():
    result = analyze(
        make_mr(101, 11),
        make_mr(102, 12, description="Depends on: !11"),
    )

    assert result["nodes"] == [101, 102]
    assert pairs(result) == {(101, 102)}

def test_multiple_dependencies():
    result = analyze(
        make_mr(101, 11),
        make_mr(102, 12),
        make_mr(103, 13, description="Requires: !11, !12"),
    )

    assert pairs(result) == {(101, 103), (102, 103)}

def test_no_dependencies():
    result = analyze(
        make_mr(101, 11),
        make_mr(102, 12),
    )

    assert result["dependencies"] == []

def test_cross_project_dependency():
    result = analyze(
        make_mr(5066, 66, project_id=1),
        make_mr(
            5113, 113,
            project_id=2,
            description="Depends on: !66",
        ),
    )

    assert pairs(result) == {(5066, 5113)}

def test_local_project_has_priority():
    result = analyze(
        make_mr(101, 11, project_id=1),
        make_mr(201, 11, project_id=2),
        make_mr(
            202, 12,
            project_id=2,
            description="Blocked by: !11",
        ),
    )

    assert pairs(result) == {(201, 202)}

def test_ambiguous_global_reference():
    result = analyze(
        make_mr(101, 11, project_id=1),
        make_mr(201, 11, project_id=2),
        make_mr(
            301, 12,
            project_id=3,
            description="Depends on: !11",
        ),
    )

    assert result["dependencies"] == []
    assert len(result["warnings"]) == 1

def test_missing_reference():
    result = analyze(
        make_mr(101, 11, description="Requires: !999"),
    )

    assert result["dependencies"] == []
    assert result["warnings"][0]["iid"] == 999

def test_duplicate_dependencies():
    result = analyze(
        make_mr(101, 11),
        make_mr(
            102, 12,
            description="Depends on: !11\nBlocked by: !11",
        ),
    )

    assert len(result["dependencies"]) == 1

def test_direction():
    result = analyze(
        make_mr(101, 11),
        make_mr(102, 12, description="Blocked by: !11"),
    )

    edge = result["dependencies"][0]

    assert edge["source"] == 101
    assert edge["target"] == 102

def test_future_mr_excluded():
    result = analyze(
        make_mr(101, 11),
        make_mr(
            102, 12,
            created_at="2026-05-02T00:00:00Z",
            description="Depends on: !11",
        ),
    )

    assert result["nodes"] == [101]
    assert result["dependencies"] == []

def test_future_blocker_excluded():
    result = analyze(
        make_mr(
            101, 11,
            created_at="2026-05-02T00:00:00Z",
        ),
        make_mr(102, 12, description="Depends on: !11"),
    )

    assert result["nodes"] == [102]
    assert result["dependencies"] == []

def test_plain_mentions():
    result = analyze(
        make_mr(101, 11),
        make_mr(102, 12, description="See !11 and #11"),
    )

    assert result["dependencies"] == []

def test_self_reference():
    result = analyze(
        make_mr(101, 11, description="Depends on: !11"),
    )

    assert result["dependencies"] == []

def test_russian_and_case_insensitive():
    result = analyze(
        make_mr(101, 11),
        make_mr(102, 12, description="ТРЕБУЕТ: !11"),
    )

    assert pairs(result) == {(101, 102)}

def test_description_date_estimates_mr_creation():
    result = analyze(
        make_mr(101, 11),
        make_mr(102, 12, description="Requires: !11"),
    )

    edge = result["dependencies"][0]
    assert edge["detected_at"] == "2026-04-01T00:00:00Z"
    assert edge["time_basis"] == "creation_time_estimate"

def test_comment_dependency():
    dataset = {
        "merge_requests": [
            make_mr(101, 11),
            make_mr(102, 12),
        ],
        "discussions": [{
            "mr_iid": 12,
            "notes": [{
                "body": "Blocked by: !11",
                "system": False,
                "created_at": "2026-04-10T12:00:00Z",
            }],
        }],
    }

    result = find_dependencies(dataset, AS_OF)

    assert pairs(result) == {(101, 102)}
    assert (
        result["dependencies"][0]["detected_at"]
        == "2026-04-10T12:00:00Z"
    )

def test_system_comment_ignored():
    mr = make_mr(102, 12)
    mr["notes"] = [{
        "body": "Depends on: !11",
        "system": True,
    }]

    result = analyze(make_mr(101, 11), mr)

    assert result["dependencies"] == []

def test_future_comment_ignored():
    mr = make_mr(102, 12)
    mr["notes"] = [{
        "body": "Depends on: !11",
        "system": False,
        "created_at": "2026-05-02T00:00:00Z",
    }]

    result = analyze(make_mr(101, 11), mr)

    assert result["dependencies"] == []

def test_earliest_known_date():
    mr = make_mr(
        102, 12,
        description="Depends on: !11",
        created_at=None,
    )

    mr["notes"] = [
        {
            "body": "Depends on: !11",
            "created_at": "2026-04-15T00:00:00Z",
        },
        {
            "body": "Blocked by: !11",
            "created_at": "2026-04-10T00:00:00Z",
        },
    ]

    result = analyze(make_mr(101, 11), mr)

    assert len(result["dependencies"]) == 1
    assert (
        result["dependencies"][0]["detected_at"]
        == "2026-04-10T00:00:00Z"
    )

def test_blocked_label_without_reference():
    mr = make_mr(101, 11)
    mr["labels"] = ["blocked"]

    result = analyze(mr)

    assert result["dependencies"] == []
    assert result["diagnostics"][0]["type"] == "blocked_without_reference"

def test_empty_dataset():
    result = find_dependencies(
        {"merge_requests": []},
        AS_OF,
    )

    assert result["nodes"] == []
    assert result["dependencies"] == []

def test_dataset_not_modified():
    dataset = {
        "merge_requests": [
            make_mr(101, 11),
            make_mr(102, 12, description="Depends on: !11"),
        ],
    }

    original = deepcopy(dataset)

    find_dependencies(dataset, AS_OF)

    assert dataset == original


def test_russian_phrases_with_optional_colon_and_extra_spaces():
    result = analyze(
        make_mr(101, 11),
        make_mr(102, 12),
        make_mr(103, 13, description="ЗАВИСИТ   ОТ !11\nЗаблокирован : !12"),
    )
    assert pairs(result) == {(101, 103), (102, 103)}


def test_qualified_references_stay_in_the_named_project():
    result = find_dependencies({
        "projects": [{"id": 2, "path_with_namespace": "shop/api"}],
        "merge_requests": [
            make_mr(101, 11),
            make_mr(201, 11, project_id=2),
            make_mr(202, 12, project_id=2),
            make_mr(104, 14),
            make_mr(103, 13, description=(
                "Depends on shop/api!11, "
                "https://gitlab.example.com/shop/api/-/merge_requests/12, "
                "shop/api!14"
            )),
        ],
    }, AS_OF)
    assert pairs(result) == {(201, 103), (202, 103)}
    assert result["unresolved_references"][0]["reason"] == "not_found"


def test_preserves_evidence_from_description_comment_and_label():
    mr = make_mr(102, 12, description="Depends on !11")
    mr["notes"] = [{
        "id": 25,
        "body": "Blocked by !11",
        "created_at": "2026-04-10T12:00:00Z",
    }]
    mr["labels"] = ["blocked: !11"]
    result = analyze(make_mr(101, 11), mr)
    edge, = result["dependencies"]
    description, comment, label = edge["evidence_details"]
    assert edge["detected_at"] == "2026-04-01T00:00:00Z"
    assert edge["time_basis"] == "creation_time_estimate"
    assert description["source_kind"] == "description"
    assert comment == {
        "source_kind": "comment",
        "text": "Blocked by !11",
        "detected_at": "2026-04-10T12:00:00Z",
        "time_basis": "note_timestamp",
        "note_id": 25,
    }
    assert label["source_kind"] == "label"
    assert label["text"] == "blocked: !11"
    assert label["detected_at"] == "2026-04-01T00:00:00Z"
    assert label["time_basis"] == "creation_time_estimate"


def test_reports_reasons_for_unresolved_references():
    mr = make_mr(102, 12, description=(
        "Depends on !99, !11, missing/project!11, !12, !15, !oops"
    ))
    result = analyze(
        make_mr(201, 11, project_id=2),
        make_mr(301, 11, project_id=3),
        make_mr(105, 15, created_at="2026-05-02T00:00:00Z"),
        mr,
    )
    assert result["dependencies"] == []
    assert {
        item["reference"]: item["reason"] for item in result["unresolved_references"]
    } == {
        "!99": "not_found",
        "!11": "ambiguous_reference",
        "missing/project!11": "project_not_found",
        "!12": "self_reference",
        "!15": "not_created_as_of",
        "!oops": "invalid_reference",
    }


def test_future_local_blocker_does_not_fall_back_to_another_project():
    result = analyze(
        make_mr(101, 11, created_at="2026-05-02T00:00:00Z"),
        make_mr(201, 11, project_id=2),
        make_mr(102, 12, description="Requires: !11"),
    )
    assert pairs(result) == set()
    assert result["unresolved_references"][0]["reason"] == "not_created_as_of"


def test_ambiguous_path_and_unresolved_link_do_not_create_blocked_diagnostic():
    target = make_mr(102, 12, description="Requires: shop/api!11")
    target["labels"] = ["blocked"]
    result = find_dependencies({
        "projects": [{"id": n, "path_with_namespace": "shop/api"} for n in (1, 2)],
        "merge_requests": [make_mr(101, 11), target],
    }, AS_OF)
    assert pairs(result) == set()
    assert result["unresolved_references"][0]["reason"] == "ambiguous_reference"
    assert result["diagnostics"] == []


def test_deduplicates_evidence_and_prefers_comment_at_equal_time():
    target = make_mr(102, 12, description="Requires: !11\nRequires: !11")
    target["notes"] = [
        {"id": 25, "created_at": target["created_at"], "body": "Blocked by: !11"},
        {"id": 26, "body": "Requires: !99"},
    ]
    result = analyze(make_mr(101, 11), target)
    edge, = result["dependencies"]
    assert len(edge["evidence_details"]) == 2
    assert edge["time_basis"] == "note_timestamp"
    assert edge["evidence"] == "Blocked by: !11"
    assert result["unresolved_references"] == []
    assert result["warnings"][0]["type"] == "unknown_comment_date"


def test_dependency_lists_and_inline_expressions():
    cases = (
        ("Depends on: !1 and !2", {101, 102}),
        ("Depends on: !1, !2 and !3", {101, 102, 103}),
        ("Depends on: !1; !2", {101, 102}),
        ("Depends on: !1; Requires: !2", {101, 102}),
        ("This MR depends on !1", {101}),
    )
    for description, sources in cases:
        result = analyze(
            make_mr(101, 1), make_mr(102, 2), make_mr(103, 3),
            make_mr(104, 4, description=description),
        )
        assert pairs(result) == {(source, 104) for source in sources}, description
        assert result["unresolved_references"] == [], description


def test_dependency_list_stops_at_trailing_prose():
    result = analyze(
        make_mr(101, 1), make_mr(102, 2),
        make_mr(103, 3, description="Depends on: !1, see also !2"),
    )
    assert pairs(result) == {(101, 103)}
    assert result["unresolved_references"] == []
    assert result["dependencies"][0]["evidence"] == "Depends on: !1"


def test_negated_dependency_expressions_do_not_create_edges_or_warnings():
    for text in (
        "This MR no longer depends on !1",
        "This MR is not blocked by !1",
        "This MR doesn't depend on !1",
        "This MR isn’t blocked by !1",
        "This MR never requires !1",
        "Этот MR больше не зависит от !1",
        "Этот MR не заблокирован !1",
    ):
        result = analyze(make_mr(101, 1), make_mr(102, 2, description=text))
        assert result["dependencies"] == [], text
        assert result["unresolved_references"] == [], text


def test_negated_expression_does_not_hide_affirmative_dependency():
    result = analyze(
        make_mr(101, 1), make_mr(102, 2),
        make_mr(103, 3, description="This MR no longer depends on !99; it depends on !2"),
    )
    assert pairs(result) == {(102, 103)}
    assert result["unresolved_references"] == []


def test_dependencies_on_full_dataset():
    dataset = read_analysis_dataset()
    original = deepcopy(dataset)
    result = find_dependencies(dataset, AS_OF)
    projects = {mr["id"]: mr["project_id"] for mr in dataset["merge_requests"]}
    edges = pairs(result)

    assert len(result["nodes"]) == 240
    assert len(result["dependencies"]) == len(edges) == 47
    assert (5012, 5015) in edges
    assert sum(projects[source] != projects[target] for source, target in edges) == 40
    assert dataset == original
