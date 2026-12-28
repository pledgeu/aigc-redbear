from pathlib import Path

from scripts.check_architecture import check


def write(root, name, source):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)


def test_repository_architecture():
    assert check(Path(__file__).resolve().parents[2]) == []


def test_missing_module_is_reported_without_importing_code(tmp_path):
    write(tmp_path, 'applications/hidata_aiend/src/main.py',
          'raise RuntimeError("must not execute")\nfrom applications.missing import value\n')
    assert any('missing local module' in error for error in check(tmp_path))


def test_provider_cannot_import_database_application(tmp_path):
    write(tmp_path, 'applications/hidata_aiend/src/main.py',
          'from applications.hidata_backend.hidata_common_backend.src.model import data\n')
    write(tmp_path, 'applications/hidata_backend/hidata_common_backend/src/model.py', 'data = None\n')
    assert any('forbidden dependency aiend -> backend' in error for error in check(tmp_path))


def test_image_must_include_local_import_dependencies(tmp_path):
    write(tmp_path, 'applications/hidata_backend/hidata_manage_backend/src/main.py',
          'from applications.hidata_backend.hidata_common_backend.src.model import data\n')
    write(tmp_path, 'applications/hidata_backend/hidata_common_backend/src/model.py', 'data = None\n')
    write(tmp_path, 'applications/hidata_backend/hidata_manage_backend/Dockerfile',
          'FROM python:3.12-slim\nCOPY applications/hidata_backend/hidata_manage_backend /app/applications/hidata_backend/hidata_manage_backend\n')
    assert any('Docker image omits' in error for error in check(tmp_path))


def test_cross_frontend_page_import_is_rejected(tmp_path):
    write(tmp_path, 'applications/hidata_frontend/hidata_canvas_frontend/src/editor.ts',
          "const editor = import('../../hidata_common_frontend/src/Editor.vue')\n")
    assert any('another frontend application' in error for error in check(tmp_path))


def test_image_tools_cannot_import_page_state_or_components(tmp_path):
    write(tmp_path, 'applications/hidata_frontend/hidata_common_frontend/src/features/canvas/model/image-tools/editor.ts',
          "import page from '../../../../pages/canvas/canvas'\n")
    assert any('image-tool module imports a page' in error for error in check(tmp_path))


def test_frontend_service_import_cycle_is_reported(tmp_path):
    services = 'applications/hidata_frontend/hidata_common_frontend/src/services'
    write(tmp_path, f'{services}/auth.ts', "import { isViewer } from './projectReview'\n")
    write(tmp_path, f'{services}/projectReview.ts', "import { getCachedUser } from './auth'\n")
    errors = [error for error in check(tmp_path) if 'service import cycle' in error]
    assert len(errors) == 1
    assert 'auth.ts' in errors[0] and 'projectReview.ts' in errors[0]


def test_frontend_service_shared_context_is_not_a_cycle(tmp_path):
    services = 'applications/hidata_frontend/hidata_common_frontend/src/services'
    write(tmp_path, f'{services}/projectReviewContext.ts', 'export const reviewUserId = () => ""\n')
    write(tmp_path, f'{services}/auth.ts', "import { reviewUserId } from './projectReviewContext'\n")
    write(tmp_path, f'{services}/projectReview.ts',
          "import { getCachedUser } from './auth'\nexport { reviewUserId } from './projectReviewContext'\n")
    assert not [error for error in check(tmp_path) if 'service import cycle' in error]


def test_prompt_controllers_cannot_import_pages(tmp_path):
    write(tmp_path, 'applications/hidata_frontend/hidata_common_frontend/src/features/canvas/model/prompt/editor.ts',
          "import page from '../../../../pages/canvas/canvas'\n")
    assert any('prompt module imports a page' in error for error in check(tmp_path))


def test_current_shared_api_cycle_through_shared_lib_is_reported(tmp_path):
    src = 'applications/hidata_frontend/hidata_canvas_frontend/src/shared'
    write(tmp_path, f'{src}/api/auth.ts', "import { context } from '../lib/context'\n")
    write(tmp_path, f'{src}/lib/context.ts', "import {\n getUser\n} from '../api/auth'\n")
    assert any('service import cycle' in error for error in check(tmp_path))


def test_type_only_imports_do_not_create_runtime_cycles(tmp_path):
    src = 'applications/hidata_frontend/hidata_common_frontend/src/shared/api'
    write(tmp_path, f'{src}/auth.ts', "import { read } from './context'\n")
    write(tmp_path, f'{src}/context.ts', "import type {\n User\n} from './auth'\ntype U = import('./auth').User\n")
    assert check(tmp_path) == []


def test_optional_production_layout_import_is_allowed_but_required_import_is_not(tmp_path):
    path = 'applications/hidata_backend/hidata_common_backend/src/model.py'
    write(tmp_path, path, 'try:\n from applications.optional_layout import DOMAIN_LAYOUT\nexcept ModuleNotFoundError:\n DOMAIN_LAYOUT = False\n')
    assert check(tmp_path) == []
    write(tmp_path, path, 'from applications.optional_layout import DOMAIN_LAYOUT\n')
    assert any('missing local module' in error for error in check(tmp_path))


def test_shared_logging_cannot_import_business_backend(tmp_path):
    write(tmp_path, 'applications/shared/observability/logging_config.py',
          'from applications.hidata_backend.hidata_common_backend.src.service import business\n')
    write(tmp_path, 'applications/hidata_backend/hidata_common_backend/src/service.py', '')
    assert any('forbidden dependency shared -> backend' in error for error in check(tmp_path))


