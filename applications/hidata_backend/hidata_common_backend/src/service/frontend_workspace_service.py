"""Read models for the public workspace, backed by canonical domain tables."""
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.model.billing_model import UserPointAccount
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


class FrontendWorkspaceService:
    @staticmethod
    def _require_user(user_id: int) -> None:
        if not User.objects.filter(id=user_id, status=1).exists():
            raise BusinessException("账号不可用", status_code=403)

    @classmethod
    def pricing_policy(cls, user_id: int) -> dict:
        cls._require_user(user_id)
        # The browser displays the same policy used by server-side quotes.
        return PricingService._load_global_policy().model_dump(mode="json")

    @staticmethod
    def _kind(task_type: str) -> str:
        value = str(task_type or "").lower()
        if "video" in value:
            return "video"
        if any(part in value for part in ("audio", "music", "speech")):
            return "music"
        return "image" if "image" in value else "text"

    @classmethod
    def usage(cls, user_id: int, *, page: int, page_size: int,
              kind: str = "all", model: str = "all", days: int = 0) -> dict:
        cls._require_user(user_id)
        owned = GenerateTask.objects.filter(user_id=user_id).exclude(task_type="workflow_snapshot")
        available_models = list(owned.exclude(model__code__isnull=True)
                                .order_by("model__code").values_list("model__code", flat=True).distinct())
        rows = owned.select_related("model").order_by("-created_at", "-id")
        audio = Q(task_type__icontains="audio") | Q(task_type__icontains="music") | Q(task_type__icontains="speech")
        video = Q(task_type__icontains="video")
        image = Q(task_type__icontains="image")
        if kind == "video":
            rows = rows.filter(video)
        elif kind == "music":
            rows = rows.filter(audio).exclude(video)
        elif kind == "image":
            rows = rows.filter(image).exclude(video | audio)
        elif kind == "text":
            rows = rows.exclude(video | audio | image)
        if model and model != "all":
            rows = rows.filter(model__code=model)
        if days:
            rows = rows.filter(created_at__gte=timezone.now() - timedelta(days=days))
        total = rows.count()
        account = UserPointAccount.objects.filter(user_id=user_id).first()
        labels = {"success": "成功", "failed": "失败", "processing": "生成中", "pending": "排队中", "cancelled": "已取消"}
        records = [{
            "id": item.id, "task_id": item.task_id, "kind": cls._kind(item.task_type),
            "title": item.title or "生成任务", "prompt_type": item.task_type,
            "model": item.model.code if item.model else "",
            "model_desc": item.model.name if item.model else "",
            "created_at": item.created_at, "cost_point": item.cost_point,
            "status": item.status, "status_label": labels.get(item.status, item.status),
        } for item in rows[(page - 1) * page_size:page * page_size]]
        return {"records": records, "total": total, "page": page, "page_size": page_size,
                "current_point": int(account.balance if account else 0), "available_models": available_models}
