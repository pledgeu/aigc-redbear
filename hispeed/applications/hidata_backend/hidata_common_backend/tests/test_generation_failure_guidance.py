from types import SimpleNamespace
import json

import pytest

from applications.hidata_backend.hidata_common_backend.src.utils.generation_error import normalize_generation_error
from applications.hidata_backend.hidata_common_backend.src.utils.provider_failure_diagnostics import (
    prior_failure_summary, route_failure_evidence, submission_failure_reason,
)


@pytest.mark.parametrize("code,message", [
    ("GENERATION_ACCESS_DENIED", "private-marker"),
    ("AIEND_HTTP_422", "private-marker（错误码：GENERATION_ACCESS_DENIED）"),
])
def test_generation_refusal_is_not_bad_parameters(code, message):
    error = normalize_generation_error(code, message)
    assert error.code == "GENERATION_ACCESS_DENIED" and error.retryable is False
    assert "管理员" in error.guidance and "private-marker" not in error.message


@pytest.mark.parametrize('message', [
    'FullCup 提交结果不确定（HTTP 500，text/plain），未自动重复提交，请核查供应商记录',
    'FullCup 返回无效响应', 'FullCup 未返回任务 ID，未自动重复提交',
])
def test_fullcup_unknown_response_is_not_reported_as_bad_user_parameters(message):
    result = normalize_generation_error('AIEND_HTTP_424', message)
    assert result.category == 'provider_submission_uncertain'
    assert result.retryable is False
    assert '核查' in result.guidance
    cause = SimpleNamespace(message=message, error_code='AIEND_HTTP_424')
    assert 'FullCup' in submission_failure_reason(cause)


@pytest.mark.parametrize('message', ['FullCup 请求失败：余额不足', 'FullCup 请求失败：insufficient balance'])
def test_upstream_balance_failure_guides_admin_not_user_recharge(message):
    result = normalize_generation_error('AIEND_HTTP_422', message)
    assert result.code == 'PROVIDER_BALANCE_INSUFFICIENT'
    assert '管理员' in result.guidance
    assert result.retryable is False


def test_platform_wallet_failure_is_not_relabeled_as_supplier_balance():
    result = normalize_generation_error('INSUFFICIENT_POINTS', '用户积分余额不足')
    assert result.code == 'INSUFFICIENT_POINTS'


def test_unsupported_materials_receive_actionable_guidance():
    result = normalize_generation_error('AIEND_HTTP_422', 'FullCup 请求失败：当前模型不支持视频素材')
    assert result.code == 'INPUT_VIDEO_NOT_SUPPORTED'
    assert '移除' in result.guidance
    assert result.retryable is False


def test_each_failed_route_keeps_a_safe_actionable_reason():
    cause = SimpleNamespace(error_code='INPUT_PRIVACY_POLICY_VIOLATION', message='输入素材审核未通过', raw_error=None, status_code=400)
    evidence = route_failure_evidence('huoshanfangzhou', cause)
    summary = prior_failure_summary([evidence])
    assert '输入审核' in summary
    assert 'huoshanfangzhou' in summary


def test_fullcup_http_diagnostic_never_echoes_content_or_signed_url():
    cause = SimpleNamespace(message='FullCup 提交结果不确定（HTTP 500，text/plain） https://private.invalid/?token=secret', error_code='AIEND_HTTP_424')
    result = submission_failure_reason(cause)
    assert 'HTTP 500' in result
    assert 'secret' not in result and 'private.invalid' not in result


@pytest.mark.parametrize('code,message,expected', [
    ('CONTENT_REJECTED', 'FullCup 视频生成失败：内容审核未通过', 'CONTENT_POLICY_VIOLATION'),
    ('UPSTREAM_BUSY', 'FullCup 视频生成失败：生成服务繁忙', 'PROVIDER_BUSY'),
])
def test_fullcup_terminal_json_codes_keep_their_cause_across_routes(code, message, expected):
    raw = json.dumps({'terminal': True, 'provider_error_code': code, 'provider_task_id': 'accepted-job'})
    normalized = normalize_generation_error('AIEND_HTTP_422', message, raw)
    assert normalized.code == expected
    assert normalized.provider_error_code == code
    cause = SimpleNamespace(error_code='AIEND_HTTP_422', message=message, raw_error=raw, status_code=422)
    assert prior_failure_summary([route_failure_evidence('jinchuan', cause)])


def test_missing_fullcup_submit_endpoint_is_actionable_but_poll_404_is_not_reclassified():
    raw = {'provider_code': 'jinchuan', 'phase': 'provider_submit', 'upstream_http_status': 404}
    result = normalize_generation_error('AIEND_HTTP_422', 'FullCup 请求失败：404', json.dumps(raw))
    assert result.code == 'PROVIDER_MODEL_UNAVAILABLE'
    assert '管理员' in result.guidance
    raw['phase'] = 'provider_poll'
    result = normalize_generation_error('AIEND_HTTP_422', 'FullCup 请求失败：404', json.dumps(raw))
    assert result.code != 'PROVIDER_MODEL_UNAVAILABLE'


@pytest.mark.parametrize('message', ['RayiX返回无效响应', 'RayiX任务提交响应超时，已停止自动重复提交', '无法连接RayiX服务'])
def test_rayix_uncertainty_keeps_safe_transport_cause(message):
    cause = SimpleNamespace(message=message + ' https://private.invalid/?token=secret', error_code='AIEND_HTTP_502')
    result = submission_failure_reason(cause)
    assert 'RayiX' in result and '未自动重复提交' in result
    assert 'secret' not in result
