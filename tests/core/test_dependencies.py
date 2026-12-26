# SPDX-License-Identifier: Apache-2.0
"""Check shared imports in every scope and detect cycles among direct module imports."""

import ast
import unittest
from graphlib import TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path

from guardian_tales import _compat

PACKAGE = Path(__file__).resolve().parents[2] / "guardian_tales"

# Legacy exports are public, but new production imports should use the shared modules.
SHARED_EXPORTS = {
    "guardian_tales.settlement.village": {
        "INT_MAX",
        "MAX_REVISION",
        "MAX_TIME",
        "GOLD",
        "SOUL_POINTS",
        "integer",
    },
    "guardian_tales.modes.guild.raid_static": {
        "MAX_STATIC",
        "atomic_replace",
        "compress",
        "decode",
        "digest",
        "record_bytes",
        "records",
        "selected_static_seed",
        "source_tables",
    },
    "guardian_tales.modes.guild.punchking_static": {"atomic_write", "atomic_replace"},
}


def canonical(name):
    return _compat._TARGETS.get(name, name)


def dependencies(tree, module, package):
    direct = set(tree.body)
    imports = set()
    violations = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and node in direct:
            imports.update(canonical(alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            name = "." * node.level + (node.module or "")
            source = canonical(resolve_name(name, package))
            for alias in node.names:
                if alias.name in SHARED_EXPORTS.get(source, ()):
                    violations.append(
                        f"{module}:{node.lineno} imports {alias.name} through {source}"
                    )
            # Deferred imports are valid even if they would form a cycle at module load.
            if node in direct:
                if source != module:
                    imports.add(source)
                imports.update(canonical(f"{source}.{alias.name}") for alias in node.names)
    return imports, violations


class DependencyTests(unittest.TestCase):
    def test_imports_use_shared_helpers_and_direct_imports_have_no_cycles(self):
        graph = {}
        violations = []
        for file in PACKAGE.rglob("*.py"):
            parts = file.relative_to(PACKAGE.parent).with_suffix("").parts
            package = ".".join(parts[:-1])
            module = package if file.stem == "__init__" else ".".join(parts)
            tree = ast.parse(file.read_bytes(), filename=str(file))
            graph[module], errors = dependencies(tree, module, package)
            violations.extend(errors)

        self.assertFalse(violations, "\n".join(sorted(violations)))
        local = {name: deps & graph.keys() for name, deps in graph.items()}
        TopologicalSorter(local).prepare()

    def test_deferred_imports_check_aliases_without_adding_startup_edges(self):
        tree = ast.parse(
            "from . import sibling\n"
            "def load():\n"
            "    if enabled:\n"
            "        from .raid_static import source_tables as read\n"
            "    from guardian_tales.core.atomic import atomic_write\n"
        )
        package = "guardian_tales.modes.guild"
        imports, errors = dependencies(tree, package + ".sample", package)
        self.assertEqual(imports, {package, package + ".sibling"})
        self.assertEqual(
            errors, [f"{package}.sample:4 imports source_tables through {package}.raid_static"]
        )
