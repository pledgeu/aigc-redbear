# OSS Transfer Function

This function owns OSS data transfer only. It never invokes FFmpeg and does not
compose media.

Supported signed control actions:

- `issue_upload`: issue a short-lived browser-to-OSS PUT URL.
- `verify_upload`: verify the uploaded object length through OSS metadata.
- `transfer_remote`: stream an allowlisted supplier HTTPS URL directly to OSS.
- `health`: validate function configuration and signed invocation.

Required production variables:

- `OSS_TRANSFER_FUNCTION_SECRET` (at least 32 random bytes)
- `OSS_ENDPOINT`
- `OSS_BUCKET`
- `OSS_PUBLIC_BASE_URL`
- `OSS_OBJECT_PREFIX` (defaults to `hidata_ai/`)
- `SOURCE_HOST_ALLOWLIST` (required, comma-separated exact hostnames)

Use a bound RAM role with only the required target-bucket object permissions.
Do not grant object deletion, bucket listing, or bucket administration.
