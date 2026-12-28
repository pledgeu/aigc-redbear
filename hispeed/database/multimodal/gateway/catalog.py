"""Opt-in Django gateway catalog. Inputs are authenticated principals, never client-provided IDs.

No settings initialization, migration, secret resolution or network I/O on import. Call the
original admission/limits services in the submit transaction in addition to these checks.
"""

import json
import re
from dataclasses import dataclass, field
from ipaddress import ip_address
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from pydantic import ValidationError

from applications.hidata_backend.hidata_common_backend.src.model.ai_model import (
    AiProvider,
)
from applications.hidata_backend.hidata_common_backend.src.model.open_image_connection_model import (
    OpenImageConnection,
)
from applications.hidata_backend.hidata_common_backend.src.model.open_media_connection_model import (
    OpenMediaConnection,
)
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
    OpenApplication,
    OpenModelPublication,
    OpenModelPublicationVersion,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.service import (
    model_access_service,
    open_inference_access,
    open_platform_operations,
    open_publication_version_service,
    seedance_public,
)
from applications.hidata_backend.hidata_common_backend.src.service.open_platform_errors import (
    OpenError,
)
from applications.hidata_backend.hidata_common_backend.src.utils.admin_access import (
    can_access_admin,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.shared.providers.open_image_protocol import (
    PROTOCOL as IMAGE_PROTOCOL,
)
from applications.hidata_backend.shared.providers.open_image_protocol import (
    valid_base_url,
)
from applications.hidata_backend.shared.providers.open_media_protocol import (
    PROVIDER as MEDIA_PROVIDER,
)


@dataclass(frozen=True)
class Port:
    direction: str
    role: str
    modality: str
    min_count: int = 1
    max_count: int = 1
    constraints: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Route:
    provider: str
    account: str
    channel: str
    endpoint: str
    protocol: str
    secret_ref: str = field(repr=False)
    upstream_code: str
    priority: int = 100
    weight: int = 1
    revision: int = 1
    upstream_revision: str = "1"
    parameter_map: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Resolution:
    capability_id: int
    publication_id: int
    model_id: int
    version: int
    public_id: str
    stored_id: str
    family: str


@dataclass(frozen=True)
class _Principal:
    """Minimal shape for the original, live open_inference_access.bind contract."""

    user_id: int
    app_id: UUID
    key_id: UUID
    family_id: UUID | None = None
    scope: open_inference_access.Scope | None = None


def _publication(model, *, lock=False):
    # Never let a new alias mask another model, including legacy Seedance names.
    names = seedance_public.aliases(model)
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT id FROM hidata_common.open_model_publications WHERE public_id=ANY(%s)
            UNION SELECT publication_id FROM hs_mm.model_aliases WHERE alias=%s AND enabled
        """,
            (list(names), model),
        )
        ids = cur.fetchall()
    if len(ids) != 1:
        raise LookupError("Unknown or ambiguous publication")
    pub = OpenModelPublication.objects.select_related("model__provider").defer(
        "model__provider__config",
        "supplier_sync_state",
    )
    if lock:
        pub = pub.select_for_update(of=("self",))
    return pub.get(pk=ids[0][0])


def _check_release(pub):
    model = pub.model
    if (
        not pub.enabled
        or model.status != 1
        or not model.provider_id
        or model.provider.status != 1
        or model.model_type not in ("image", "audio", "video", "multimodal")
        or pub.task_type == "text_to_text"
    ):
        raise LookupError("Not a live media release")
    if (model.provider.code == MEDIA_PROVIDER) != bool(pub.open_media_connection_id) or (
        model.provider.code == IMAGE_PROTOCOL
    ) != bool(pub.open_image_connection_id):
        raise LookupError("Inconsistent release connection")
    if (
        pub.open_media_connection_id
        and not OpenMediaConnection.objects.filter(
            pk=pub.open_media_connection_id, enabled=True, task_type=pub.task_type
        ).exists()
    ):
        raise LookupError("Inactive media connection")
    if pub.open_image_connection_id and (
        pub.task_type != "text_to_image"
        or not OpenImageConnection.objects.filter(
            pk=pub.open_image_connection_id,
            enabled=True,
            protocol=IMAGE_PROTOCOL,
        ).exists()
    ):
        raise LookupError("Inactive image connection")
    version = OpenModelPublicationVersion.objects.filter(publication=pub, version=pub.active_version).first()
    expected = open_publication_version_service.snapshot(pub)
    # Match the execution fields compared by the original open_inference_registry.pin_release.
    for mutable in ("pricing_config", "display_name", "description"):
        expected.pop(mutable)
    if (
        not version
        or version.model_id != pub.model_id
        or version.open_image_connection_id != pub.open_image_connection_id
        or version.open_media_connection_id != pub.open_media_connection_id
        or not isinstance(version.snapshot, dict)
        or any(version.snapshot[k] != value for k, value in expected.items() if k in version.snapshot)
    ):
        raise LookupError("Missing or inconsistent published revision")


def _authorize(*, user_id, application_id, key_id, model, client_ip, invoke):
    if not OpenApplication.objects.filter(pk=application_id, owner_id=user_id, owner__status=1).exists():
        raise PermissionDenied("Application unavailable")
    pub = _publication(model)
    try:
        model_access_service.validate_model_access(user_id, pub.model)
        if key_id is not None:
            caller = open_inference_access.bind(
                _Principal(
                    user_id,
                    UUID(str(application_id)),
                    UUID(str(key_id)),
                )
            )
            open_inference_access.require_model(caller, pub.public_id)
            if invoke:
                open_inference_access.require_write(caller)
            addr = str(ip_address(client_ip)) if client_ip is not None else None
            with connection.cursor() as cur:
                cur.execute(
                    "SELECT hs_mm.key_permits(%s,%s,%s,%s::inet,%s)",
                    (caller.key_id, caller.app_id, pub.id, addr, invoke),
                )
                if not cur.fetchone()[0]:
                    raise PermissionDenied("Key policy denied")
    except (BusinessException, ValidationError, OpenError, ValueError):
        raise PermissionDenied("Model or key unavailable") from None
    return pub


def authorize(*, user_id, application_id, key_id, model, client_ip=None, invoke=False):
    """Check replay/history/file access. The calling service still verifies object ownership."""
    return _authorize(
        user_id=user_id,
        application_id=application_id,
        key_id=key_id,
        model=model,
        client_ip=client_ip,
        invoke=invoke,
    ).pk


def resolve(
    *,
    user_id,
    application_id,
    key_id,
    model,
    operation,
    profile="default",
    execution="async",
    client_ip=None,
    invoke=True,
):
    """Look up one active media profile. For a charged request, lock the owner first."""
    pub = _authorize(
        user_id=user_id,
        application_id=application_id,
        key_id=key_id,
        model=model,
        client_ip=client_ip,
        invoke=invoke,
    )
    _check_release(pub)
    if pub.public_id in open_platform_operations.hidden_models():
        raise PermissionDenied("Model unavailable")
    with connection.cursor() as cur:
        cur.execute(
            """SELECT id,family FROM hs_mm.capabilities WHERE publication_id=%s AND version=%s
                       AND operation=%s AND profile=%s AND execution=%s AND enabled AND sealed""",
            (pub.pk, pub.active_version, operation, profile, execution),
        )
        capability = cur.fetchone()
    if capability is None:
        raise LookupError("No active media profile")
    return Resolution(
        capability[0],
        pub.pk,
        pub.model_id,
        pub.active_version,
        seedance_public.model_id(pub.public_id),
        pub.public_id,
        capability[1],
    )


def shadow(**request):
    """Compare legacy default provider and currently configured routes without selecting or submitting."""
    result = resolve(**request)
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT p.code, a.provider_id=m.provider_id, h.state, r.priority, r.id
             FROM hs_mm.routes r JOIN hs_mm.channels c ON c.id=r.channel_id
             JOIN hs_mm.provider_accounts a ON a.id=c.account_id
             JOIN hidata_common.ai_providers p ON p.id=a.provider_id
             JOIN hidata_common.ai_models m ON m.id=%s
             LEFT JOIN hs_mm.channel_health h ON h.channel_id=c.id
             WHERE r.capability_id=%s AND r.enabled AND c.state='enabled' AND a.enabled AND p.status=1
             ORDER BY r.priority,r.id
        """,
            (result.model_id, result.capability_id),
        )
        candidates = cur.fetchall()
    return {
        "release": result,
        "provider_match": any(row[1] for row in candidates),
        "candidates": [
            {"provider": code, "health": state, "priority": priority, "route_id": rid}
            for code, _, state, priority, rid in candidates
        ],
    }


