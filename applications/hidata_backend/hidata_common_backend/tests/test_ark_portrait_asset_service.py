from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()

from applications.hidata_backend.hidata_common_backend.src.config.ark_asset_aiend_client import (  # noqa: E402
    ArkAssetAiendClientError,
)
from applications.hidata_backend.hidata_common_backend.src.service.ark_portrait_asset_service import (  # noqa: E402
    ArkPortraitAssetService,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (  # noqa: E402
    BusinessException,
)


class StubFileService:
    upload_arguments: dict | None = None
    file_type = "image"

    @classmethod
    def upload_file(cls, **kwargs):
        cls.upload_arguments = kwargs

        return SimpleNamespace(
            id=101,
            file_name="stored.jpg",
            original_name="portrait.jpg",
            file_type=cls.file_type,
            public_url="https://oss.example.com/portrait.jpg",
            checksum="a" * 64,
            created_at=datetime(2026, 8, 21, tzinfo=UTC),
        )


class StubMapper:
    def __init__(
        self,
        *,
        has_group: bool = True,
        provider_code: str = "volcengine",
    ) -> None:
        self.has_group = has_group
        self.provider_code = provider_code
        self.reserve_arguments: dict | None = None
        self.processing_arguments: tuple[int, str] | None = None
        self.failed_arguments: tuple[int, str, str] | None = None
        self.uncertain_arguments: tuple[int, str, str] | None = None
        self.record = None
        self.get_arguments: tuple[int, int, str] | None = None
        self.list_arguments: dict | None = None
        self.remote_state_arguments: dict | None = None
        self.recovery_checked = False

    def reserve_virtual_group_and_create(self, **kwargs):
        self.reserve_arguments = kwargs

        if not self.has_group:
            return None

        return SimpleNamespace(
            id=501,
            display_name=kwargs["display_name"],
            provider_asset_name=("HD1-P-V-U42-01JMEZ5CQ3H2G4N8W6K9T7R1XA-AAAAAAAA"),
            group_record=SimpleNamespace(
                group_id="group-20260819180101-mvj8b",
            ),
            provider_account=SimpleNamespace(
                project_name="default",
                provider=self.provider_code,
            ),
        )

    def mark_processing(self, record_id: int, asset_id: str) -> int:
        self.processing_arguments = (record_id, asset_id)
        return 1

    def mark_failed(self, record_id: int, error_code: str, error_message: str) -> int:
        self.failed_arguments = (record_id, error_code, error_message)
        return 1

    def mark_submission_uncertain(
        self,
        record_id: int,
        error_code: str,
        error_message: str,
    ) -> int:
        self.uncertain_arguments = (record_id, error_code, error_message)
        return 1

    def get_user_asset(self, user_id: int, record_id: int, provider_code: str):
        self.get_arguments = (user_id, record_id, provider_code)

        if (
            self.record is not None
            and self.record.provider_account.provider != provider_code
        ):
            return None

        return self.record

    def list_user_assets(self, **kwargs):
        self.list_arguments = kwargs
        items = [self.record] if self.record is not None else []
        return items, len(items)

    def apply_remote_state(self, **kwargs) -> int:
        self.remote_state_arguments = kwargs
        self.record.asset_id = kwargs["asset_id"]
        self.record.status = kwargs["status"]
        self.record.last_error_code = kwargs["error_code"]
        self.record.last_error_message = kwargs["error_message"]
        return 1

    def mark_recovery_checked(self, user_id: int, record_id: int) -> int:
        self.recovery_checked = True
        return 1


class StubAiendClient:
    def __init__(self, error: ArkAssetAiendClientError | None = None) -> None:
        self.error = error
        self.payload: dict | None = None
        self.detail: dict | None = None
        self.matches: list[dict] = []
        self.get_arguments: tuple[str, str, str] | None = None
        self.search_payload: dict | None = None

    def create_asset(self, payload: dict) -> dict[str, str]:
        self.payload = payload

        if self.error is not None:
            raise self.error

        return {
            "asset_id": "asset-20260821080000-abcde",
            "status": "Processing",
        }

    def get_asset(
        self,
        asset_id: str,
        project_name: str,
        provider_code: str,
    ) -> dict:
        self.get_arguments = (asset_id, project_name, provider_code)

        if self.error is not None:
            raise self.error
        if self.detail is None:
            raise AssertionError("测试未提供素材详情")

        return self.detail

    def search_assets(self, payload: dict) -> list[dict]:
        self.search_payload = payload

        if self.error is not None:
            raise self.error

        return self.matches


def build_upload_file(content_type: str = "image/jpeg"):
    return SimpleNamespace(
        content_type=content_type,
        filename="portrait.jpg",
    )


def build_asset_record(
    *,
    asset_id: str | None,
    status: str,
    provider_code: str = "volcengine",
):
    now = datetime(2026, 8, 21, tzinfo=UTC)

    return SimpleNamespace(
        id=501,
        source_file_id=101,
        source_file=SimpleNamespace(
            public_url="https://oss.example.com/portrait.jpg",
        ),
        asset_id=asset_id,
        group_record=SimpleNamespace(
            group_id="group-20260819180101-mvj8b",
        ),
        provider_account=SimpleNamespace(
            project_name="default",
            provider=provider_code,
        ),
        provider_asset_name=("HD1-P-V-U42-01JMEZ5CQ3H2G4N8W6K9T7R1XA-AAAAAAAA"),
        display_name="我的角色",
        status=status,
        last_error_code=None,
        last_error_message=None,
        created_at=now,
        updated_at=now,
    )


def test_upload_runs_file_group_and_aiend_workflow() -> None:
    mapper = StubMapper()
    aiend_client = StubAiendClient()
    service = ArkPortraitAssetService(
        file_service=StubFileService,
        mapper=mapper,
        aiend_client_factory=lambda: aiend_client,
    )

    result = service.upload(
        user_id=42,
        upload_file=build_upload_file(),
        display_name=" 我的角色 ",
    )

    assert result.id == 501
    assert result.file_id == 101
    assert result.status == "PROCESSING"
    assert StubFileService.upload_arguments["extra_metadata"] == {
        "purpose": "ark_virtual_portrait"
    }
    assert mapper.reserve_arguments["user_id"] == 42
    assert mapper.reserve_arguments["file_id"] == 101
    assert mapper.reserve_arguments["source_checksum"] == "a" * 64
    assert mapper.reserve_arguments["provider_code"] == "volcengine"
    assert aiend_client.payload == {
        "provider_code": "volcengine",
        "group_id": "group-20260819180101-mvj8b",
        "source_url": "https://oss.example.com/portrait.jpg",
        "name": "HD1-P-V-U42-01JMEZ5CQ3H2G4N8W6K9T7R1XA-AAAAAAAA",
        "project_name": "default",
    }
    assert mapper.processing_arguments == (
        501,
        "asset-20260821080000-abcde",
    )


def test_upload_marks_local_record_failed_when_aiend_fails() -> None:
    mapper = StubMapper()
    aiend_client = StubAiendClient(
        ArkAssetAiendClientError(
            "AIEND素材服务请求失败",
            error_code="AIEND_ARK_ASSET_HTTP_502",
            status_code=502,
        )
    )
    service = ArkPortraitAssetService(
        file_service=StubFileService,
        mapper=mapper,
        aiend_client_factory=lambda: aiend_client,
    )

    with pytest.raises(BusinessException, match="AIEND素材服务请求失败"):
        service.upload(user_id=42, upload_file=build_upload_file())

    assert mapper.failed_arguments == (
        501,
        "AIEND_ARK_ASSET_HTTP_502",
        "AIEND素材服务请求失败",
    )
    assert mapper.processing_arguments is None


def test_upload_keeps_uncertain_timeout_for_later_reconciliation() -> None:
    mapper = StubMapper()
    aiend_client = StubAiendClient(
        ArkAssetAiendClientError(
            "等待AIEND素材服务响应超时",
            error_code="AIEND_ARK_ASSET_READ_TIMEOUT",
            status_code=504,
        )
    )
    service = ArkPortraitAssetService(
        file_service=StubFileService,
        mapper=mapper,
        aiend_client_factory=lambda: aiend_client,
    )

    with pytest.raises(BusinessException, match="响应超时"):
        service.upload(user_id=42, upload_file=build_upload_file())

    assert mapper.uncertain_arguments == (
        501,
        "AIEND_ARK_ASSET_READ_TIMEOUT",
        "等待AIEND素材服务响应超时",
    )
    assert mapper.failed_arguments is None


def test_upload_rejects_non_image_before_storing_file() -> None:
    StubFileService.upload_arguments = None
    service = ArkPortraitAssetService(
        file_service=StubFileService,
        mapper=StubMapper(),
        aiend_client_factory=StubAiendClient,
    )

    with pytest.raises(BusinessException, match="仅支持") as exc_info:
        service.upload(
            user_id=42,
            upload_file=build_upload_file("video/mp4"),
        )

    assert exc_info.value.status_code == 415
    assert StubFileService.upload_arguments is None


def test_upload_reports_unavailable_virtual_group() -> None:
    service = ArkPortraitAssetService(
        file_service=StubFileService,
        mapper=StubMapper(has_group=False),
        aiend_client_factory=StubAiendClient,
    )

    with pytest.raises(BusinessException, match="没有可用") as exc_info:
        service.upload(user_id=42, upload_file=build_upload_file())

    assert exc_info.value.status_code == 503


def test_get_processing_asset_refreshes_to_active() -> None:
    mapper = StubMapper()
    mapper.record = build_asset_record(
        asset_id="asset-20260821080000-abcde",
        status="PROCESSING",
    )
    aiend_client = StubAiendClient()
    aiend_client.detail = {
        "asset_id": "asset-20260821080000-abcde",
        "group_id": mapper.record.group_record.group_id,
        "name": mapper.record.provider_asset_name,
        "asset_type": "Image",
        "status": "Active",
        "project_name": "default",
        "error_code": None,
        "error_message": None,
    }
    service = ArkPortraitAssetService(
        file_service=StubFileService,
        mapper=mapper,
        aiend_client_factory=lambda: aiend_client,
    )

    result = service.get_user_asset(
        user_id=42,
        record_id=501,
        provider_code="volcengine",
    )

    assert result.status == "ACTIVE"
    assert mapper.remote_state_arguments["status"] == "ACTIVE"
    assert aiend_client.get_arguments == (
        "asset-20260821080000-abcde",
        "default",
        "volcengine",
    )


def test_get_uncertain_asset_recovers_asset_id_by_stable_name() -> None:
    mapper = StubMapper()
    mapper.record = build_asset_record(asset_id=None, status="UPLOADING")
    aiend_client = StubAiendClient()
    aiend_client.matches = [
        {
            "asset_id": "asset-20260821080000-abcde",
            "group_id": mapper.record.group_record.group_id,
            "name": mapper.record.provider_asset_name,
            "asset_type": "Image",
            "status": "Processing",
            "project_name": "default",
            "error_code": None,
            "error_message": None,
        }
    ]
    service = ArkPortraitAssetService(
        file_service=StubFileService,
        mapper=mapper,
        aiend_client_factory=lambda: aiend_client,
    )

    result = service.get_user_asset(
        user_id=42,
        record_id=501,
        provider_code="volcengine",
    )

    assert result.asset_id == "asset-20260821080000-abcde"
    assert result.status == "PROCESSING"
    assert aiend_client.search_payload == {
        "provider_code": "volcengine",
        "group_id": "group-20260819180101-mvj8b",
        "name": mapper.record.provider_asset_name,
        "project_name": "default",
    }


def test_get_uncertain_asset_without_match_stays_uploading() -> None:
    mapper = StubMapper()
    mapper.record = build_asset_record(asset_id=None, status="UPLOADING")
    service = ArkPortraitAssetService(
        file_service=StubFileService,
        mapper=mapper,
        aiend_client_factory=StubAiendClient,
    )

    result = service.get_user_asset(
        user_id=42,
        record_id=501,
        provider_code="volcengine",
    )

    assert result.status == "UPLOADING"
    assert result.asset_id is None
    assert mapper.recovery_checked is True


@pytest.mark.parametrize("provider_code", ["volcengine", "oasis", "ecloud"])
def test_list_user_assets_filters_selected_provider(provider_code: str) -> None:
    mapper = StubMapper(provider_code=provider_code)
    mapper.record = build_asset_record(
        asset_id="asset-20260821080000-abcde",
        status="ACTIVE",
        provider_code=provider_code,
    )
    service = ArkPortraitAssetService(
        file_service=StubFileService,
        mapper=mapper,
        aiend_client_factory=StubAiendClient,
    )

    result = service.list_user_assets(
        user_id=42,
        provider_code=provider_code,
        status="ACTIVE",
    )

    assert result.total == 1
    assert result.items[0].provider_code == provider_code
    assert mapper.list_arguments == {
        "user_id": 42,
        "provider_code": provider_code,
        "status": "ACTIVE",
        "offset": 0,
        "limit": 20,
    }


def test_get_user_asset_rejects_record_from_another_provider() -> None:
    mapper = StubMapper(provider_code="ecloud")
    mapper.record = build_asset_record(
        asset_id="asset-20260821080000-abcde",
        status="ACTIVE",
        provider_code="ecloud",
    )
    service = ArkPortraitAssetService(
        file_service=StubFileService,
        mapper=mapper,
        aiend_client_factory=StubAiendClient,
    )

    with pytest.raises(BusinessException, match="人像素材不存在") as exc_info:
        service.get_user_asset(
            user_id=42,
            record_id=501,
            provider_code="volcengine",
        )

    assert exc_info.value.status_code == 404
    assert mapper.get_arguments == (42, 501, "volcengine")


def test_upload_routes_oasis_provider_from_database_account() -> None:
    mapper = StubMapper(provider_code="oasis")
    aiend_client = StubAiendClient()
    service = ArkPortraitAssetService(
        file_service=StubFileService,
        mapper=mapper,
        aiend_client_factory=lambda: aiend_client,
    )

    result = service.upload(
        user_id=42,
        upload_file=build_upload_file(),
        provider_code="oasis",
    )

    assert result.provider_code == "oasis"
    assert aiend_client.payload["provider_code"] == "oasis"


def test_upload_routes_ecloud_provider_from_database_account() -> None:
    mapper = StubMapper(provider_code="ecloud")
    aiend_client = StubAiendClient()
    service = ArkPortraitAssetService(
        file_service=StubFileService,
        mapper=mapper,
        aiend_client_factory=lambda: aiend_client,
    )

    result = service.upload(
        user_id=42,
        upload_file=build_upload_file(),
        provider_code="ecloud",
    )

    assert result.provider_code == "ecloud"
    assert mapper.reserve_arguments["provider_code"] == "ecloud"
    assert aiend_client.payload["provider_code"] == "ecloud"
