from application.lifecycle import LifecycleService

_service = LifecycleService()


def get_status() -> dict:
    return _service.get_status()
