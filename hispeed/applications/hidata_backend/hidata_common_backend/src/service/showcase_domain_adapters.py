"""Explicit mappings for target domain schemas; never copy source workflow IDs."""

from uuid import uuid4

from django.db import transaction

from applications.hidata_backend.hidata_canvas_backend.src.model.canvas_model import (
    Canvas,
    CanvasRevision,
)
from applications.hidata_backend.hidata_common_backend.src.service.showcase_adapter import (
    ShowcaseCapturedSnapshot,
    ShowcaseCloneResult,
    ShowcaseOwnedProject,
    ShowcaseOwnedProjectPage,
)
from applications.hidata_backend.hidata_common_backend.src.service.canvas_share_snapshot import (
    node_output,
    select_share_graph,
    share_source_key,
)
from applications.hidata_backend.hidata_common_backend.src.service.showcase_project_adapters import (
    detach_project_media,
    restore_snapshot_resources,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


def strip_execution_handles(value):
    if isinstance(value, list):
        return [strip_execution_handles(item) for item in value]
    if isinstance(value, dict):
        return {
            key: strip_execution_handles(item)
            for key, item in value.items()
            if str(key).lower().replace("_", "")
            not in {
                "taskid",
                "providertaskid",
                "jobid",
                "idempotencykey",
                "clientrequestkey",
                "submission",
                "submissionsnapshot",
                "activetaskid",
                "uploadpending",
                "uploadbackupid",
                "generationidempotencykey",
                "generationrequestkey",
                "generationrequestsnapshot",
                "pendinggeneration",
                "paymentno",
                "generationtaskpk",
            }
        }
    return value


class CanvasAdapter:
    project_type = "canvas"

    def list_owned_projects(self, user_id, offset, limit):
        query = (
            Canvas.objects.filter(user_id=user_id)
            .exclude(status__in=["deleted", "archived"])
            .order_by("-updated_at", "-id")
        )
        return ShowcaseOwnedProjectPage(
            tuple(
                ShowcaseOwnedProject(
                    "canvas",
                    row.canvas_no,
                    row.title,
                    row.updated_at,
                    row.cover_url,
                    "image",
                )
                for row in query[offset : offset + limit]
            ),
            query.count(),
        )

    def capture_owned_project(self, user_id, source_project_key, *, share=False, node_id=None):
        row = (
            Canvas.objects.filter(user_id=user_id, canvas_no=source_project_key)
            .exclude(status__in=["deleted", "archived"])
            .first()
        )
        if row is None:
            raise BusinessException("画布不存在或不属于当前用户", 404)
        nodes, edges = (
            select_share_graph(row.nodes, row.edges, node_id)
            if share else (row.nodes, row.edges)
        )
        selected = next((node for node in nodes if node["id"] == node_id), None)
        title = (selected.get("name") or selected.get("title") or row.title) if selected else row.title
        cover = node_output(selected) if selected else row.cover_url
        payload, resources = detach_project_media(
            {
                "title": title,
                "description": None if selected else row.description,
                "nodes": nodes,
                "edges": edges,
                "viewport": row.viewport,
                "cover_url": cover,
                **({"shared_node_id": node_id} if share else {}),
            }
        )
        cover_key = resources[0].logical_key if resources else None
        if share:
            cover_key = next(
                (resource.logical_key for resource in resources if resource.source_url == cover),
                None if selected else cover_key,
            )
        return ShowcaseCapturedSnapshot(
            "canvas",
            share_source_key(row.canvas_no, node_id) if share else row.canvas_no,
            title,
            row.updated_at,
            row.schema_version,
            payload,
            resources,
            cover_key,
        )

    @transaction.atomic
    def clone_snapshot(
        self, target_user_id, snapshot_payload, resource_file_ids, title
    ):
        payload = restore_snapshot_resources(snapshot_payload, resource_file_ids)
        number = "canvas-" + uuid4().hex
        nodes = payload.get("nodes", [])

        nodes = strip_execution_handles(nodes)
        for node in nodes:
            if node.get("status") in {"running", "processing", "pending", "uploading"}:
                node["status"] = "idle"
        from applications.hidata_backend.hidata_canvas_backend.src.schema.canvas_schema import (
            CanvasDocumentSchema,
        )

        document = CanvasDocumentSchema.model_validate(
            {
                "title": (title or payload.get("title") or "作品副本")[:200],
                "description": payload.get("description"),
                "nodes": nodes,
                "edges": payload.get("edges", []),
                "viewport": payload.get("viewport") or {},
                "metadata": {"source": "showcase_remix"},
            }
        ).model_dump(mode="json")
        nodes = document["nodes"]
        row = Canvas.objects.create(
            user_id=target_user_id,
            canvas_no=number,
            title=(title or payload.get("title") or "作品副本")[:200],
            description=payload.get("description"),
            nodes=nodes,
            edges=document["edges"],
            viewport=document["viewport"],
            schema_version=1,
            node_count=len(nodes),
            edge_count=len(payload.get("edges", [])),
            metadata={"source": "showcase_remix"},
            status="draft",
        )
        CanvasRevision.objects.create(
            canvas_id=row.id,
            revision_no=1,
            schema_version=1,
            document={
                "title": row.title,
                "nodes": nodes,
                "edges": row.edges,
                "viewport": row.viewport,
                "metadata": row.metadata,
            },
            source_type="migration",
            created_by=target_user_id,
        )
        return ShowcaseCloneResult("canvas", number, f"/canvas/{number}")


def default_showcase_adapters():
    return {"canvas": CanvasAdapter()}
