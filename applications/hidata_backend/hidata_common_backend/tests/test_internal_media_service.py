from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.schema.internal_media_schema import (
    InternalMediaResolveRequest,
)
from applications.hidata_backend.hidata_common_backend.src.service.internal_media_service import (
    InternalMediaService,
)


def test_internal_media_mock_preserves_requested_order(monkeypatch) -> None:
    monkeypatch.setattr(settings, "INTERNAL_MEDIA_MOCK_ENABLED", True)

    result = InternalMediaService.resolve(
        InternalMediaResolveRequest(user_id=7, file_ids=[19, 11], mock=True)
    )

    assert result.mode == "mock"
    assert [item.id for item in result.items] == [19, 11]
    assert all(item.public_url.startswith("https://") for item in result.items)
