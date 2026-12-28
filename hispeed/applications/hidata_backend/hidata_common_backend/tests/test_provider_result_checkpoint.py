import base64
import json
import pytest
from applications.hidata_backend.hidata_common_backend.src.service import provider_result_checkpoint as checkpoint
from applications.hidata_backend.hidata_common_backend.src.service.provider_job_lifecycle import advance_synchronous_result

@pytest.fixture
def storage(monkeypatch):
    objects = {}
    monkeypatch.setattr(checkpoint, '_put_blob', lambda key, raw: objects.__setitem__(key, raw))
    monkeypatch.setattr(checkpoint, '_get_blob', lambda key, size: objects[key])
    return objects

def large_result():
    return {'provider_name': 'apiyi', 'provider_metadata': {'timings': {'total_ms': 123}},
            'images': [{'b64_json': base64.b64encode(b'original image bytes' * 50000).decode()}]}

def test_paid_result_checkpoints_are_small_and_resume_without_resubmission(storage):
    original = large_result()
    saved = {}
    calls = []
    def persist(job):
        saved.update(job)
        if 'result' in job:
            saved['result'] = checkpoint.compact_provider_result(job['result'], user_id=4, task_id=20)
    result = advance_synchronous_result(saved={}, call=lambda: calls.append(1) or original, persist=persist)
    assert result == original and len(calls) == 1
    assert len(json.dumps(saved)) < 2000
    restored = checkpoint.restore_provider_result(saved['result'], user_id=4, task_id=20)
    replay = advance_synchronous_result(saved={**saved, 'result': restored}, call=lambda: pytest.fail('paid POST repeated'), persist=persist)
    assert replay == original
    assert len(storage) == 1 and saved['result']['provider_name'] == 'apiyi'
    assert 'b64_json' in original['images'][0]

def test_storage_failure_preserves_inline_result(monkeypatch):
    def fail(*args): raise OSError('storage unavailable')
    monkeypatch.setattr(checkpoint, '_put_blob', fail)
    original = large_result()
    assert checkpoint.compact_provider_result(original, user_id=4, task_id=20) == original

@pytest.mark.parametrize('user_id,task_id', [(5,20),(4,21)])
def test_checkpoint_cannot_read_another_task_or_account(storage,user_id,task_id):
    compact = checkpoint.compact_provider_result(large_result(),user_id=4,task_id=20)
    with pytest.raises(ValueError,match='Invalid'):
        checkpoint.restore_provider_result(compact,user_id=user_id,task_id=task_id)

def test_corrupt_blob_is_not_delivered_or_regenerated(storage):
    compact = checkpoint.compact_provider_result(large_result(),user_id=4,task_id=20)
    storage[compact[checkpoint.MARKER]['key']] = b'corrupt'
    with pytest.raises(ValueError,match='integrity'):
        checkpoint.restore_provider_result(compact,user_id=4,task_id=20)

def test_existing_url_and_small_inline_results_stay_compatible(storage):
    for original in [{'images':[{'url':'https://example.com/a.png'}]}, {'images':[{'b64_json':'eA=='}]}]:
        assert checkpoint.compact_provider_result(original,user_id=4,task_id=20) == original
        restored=checkpoint.restore_provider_result(original,user_id=4,task_id=20)
        restored['images'].clear()
        assert original['images']
    assert not storage
