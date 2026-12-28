"""Explicit composition for the internal media and runtime endpoints."""
from fastapi import APIRouter

from .open_media_controller import router as media
from .open_runtime_controller import router as runtime

router = APIRouter()
router.include_router(media)
router.include_router(runtime)
