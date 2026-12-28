from datetime import datetime, timezone

from applications.hidata_backend.hidata_common_backend.src.schema.generation_schema import (
    GenerateTaskDetailResponseSchema, GenerateTaskListItemSchema,
)


def test_public_task_serialization_hides_stored_provider_errors_and_route_checkpoints():
    now = datetime.now(timezone.utc)
    payload = dict(id=1, task_id='retained-task', task_no='retained-task', task_type='text_to_video', status='failed',
                   progress=0, quoted_point=10, cost_point=0, submitted_at=now, created_at=now,
                   updated_at=now, error_code='FULLCUP_SUBMISSION_UNCERTAIN',
                   error_message='FullCup 提交响应异常（HTTP 500）',
                   result_summary={'_provider_job': {'route': {'provider_code': 'jinchuan'},
                                                    'submission_error_message': 'FullCup secret'},
                                   'video_count': 0})
    detail = GenerateTaskDetailResponseSchema(**payload).model_dump(mode='json')
    listing = GenerateTaskListItemSchema(**payload).model_dump(mode='json')
    for public in (detail, listing):
        assert public['error_message'] == '当前算力紧张，请稍后重试。'
    assert detail['error_code'] == 'GENERATION_CAPACITY_BUSY'
    assert detail['result_summary'] == {'video_count': 0}
    assert payload['error_message'].startswith('FullCup')
    assert '_provider_job' in payload['result_summary']


def test_received_server_error_never_overrides_explicit_input_rejection():
    from applications.hidata_backend.hidata_common_backend.src.config.aiend_client import AiendClientError
    from applications.hidata_backend.hidata_common_backend.src.service.provider_failover_policy import is_terminal_provider_failure
    for code in ('INPUT_CONTENT_POLICY_VIOLATION', 'INVALID_PARAMETER', 'INPUT_PRIVACY_POLICY_VIOLATION'):
        error = AiendClientError('FullCup 提交结果不确定', code, 424, failover_allowed=True)
        assert is_terminal_provider_failure(error)


def test_dreamkey_list_and_detail_allow_only_known_problem_messages():
    from applications.hidata_backend.shared.providers import dreamkey

    now = datetime.now(timezone.utc)
    cases = [
        ("DreamKey 请求失败（错误码：DREAMKEY_IMAGE_REJECTED）", "REFERENCE_IMAGE_REJECTED",
         "参考图未通过内容审核，请更换参考图后重新生成。"),
        ("DreamKey 视频生成失败（错误码：DREAMKEY_IMAGE_RATIO）", "REFERENCE_IMAGE_RATIO",
         "参考图宽高比需在 0.4 至 2.5 之间，请补边或更换图片。"),
        ("DreamKey 请求失败（HTTP 400）。请根据错误信息调整参数。 供应商错误码：400", "GENERATION_REQUEST_REJECTED",
         "本次请求未获受理，请检查参考素材、提示词和生成参数。"),
        ("当前供应商额度不足。 供应商错误码：PROVIDER_BALANCE_INSUFFICIENT", "VIDEO_ROUTE_UNAVAILABLE",
         "当前视频线路暂不可用，请切换模型或稍后再试。"),
        ("DreamKey 请求失败（HTTP 500）", "GENERATION_CAPACITY_BUSY", "当前算力紧张，请稍后重试。"),
        ("DreamKey 请求失败（错误码：DREAMKEY_IMAGE_REJECTED_UNKNOWN）",
         "GENERATION_CAPACITY_BUSY", "当前算力紧张，请稍后重试。"),
    ]
    for raw, code, message in cases:
        payload = dict(id=1, task_id="retained", model_code=dreamkey.CODE, task_type="image_to_video",
                       status="failed", progress=0, quoted_point=2099, cost_point=0, submitted_at=now,
                       created_at=now, updated_at=now, error_code="AIEND_HTTP_422",
                       error_message=raw + " secret https://example.invalid/private")
        detail = GenerateTaskDetailResponseSchema(**payload).model_dump(mode="json")
        assert detail["error_code"] == code
        assert detail["error_message"] == message
        assert GenerateTaskListItemSchema(**payload).model_dump()["error_message"] == message
        payload["model_code"] = "other"
        assert GenerateTaskDetailResponseSchema(**payload).model_dump()["error_message"] == "当前算力紧张，请稍后重试。"
