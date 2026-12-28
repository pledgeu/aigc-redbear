from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()
from applications.hidata_backend.hidata_manage_backend.src.service.operational_health_service import (
    lane_tasks,
    wait_percentiles,
)


def test_empty_samples_are_unknown_not_zero_latency():
    assert wait_percentiles([]) == {
        "sample_count": 0,
        "p50_seconds": None,
        "p95_seconds": None,
        "max_seconds": None,
    }


def test_waits_use_nearest_rank_and_clock_skew_clamps_to_zero():
    result = wait_percentiles([-3, 1, 4, 9, 20])
    assert result == {
        "sample_count": 5,
        "p50_seconds": 4.0,
        "p95_seconds": 20.0,
        "max_seconds": 20.0,
    }


def test_video_lane_uses_canonical_task_types_without_database():
    from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
        GenerateTask,
    )

    video = lane_tasks(GenerateTask.objects.all(), "video")
    interactive = lane_tasks(GenerateTask.objects.all(), "interactive")
    assert tuple(video.query.where.children[0].rhs) == (
        "text_to_video",
        "image_to_video",
        "video_to_video",
    )
    assert interactive.query.where.children[0].negated
    assert (
        interactive.query.where.children[0].children[0].rhs
        == video.query.where.children[0].rhs
    )
