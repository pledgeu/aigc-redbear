"""Static validation and provider forwarding policy for generation tasks."""

GENERATION_TASK_RULES = {
    "text_to_text": {
        "model_type": "text",
        "output_type": "text",
        "required_input_type": "text",
        "allowed_file_types": {"image"},
        "allowed_roles": {"reference_image"},
        "min_files": 0,
        "max_files": 4,
    },
    "text_to_image": {
        "model_type": "image",
        "output_type": "image",
        "required_input_type": "text",
        "allowed_file_types": set(),
        "allowed_roles": set(),
        "min_files": 0,
        "max_files": 0,
    },
    "image_to_image": {
        "model_type": "image",
        "output_type": "image",
        "required_input_type": "image",
        "allowed_file_types": {"image"},
        "allowed_roles": {"reference_image"},
        "min_files": 1,
        "max_files": 16,
    },
    "text_to_video": {
        "model_type": "video",
        "output_type": "video",
        "required_input_type": "text",
        "allowed_file_types": set(),
        "allowed_roles": set(),
        "min_files": 0,
        "max_files": 0,
    },
    "image_to_video": {
        "model_type": "video",
        "output_type": "video",
        "required_input_type": "image",
        "allowed_file_types": {"audio", "image"},
        "allowed_roles": {
            "reference_image",
            "first_frame",
            "last_frame",
            "reference_audio",
        },
        "min_files": 1,
        "max_files": 50,
    },
    "video_to_video": {
        "model_type": "video",
        "output_type": "video",
        "required_input_type": "video",
        "allowed_file_types": {
            "audio",
            "image",
            "video",
        },
        "allowed_roles": {
            "reference_image",
            "input_video",
            "reference_video",
            "reference_audio",
        },
        "min_files": 1,
        "max_files": 50,
    },
    "text_to_audio": {
        "model_type": "audio",
        "output_type": "audio",
        "required_input_type": "text",
        "allowed_file_types": {"audio"},
        "allowed_roles": {"reference_audio"},
        "min_files": 0,
        "max_files": 1,
    },
}

# Native text adapters with implemented reference-image forwarding. Supplier
# runtime publications use their own immutable file contract instead.
GENERATION_TEXT_IMAGE_MODEL_CODES = frozenset({"doubao-seed-2-1-pro"})

GENERATION_ROLE_FILE_TYPES = {
    "reference_image": "image",
    "first_frame": "image",
    "last_frame": "image",
    "input_video": "video",
    "reference_video": "video",
    "reference_audio": "audio",
}

GENERATION_TASK_STATUSES = {
    "pending",
    "processing",
    "success",
    "failed",
    "cancelled",
}

GENERATION_PROTECTED_PARAM_KEYS = {
    "model",
    "prompt",
    "negative_prompt",
    "text",
    "images",
    "videos",
    "audios",
    "audio",
    "reference_audio",
    "trusted_asset_references",
    "provider_name",
}

ARK_PORTRAIT_ASSET_PROVIDER_BY_MODEL_CODE = {
    "doubao-seedance-2-0": "volcengine",
    "doubao-seedance-2-0-fast": "volcengine",
    "doubao-seedance-2-0-mini": "volcengine",
    "doubao-seedance-2-5": "volcengine",
    "moma-seedance-2-0": "ecloud",
    "oasis-seedance-2-0": "oasis",
    "rayix-seedance-2-0": "rayix",
}
ARK_PORTRAIT_ASSET_MODEL_CODES = set(ARK_PORTRAIT_ASSET_PROVIDER_BY_MODEL_CODE)

_IMAGE_PARAMS = {
    "size",
    "ratio",
    "output_format",
    "quality",
    "seed",
    "guidance_scale",
    "stream",
    "watermark",
    "max_images",
    "provider_options",
}
_VIDEO_PARAMS = {
    "resolution",
    "ratio",
    "duration",
    "fps",
    "seed",
    "guidance_scale",
    "generate_audio",
    "watermark",
    "return_last_frame",
    "provider_options",
}

GENERATION_AIEND_PARAM_KEYS = {
    "text_to_text": {
        "prompt_key",
        "system_prompt",
        "max_tokens",
        "max_completion_tokens",
        "temperature",
        "top_p",
        "stream",
        "thinking",
        "reasoning_effort",
        "stop",
        "frequency_penalty",
        "presence_penalty",
        "logprobs",
        "top_logprobs",
        "response_format",
        "provider_options",
    },
    "text_to_image": set(_IMAGE_PARAMS),
    "image_to_image": set(_IMAGE_PARAMS),
    "text_to_video": set(_VIDEO_PARAMS),
    "image_to_video": set(_VIDEO_PARAMS),
    "video_to_video": set(_VIDEO_PARAMS),
    "text_to_audio": {
        "music_mode", "lyrics", "music_style", "music_title", "vocal_gender",
        "speaker",
        "voice_prompt",
        "language",
        "emotion",
        "output_format",
        "sample_rate",
        "bit_rate",
        "speed",
        "volume",
        "pitch",
        "enable_subtitle",
        "stream",
        "provider_options",
    },
}

GENERATION_MIME_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".pcm": "application/octet-stream",
    ".opus": "audio/opus",
    ".aac": "audio/aac",
    ".flac": "audio/flac",
}

GENERATION_FILE_TYPE_EXTENSIONS = {
    "image": {
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".gif",
    },
    "video": {
        ".mp4",
        ".webm",
        ".mov",
    },
    "audio": {
        ".mp3",
        ".wav",
        ".ogg",
        ".m4a",
        ".pcm",
        ".opus",
        ".aac",
        ".flac",
    },
}
