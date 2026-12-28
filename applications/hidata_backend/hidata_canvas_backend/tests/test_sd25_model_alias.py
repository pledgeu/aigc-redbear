import pytest
from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_generation_service import CanvasGenerationService

@pytest.mark.parametrize('label', ['SD2.5', 'sd2.5', ' SD 2.5 ', 'jinchuan-seedance-2-5'])
def test_sd25_canvas_label_resolves_to_per_call_provider_model(label):
    expected = 'xiaojuzi-seedance-2-5-c3' if label.strip().lower().replace(' ', '') == 'sd2.5' else 'jinchuan-seedance-2-5'
    assert CanvasGenerationService._normalize_model(label, 'video') == expected
