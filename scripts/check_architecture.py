#!/usr/bin/env python3
"""Check source ownership and Docker import closure without importing application code."""
from __future__ import annotations

import argparse
import ast
from importlib.util import resolve_name
import json
from pathlib import Path
import re
import shlex

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED = {'node_modules', 'dist', '__pycache__', 'tests', 'test'}
OWNERS = {
    'aiend': 'applications/hidata_aiend',
    'backend': 'applications/hidata_backend/hidata_common_backend',
    'admin': 'applications/hidata_backend/hidata_manage_backend',
    'canvas': 'applications/hidata_backend/hidata_canvas_backend',
    'backend_shared': 'applications/hidata_backend/shared',
    'shared': 'applications/shared',
}
ALLOWED_DEPENDENCIES = {
    'aiend': {'aiend', 'backend_shared', 'shared'},
    'backend': {'backend', 'backend_shared', 'shared'},
    'admin': {'admin', 'backend', 'backend_shared', 'shared'},
    'canvas': {'canvas', 'backend_shared', 'shared'},
    'backend_shared': {'backend_shared', 'shared'},
    'shared': {'shared'},
}
# These integrations deliberately cross a boundary. Allow each exact pair,
# never a whole domain just because its router or model is needed in one place.
BRIDGE_IMPORTS = {
    'applications.hidata_backend.hidata_common_backend.src.service.showcase_domain_adapters': {
        'applications.hidata_backend.hidata_canvas_backend.src.model.canvas_model',
        'applications.hidata_backend.hidata_canvas_backend.src.schema.canvas_schema',
    },
    'applications.hidata_backend.hidata_common_backend.src.service.story_planner_pricing': {
        'applications.hidata_backend.hidata_canvas_backend.src.service.story_planner',
    },
}
COMMON_FRONTEND = 'applications/hidata_frontend/hidata_common_frontend'
FRONTENDS = (
    COMMON_FRONTEND,
    'applications/hidata_frontend/hidata_canvas_frontend',
    'applications/hidata_frontend/hidata_manage_frontend',
)


def python_modules(root: Path) -> dict[str, Path]:
    modules = {}
    for base in ('applications', 'packages', 'scripts'):
        for path in (root / base).rglob('*.py'):
            if set(path.relative_to(root).parts) & EXCLUDED:
                continue
            relative = path.relative_to(root).with_suffix('')
            parts = relative.parts[:-1] if relative.name == '__init__' else relative.parts
            modules['.'.join(parts)] = path
    return modules


def optional_imports(tree: ast.Module) -> set[ast.stmt]:
    """Only exempt the specific imports guarded by an ImportError fallback."""
    result = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try):
            continue
        catches = [item for handler in node.handlers if handler.type is not None
                   for item in ast.walk(handler.type)]
        if any(isinstance(item, ast.Name) and item.id in {'ImportError', 'ModuleNotFoundError'} for item in catches):
            result.update(stmt for stmt in node.body if isinstance(stmt, (ast.Import, ast.ImportFrom)))
    return result


def local_imports(
    path: Path, package: str, known: set[str], namespaces: set[str],
) -> list[tuple[str, int, bool]]:
    """Resolve static imports, including relative and function-local ones, without executing them."""
    tree = ast.parse(path.read_text(encoding='utf-8-sig'), filename=str(path))
    optional = optional_imports(tree)
    imports = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            base = resolve_name('.' * node.level + (node.module or ''), package)
            # 'from pkg import x' references pkg.x if it is a submodule,
            # otherwise x may just be a symbol exported by pkg.
            names = set()
            for item in node.names:
                child = f'{base}.{item.name}'
                # Namespace packages have no __init__.py to export symbols.
                submodule = base in namespaces and item.name != '*' and not item.name.startswith('__')
                names.add(child if submodule or child in known else base)
        elif isinstance(node, ast.Import):
            names = {item.name for item in node.names}
        else:
            continue
        imports.extend((name, node.lineno, node in optional)
                       for name in names if name.startswith('applications.'))
    return imports


