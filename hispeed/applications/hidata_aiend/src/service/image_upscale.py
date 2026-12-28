"""Image integrity and size checks for the Canvas super-resolution path."""
from __future__ import annotations

import base64
from io import BytesIO

from PIL import Image, ImageChops, ImageFilter, ImageOps

from applications.hidata_aiend.src.utils.exception import BusinessException

MAX_PIXELS = 8192 * 8192


def image_dimensions(content: bytes, *, output: bool = False) -> tuple[int, int]:
    try:
        with Image.open(BytesIO(content)) as image:
            if image.width * image.height > MAX_PIXELS or getattr(image, "n_frames", 1) != 1:
                raise ValueError("image exceeds size limit or is animated")
            # Decode the entire image: a valid header does not rule out a
            # truncated/corrupt provider response.
            image.load()
            width, height = image.size
            if image.getexif().get(274) in {5, 6, 7, 8}:
                width, height = height, width
            return width, height
    except Exception as exc:
        raise BusinessException(
            message=("超分服务返回的图片损坏或尺寸超限，请重试" if output
                     else "原图无法解码、超过 8K 像素上限或为动图，请使用静态图片"),
            status_code=502 if output else 400,
        ) from exc


def prepare_upscale(image: str) -> tuple[dict, tuple[int, int]]:
    # The authenticated upload gateway supplies original bytes as a data URL.
    # Do not accept a thumbnail URL or resize the input to fit a model limit.
    try:
        header, encoded = image.split(",", 1)
        if not header.startswith("data:image/") or not header.endswith(";base64"):
            raise ValueError("expected uploaded image data")
        content = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError) as exc:
        raise BusinessException(message="超分需要完整原图，请重新上传图片", status_code=400) from exc
    dimensions = image_dimensions(content)
    pixels = dimensions[0] * dimensions[1]
    if pixels + sum(dimensions) >= 8192 * 8192:
        raise BusinessException(message="原图已达到 8K，当前超分无法继续提升分辨率", status_code=400)
    # Provider tiers are square-equivalent pixel budgets, not long edges:
    # the verified 16:9 4k response is 5461 x 3072 (~4096 squared).
    target = "4k" if pixels + sum(dimensions) < 4096 * 4096 else "8k"
    with Image.open(BytesIO(content)) as source:
        if source.getexif().get(274, 1) != 1:
            with ImageOps.exif_transpose(source) as oriented:
                normalized = BytesIO()
                oriented.save(normalized, format="PNG")
                image = "data:image/png;base64," + base64.b64encode(normalized.getvalue()).decode("ascii")
    return {
        "image": image,
        "target_resolution": target,
        "output_format": "png",
        "enable_base64_output": True,
    }, dimensions


def validate_upscale(
    content: bytes, source: tuple[int, int], *, target_resolution: str = "",
) -> tuple[int, int]:
    width, height = image_dimensions(content, output=True)
    source_width, source_height = source
    if width <= source_width or height <= source_height:
        raise BusinessException(
            message="超分结果未提升原图分辨率，已拒绝该结果，请重试", status_code=502,
        )
    # Allow rounding to whole pixels, but reject cropping/stretching.
    ratio_error = abs(width * source_height - height * source_width)
    if ratio_error > max(source_width, source_height) * 2:
        raise BusinessException(
            message="超分结果改变了原图比例，已拒绝该结果，请重试", status_code=502,
        )
    minimum_pixels = {"4k": 4096 ** 2, "8k": 8192 ** 2}.get(target_resolution, 0)
    if width * height + width + height < minimum_pixels:
        raise BusinessException(
            message="超分结果未达到目标分辨率，已拒绝该结果，请重试", status_code=502,
        )
    return width, height


def _largest_channel(image: Image.Image) -> Image.Image:
    red, green, blue = image.split()
    return ImageChops.lighter(ImageChops.lighter(red, green), blue)


def constrain_upscale_to_source(content: bytes, source_data_url: str) -> tuple[bytes, bool]:
    """Suppress invented marks in smooth source regions without global blur.

    A model can return a decodable large image while hallucinating colored
    marks on white products or grain in sky gradients. Source local contrast
    protects real edges/textures; only new deviations in smooth areas blend
    back toward a resampled source. The AI's textured areas remain untouched.
    """
    source_bytes = base64.b64decode(source_data_url.split(",", 1)[1], validate=True)
    with Image.open(BytesIO(source_bytes)) as source_image, Image.open(BytesIO(content)) as output_image:
        ImageOps.exif_transpose(output_image, in_place=True)
        source = ImageOps.exif_transpose(source_image).convert("RGB")
        output = output_image.convert("RGB")
        reference = source.resize(output.size, Image.Resampling.LANCZOS)
        contrast = _largest_channel(ImageChops.subtract(
            source.filter(ImageFilter.MaxFilter(5)),
            source.filter(ImageFilter.MinFilter(5)),
        ))
        flat = contrast.point([round(255 * max(0, min(1, (12 - value) / 8))) for value in range(256)])
        flat = flat.resize(output.size, Image.Resampling.BILINEAR)
        deviation_lut = [round(255 * max(0, min(1, (value - 4) / 8))) for value in range(256)]
        changed = False
        # Bound temporary RGB/mask buffers. A four-pixel halo makes filtering
        # independent of tile boundaries and prevents visible seams.
        for y in range(0, output.height, 512):
            for x in range(0, output.width, 512):
                right, bottom = min(x + 512, output.width), min(y + 512, output.height)
                box = (max(0, x - 4), max(0, y - 4), min(right + 4, output.width), min(bottom + 4, output.height))
                original = output_image.crop(box).convert("RGB")
                baseline = reference.crop(box)
                deviation = _largest_channel(ImageChops.difference(original, baseline)).point(deviation_lut)
                feathered = deviation.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(1))
                deviation = ImageChops.lighter(deviation, feathered)
                mask = ImageChops.multiply(deviation, flat.crop(box))
                if not mask.getbbox():
                    continue
                restored = Image.composite(baseline, original, mask)
                inner = (x - box[0], y - box[1], right - box[0], bottom - box[1])
                output.paste(restored.crop(inner), (x, y))
                changed = True
        if not changed:
            return content, False
        if "A" in output_image.getbands():
            output.putalpha(output_image.getchannel("A"))
        stream = BytesIO()
        output.save(stream, format="PNG")
        return stream.getvalue(), True
