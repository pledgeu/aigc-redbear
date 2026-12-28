"""Private Seedance 2.5 attribution. The catalog model is shared by both routes."""
from applications.hidata_backend.shared.providers.dreamkey import CODE as CODE, MODEL_ID as MODEL_ID

CHANNELS = {"osprey": "枭毅科技", "dreamkey": "DreamKey"}


def channel(summary, provider_task_id=None):
    """Read accepted jobs and their compacted success receipts, never a current routing preference."""
    def obj(value):
        return value if isinstance(value, dict) else {}

    summary = obj(summary)
    job = obj(summary.get("_provider_job"))
    result = obj(job.get("result")) or summary
    markers = [value for value in (obj(result.get("provider_metadata")).get("seedance_channel"),
                                    obj(job.get("provider_state")).get("seedance_channel"),
                                    result.get("provider_name")) if value is not None]
    if markers:
        if any(not isinstance(value, str) or value not in CHANNELS or value != markers[0] for value in markers):
            return ""
        return markers[0]
    # Before channel pinning, only DreamKey could have issued a task ID.
    return "dreamkey" if provider_task_id or job.get("provider_task_id") or result.get("provider_task_id") else ""