def owner(path: str) -> str | None:
    return next((name for name, prefix in OWNERS.items() if path == prefix or path.startswith(prefix + '/')), None)


def copied_sources(dockerfile: Path, root: Path) -> list[Path]:
    """Local COPY inputs; build-stage inputs are not repository paths."""
    result = []
    for line in dockerfile.read_text().replace('\\\n', ' ').splitlines():
        if not line.lstrip().upper().startswith('COPY '):
            continue
        fields = shlex.split(line, comments=True)
        if not fields or fields[0].upper() != 'COPY' or any(f.startswith('--from') for f in fields):
            continue
        fields = [f for f in fields[1:] if not f.startswith('--')]
        for source in fields[:-1]:
            result.extend(root.glob(source))
    return result


def resolve_frontend_module(path: Path, specifier: str, src_root: Path | None = None) -> Path | None:
    """Resolve a Vite-style relative import (extension and index optional)."""
    specifier = specifier.split('?')[0]
    base = ((src_root / specifier[2:]) if specifier.startswith('@/') and src_root else path.parent / specifier).resolve()
    candidates = [base] if base.suffix in {'.ts', '.vue', '.js'} else []
    candidates += [base.with_name(base.name + ext) for ext in ('.ts', '.vue', '.js')]
    candidates += [base / 'index.ts', base / 'index.js']
    return next((candidate for candidate in candidates if candidate.is_file()), None)


def runtime_frontend_source(path: Path) -> str:
    source = path.read_text(encoding='utf-8-sig')
    source = re.sub(r"\b(?:import|export)\s+type\s+(?:\{[^}]*\}|[\w$]+)\s+from\s*['\"][^'\"]+['\"]", '', source)
    # TS import('module').Type is erased; await import('module') is runtime.
    return re.sub(r"\bimport\s*\(['\"][^'\"]+['\"]\)\s*\.\s*(?!then\b|catch\b|finally\b)\w+", '', source)


def service_cycles(root: Path, import_pattern: re.Pattern[str]) -> list[str]:
    """Frontend service and shared modules are infrastructure (auth, review,
    billing). An import cycle among them makes initialization order fragile, so
    each cycle is reported once, independent of where it is entered."""
    errors = []
    for prefix in FRONTENDS:
        # Both the former production layout and the current shared layer are
        # infrastructure. Follow edges across them without requiring empty dirs.
        service_roots = [root / prefix / 'src' / name for name in ('services', 'shared/api', 'shared/lib')]
        graph: dict[Path, set[Path]] = {}
        paths = (path for services in service_roots for path in services.rglob('*'))
        for path in paths:
            if path.suffix not in {'.ts', '.vue', '.js'}:
                continue
            targets = set()
            for match in import_pattern.finditer(runtime_frontend_source(path)):
                specifier = match.group(1)
                if not specifier.startswith(('.', '@/')):
                    continue
                target = resolve_frontend_module(path, specifier, root / prefix / 'src')
                if target and any(target.is_relative_to(services) for services in service_roots):
                    targets.add(target)
            graph[path.resolve()] = targets
        seen: set[tuple[str, ...]] = set()
        visited: set[Path] = set()

        def visit(node: Path, stack: list[Path]) -> None:
            if node in stack:
                cycle = stack[stack.index(node):]
                names = [p.relative_to(root).as_posix() for p in cycle]
                start = names.index(min(names))
                key = tuple(names[start:] + names[:start])
                if key not in seen:
                    seen.add(key)
                    errors.append(f'{prefix} service import cycle: ' + ' -> '.join((*key, key[0])))
                return
            if node in visited:
                return
            for target in sorted(graph.get(node, ())):
                visit(target, [*stack, node])
            visited.add(node)

        for node in sorted(graph):
            visit(node, [])
    return errors


