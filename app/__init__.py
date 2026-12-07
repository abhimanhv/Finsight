import os
from pathlib import Path

# Extend this package's __path__ to include the actual backend app package.
# This allows imports like `import app.database` to resolve to `backend/app/database.py`.
_current_dir = Path(__file__).resolve().parent
_backend_app_path = (_current_dir / ".." / "backend" / "app").resolve()
if _backend_app_path.is_dir():
    __path__.append(str(_backend_app_path))
else:
    raise RuntimeError(f"Backend app path not found: {_backend_app_path}")
