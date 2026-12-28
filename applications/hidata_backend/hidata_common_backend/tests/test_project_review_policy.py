from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from applications.hidata_backend.hidata_common_backend.src.service.project_review_service import (
    redact_review_value,
    require_review_role,
)


@pytest.mark.parametrize(
    "user",
    [
        None,
        SimpleNamespace(role="user", status=1),
        SimpleNamespace(role="admin", status=1),
        SimpleNamespace(role="project_viewer", status=2),
    ],
)
def test_only_active_explicit_reviewer_can_read_other_users(user):
    with pytest.raises(HTTPException) as caught:
        require_review_role(user)
    assert caught.value.status_code == 403


def test_reviewer_role_and_media_owner_are_explicit():
    require_review_role(SimpleNamespace(role="project_viewer", status=1))
    value = {
        "assets": [
            {
                "url": "/api/upload/content/20",
                "metadata": {"api_key": "must-not-leak", "prompt": "saved prompt"},
            }
        ],
        "password_hash": "must-not-leak",
        "params": {"secret": "must-not-leak", "ratio": "9:16"},
    }
    result = redact_review_value(value, 12)
    assert result["assets"][0]["url"] == "/api/project-review/users/12/media/20"
    assert result["assets"][0]["metadata"] == {"prompt": "saved prompt"}
    assert result["params"] == {"ratio": "9:16"}
    assert "password_hash" not in result
