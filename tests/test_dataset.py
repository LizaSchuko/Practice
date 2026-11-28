import json
from pathlib import Path


def test_original_dataset():
    path = Path(__file__).resolve().parents[1] / "data" / "dataset.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert len(data["merge_requests"]) == 240
    assert len(data["users"]) == 16
    assert len({mr["id"] for mr in data["merge_requests"]}) == 240
    assert {u["actor_type"] for u in data["users"]} == {"human", "ai_agent", "unknown"}
