"""Private file metadata for the opt-in execution path. No network or storage I/O."""

from collections import Counter
from dataclasses import dataclass
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.db import connection, transaction

from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
    GenerateTask,
    GenerateTaskOutput,
)
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
    OpenGeneration,
)

from .catalog import authorize


@dataclass(frozen=True)
class StagedFile:
    file_id: int
    object_key: str
    role: str


@dataclass(frozen=True)
class TextResult:
    role: str
    content: str


@transaction.atomic
def register_upload(file_id, *, application_id, access_mode="owner", expires_at=None):
    """Attach only to a verified, application-owned legacy upload. No public access."""
    with connection.cursor() as cur:
        cur.execute(
            """
            INSERT INTO hs_mm.file_policies(file_id,application_id,access_mode,state,expires_at)
            VALUES(%s,%s,%s,'ready',%s)
        """,
            [file_id, application_id, access_mode, expires_at],
        )


@transaction.atomic
def authorized_file(file_id, *, user_id, application_id, key_id, model, client_ip=None, invoke=False):
    """Recheck both current scope and original output visibility before use or signing."""
    caller = dict(user_id=user_id, application_id=application_id, key_id=key_id, client_ip=client_ip)
    authorize(**caller, model=model, invoke=invoke)
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT p.origin_generation_id,g.public_model FROM hs_mm.file_policies p
            JOIN hidata_common.files f ON f.id=p.file_id
            LEFT JOIN hidata_common.open_generations g ON g.id=p.origin_generation_id
            WHERE p.file_id=%s AND p.application_id=%s AND f.user_id=%s
              AND p.state='ready' AND (p.expires_at IS NULL OR p.expires_at>clock_timestamp())
              AND (p.access_mode='application' OR %s) AND f.status=1
              AND (g.id IS NULL OR g.snapshot->>'_console_archived' IS DISTINCT FROM 'true')
            FOR SHARE OF p,f
        """,
            [file_id, application_id, user_id, key_id is None],
        )
        row = cur.fetchone()
        if row is None:
            raise PermissionDenied("Media unavailable")
        origin, source_model = row
        if origin is not None:
            authorize(**caller, model=source_model)
        cur.execute("SELECT hs_mm.check_media_owner(%s,%s,%s)", [file_id, application_id, origin])
    return File.objects.get(id=file_id, user_id=user_id, status=1)


@transaction.atomic
def bind_input(request_id, *, file_id, role, ordinal, client_ip=None):
    """Use inside the acceptance transaction before other workers can claim the GT."""
    with connection.cursor() as cur:
        cur.execute("SELECT hs_mm.lock_task(%s)", [request_id])
        link = OpenGeneration.objects.select_related("task").get(pk=request_id, task__status="pending")
        authorized_file(
            file_id,
            user_id=link.task.user_id,
            application_id=link.application_id,
            key_id=link.key_id,
            model=link.public_model,
            client_ip=client_ip,
            invoke=True,
        )
        cur.execute(
            """
            INSERT INTO hs_mm.request_files(request_id,direction,role,ordinal,file_id)
            VALUES(%s,'in',%s,%s,%s)
        """,
            [request_id, role, ordinal, file_id],
        )


@transaction.atomic
def bind_inputs(request_id, inputs, *, client_ip=None, role_map=None):
    """billing.submit hook. Only the trusted adapter supplies the public-role mapping."""
    ordinals = Counter()
    for item in inputs:
        role = (role_map or {}).get(item.role, item.role)
        ordinals[role] += 1
        bind_input(request_id, file_id=item.file_id, role=role, ordinal=ordinals[role], client_ip=client_ip)


def _inputs_ready(request_id):
    """Files can expire or be revoked between admission and a new supplier submission."""
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT b.file_id, p.application_id=q.application_id AND f.user_id=q.user_id
                   AND (p.access_mode='application' OR q.key_id IS NULL)
                   AND p.state='ready' AND f.status=1 AND (p.expires_at IS NULL OR p.expires_at>clock_timestamp())
                   AND (p.origin_generation_id IS NULL OR (t.status='success'
                        AND g.snapshot->>'_console_archived' IS DISTINCT FROM 'true'))
            FROM hs_mm.request_files b JOIN hs_mm.file_policies p ON p.file_id=b.file_id
            JOIN hs_mm.requests q ON q.id=b.request_id
            JOIN hidata_common.files f ON f.id=b.file_id
            LEFT JOIN hidata_common.open_generations g ON g.id=p.origin_generation_id
            LEFT JOIN hidata_common.generate_tasks t ON t.id=g.task_id
            WHERE b.request_id=%s AND b.direction='in' FOR SHARE OF p,f
        """,
            [request_id],
        )
        rows = cur.fetchall()
        # A file deletion can cascade through the binding table. An empty result
        # must not turn a task with missing media into a prompt-only submission.
        expected = OpenGeneration.objects.values_list("task__input_files", flat=True).get(pk=request_id)
        return all(ok for _, ok in rows) and Counter(file_id for file_id, _ in rows) == Counter(
            item["file_id"] for item in expected
        )


