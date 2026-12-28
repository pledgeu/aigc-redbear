"""A delayed list query must not repopulate the current cache after an edit."""
from unittest.mock import Mock

from applications.hidata_backend.hidata_canvas_backend.src.config.django_config import setup_django

setup_django()
from applications.hidata_backend.hidata_canvas_backend.src.service import canvas_service as service  # noqa: E402
from applications.hidata_backend.hidata_canvas_backend.src.utils.redis_util import RedisUtilError  # noqa: E402


def test_late_fill_and_eviction_do_not_resurrect_old_canvas_lists(monkeypatch):
    keys = {}
    cache = Mock(spec=["get", "get_json", "set_json", "delete", "set_if_absent"])
    cache.get.side_effect = keys.get
    cache.get_json.side_effect = keys.get
    cache.delete.side_effect = lambda key: keys.pop(key, None)
    cache.set_if_absent.side_effect = lambda key, value, ttl: keys.setdefault(key, value) == value
    cache.set_json.side_effect = lambda key, value, ttl_seconds: keys.update({key: value.model_dump(mode="json")})
    monkeypatch.setattr(service, "redis_util", cache)
    monkeypatch.setattr(service.CanvasMapper, "list_user_canvases", lambda **kwargs: [])
    canvas = service.CanvasService

    def late(**kwargs):
        canvas._invalidate_user_list_cache(kwargs["user_id"])
        return 1

    count = Mock(side_effect=late)
    monkeypatch.setattr(service.CanvasMapper, "count_user_canvases", count)
    assert canvas.list_user_canvases(user_id=1).total == 1
    count.side_effect = None
    count.return_value = 2
    assert canvas.list_user_canvases(user_id=1).total == 2
    count.return_value = 3
    assert canvas.list_user_canvases(user_id=1).total == 2
    assert canvas.list_user_canvases(user_id=2).total == 3
    del keys[canvas._list_generation_key(1)]
    assert canvas.list_user_canvases(user_id=1).total == 3
    assert count.call_count == 4
    assert cache.set_json.call_args.kwargs["ttl_seconds"] == 300

    # Avoid another Redis timeout on the same fallback read.
    cache.get.side_effect = RedisUtilError("unavailable")
    cache.delete.side_effect = RedisUtilError("unavailable")
    count.return_value = 4
    canvas._invalidate_user_list_cache(1)
    assert canvas.list_user_canvases(user_id=1).total == 4
    assert cache.set_json.call_count == 4
