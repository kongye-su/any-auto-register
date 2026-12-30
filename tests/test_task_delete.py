from __future__ import annotations

from infrastructure.tasks_repository import TasksRepository


def test_delete_tasks_removes_task_and_events():
    repository = TasksRepository()
    task = repository.create_task(task_type="test", platform="test", payload={"n": 1}, progress_total=1)
    task_id = task.id
    repository.append_task_event(task_id, "keep-me-or-not")
    assert repository.get_task(task_id) is not None
    assert repository.list_task_events(task_id, before=0, limit=10)

    result = repository.delete_tasks([task_id, task_id, ""])
    assert result["deleted"] == 1
    assert result["ids"] == [task_id]
    assert result["select_all"] is False
    assert repository.get_task(task_id) is None
    assert repository.is_cancel_requested(task_id)
    assert repository.append_task_event(task_id, "late worker message") is None
    assert repository.list_task_events(task_id, before=0, limit=10) == []


def test_delete_tasks_empty_ids_deletes_all_matching_filter():
    repository = TasksRepository()
    keep = repository.create_task(task_type="test", platform="keep-platform", payload={"n": 1}, progress_total=1)
    drop_a = repository.create_task(task_type="test", platform="drop-platform", payload={"n": 1}, progress_total=1)
    drop_b = repository.create_task(task_type="test", platform="drop-platform", payload={"n": 1}, progress_total=1)
    repository.append_task_event(drop_a.id, "event-a")
    repository.append_task_event(drop_b.id, "event-b")

    result = repository.delete_tasks([], platform="drop-platform")
    assert result["select_all"] is True
    assert result["deleted"] >= 2
    assert drop_a.id in result["ids"]
    assert drop_b.id in result["ids"]
    assert repository.get_task(drop_a.id) is None
    assert repository.get_task(drop_b.id) is None
    assert repository.get_task(keep.id) is not None
    assert repository.list_task_events(drop_a.id, before=0, limit=10) == []