def _stage(claim, role, mime, size):
    """Internal to worker.prepare_output. Accept only formats handled by the legacy media service."""
    from applications.hidata_backend.hidata_common_backend.src.utils.oss_util import (
        OssUtil,
    )

    kind = mime.partition("/")[0]
    suffix = OssUtil.REMOTE_CONTENT_TYPE_SUFFIXES.get(mime)
    if (
        kind not in {"audio", "image", "video"}
        or not suffix
        or type(size) is not int
        or not 0 < size <= OssUtil.REMOTE_DOWNLOAD_LIMITS[kind + "s"]
    ):
        raise ValueError("Unsupported media type or size")
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT q.user_id,t.task_id FROM hs_mm.requests q
            JOIN hs_mm.ports p ON p.capability_id=q.capability_id
            JOIN hs_mm.reservations r ON r.request_id=q.id
            JOIN hidata_common.generate_tasks t ON t.id=r.task_id
            WHERE q.id=%s AND p.direction='out' AND p.role=%s AND p.modality=%s
        """,
            [claim.request_id, role, kind],
        )
        row = cur.fetchone()
        if row is None:
            raise ValueError("No matching output port")
    user_id, number = row
    name = uuid4().hex + suffix
    key = f"hidata_ai/users/{user_id}/{kind}s/{name}"
    record = File.objects.create(
        user_id=user_id,
        file_name=name,
        original_name=name,
        storage_path=key,
        file_type=kind,
        storage_type="oss",
        file_ext=suffix,
        file_size=size,
        mime_type=mime,
        status=0,
        metadata={
            "source": "open_platform",
            "task_pk": claim.task_id,
            "task_id": number,
            "request_id": str(claim.request_id),
            "role": role,
        },
    )
    return StagedFile(record.pk, key, role)


def _publish(claim, outputs):
    """Internal to worker.deliver. An incomplete or mismatched delivery rolls settlement back."""
    gt = GenerateTask.objects.get(pk=claim.task_id, status="success")
    emitted = Counter()
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT q.application_id,i.role,i.modality FROM hs_mm.requests q
            JOIN hs_mm.io_items i ON i.request_id=q.id AND i.accepted_at=q.created_at
            WHERE q.id=%s AND i.direction='out'
        """,
            [claim.request_id],
        )
        measured = cur.fetchall()
        if not measured:
            raise ValueError("No metered outputs")
        app = measured[0][0]
        for index, output in enumerate(outputs):
            if isinstance(output, TextResult):
                emitted[output.role, "text"] += 1
                GenerateTaskOutput.objects.create(
                    task=gt, user_id=gt.user_id, sort_order=index, output_type="text", content=output.content
                )
                continue
            if not isinstance(output, StagedFile):
                raise TypeError("Expected a staged file or text result")
            record = (
                File.objects.select_for_update()
                .filter(
                    pk=output.file_id,
                    user_id=gt.user_id,
                    status=0,
                    storage_type="oss",
                    storage_path=output.object_key,
                    metadata__task_pk=gt.pk,
                    metadata__role=output.role,
                    metadata__request_id=str(claim.request_id),
                )
                .first()
            )
            if record is None:
                raise PermissionDenied("Staged object does not match the task")
            record.status = 1
            record.save(update_fields=["status"])
            GenerateTaskOutput.objects.create(
                task=gt, user_id=gt.user_id, sort_order=index, output_type=record.file_type, file=record
            )
            emitted[output.role, record.file_type] += 1
            cur.execute(
                """
                INSERT INTO hs_mm.file_policies(file_id,application_id,origin_generation_id,access_mode,state)
                VALUES(%s,%s,%s,'application','ready')
            """,
                [record.pk, app, claim.request_id],
            )
            cur.execute(
                """
                INSERT INTO hs_mm.request_files(request_id,direction,role,ordinal,file_id)
                VALUES(%s,'out',%s,%s,%s)
            """,
                [claim.request_id, output.role, emitted[output.role, record.file_type], record.pk],
            )
        if emitted != Counter((role, kind) for _, role, kind in measured):
            raise ValueError("Delivery does not match the metered outputs")