def _admin(actor_id):
    user = User.objects.filter(pk=actor_id).only("account", "role", "status").first()
    if not can_access_admin(user):
        raise PermissionDenied("Administrator required")


def _audit(cur, actor_id, cap, event, **changes):
    cur.execute(
        """INSERT INTO hs_mm.audit_events(actor_id,source,event,object_type,object_id,changes)
                   VALUES(%s,'catalog',%s,'capability',%s,%s::jsonb)""",
        (actor_id, event, str(cap), json.dumps(changes)),
    )


def _route(cur, cap, spec):
    # Operations hold a catalog advisory lock. Never reuse an ID with a changed secret or endpoint.
    if not re.fullmatch(
        r"(?:vault/(?:[a-zA-Z0-9_-]+/)+[a-zA-Z0-9_-]+|HIDATA_OPEN_(?:IMAGE|MEDIA)_KEY_[A-Z0-9_]{1,96})",
        spec.secret_ref,
    ):
        raise ValueError("Use a versioned vault reference or an existing credential reference")
    endpoint = valid_base_url(spec.endpoint)
    if not isinstance(spec.parameter_map, dict) or any(
        not isinstance(name, str)
        or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,63}", name)
        or name.lower() in {"api_key", "authorization", "secret", "secret_ref", "encrypted_key"}
        for pair in spec.parameter_map.items()
        for name in pair
    ):
        raise ValueError("Use field names only in parameter maps")
    provider = AiProvider.objects.values_list("pk", flat=True).get(code=spec.provider, status=1)
    cur.execute(
        """INSERT INTO hs_mm.provider_accounts(provider_id,account_code,enabled)
                     VALUES(%s,%s,true) ON CONFLICT DO NOTHING""",
        (provider, spec.account),
    )
    cur.execute(
        "SELECT id FROM hs_mm.provider_accounts WHERE provider_id=%s AND account_code=%s AND enabled",
        (provider, spec.account),
    )
    row = cur.fetchone()
    if not row:
        raise ValueError("Provider account disabled")
    account = row[0]
    upstream = (provider, spec.upstream_code, spec.upstream_revision)
    cur.execute(
        """INSERT INTO hs_mm.provider_models(provider_id,upstream_code,revision)
                     VALUES(%s,%s,%s) ON CONFLICT DO NOTHING""",
        upstream,
    )
    cur.execute(
        "SELECT id FROM hs_mm.provider_models WHERE provider_id=%s AND upstream_code=%s AND revision=%s",
        upstream,
    )
    product = cur.fetchone()[0]
    binding = (account, spec.channel, spec.revision, endpoint, spec.protocol, spec.secret_ref)
    cur.execute(
        """INSERT INTO hs_mm.channels(account_id,code,revision,endpoint,protocol,secret_ref,provider_id,state)
                     VALUES(%s,%s,%s,%s,%s,%s,%s,'enabled') ON CONFLICT DO NOTHING""",
        (*binding, provider),
    )
    cur.execute(
        """SELECT id FROM hs_mm.channels WHERE account_id=%s AND code=%s AND revision=%s AND endpoint=%s
                   AND protocol=%s AND secret_ref=%s AND state='enabled'""",
        binding,
    )
    row = cur.fetchone()
    if not row:
        raise ValueError("Channel revision disabled or changed")
    channel = row[0]
    values = (cap, channel, product, spec.priority, spec.weight, json.dumps(spec.parameter_map))
    cur.execute(
        """INSERT INTO hs_mm.routes(capability_id,channel_id,provider_model_id,priority,weight,parameter_map,
                    provider_id,enabled) VALUES(%s,%s,%s,%s,%s,%s::jsonb,%s,true) ON CONFLICT DO NOTHING RETURNING id""",
        (*values, provider),
    )
    if row := cur.fetchone():
        return row[0], True
    cur.execute(
        """SELECT id FROM hs_mm.routes WHERE capability_id=%s AND channel_id=%s AND provider_model_id=%s
                   AND priority=%s AND weight=%s AND parameter_map=%s::jsonb AND enabled""",
        values,
    )
    if not (row := cur.fetchone()):
        raise ValueError("Route changed or disabled")
    return row[0], False