def check(root: Path) -> list[str]:
    errors = []
    modules = python_modules(root)
    # Include namespace packages, which need no __init__.py.
    known = set(modules)
    for path in modules.values():
        known.update('.'.join(parent.parts) for parent in path.relative_to(root).parents if parent.parts)
    namespaces = known.difference(modules)
    imports = {}
    for source, path in modules.items():
        relative = path.relative_to(root).as_posix()
        source_owner = owner(relative)
        package = '.'.join(path.relative_to(root).parent.parts)
        try:
            imports[path] = local_imports(path, package, known, namespaces)
        except SyntaxError as exc:
            errors.append(f'{relative}:{exc.lineno}: invalid Python syntax')
            continue
        except ImportError as exc:
            errors.append(f'{relative}: invalid relative import: {exc}')
            continue
        for name, line, optional in imports[path]:
            if name not in known and not optional:
                errors.append(f'{relative}:{line}: missing local module {name}')
            target_owner = owner(name.replace('.', '/'))
            if (source_owner and target_owner and target_owner not in ALLOWED_DEPENDENCIES[source_owner]
                    and name not in BRIDGE_IMPORTS.get(source, ())):
                errors.append(f'{relative}:{line}: forbidden dependency {source_owner} -> {target_owner} ({name})')
            if (source_owner and re.search(r'/src/services?/', relative)
                    and re.search(r'\.src\.controllers?(?:\.|$)', name)):
                errors.append(f'{relative}:{line}: service imports a controller: {name}')

    for name, prefix in OWNERS.items():
        dockerfile = root / prefix / 'Dockerfile'
        if not dockerfile.is_file():
            continue
        copied = copied_sources(dockerfile, root)

        def included(path: Path) -> bool:
            return any(path == source or path.is_relative_to(source) for source in copied)

        for path, references in imports.items():
            if not included(path):
                continue
            for module, line, _ in references:
                target = modules.get(module)
                # A from-import may target a namespace package without __init__.py.
                targets = [target] if target else [p for m, p in modules.items() if m.startswith(module + '.')]
                if targets and not any(included(p) for p in targets):
                    errors.append(f'{name} Docker image omits {module}, imported by {path.relative_to(root)}:{line}')

    import_pattern = re.compile(r'(?:\b(?:import|export)(?!\s+type\b)\s+(?:\{[^}]*\}|[\w*][^;\n]*?)\s+from\s*|\bimport\s*\(\s*|\bimport\s*)[\'"]([^\'"]+)[\'"]')
    errors.extend(service_cycles(root, import_pattern))
    for prefix in (*FRONTENDS, 'applications/hidata_frontend/packages/frontend-sdk'):
        for path in (root / prefix / 'src').rglob('*'):
            if path.suffix not in {'.ts', '.vue', '.js'}:
                continue
            for match in import_pattern.finditer(runtime_frontend_source(path)):
                specifier = match.group(1)
                if not specifier.startswith(('.', '@/')):
                    continue
                src = root / prefix / 'src'
                name = specifier.split('?')[0]
                target = (src / name[2:] if name.startswith('@/') else path.parent / name).resolve()
                if (prefix == COMMON_FRONTEND and path.relative_to(src).parts[0] in {'features', 'entities', 'shared'}
                        and target.is_relative_to(src / 'pages')):
                    errors.append(f'{path.relative_to(root)} imports a page from a lower layer: {specifier}')
                # Domain controllers expose ports to pages, never page imports.
                for module, label in (('image-tools', 'image-tool'), ('prompt', 'prompt')):
                    domain = root / prefix / 'src/features/canvas/model' / module
                    if path.is_relative_to(domain) and target.is_relative_to(root / prefix / 'src/pages'):
                        errors.append(f'{path.relative_to(root)} {label} module imports a page: {specifier}')
                other_app = any(target.is_relative_to(root / app) for app in FRONTENDS if app != prefix)
                if other_app:
                    errors.append(f'{path.relative_to(root)} imports another frontend application: {specifier}')
    return sorted(set(errors))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args()
    errors = check(args.root.resolve())
    print(json.dumps({'status': 'FAIL' if errors else 'PASS', 'errors': errors}, ensure_ascii=False, indent=2))
    return int(bool(errors))


if __name__ == '__main__':
    raise SystemExit(main())