def test_alias_import_and_dynamic_then_form_runtime_cycle(tmp_path):
    src = 'applications/hidata_frontend/hidata_canvas_frontend/src/shared'
    write(tmp_path, f'{src}/api/auth.ts', "import('@/shared/lib/context').then(useContext)\n")
    write(tmp_path, f'{src}/lib/context.ts', "import { getUser } from '@/shared/api/auth'\n")
    assert any('service import cycle' in error for error in check(tmp_path))


def test_domain_services_cannot_import_controllers_even_lazily(tmp_path):
    app = 'applications/hidata_backend/hidata_canvas_backend/src'
    write(tmp_path, f'{app}/controller/canvas_controller.py', '')
    write(tmp_path, f'{app}/services/planning.py',
          'def run():\n    from ..controller.canvas_controller import _aiend\n')
    write(tmp_path, f'{app}/services/analysis.py', 'from .. import controller as routes\n')
    errors = check(tmp_path)
    assert len(errors) == 2
    assert all('service imports a controller' in error for error in errors)


def test_cross_domain_imports_include_packages_relative_names_and_aliases(tmp_path):
    backend = 'applications/hidata_backend'
    write(tmp_path, f'{backend}/hidata_common_backend/src/model/account.py', '')
    write(tmp_path, f'{backend}/hidata_canvas_backend/src/main.py',
          'from applications.hidata_backend import hidata_common_backend as common\n')
    write(tmp_path, f'{backend}/hidata_manage_backend/src/client.py',
          'from ...hidata_canvas_backend.src import main as canvas\n')
    write(tmp_path, f'{backend}/shared/providers/vendor.py',
          'from ...hidata_common_backend.src.model import account\n')
    errors = check(tmp_path)
    for edge in ('canvas -> backend', 'admin -> canvas', 'backend_shared -> backend'):
        assert any(f'forbidden dependency {edge}' in error for error in errors), errors


def test_only_the_story_pricing_bridge_can_import_canvas_planner(tmp_path):
    backend = 'applications/hidata_backend'
    write(tmp_path, f'{backend}/hidata_canvas_backend/src/service/story_planner.py', '')
    source = 'from applications.hidata_backend.hidata_canvas_backend.src.service import story_planner\n'
    write(tmp_path, f'{backend}/hidata_common_backend/src/service/story_planner_pricing.py', source)
    assert check(tmp_path) == []
    write(tmp_path, f'{backend}/hidata_common_backend/src/utils/other.py', source)
    assert any('forbidden dependency backend -> canvas' in error for error in check(tmp_path))


def test_new_service_can_use_shared_contracts_but_not_aiend_implementation(tmp_path):
    write(tmp_path, 'applications/hidata_backend/shared/project_review.py', '')
    write(tmp_path, 'applications/hidata_aiend/src/service/video.py', '')
    path = 'applications/hidata_backend/hidata_canvas_backend/src/services/requests.py'
    write(tmp_path, path, 'from ....shared import project_review\n')
    assert check(tmp_path) == []
    write(tmp_path, path, 'import applications.hidata_aiend.src.service.video as video\n')
    assert any('forbidden dependency canvas -> aiend' in error for error in check(tmp_path))


def test_optional_import_does_not_hide_a_required_import_of_same_module(tmp_path):
    path = 'applications/hidata_backend/hidata_canvas_backend/src/main.py'
    write(tmp_path, path, 'try:\n    from .absent import a\nexcept ImportError:\n    pass\nfrom .absent import b\n')
    errors = check(tmp_path)
    assert len(errors) == 1 and f'{path}:5: missing local module' in errors[0]


def test_docker_must_copy_the_specific_imported_shared_module(tmp_path):
    app = 'applications/hidata_backend/hidata_canvas_backend'
    write(tmp_path, f'{app}/src/main.py', 'from ...shared import project_review\n')
    write(tmp_path, 'applications/hidata_backend/shared/project_review.py', '')
    write(tmp_path, 'applications/hidata_backend/shared/other.py', '')
    write(tmp_path, f'{app}/Dockerfile',
          f'COPY {app} /app/canvas\nCOPY applications/hidata_backend/shared/other.py /app/other.py\n')
    assert any('canvas Docker image omits applications.hidata_backend.shared.project_review' in error
               for error in check(tmp_path))


def test_missing_namespace_child_is_not_confused_with_an_export(tmp_path):
    app = 'applications/hidata_backend/hidata_canvas_backend/src/services'
    write(tmp_path, f'{app}/planning.py', 'from . import canvas_aiend\n')
    assert any('missing local module' in error and error.endswith('services.canvas_aiend')
               for error in check(tmp_path))
    write(tmp_path, f'{app}/__init__.py', 'canvas_aiend = object()\n')
    assert check(tmp_path) == []


def test_common_ui_reuses_entities_without_importing_pages(tmp_path):
    src = 'applications/hidata_frontend/hidata_common_frontend/src'
    write(tmp_path, f'{src}/features/home.ts', "import { taskNumber } from '@/entities/payment/display'\n")
    write(tmp_path, f'{src}/pages/wallet.ts', "import { taskNumber } from '../entities/payment/display'\n")
    write(tmp_path, f'{src}/entities/payment/display.ts', 'export const taskNumber = () => ""\n')
    assert check(tmp_path) == []
    write(tmp_path, f'{src}/features/home.ts', "import { taskNumber } from '@/pages/wallet'\n")
    write(tmp_path, f'{src}/entities/payment/display.ts', "import('../../pages/wallet')\n")
    assert len([error for error in check(tmp_path) if 'imports a page' in error]) == 2
