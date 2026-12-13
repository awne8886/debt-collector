"""Each core.*, features.*, cogs.* and utils.* module imports on its own, in a fresh interpreter."""

import glob
import os
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGES = ("core", "features", "cogs", "utils")


def _modules():
    # Recursive, so a module split into a package (features/ai/...) is still covered:
    # the package itself and each of its submodules.
    names = []
    for package in PACKAGES:
        pattern = os.path.join(ROOT, package, "**", "*.py")
        for path in sorted(glob.glob(pattern, recursive=True)):
            parts = os.path.relpath(path, ROOT)[: -len(".py")].split(os.sep)
            if parts[-1] == "__init__":
                parts = parts[:-1]
            if len(parts) > 1:
                names.append(".".join(parts))
    return names


def _import_alone(module: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["MONGO_URI"] = "mongodb://127.0.0.1:1/?serverSelectionTimeoutMS=200"
    env["DISCORD_TOKEN"] = "dummy-token"
    return subprocess.run(
        [sys.executable, "-c", f"import {module}"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


class TestIsolatedImports(unittest.TestCase):
    def test_each_module_imports_in_a_fresh_interpreter(self):
        # Catches a dependency that only main.py's import order used to satisfy.
        modules = _modules()
        self.assertTrue(any(m.startswith("core.") for m in modules))
        with ThreadPoolExecutor(max_workers=max(2, os.cpu_count() or 2)) as pool:
            results = dict(zip(modules, pool.map(_import_alone, modules), strict=True))
        for module, result in results.items():
            with self.subTest(module=module):
                self.assertEqual(result.returncode, 0, result.stderr[-3000:])


if __name__ == "__main__":
    unittest.main()
