"""Isolated module loader preventing top-level name collisions across services.

Multiple microservices in `services/*/` expose flat modules with identical names
(such as `main.py`, `config.py`, `database.py`, `auth.py`, `schemas.py`). When
pytest or unittest loads tests for more than one service in the same Python
process, bare `sys.path.insert()` + `import main` causes cross-service module
collisions in `sys.modules`.

This helper loads each service's modules under unique `sys.modules` keys
(`_svc_<service>_<module>`) while temporarily binding local module names only
for the duration of that service's import resolution.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[1]

SERVICE_MODULE_ORDERS: dict[str, tuple[str, ...]] = {
    "bhxh_query_api": ("config", "auth", "database", "queries", "schemas", "main"),
    "camera_query_api": (
        "v2_config",
        "v2_auth",
        "v2_queries",
        "v2_database",
        "v2_schemas",
        "v2_routes",
        "main",
    ),
    "camera_publisher": ("main",),
    "node_gateway": ("config", "auth", "schemas", "upstream", "main"),
    "batch_api": ("config", "auth", "schemas", "storage", "main"),
}


def ensure_service_package_root(service_name: str) -> Path:
    """Add a package-structured service directory (e.g. batch_uploader, out_consumer) to sys.path."""
    pkg_root = REPO_ROOT / "services" / service_name
    if not pkg_root.is_dir():
        raise FileNotFoundError(f"Service directory not found: {pkg_root}")
    pkg_root_str = str(pkg_root)
    if pkg_root_str not in sys.path:
        sys.path.insert(0, pkg_root_str)
    return pkg_root


def load_service_modules(
    service_name: str,
    module_names: tuple[str, ...] | None = None,
    *,
    service_dir: Path | None = None,
) -> dict[str, ModuleType]:
    """Load and cache a service's local modules without polluting bare `sys.modules` names."""
    ordered = module_names or SERVICE_MODULE_ORDERS.get(service_name)
    if not ordered:
        raise ValueError(f"Unknown service_name={service_name!r} and no module_names provided")

    base_dir = service_dir if service_dir is not None else (REPO_ROOT / "services" / service_name)
    if not base_dir.is_dir():
        raise FileNotFoundError(f"Service directory not found: {base_dir}")

    unique_keys = {name: f"_svc_{service_name}_{name}" for name in ordered}
    if all(key in sys.modules for key in unique_keys.values()):
        return {name: sys.modules[key] for name, key in unique_keys.items()}

    local_py_names = {p.stem for p in base_dir.glob("*.py")}
    saved_modules: dict[str, ModuleType | None] = {
        name: sys.modules.get(name) for name in local_py_names
    }
    base_dir_str = str(base_dir)
    path_inserted = False

    try:
        for name in local_py_names:
            sys.modules.pop(name, None)

        sys.path.insert(0, base_dir_str)
        path_inserted = True

        loaded: dict[str, ModuleType] = {}
        for name in ordered:
            unique_key = unique_keys[name]
            existing = sys.modules.get(unique_key)
            if existing is not None:
                sys.modules[name] = existing
                loaded[name] = existing
                continue

            mod_path = base_dir / f"{name}.py"
            spec = importlib.util.spec_from_file_location(unique_key, mod_path)
            if spec is None or spec.loader is None:
                raise ImportError(f"Unable to build module spec for {mod_path}")
            module = importlib.util.module_from_spec(spec)
            sys.modules[unique_key] = module
            sys.modules[name] = module
            try:
                spec.loader.exec_module(module)
            except Exception:
                sys.modules.pop(unique_key, None)
                raise
            loaded[name] = module

        return loaded
    finally:
        if path_inserted:
            try:
                sys.path.remove(base_dir_str)
            except ValueError:
                pass
        for name, prev in saved_modules.items():
            if prev is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = prev
