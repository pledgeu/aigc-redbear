from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from starlette.requests import Request
from applications.hidata_backend.hidata_common_backend.src.utils import jwt_util


@pytest.mark.parametrize('expected', ['17', None])
def test_account_scope_matches_authenticated_actor(monkeypatch, expected):
    decode = Mock(return_value=17)
    monkeypatch.setattr(jwt_util, 'get_user_id_from_token', decode)
    headers = [] if expected is None else [(b'x-hidata-user-id', expected.encode())]
    assert jwt_util.get_current_user_id(Request({'type': 'http', 'headers': headers}), 'token') == 17
    decode.assert_called_once_with('token')


def test_changed_cookie_account_rejects_old_ui_before_project_access(monkeypatch):
    monkeypatch.setattr(jwt_util, 'get_user_id_from_token', lambda token: 17)
    request = Request({'type': 'http', 'headers': [(b'x-hidata-user-id', b'93')]})
    with pytest.raises(HTTPException) as exc:
        jwt_util.get_current_user_id(request, 'token')
    assert exc.value.status_code == 409
    assert exc.value.headers['X-Hidata-Account-Changed'] == '1'
