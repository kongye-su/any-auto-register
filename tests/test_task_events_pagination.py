from __future__ import annotations

from db.tasks_repository import TasksRepository


def test_list_task_events_supports_latest_page_and_before_cursor():
    repository = TasksRepository()
    task = repository.create_task(task_type="test", platform="test", payload={"n": 1}, progress_total=1)
    task_id = task.id

    # create_task already inserts a creation event; collect only the events we append here.
    created_ids = []
    for i in range(1, 8):
        event = repository.append_task_event(task_id, f"line-{i}", level="info")
        created_ids.append(event.id)

    latest = repository.list_task_events(task_id, before=0, limit=3)
    assert [item.id for item in latest] == created_ids[-3:]
    assert [item.message for item in latest] == ["line-5", "line-6", "line-7"]

    older = repository.list_task_events(task_id, before=created_ids[-3], limit=3)
    assert [item.id for item in older] == created_ids[-6:-3]
    assert [item.message for item in older] == ["line-2", "line-3", "line-4"]

    # Remaining history includes the create-task event plus line-1.
    oldest = repository.list_task_events(task_id, before=created_ids[-6], limit=5)
    assert [item.message for item in oldest][-1] == "line-1"
    assert len(oldest) >= 1

    forward = repository.list_task_events(task_id, since=created_ids[2], limit=10)
    assert [item.id for item in forward] == created_ids[3:]


def test_task_logs_route_not_shadowed_by_task_id_route(client):
    resp = client.get("/api/tasks/logs")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 0
    assert data["items"] == []
