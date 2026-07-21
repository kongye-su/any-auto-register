from __future__ import annotations

from application.tasks import append_task_event, create_task, delete_tasks, get_task, list_task_events


def test_delete_tasks_removes_task_and_events():
    task = create_task(task_type="test", platform="test", payload={"n": 1}, progress_total=1)
    task_id = task["task_id"]
    append_task_event(task_id, "keep-me-or-not")
    assert get_task(task_id) is not None
    assert list_task_events(task_id, before=0, limit=10)

    result = delete_tasks([task_id, task_id, ""])
    assert result["deleted"] == 1
    assert result["ids"] == [task_id]
    assert result["select_all"] is False
    assert get_task(task_id) is None
    assert list_task_events(task_id, before=0, limit=10) == []


def test_delete_tasks_empty_ids_deletes_all_matching_filter():
    keep = create_task(task_type="test", platform="keep-platform", payload={"n": 1}, progress_total=1)
    drop_a = create_task(task_type="test", platform="drop-platform", payload={"n": 1}, progress_total=1)
    drop_b = create_task(task_type="test", platform="drop-platform", payload={"n": 1}, progress_total=1)
    append_task_event(drop_a["task_id"], "event-a")
    append_task_event(drop_b["task_id"], "event-b")

    result = delete_tasks([], platform="drop-platform")
    assert result["select_all"] is True
    assert result["deleted"] >= 2
    assert drop_a["task_id"] in result["ids"]
    assert drop_b["task_id"] in result["ids"]
    assert get_task(drop_a["task_id"]) is None
    assert get_task(drop_b["task_id"]) is None
    assert get_task(keep["task_id"]) is not None
    assert list_task_events(drop_a["task_id"], before=0, limit=10) == []
