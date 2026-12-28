"""Retired providers and upstream model identities.

Keep adapters and pricing snapshots for accepted tasks. Registration must not
create selectable routes for these unavailable upstream model identities.
"""

# Provider-wide retirement also blocks registration of A1 and Stable.
RETIRED_PROVIDERS = frozenset({"xiaojuzi"})

# Individual upstream identities verified against account catalogs on 2026-12-09.
RETIRED_MODELS = {
    'xiaojuzi-seedance-2-5-c3': {'provider': 'xiaojuzi', 'upstream_model': 'vip-seedance-2.5-c3'},
    'xiaojuzi-seedance-2-5-full': {'provider': 'xiaojuzi', 'upstream_model': '新上-seedance-2.5-全参'},
    'jinchuan-kling-4': {'provider': 'jinchuan', 'upstream_model': '43'},
}
