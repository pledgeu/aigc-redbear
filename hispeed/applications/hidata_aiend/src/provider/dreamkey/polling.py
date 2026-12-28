"""Seedance polling cadence shared by the adapter and the offline capacity model."""
from hashlib import blake2s


# First check stays near 5s. A long job costs one status read per 20–24s.
# Persist only a bounded step in the private provider checkpoint so retries and
# worker restarts don't put every job back on the fastest interval.
STEPS = (5, 10, 15, 20)
SPREAD = 5


def poll_window(task_id: str, previous: object = 0) -> tuple[int, int]:
    step = previous if type(previous) is int and 0 <= previous < len(STEPS) else 0
    digest = blake2s(f"{task_id}/{step}".encode(), digest_size=4).digest()
    jitter = int.from_bytes(digest, "big") % SPREAD
    return STEPS[step] + jitter, min(step + 1, len(STEPS) - 1)
