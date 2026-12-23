"""Regression checks for initializing a new, empty database.

The cursor models table existence only; a real PostgreSQL smoke test is still
needed to validate SQL syntax, types, constraints and deployment configuration.
"""
import ast
from pathlib import Path
import re
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]


class EmptyDatabaseBootstrapTest(unittest.TestCase):
    def test_schema_creates_tables_before_foreign_keys_and_alterations(self):
        tree = ast.parse((ROOT / "app/database.py").read_text())
        function = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                        and n.name == "create_database")
        connection = MagicMock()
        cursor = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
        tables, missing = set(), []

        def execute(sql, *args):
            create = re.match(r"\s*CREATE TABLE IF NOT EXISTS (\w+)", sql, re.I)
            alter = re.match(r"\s*ALTER TABLE (\w+)", sql, re.I)
            required = re.findall(r"\bREFERENCES\s+(\w+)\s*\(", sql, re.I)
            if alter:
                required.append(alter.group(1))
            for table in required:
                if table not in tables:
                    missing.append(table)
            if create:
                tables.add(create.group(1))

        cursor.execute.side_effect = execute
        ns = {"get_connection": lambda: connection}
        exec(compile(ast.Module(body=[function], type_ignores=[]), "database.py", "exec"), ns)
        ns["create_database"]()
        self.assertEqual(missing, [], "Referenced tables must exist on a clean database")
        self.assertTrue({"clients", "foundations_cohorts", "foundations_reflections"} <= tables)

    def test_base_schema_is_initialized_before_router_imports(self):
        tree = ast.parse((ROOT / "app/main.py").read_text())
        # Execute actual module startup statements through the first FastAPI
        # instantiation, substituting imports to avoid live DB/network access.
        initialized = False

        def create_database():
            nonlocal initialized
            initialized = True

        def import_module(name, globals=None, locals=None, fromlist=(), level=0):
            if name in {"app.coach.clients", "app.client.portal"}:
                self.assertTrue(initialized, f"{name} can create tables during import")
            return SimpleNamespace(**{
                key: create_database if key == "create_database" else lambda: None
                for key in fromlist
            })

        prefix = []
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "app" for t in node.targets
            ):
                break
            prefix.append(node)

        exec(compile(ast.Module(body=prefix, type_ignores=[]), "main.py", "exec"),
             {"__builtins__": {"__import__": import_module}})
        self.assertTrue(initialized)


if __name__ == "__main__":
    unittest.main()
