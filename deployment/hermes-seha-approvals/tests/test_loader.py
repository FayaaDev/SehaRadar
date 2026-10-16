"""Clean interpreter regression: no plugin source directory on sys.path."""
import subprocess
import os
import json
import sys
import tempfile
import unittest
from pathlib import Path


class LoaderTests(unittest.TestCase):
    def test_actual_installed_directory_loader_with_fake_context(self):
        root = Path("/home/fayaalink/.hermes/hermes-agent")
        facts = Path("/home/fayaalink/.hermes/installs/612c9c97c5fde1ee/facts.json")
        if not (root / "hermes_cli/plugins_loader.py").is_file() or not facts.is_file():
            self.skipTest("installed Hermes source unavailable")
        runtime = Path(json.loads(facts.read_text())["packages"]["venv"]["environment"]) / "bin/python"
        plugin = Path(__file__).resolve().parents[1]
        code = '''
import sys
sys.dont_write_bytecode = True
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])  # Installed Hermes only; never the plugin source.
def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo"):
        raise AssertionError("network forbidden")
sys.addaudithook(offline)
from hermes_cli.plugins_loader import PluginLoaderMixin
import hermes_constants
home = Path(sys.argv[3])
hermes_constants.get_hermes_home = lambda: home
plugin = Path(sys.argv[2])
assert str(plugin) not in sys.path
module = PluginLoaderMixin()._load_directory_module(
    SimpleNamespace(path=str(plugin)), module_name="hermes_plugins.seha_approvals_fix_test")
registrations = []
module.register(SimpleNamespace(profile_name="seha-bot",
    register_platform_handler=lambda *args: registrations.append(args)))
assert len(registrations) == 1
assert registrations[0][0] == "telegram"
assert str(plugin) not in sys.path
assert not list(home.iterdir())
'''
        with tempfile.TemporaryDirectory() as home:
            env = {**os.environ, "HOME": home, "HERMES_HOME": home, "PYTHONDONTWRITEBYTECODE": "1"}
            result = subprocess.run([str(runtime), "-I", "-c", code, str(root), str(plugin), home],
                                    env=env, capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)

    def test_isolated_package_loader(self):
        plugin = Path(__file__).resolve().parents[1]
        code = '''
import importlib.util, sys, tempfile
from pathlib import Path
from types import ModuleType, SimpleNamespace
source = Path(sys.argv[1])
assert str(source) not in sys.path
spec = importlib.util.spec_from_file_location(
    "hermes_plugins.seha_approvals", source / "__init__.py",
    submodule_search_locations=[str(source)])
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
with tempfile.TemporaryDirectory() as tmp:
    constants = ModuleType("hermes_constants")
    constants.get_hermes_home = lambda: Path(tmp)
    sys.modules["hermes_constants"] = constants
    registrations = []
    module.register(SimpleNamespace(profile_name="seha-bot",
        register_platform_handler=lambda *args: registrations.append(args)))
    assert len(registrations) == 1
assert str(source) not in sys.path
'''
        result = subprocess.run([sys.executable, "-I", "-c", code, str(plugin)],
                                capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)