@transaction.atomic
def publish(
    *,
    actor_id,
    public_id,
    version,
    family,
    operation,
    ports,
    routes,
    aliases=(),
    profile="default",
    execution="async",
    enabled=False,
    parameters=None,
):
    """Explicitly map an existing immutable publication. Reruns never reactivate a disabled profile."""
    _admin(actor_id)
    with connection.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtext('hs_mm.catalog'))")
        pub = _publication(public_id, lock=True)
        _check_release(pub)
        if (
            public_id not in (pub.public_id, seedance_public.model_id(pub.public_id))
            or pub.active_version != version
        ):
            raise ValueError("Expected active publication and version")
        if (
            not routes
            or not ports
            or not any(p.modality in ("image", "audio", "video") and p.min_count for p in ports)
        ):
            raise ValueError("A route and a required media port are mandatory")
        if family != pub.model.model_type and family != "multimodal":
            raise ValueError("Family mismatch")
        if any(
            p.modality not in (pub.model.input_types if p.direction == "in" else pub.model.output_types)
            for p in ports
        ):
            raise ValueError("Port outside original model modalities")
        if len({(p.direction, p.role) for p in ports}) != len(ports):
            raise ValueError("Duplicate port")
        identity = (pub.id, version, operation, profile, execution)
        cur.execute(
            """SELECT id FROM hs_mm.capabilities WHERE publication_id=%s AND version=%s AND operation=%s
                         AND profile=%s AND execution=%s FOR UPDATE""",
            identity,
        )
        old = cur.fetchone()
        if not old:
            cur.execute(
                """INSERT INTO hs_mm.capabilities(publication_id,version,operation,profile,execution,family,parameters)
                             VALUES(%s,%s,%s,%s,%s,%s,%s::jsonb) RETURNING id""",
                (*identity, family, json.dumps(parameters or {})),
            )
            cap = cur.fetchone()[0]
            cur.executemany(
                """INSERT INTO hs_mm.ports(capability_id,direction,role,modality,min_count,max_count,constraints_json)
                               VALUES(%s,%s,%s,%s,%s,%s,%s::jsonb)""",
                [
                    (
                        cap,
                        p.direction,
                        p.role,
                        p.modality,
                        p.min_count,
                        p.max_count,
                        json.dumps(p.constraints),
                    )
                    for p in ports
                ],
            )
            cur.execute("UPDATE hs_mm.capabilities SET enabled=%s,sealed=true WHERE id=%s", (enabled, cap))
        else:
            cap = old[0]
            cur.execute(
                """SELECT family,parameters::text FROM hs_mm.capabilities WHERE id=%s AND sealed""", (cap,)
            )
            row = cur.fetchone()
            cur.execute(
                """SELECT direction,role,modality,min_count,max_count,constraints_json::text
                           FROM hs_mm.ports WHERE capability_id=%s""",
                (cap,),
            )
            existing = {
                (d, r): Port(d, r, m, lo, hi, json.loads(limits))
                for d, r, m, lo, hi, limits in cur.fetchall()
            }
            if (
                not row
                or row[0] != family
                or json.loads(row[1]) != (parameters or {})
                or existing != {(p.direction, p.role): p for p in ports}
            ):
                raise ValueError("Profile changed. Create a new immutable revision")
        new_aliases, new_routes = [], []
        names = set(aliases) | {seedance_public.model_id(pub.public_id)}
        for name in sorted(names - {pub.public_id}):
            if (
                OpenModelPublication.objects.filter(public_id__in=seedance_public.aliases(name))
                .exclude(pk=pub.pk)
                .exists()
            ):
                raise ValueError("Alias conflicts with a publication")
            cur.execute(
                """INSERT INTO hs_mm.model_aliases(alias,publication_id,enabled) VALUES(%s,%s,true)
                           ON CONFLICT DO NOTHING RETURNING alias""",
                (name, pub.id),
            )
            if cur.fetchone():
                new_aliases.append(name)
            else:
                cur.execute(
                    "SELECT 1 FROM hs_mm.model_aliases WHERE alias=%s AND publication_id=%s AND enabled",
                    (name, pub.id),
                )
                if not cur.fetchone():
                    raise ValueError("Alias conflicts with an existing binding")
        for route in routes:
            route_id, created = _route(cur, cap, route)
            if created:
                new_routes.append(route_id)
        if not old or new_routes or new_aliases:
            _audit(
                cur,
                actor_id,
                cap,
                "profile.published" if not old else "profile.extended",
                aliases=new_aliases,
                routes=new_routes,
                version=version,
            )
        return cap


@transaction.atomic
def set_enabled(*, actor_id, capability_id, enabled):
    """Change only the new profile gate. Historic application tasks and releases remain intact."""
    _admin(actor_id)
    with connection.cursor() as cur:
        cur.execute(
            "SELECT publication_id,version,enabled FROM hs_mm.capabilities WHERE id=%s", (capability_id,)
        )
        row = cur.fetchone()
        if not row:
            raise LookupError("Unknown capability")
        if enabled:
            pub = (
                OpenModelPublication.objects.select_for_update(of=("self",))
                .select_related("model__provider")
                .get(id=row[0])
            )
            _check_release(pub)
            if row[1] != pub.active_version:
                raise ValueError("Cannot activate retired revision")
        cur.execute(
            "UPDATE hs_mm.capabilities SET enabled=%s WHERE id=%s AND enabled<>%s RETURNING id",
            (enabled, capability_id, enabled),
        )
        if cur.fetchone():
            _audit(cur, actor_id, capability_id, "profile.enabled" if enabled else "profile.disabled")
