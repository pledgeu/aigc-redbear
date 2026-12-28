"""Protocol eligibility shared by discovery, publication evidence and request parsing."""
from .open_compat_inputs import media_bindings

PREFIX = "/api/compat/wavespeed/v3"
SDK_BASE = "/api/compat/wavespeed"
SDK_PREFIX = SDK_BASE + "/api/v3"
FLAT_FIELDS = {"prompt", "text", "enable_sync_mode", "enable_base64_output", "max_points", "input_files",
               "image", "images", "image_url", "image_urls", "first_frame", "first_frame_image",
               "last_frame", "last_frame_image", "last_image"}
FLAT_FIELDS.update({"audio", "audios", "audio_url", "audio_urls", "reference_audio", "reference_audios",
                    "video", "videos", "video_url", "video_urls", "input_video", "input_videos", "reference_video", "reference_videos"})


def flat_collision(model):
    properties = (model.get("input_schema") or {}).get("properties", model.get("parameters", {}))
    fields = FLAT_FIELDS | {field for binding in media_bindings(model) for field in binding["aliases"]}
    return bool(fields.intersection(properties))


def supports_generation(model):
    rules = model.get('file_inputs') or {}
    return (model['modality'] == 'image' and model['task_type'] == 'text_to_image'
            and not rules.get('min_files') and not rules.get('required_groups')
            and not any(role.get('required') for role in rules.get('roles', [])))


def edit_role(model, mask=False):
    roles = (model.get('file_inputs') or {}).get('roles', [])
    names = {'mask', 'supplier_mask'} if mask else {'reference_image', 'supplier_images', 'supplier_image'}
    return next((role for role in roles if role.get('type') == 'image' and role['role'] in names), None)


def supports_edit(model):
    return model['modality'] == 'image' and edit_role(model) is not None
