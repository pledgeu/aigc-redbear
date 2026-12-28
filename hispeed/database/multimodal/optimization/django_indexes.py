"""Opt-in index declarations for standalone PostgreSQL schema creation only.

Importing this module neither changes Django metadata nor opens a connection.
Existing installations use the separately guarded concurrent SQL scripts.
"""


def index_definitions():
    """Return fresh (model, index) pairs for an explicit schema_editor.add_index."""
    from django.contrib.postgres.indexes import BTreeIndex
    from django.db.models import Q

    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
        OpenGeneration,
    )
    from applications.hidata_backend.hidata_common_backend.src.model.open_webhook_model import (
        OpenWebhookDelivery,
    )

    return (
        (
            OpenGeneration,
            BTreeIndex(
                name="ix_hsmm_generation_model_history",
                fields=["application", "public_model", "-created_at", "-id"],
            ),
        ),
        (
            OpenWebhookDelivery,
            BTreeIndex(
                name="ix_hsmm_hook_awaiting",
                fields=["created_at"],
                include=["id", "generation"],
                condition=Q(status="awaiting"),
            ),
        ),
    )
