"""Portable demos: authoring, environment selection, and native Python startup."""
import contextlib
import inspect
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from McUtils.Docs import Demo
from McUtils.Jupyter import NotebookReader

implementation = inspect.getmodule(Demo)


class DemoTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="demo tests ")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def build(self, **kwargs):
        return Demo("Demo", python="3.11", **kwargs).write(self.root / "demo with spaces")

    def test_notebook_and_declared_runtime_requirements(self):
        root = self.build(cells=[("markdown", "# Example"), ("code", "answer = 42\nanswer")])
        document = json.loads((root / "demo.ipynb").read_text())
        self.assertEqual(document["nbformat"], 4)
        self.assertEqual(document["cells"][1]["outputs"], [])
        self.assertEqual(document["cells"][1]["execution_count"], None)
        self.assertEqual(NotebookReader(document).cell_list()[1].text, "answer = 42\nanswer")
        data = json.loads((root / "environment.yml").read_text())
        constraint, conda, requirements = implementation._environment_parts(data)
        self.assertEqual(constraint, "=3.11")
        self.assertEqual(conda, [])
        self.assertTrue({"jupyterlab", "ipykernel", "PyYAML", "packaging", "mccoygroup-mcutils", "mccoygroup-psience"} <= set(requirements))
        self.assertEqual(json.loads((root / "demo.json").read_text())["launcher"],
                         ["{python}", "-m", "jupyterlab", "{target}"])
        self.assertTrue(os.access(root / "launch.sh", os.X_OK))
        self.assertTrue((root / "launch.cmd").is_file())
        self.assertTrue((root / "launch.ps1").is_file())
        if os.name == "posix":
            subprocess.run(["sh", "-n", str(root / "launch.sh")], check=True)

    def test_yaml_file_pinned_dependencies_and_input_preserved(self):
        environment = self.root / "environment.yml"
        environment.write_text("dependencies:\n  - python=3.11\n  - pip:\n    - jupyterlab==4.4.0\n    - matplotlib>=3.8\n")
        root = self.build(cells=[], environment=environment)
        _, _, requirements = implementation._environment_parts(json.loads((root / "environment.yml").read_text()))
        self.assertIn("jupyterlab==4.4.0", requirements)
        self.assertNotIn("jupyterlab", requirements)
        self.assertIn("matplotlib>=3.8", requirements)
        self.assertIn("jupyterlab==4.4.0", environment.read_text())

    def test_script_and_repl_use_native_interactive_startup(self):
        script = self.root / "source.py"
        script.write_text("answer = 42\n")
        root = self.build(script=script)
        self.assertEqual(json.loads((root / "demo.json").read_text())["launcher"], ["{python}", "-i", "{target}"])
        self.assertEqual((root / "demo.py").read_text(), script.read_text())
        repl = Demo("REPL").write(self.root / "repl", platforms=("posix",))
        self.assertEqual(json.loads((repl / "demo.json").read_text())["launcher"], ["{python}", "-i"])
        self.assertFalse((repl / "demo.ipynb").exists())

    def test_predefined_notebook_custom_launcher_and_no_authoring_installs(self):
        notebook = self.root / "source.ipynb"
        text = '{"nbformat":4,"nbformat_minor":4,"metadata":{},"cells":[]}'
        notebook.write_text(text)
        with mock.patch.object(implementation, "_run", side_effect=AssertionError("authoring must not install")):
            root = self.build(notebook=notebook, launcher=["{python}", "-m", "notebook", "{target}"])
        self.assertEqual((root / "demo.ipynb").read_text(), text)
        self.assertEqual(json.loads((root / "demo.json").read_text())["launcher"][2], "notebook")

    def test_predefined_notebook_kernel_is_registered_in_selected_environment(self):
        notebook = self.root / "source.ipynb"
        notebook.write_text(json.dumps({"nbformat": 4, "cells": [], "metadata": {
            "kernelspec": {"name": "old-environment", "language": "python", "display_name": "Old"}}}))
        root = self.build(notebook=notebook)
        with self.managers({"uv"}) as (commands, _):
            self.prepare(root)
        kernel = next(command for command in commands if "ipykernel" in command)
        self.assertEqual(kernel[kernel.index("--name") + 1], "old-environment")
        self.assertIn(str(root), kernel[kernel.index("--prefix") + 1])

    def test_windows_venv_and_conda_interpreter_locations(self):
        prefix = self.root / "windows env"
        prefix.mkdir()
        with mock.patch.object(implementation.os, "name", "nt"):
            self.assertEqual(implementation._env_python(prefix), prefix / "Scripts/python.exe")
        (prefix / "python.exe").touch()
        with mock.patch.object(implementation.os, "name", "nt"):
            self.assertEqual(implementation._env_python(prefix), prefix / "python.exe")

    def test_no_partial_overwrite_and_no_mutation_of_environment(self):
        environment = {"dependencies": [{"pip": ["matplotlib"]}]}
        before = json.dumps(environment)
        root = self.build(environment=environment)
        self.assertEqual(json.dumps(environment), before)
        (root / "demo.json").write_text("human edit")
        with self.assertRaises(FileExistsError):
            Demo("Replacement", cells=[]).write(root)
        self.assertEqual((root / "demo.json").read_text(), "human edit")
        self.assertFalse((root / "demo.ipynb").exists())

    def test_custom_launcher_templates_are_loaded_for_each_output(self):
        scripts = {}
        for name in ("launch.sh", "launch.ps1", "launch.cmd"):
            template = self.root / ("custom " + name)
            template.write_text("custom " + name + " @PYTHON@ $preserved {literal}\n")
            scripts[name] = template
        root = self.build(launcher_scripts=scripts)
        for name in scripts:
            self.assertEqual((root / name).read_text(),
                             "custom " + name + " 3.11 $preserved {literal}\n")
        self.assertTrue(os.access(root / "launch.sh", os.X_OK))

    def test_partial_template_override_retains_defaults_for_other_outputs(self):
        custom = self.root / "custom.sh"
        custom.write_text("#!/bin/sh\n# custom @PYTHON@\n")
        root = self.build(launcher_scripts={"launch.sh": custom})
        self.assertIn("# custom 3.11", (root / "launch.sh").read_text())
        resource = Path(implementation.__file__).with_name("resources") / "DemoLaunch.ps1"
        self.assertEqual((root / "launch.ps1").read_text(),
                         resource.read_text().replace("@PYTHON@", "3.11"))
        self.assertIn("launch.ps1", (root / "launch.cmd").read_text())

    def test_only_selected_platform_templates_are_required(self):
        custom = self.root / "custom.sh"
        custom.write_text("#!/bin/sh\n")
        missing = self.root / "missing.ps1"
        demo = Demo("Unix", launcher_scripts={"launch.sh": custom, "launch.ps1": missing})
        root = demo.write(self.root / "unix only", platforms=("posix",))
        self.assertTrue((root / "launch.sh").is_file())
        self.assertFalse((root / "launch.ps1").exists())
        with self.assertRaises(FileNotFoundError):
            demo.write(self.root / "missing template")
        self.assertFalse((self.root / "missing template").exists())

    def test_companion_files_and_directories_are_copied_with_binary_contents(self):
        helpers = self.root / "source helpers"
        (helpers / "nested/empty").mkdir(parents=True)
        (helpers / "helper.py").write_text("answer = 42\n")
        (helpers / "nested/data.bin").write_bytes(b"\x00\xff\r\n")
        extra = self.root / "extra.bin"
        extra.write_bytes(b"\x80\x00")
        root = self.build(files={"helpers": helpers, "data/extra.bin": extra})
        self.assertEqual((root / "helpers/helper.py").read_text(), "answer = 42\n")
        self.assertEqual((root / "helpers/nested/data.bin").read_bytes(), b"\x00\xff\r\n")
        self.assertTrue((root / "helpers/nested/empty").is_dir())
        self.assertEqual((root / "data/extra.bin").read_bytes(), extra.read_bytes())

    def test_companion_conflicts_are_found_before_generated_files_are_written(self):
        extra = self.root / "extra.bin"
        extra.write_bytes(b"replacement")
        root = self.root / "existing demo"
        (root / "data").mkdir(parents=True)
        (root / "data/extra.bin").write_bytes(b"human edit")
        demo = Demo("Companions", files={"data/extra.bin": extra})
        with self.assertRaises(FileExistsError):
            demo.write(root)
        self.assertFalse((root / "demo.json").exists())
        self.assertEqual((root / "data/extra.bin").read_bytes(), b"human edit")
        demo.write(root, overwrite=True)
        self.assertEqual((root / "data/extra.bin").read_bytes(), b"replacement")

    def test_companion_destinations_stay_inside_demo_and_do_not_overlap(self):
        source = self.root / "source.bin"
        source.touch()
        for name in ("../escape", "/absolute", "C:\\outside", "demo.json", "DEMO.PY", ".demo/cache"):
            with self.subTest(destination=name), self.assertRaises(ValueError):
                Demo("Invalid", files={name: source}).write(self.root / "invalid")
        with self.assertRaises(ValueError):
            Demo("Overlap", files={"data": source, "data/nested": source}).write(self.root / "invalid")
        with self.assertRaises(ValueError):
            Demo("Recursive", files={"copy": self.root}).write(self.root / "invalid")
        with self.assertRaises(FileNotFoundError):
            Demo("Missing", files={"data": self.root / "missing"}).write(self.root / "invalid")
        self.assertFalse((self.root / "invalid").exists())

    @unittest.skipUnless(os.name == "posix", "symlink fixture")
    def test_companion_overwrite_does_not_follow_output_symlinks(self):
        source = self.root / "source"
        source.mkdir()
        (source / "data.bin").write_bytes(b"new")
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "data.bin").write_bytes(b"original")
        root = self.root / "demo"
        root.mkdir()
        (root / "assets").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            Demo("Links", files={"assets": source}).write(root, overwrite=True)
        self.assertEqual((outside / "data.bin").read_bytes(), b"original")
        self.assertFalse((root / "demo.json").exists())

    def test_invalid_inputs_fail_before_writing(self):
        for kwargs in ({"script": "a", "cells": []}, {"python": "3.9"}, {"launcher": "python -i"},
                       {"launcher_scripts": {"unknown.sh": "somewhere"}}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                Demo("invalid", **kwargs)
        for environment in ({"prefix": "/wrong"}, {"dependencies": [{"pip": "numpy"}]}, {"dependencies": [123]}):
            with self.subTest(environment=environment), self.assertRaises(ValueError):
                self.build(environment=environment)
        self.assertFalse((self.root / "demo with spaces").exists())

    @contextlib.contextmanager
    def managers(self, tools, *, fail=(), modern=True):
        """Exercise real selection/cache logic against synthetic tool processes."""
        commands = []

        def create_python(prefix, conda=False):
            if os.name == "nt" and conda:
                python = prefix / "python.exe"
            else:
                python = implementation._env_python(prefix)
            python.parent.mkdir(parents=True, exist_ok=True)
            python.touch()

        def which(name):
            if name == sys.executable:
                return name
            if name in tools or name in ("python3.11", "python3", "python"):
                return "/fake/" + name
            return None

        def version(python):
            return "3.11.9" if modern or ".demo" in str(python) else "3.9.0"

        def run(argv, **kwargs):
            args = list(map(str, argv))
            commands.append(args)
            provider = Path(args[0]).name
            if provider in fail:
                raise subprocess.CalledProcessError(1, args)
            if "venv" in args:
                prefix = Path(args[-1])
                create_python(prefix)
            elif provider == "pixi" and "init" in args:
                project = Path(args[-1])
                project.mkdir(parents=True, exist_ok=True)
                (project / "pixi.toml").touch()
                create_python(project / ".pixi/envs/default", conda=True)
            elif provider == "conda" and "create" in args:
                prefix = Path(args[args.index("--prefix") + 1])
                create_python(prefix, conda=True)
            return subprocess.CompletedProcess(args, 0)

        with mock.patch.object(implementation.shutil, "which", side_effect=which), \
             mock.patch.object(implementation, "_run", side_effect=run), \
             mock.patch.object(implementation, "_version", side_effect=version), \
             mock.patch.object(implementation, "_install_uv", return_value="/downloaded/uv") as install_uv:
            yield commands, install_uv

    def prepare(self, root, manager="auto", existing=None):
        config = json.loads((root / "demo.json").read_text())
        data = json.loads((root / "environment.yml").read_text())
        return implementation._prepare(root, config, data, manager, existing)

    def test_uv_preferred_and_unchanged_environment_reused(self):
        root = self.build()
        with self.managers({"uv", "pixi", "conda"}) as (commands, install_uv):
            first = self.prepare(root)
            self.assertIn("uv-", str(first[2]))
            self.assertEqual(Path(commands[0][0]).name, "uv")
            count = len(commands)
            self.assertEqual(self.prepare(root), first)
            self.assertEqual(len(commands), count)
            install_uv.assert_not_called()
            data = json.loads((root / "environment.yml").read_text())
            data["dependencies"].append({"pip": ["matplotlib"]})
            (root / "environment.yml").write_text(json.dumps(data))
            self.assertNotEqual(self.prepare(root)[2], first[2])

    def test_bundled_local_package_paths_resolve_for_each_native_manager(self):
        wheel = self.root / "source.whl"
        wheel.write_bytes(b"wheel contents")
        for provider in ("uv", "pixi", "conda"):
            with self.subTest(provider=provider):
                root = Demo("Local", python="3.11", packages=(),
                            files={"packages/helper.whl": wheel},
                            environment={"dependencies": [{"pip": ["./packages/helper.whl"]}]}).write(self.root / provider)
                original = (root / "environment.yml").read_text()
                with self.managers({provider}) as (commands, _):
                    self.prepare(root, manager=provider)
                prepared = root / ".demo/resolved-environment.yml"
                _, _, requirements = implementation._environment_parts(json.loads(prepared.read_text()))
                uri = (root / "packages/helper.whl").resolve().as_uri()
                self.assertIn(uri, requirements)
                self.assertIn(uri, (root / ".demo/requirements.txt").read_text())
                if provider == "pixi":
                    imported = next(c for c in commands if "init" in c)
                    self.assertEqual(imported[imported.index("--import") + 1], str(prepared))
                elif provider == "conda":
                    imported = next(c for c in commands if "create" in c)
                    self.assertEqual(imported[imported.index("--file") + 1], str(prepared))
                self.assertEqual((root / "environment.yml").read_text(), original)

    def test_local_source_changes_invalidate_environment_but_build_metadata_does_not(self):
        package = self.root / "source package"
        package.mkdir()
        (package / "helper.py").write_text("answer = 42\n")
        root = self.build(files={"vendor/helper": package},
                          environment={"dependencies": [{"pip": ["./vendor/helper"]}]})
        with self.managers({"uv"}):
            first = self.prepare(root)[2]
            metadata = root / "vendor/helper/helper.egg-info"
            metadata.mkdir()
            (metadata / "PKG-INFO").write_text("generated metadata")
            self.assertEqual(self.prepare(root)[2], first)
            (root / "vendor/helper/helper.py").write_text("answer = 43\n")
            self.assertNotEqual(self.prepare(root)[2], first)

    def test_local_file_url_direct_reference_and_editable_paths(self):
        package = self.root / "package with spaces"
        package.mkdir()
        (package / "helper.py").touch()
        data = {"dependencies": [{"pip": ["helper @ file:./package%20with%20spaces",
                                          "-e ./package with spaces[extra]", "numpy>=1"]}]}
        before = json.dumps(data)
        prepared, _ = implementation._local_environment(self.root, data)
        requirements = prepared["dependencies"][0]["pip"]
        self.assertIn(package.resolve().as_uri(), requirements[0])
        self.assertEqual(requirements[1], "-e " + package.resolve().as_uri() + "[extra]")
        self.assertEqual(requirements[2], "numpy>=1")
        self.assertEqual(json.dumps(data), before)

    def test_full_git_pins_are_declared_without_unpinned_duplicates(self):
        mcutils = "mccoygroup-mcutils @ git+https://github.com/McCoyGroup/McUtils.git@" + "a" * 40
        psience = "mccoygroup-psience @ git+https://github.com/McCoyGroup/Psience.git@" + "b" * 40
        root = self.build(environment={"dependencies": [{"pip": [mcutils, psience]}]})
        _, _, requirements = implementation._environment_parts(json.loads((root / "environment.yml").read_text()))
        self.assertIn(mcutils, requirements)
        self.assertIn(psience, requirements)
        self.assertNotIn("mccoygroup-mcutils", requirements)
        self.assertNotIn("mccoygroup-psience", requirements)
        pins = implementation._git_pins(root, requirements)
        self.assertEqual([p["commit"] for p in pins], ["a" * 40, "b" * 40])
        self.assertEqual(pins[0]["url"], "https://github.com/McCoyGroup/McUtils.git")

    def test_commit_verification_checks_provenance_even_when_versions_match(self):
        import importlib.metadata as metadata
        pins = implementation._git_pins(self.root, [
            "example @ git+https://example.invalid/repository.git@" + "a" * 40])
        distribution = mock.Mock()
        distribution.version = "0.1.0"
        with mock.patch.object(metadata, "distribution", return_value=distribution):
            distribution.read_text.return_value = json.dumps({"url": pins[0]["url"],
                "vcs_info": {"vcs": "git", "commit_id": "b" * 40}})
            self.assertEqual(implementation._commit_mismatches(pins), ["example"])
            distribution.read_text.return_value = json.dumps({"url": pins[0]["url"],
                "vcs_info": {"vcs": "git", "commit_id": "a" * 40}})
            self.assertEqual(implementation._commit_mismatches(pins), [])
            distribution.read_text.return_value = None
            self.assertEqual(implementation._commit_mismatches(pins), ["example"])

    def test_cached_environment_with_wrong_commit_is_repaired(self):
        requirement = "example @ git+https://example.invalid/repository.git@" + "a" * 40
        root = self.build(packages=(requirement,))
        with self.managers({"uv"}) as (commands, _):
            with mock.patch.object(implementation, "_check_commits", return_value=[]):
                self.prepare(root)
            commands.clear()
            with mock.patch.object(implementation, "_check_commits", side_effect=[["example"], ["example"], []]):
                self.prepare(root)
        self.assertTrue(any("--reinstall" in command and "--no-deps" in command for command in commands))
        self.assertEqual(commands[-1][-2:], ["-r", str(root / ".demo/requirements.txt")])

    def test_conditional_pins_are_checked_after_fresh_environment_installation(self):
        requirement = "example @ git+https://example.invalid/repository.git@" + "a" * 40 + " ; python_version >= '3.11'"
        root = self.build(packages=(requirement,))
        self.assertEqual(len(implementation._git_pins(root, [requirement])), 1)
        with self.managers({"uv"}) as (commands, _):
            def check(*args):
                self.assertTrue(any(command[-2:] == ["-r", str(root / ".demo/requirements.txt")] for command in commands))
                return []
            with mock.patch.object(implementation, "_check_commits", side_effect=check):
                self.prepare(root)

    def test_failed_commit_verification_prevents_environment_completion(self):
        requirement = "example @ git+https://example.invalid/repository.git@" + "a" * 40
        root = self.build(packages=(requirement,))
        with self.managers({"uv"}), mock.patch.object(implementation, "_check_commits", return_value=["example"]):
            with self.assertRaisesRegex(RuntimeError, "commits do not match"):
                self.prepare(root, manager="uv")
        self.assertFalse(list((root / ".demo/envs").rglob(".mcutils-demo-*")))

    def test_failed_uv_falls_back_to_pixi(self):
        root = self.build(cells=[])
        with self.managers({"uv", "pixi", "conda"}, fail={"uv"}) as (commands, install_uv):
            # pip installation is owned by Pixi; a broken uv isn't used again.
            python, wrapper, prefix = self.prepare(root)
            self.assertIn("pixi", str(prefix))
            self.assertEqual(Path(wrapper[0]).name, "pixi")
            self.assertTrue(any("ipykernel" in c for c in commands))
            install_uv.assert_not_called()

    def test_modern_python_venv_before_conda(self):
        root = self.build()
        with self.managers({"conda"}) as (commands, install_uv):
            _, wrapper, prefix = self.prepare(root)
            self.assertIn("venv-", str(prefix))
            self.assertEqual(wrapper, [])
            self.assertEqual(commands[0][1:3], ["-m", "venv"])
            install_uv.assert_not_called()

    def test_broken_uv_does_not_block_native_venv_pip(self):
        root = self.build()
        with self.managers({"uv"}, fail={"uv"}) as (commands, install_uv):
            self.assertIn("venv-", str(self.prepare(root)[2]))
            self.assertTrue(any(command[1:4] == ["-m", "pip", "install"] for command in commands))
            install_uv.assert_not_called()

    def test_conda_when_no_compatible_python(self):
        root = self.build()
        with self.managers({"conda"}, modern=False) as (commands, install_uv):
            _, wrapper, prefix = self.prepare(root)
            self.assertIn("conda-", str(prefix))
            self.assertIn("--no-capture-output", wrapper)
            self.assertTrue(any(c[1:3] == ["env", "create"] for c in commands))
            install_uv.assert_not_called()

    def test_uv_bootstrap_only_after_all_providers_fail(self):
        root = self.build()
        with self.managers(set(), modern=False) as (commands, install_uv):
            self.assertIn("uv-", str(self.prepare(root)[2]))
            install_uv.assert_called_once_with(root)

    def test_conda_dependencies_never_silently_dropped(self):
        root = self.build(environment={"dependencies": ["ffmpeg"]})
        with self.managers({"uv", "pixi"}) as (commands, install_uv):
            self.assertIn("pixi", str(self.prepare(root)[2]))
            self.assertFalse(any("venv" in c for c in commands))
            install_uv.assert_not_called()
        with self.managers({"uv"}), self.assertRaisesRegex(RuntimeError, "conda dependencies"):
            self.prepare(root, manager="uv")

    def test_explicit_manager_failure_does_not_fall_back(self):
        root = self.build()
        with self.managers({"uv", "pixi"}, fail={"uv"}) as (commands, install_uv):
            with self.assertRaises(RuntimeError):
                self.prepare(root, manager="uv")
            self.assertFalse(any(Path(c[0]).name == "pixi" for c in commands))
            install_uv.assert_not_called()

    def test_existing_env_is_reused_and_invalid_path_is_not_created(self):
        root = self.build()
        prefix = self.root / "existing environment"
        python = implementation._env_python(prefix)
        python.parent.mkdir(parents=True)
        python.touch()
        with self.managers({"uv"}) as (commands, _):
            self.assertEqual(self.prepare(root, existing=str(prefix))[2], prefix)
            self.assertFalse(any("venv" in c for c in commands))
            with self.assertRaisesRegex(RuntimeError, "existing environment"):
                self.prepare(root, existing=str(self.root / "missing"))
        self.assertFalse((self.root / "missing").exists())

    def test_native_script_repl_preserves_script_globals(self):
        script = self.root / "example.py"
        script.write_text("answer = 42\n")
        result = subprocess.run([sys.executable, "-i", str(script), "argument with spaces"],
                                input="print(answer + 1)\nimport sys; print(sys.argv[1])\nexit()\n",
                                capture_output=True, text=True, check=True)
        self.assertIn("43", result.stdout)
        self.assertIn("argument with spaces", result.stdout)

    @unittest.skipUnless(os.name == "posix", "Unix launcher fixture")
    def test_no_python_or_manager_bootstraps_local_uv_then_native_repl(self):
        # Hide all installed Pythons/managers. The fake downloader/installer
        # exercise bootstrap control flow without contacting the network.
        version = ".".join(map(str, sys.version_info[:2]))
        root = Demo("Bootstrap", python=version).write(self.root / "bootstrap")
        (root / "environment.yml").write_text(json.dumps({"dependencies": ["python=" + version]}))
        binary = self.root / "only basic shell tools"
        binary.mkdir()
        for command in ("dirname", "mkdir", "sh", "cp", "chmod"):
            (binary / command).symlink_to(shutil.which(command))
        uv = self.root / "fake uv"
        uv.write_text('''#!/bin/sh
case "$1 $2" in
    'python install') exit 0 ;;
    'python find') printf '%s\\n' "$FIXTURE_PYTHON"; exit 0 ;;
esac
if [ "$1" = venv ]; then
    for arg in "$@"; do destination=$arg; done
    exec "$FIXTURE_PYTHON" -m venv "$destination"
fi
exit 77
''')
        installer = self.root / "fake installer"
        installer.write_text('''#!/bin/sh
cp "$FIXTURE_UV" "$UV_UNMANAGED_INSTALL/uv"
chmod +x "$UV_UNMANAGED_INSTALL/uv"
''')
        curl = binary / "curl"
        curl.write_text('''#!/bin/sh
while [ "$#" -gt 0 ]; do
    if [ "$1" = -o ]; then shift; destination=$1; fi
    shift
done
cp "$FIXTURE_INSTALLER" "$destination"
''')
        curl.chmod(0o755)
        env = dict(os.environ, PATH=str(binary), FIXTURE_PYTHON=sys.executable,
                   FIXTURE_UV=str(uv), FIXTURE_INSTALLER=str(installer), DEMO_MANAGER="auto")
        for variable in ("DEMO_ENV", "DEMO_LAUNCHER", "DEMO_PYTHON"):
            env.pop(variable, None)
        result = subprocess.run([str(root / "launch.sh")], env=env,
                                input="print(6*7)\nexit()\n", capture_output=True, text=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("42", result.stdout)
        self.assertTrue((root / ".demo/tools/uv").is_file())

    def test_environment_overrides_and_unparsed_argument_forwarding(self):
        root = self.build(environment={"variables": {"DEMO_VALUE": "present"}})
        prefix = root / "env"
        python = prefix / "bin/python"
        with mock.patch.object(implementation, "__file__", str(root / ".demo.py")), \
             mock.patch.object(implementation, "_prepare", return_value=(python, [], prefix)) as prepare, \
             mock.patch.object(implementation.subprocess, "call", return_value=17) as call, \
             mock.patch.dict(os.environ, {"DEMO_MANAGER": "venv", "DEMO_ENV": "somewhere",
                                          "DEMO_LAUNCHER": '["{python}", "-c", "print(1)"]'}):
            arguments = ["--env", "a b", "--help", "--", "--flag"]
            result = implementation._launch(arguments)
        self.assertEqual(result, 17)
        self.assertEqual(call.call_args.args[0], [str(python), "-c", "print(1)", *arguments])
        self.assertEqual(prepare.call_args.args[3:], ("venv", "somewhere"))
        self.assertEqual(call.call_args.kwargs["env"]["DEMO_VALUE"], "present")


if __name__ == "__main__":
    unittest.main()
