"""Run alone with --noconftest. All credentials belong to a disposable cluster."""
from pathlib import Path
import runpy

from django.db import connection
from django.test.utils import CaptureQueriesContext
import pytest

fixture = runpy.run_path(str(Path(__file__).resolve().parents[4] /
                             "deploy/releases/20261212-hispeed-commercial-runtime/test_admission_postgres.py"))
platform = fixture["platform"]


def test_auth_reads_current_key_owner_and_policy_in_one_statement(platform):
    owner = fixture["caller"](platform)
    issued = platform.issue_key(owner, "read")
    auth = lambda: platform.authenticate(issued["secret"])
    caller = auth()
    assert caller.family_id and caller.scope is None
    config = platform.access.SystemConfig.objects.create(
        config_key=platform.access.FAMILY_PREFIX + str(caller.family_id),
        config_value=dict(revision=1, application=str(owner.app_id), mode="read", models=["one"]))
    with CaptureQueriesContext(connection) as statements:
        bound = auth()
    assert len(statements) == 1 and statements[0]["sql"].strip().startswith("SELECT")
    assert bound.scope == platform.access.bind(caller).scope
    assert bound.scope.models == ["one"]
    config.config_value.update(revision=2, mode="invoke", models=["two"])
    config.save()
    assert auth().scope.models == ["two"]
    for changes, code in [({"status": 0}, 403), ({"is_public": True}, 403),
                          ({"config_value": {}}, 503),
                          ({"config_value": {**config.config_value, "application": str(caller.key_id)}}, 403)]:
        platform.access.SystemConfig.objects.filter(pk=config.pk).update(**changes)
        with pytest.raises(platform.BusinessException) as denied:
            auth()
        assert denied.value.status_code == code
        config.save()
    config.delete()
    assert auth().scope is None
    user = platform.access.User.objects.filter(pk=owner.user_id)
    user.update(status=0)
    with pytest.raises(platform.OpenError) as disabled:
        auth()
    assert disabled.value.status == 401
    user.update(status=1)
    rotated = platform.change_key(owner, caller.key_id, rotate=True)
    assert platform.authenticate(rotated["secret"]).family_id == caller.family_id
    with pytest.raises(platform.OpenError) as revoked:
        auth()
    assert revoked.value.status == 401


def test_legacy_and_mismatched_budget(platform):
    owner, other = fixture["caller"](platform), fixture["caller"](platform)
    issued = platform.issue_key(owner, "legacy")
    key = platform.OpenApiKey.objects.filter(pk=issued["id"])
    key.update(budget=None)
    caller = platform.authenticate(issued["secret"])
    assert caller.family_id is None and caller.scope is None
    key.update(budget=platform.OpenApiKeyBudget.objects.create(application_id=other.app_id))
    with pytest.raises(platform.BusinessException) as denied:
        platform.authenticate(issued["secret"])
    assert denied.value.status_code == 403
