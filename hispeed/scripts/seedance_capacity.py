"""Offline Seedance 2.5 sizing. From hispeed run python -m scripts.seedance_capacity."""
import argparse
from dataclasses import asdict, dataclass, fields
import json
from math import ceil, isfinite

from applications.hidata_aiend.src.provider.dreamkey.polling import SPREAD, STEPS


@dataclass(frozen=True)
class Load:
    monthly_tokens: int = 100_000_000_000
    days: int = 30
    tokens_per_success: int = 38830
    peak: float = 10
    success_rate: float = 0.95
    reserve_share: float = 0.20
    upstream_seconds: float = 300
    platform_seconds: float = 10
    client_poll_seconds: float = 5
    submit_ms: float = 1000
    poll_ms: float = 250
    transfer_ms: float = 2000
    input_mib: float = 2
    output_mib: float = 10
    retention_days: int = 90
    backup_copies: int = 1
    task_kib: float = 32
    event_kib: float = 2
    event_days: int = 30

    def __post_init__(self):
        optional = {"input_mib", "backup_copies", "reserve_share"}
        for key, value in asdict(self).items():
            if not isfinite(value) or value < 0 or (value == 0 and key not in optional):
                raise ValueError(f"Invalid {key}")
        if self.peak < 1 or self.success_rate > 1 or not 0 <= self.reserve_share < 1:
            raise ValueError("Require peak >= 1, success_rate in (0, 1], reserve_share in [0, 1)")


def poll_budget(seconds):
    """Maximum successful status checks for fixed duration, zero latency and no errors."""
    count = 0
    for delay in STEPS[:-1]:
        seconds -= delay
        count += 1
        if seconds <= 0:
            return count
    return count + ceil(seconds / STEPS[-1])


def size(load: Load):
    seconds = load.days * 86400
    scale = 1 / (1 - load.reserve_share)
    tps = load.monthly_tokens / seconds
    successes = ceil(load.monthly_tokens / load.tokens_per_success)
    attempts = ceil(successes / load.success_rate)
    jobs = attempts * load.peak / seconds
    # Include completion discovery and the existing production worker's <=1s spread.
    lag = STEPS[-1] + SPREAD
    upstream = load.upstream_seconds
    duration = upstream + lag + load.platform_seconds
    polls = poll_budget(upstream)
    # One immediate GET plus the final GET after completion.
    read_qps = jobs * (1 + ceil(duration / load.client_poll_seconds))
    hinted = 1 + ceil(min(duration, 30) / 5) + ceil(max(0, duration - 30) / 15)
    # A conservative transfer slot for every attempt, even failed ones.
    occupied = jobs * (load.submit_ms + polls * load.poll_ms + load.transfer_ms) / 1000
    media_mib = attempts * load.input_mib + successes * load.output_mib
    primary_gib = media_mib * load.retention_days / load.days / 1024
    events = attempts * (1 + polls)
    return {
        "assumptions": asdict(load),
        "seedance": {
            "average_tokens_per_second": round(tps, 2),
            "peak_tokens_per_minute": ceil(tps * 60 * load.peak),
            "successes_per_month": successes, "attempts_per_month": attempts,
            "peak_submits_per_second": round(jobs, 3),
            "peak_in_flight": ceil(jobs * duration),
            "old_polls_per_job": ceil(upstream / 5), "polls_per_job": polls,
            "peak_provider_poll_qps": ceil(jobs * polls),
            "peak_client_poll_qps": ceil(read_qps),
            "monthly_outbox_events": events,
            "monthly_primary_media_gib": round(media_mib / 1024, 2),
        },
        "shared_capacity_including_reserve": {
            "in_flight": ceil(jobs * duration * scale),
            "submits_per_minute": ceil(jobs * 60 * scale),
            "provider_poll_qps": ceil(jobs * polls * scale),
            "api_qps_submit_and_poll": ceil((jobs + read_qps) * scale),
            "api_qps_with_retry_after": ceil(jobs * (1 + hinted) * scale),
            "worker_slots": ceil(occupied * scale),
            "primary_media_gib": ceil(primary_gib * scale),
            "media_with_backups_gib": ceil(primary_gib * (1 + load.backup_copies) * scale),
            "peak_media_write_mbit_s": ceil(jobs * (load.input_mib + load.output_mib) * 2**20 * 8 / 1e6 * scale),
            "monthly_task_growth_gib": ceil(attempts * load.task_kib * scale / 2**20),
            "outbox_gib": ceil(events * load.event_kib * load.event_days / load.days * scale / 2**20),
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    for field in fields(Load):
        parser.add_argument("--" + field.name.replace("_", "-"), type=field.type, default=field.default,
                            help=field.name.replace("_", " "))
    try:
        result = size(Load(**vars(parser.parse_args())))
    except (ValueError, OverflowError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
