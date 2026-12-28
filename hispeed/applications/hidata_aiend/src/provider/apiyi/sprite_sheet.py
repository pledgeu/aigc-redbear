"""Encode an Image2.6 motion sheet as a looping GIF, in reading order."""
import io

from PIL import Image

GRID = 4
FRAME_MS = 120


def animation_prompt(description: str) -> str:
    return (
        f"Create a single {GRID} by {GRID} animation sprite sheet for this brief:\n"
        f"{description}\n"
        f"Use exactly {GRID} equal columns and {GRID} equal rows, edge to edge, with no "
        "gutters, borders, frame numbers or captions. Each cell is one successive pose "
        "of the same subject. Keep subject identity, camera, scale and opaque background "
        "consistent, honoring any reference images. Make the motion clearly visible, "
        "read left to right then top to bottom, and loop smoothly back to the first pose."
    )


def encode_sticker(content: bytes) -> tuple[bytes, bytes]:
    """Return the looping GIF and a full-color PNG of its opening pose."""
    with Image.open(io.BytesIO(content), formats=["PNG"]) as sheet:
        width, height = sheet.size
        if (min(width, height) < GRID or width * height > 16_777_216
                or getattr(sheet, "n_frames", 1) != 1):
            raise ValueError("Invalid animation sheet dimensions")
        # Use proportional boundaries so odd dimensions do not accumulate drift.
        frame_size = (width // GRID, height // GRID)
        if "A" in sheet.getbands() or "transparency" in sheet.info:
            rgba = sheet.convert("RGBA")
            background = Image.new("RGB", sheet.size, "white")
            background.paste(rgba, mask=rgba.getchannel("A"))
        else:
            background = sheet.convert("RGB")
        cover = io.BytesIO()
        background.crop((0, 0, *frame_size)).save(cover, format="PNG")
        # Sample every pose on the sheet for one palette, avoiding color shifts between frames.
        sample = background.reduce(max(1, (max(width, height) + 511) // 512))
        palette = sample.quantize(colors=256)
        frames = []
        for row in range(GRID):
            for col in range(GRID):
                box = (col * width // GRID, row * height // GRID,
                       (col + 1) * width // GRID, (row + 1) * height // GRID)
                frame = background.crop(box).resize(frame_size, Image.Resampling.LANCZOS)
                frames.append(frame.quantize(palette=palette, dither=Image.Dither.NONE))

    output = io.BytesIO()
    frames[0].save(output, format="GIF", save_all=True, append_images=frames[1:],
                   duration=FRAME_MS, loop=0)
    with Image.open(output) as animation:
        if not animation.is_animated:
            raise ValueError("Image2.6 returned identical animation frames")
    return output.getvalue(), cover.getvalue()
