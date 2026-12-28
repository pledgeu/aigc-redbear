from urllib.parse import urlsplit

from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.schema.internal_media_schema import (
    InternalMediaItem,
    InternalMediaResolveRequest,
    InternalMediaResolveResponse,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


class InternalMediaService:
    @staticmethod
    def _validate_ids(file_ids: list[int]) -> None:
        if len(file_ids) != len(set(file_ids)):
            raise BusinessException(
                "file_ids must not contain duplicates", status_code=422
            )

    @staticmethod
    def _mock_items(request: InternalMediaResolveRequest) -> list[InternalMediaItem]:
        if not settings.INTERNAL_MEDIA_MOCK_ENABLED:
            raise BusinessException(
                "Internal media Mock is not enabled", status_code=404
            )
        is_video = request.purpose == "video_composition"
        return [
            InternalMediaItem(
                id=file_id,
                file_type="video" if is_video else "image",
                mime_type="video/mp4" if is_video else "image/jpeg",
                file_ext=".mp4" if is_video else ".jpg",
                file_size=1024,
                public_url=(
                    f"https://mock-media.local/users/{request.user_id}/{file_id}"
                    f"{'.mp4' if is_video else '.jpg'}"
                ),
                checksum=f"mock-{file_id}",
            )
            for file_id in request.file_ids
        ]

    @classmethod
    def resolve(
        cls, request: InternalMediaResolveRequest
    ) -> InternalMediaResolveResponse:
        cls._validate_ids(request.file_ids)
        if request.mock:
            return InternalMediaResolveResponse(
                items=cls._mock_items(request), mode="mock"
            )

        # Keep the ORM implementation inside Common. Callers only depend on this DTO.
        from applications.hidata_backend.hidata_common_backend.src.mapper.files_mapper import (
            FileMapper,
        )
        from .files_service import FileService

        records = FileMapper.list_owned_files_by_ids(
            user_id=request.user_id, file_ids=request.file_ids
        )
        by_id = {int(record.id): record for record in records}
        missing = [file_id for file_id in request.file_ids if file_id not in by_id]
        if missing:
            raise BusinessException(
                "One or more files do not exist or are not accessible", status_code=404
            )

        items: list[InternalMediaItem] = []
        environment = str(settings.APP_ENV or "production").strip().lower()
        for file_id in request.file_ids:
            record = by_id[file_id]
            if request.purpose == "video_composition" and record.file_type != "video":
                raise BusinessException(
                    "Video composition accepts video files only", status_code=422
                )
            public_url = (FileService.build_access_url(record) if FileService.private_oss(record)
                          else str(record.public_url or "").strip())
            parsed = urlsplit(public_url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise BusinessException(
                    "One or more files do not have an AIEND-readable OSS URL",
                    status_code=409,
                )
            if environment == "production" and parsed.scheme != "https":
                raise BusinessException(
                    "Production media URLs must use HTTPS", status_code=409
                )
            items.append(
                InternalMediaItem(
                    id=int(record.id),
                    file_type=str(record.file_type or ""),
                    mime_type=str(record.mime_type or ""),
                    file_ext=str(record.file_ext or ""),
                    file_size=int(record.file_size or 0),
                    public_url=public_url,
                    checksum=str(record.checksum or "") or None,
                )
            )
        return InternalMediaResolveResponse(items=items, mode="database")


internal_media_service = InternalMediaService()
