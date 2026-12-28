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
