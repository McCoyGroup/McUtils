"""Explicit test-file imports must bypass directory discovery."""
import os
from pathlib import Path
import subprocess
import sys
import unittest

import json
import textwrap


class SelectedTestImporterTests(unittest.TestCase):
    def run_fixture(self, selector, hook=False, name=None):
        configuration = json.dumps(dict(selector=selector, hook=hook, name=name))
        code = r'''
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
from inspect import getmodule
from Peeves.TestUtils import TestManager

configuration = json.loads(CONFIGURATION)
with tempfile.TemporaryDirectory() as temporary:
    root = Path(temporary)
    package = root / 'selection_fixture'
    package.mkdir()
    (root / 'ChosenTests.py').write_text('raise AssertionError("wrong test file imported")\n')
    (package / '__init__.py').write_text(
        'def load_tests(*args):\n'
        '    raise AssertionError("directory discovery used for selected tests")\n')
    (package / 'Support.py').write_text('answer = 42\n')
    chosen = (
        'import unittest\n'
        'from Peeves.TestUtils import debugTest, validationTest\n'
        'from .Support import answer\n'
        'class ChosenTests(unittest.TestCase):\n'
        '    @debugTest\n'
        '    def test_core(self): self.assertEqual(answer, 42)\n'
        '    @validationTest\n'
        '    def test_validation(self): self.assertEqual(answer, 42)\n')
    if configuration['hook']:
        chosen += 'from Peeves.TestUtils import load_tests\n'
    (package / 'ChosenTests.py').write_text(chosen)
    (package / 'OtherTests.py').write_text(chosen)
    (package / 'BrokenTests.py').write_text('raise RuntimeError("unrelated test imported")\n')
    selections = {
        'stem': 'ChosenTests',
        'filename': 'ChosenTests.py',
        'list': ['ChosenTests.py'],
        'comma': 'ChosenTests.py,OtherTests.py',
        'relative': 'selection_fixture/ChosenTests.py',
        'absolute': str(package / 'ChosenTests.py'),
        'pathlike': package / 'ChosenTests.py',
        'missing': 'MissingTests.py',
        'all': 'All',
    }
    os.chdir(root)
    if configuration['selector'] == 'cli':
        with mock.patch.object(sys, 'argv', ['run_tests.py', '-f', 'ChosenTests.py']):
            selected = TestManager.collect_run_args()['test_files']
    else:
        selected = selections[configuration['selector']]
    with TestManager.with_manager(test_root=str(root), test_dir=str(package),
                                 test_pkg='selection_fixture', test_files=selected,
                                 test_name=configuration['name']) as manager:
        with mock.patch.object(unittest.TestLoader, 'discover') as discover:
            if configuration['selector'] == 'missing':
                try:
                    manager.load_tests()
                except FileNotFoundError:
                    pass
                else:
                    raise AssertionError('a missing test file must fail')
            else:
                manager.load_tests()
            if configuration['selector'] == 'all':
                discover.assert_called_once_with(str(package), top_level_dir=str(root))
            else:
                discover.assert_not_called()
        suites = manager.get_test_types(debug=True, validate=configuration['name'] is None,
                                        timing=False, data_gen=False)
        result = unittest.TestResult()
        for suite in suites.values():
            suite.run(result)
        assert result.wasSuccessful(), (result.errors, result.failures)
    assert getmodule(TestManager).ManagedTestLoader.manager is None
    assert 'selection_fixture.BrokenTests' not in sys.modules
    imported = sorted(name.rsplit('.', 1)[-1] for name in sys.modules
                      if name.startswith('selection_fixture.') and name.endswith('Tests'))
    print(json.dumps(dict(imported=imported, tests=result.testsRun)))
'''
        code = textwrap.dedent(code).replace('CONFIGURATION', repr(configuration))
        root = Path(__file__).resolve().parents[3].parent
        environment = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=str(root))
        child = subprocess.run([sys.executable, '-B', '-c', code], cwd=root,
                               env=environment, capture_output=True, text=True, timeout=60)
        self.assertEqual(child.returncode, 0, child.stdout+child.stderr)
        return json.loads(child.stdout)

    def test_selected_file_formats_bypass_directory_discovery(self):
        for hook in (False, True):
            for selector in ('stem', 'filename', 'list', 'relative', 'absolute', 'pathlike', 'cli'):
                with self.subTest(selector=selector, module_load_tests=hook):
                    self.assertEqual(self.run_fixture(selector, hook=hook),
                                     dict(imported=['ChosenTests'], tests=2))

    def test_only_requested_files_are_loaded(self):
        self.assertEqual(self.run_fixture('comma'),
                         dict(imported=['ChosenTests', 'OtherTests'], tests=4))

    def test_method_selection_is_preserved(self):
        self.assertEqual(self.run_fixture('filename', hook=True, name='core'),
                         dict(imported=['ChosenTests'], tests=1))

    def test_missing_file_does_not_fall_back_to_all_tests(self):
        self.assertEqual(self.run_fixture('missing'), dict(imported=[], tests=0))

    def test_all_retains_directory_discovery(self):
        self.assertEqual(self.run_fixture('all'), dict(imported=[], tests=0))

    def test_filename_pattern_filters_package_imports(self):
        root = Path(__file__).resolve().parents[3].parent
        code = r'''
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
with tempfile.TemporaryDirectory() as temporary:
    package = Path(temporary) / 'pattern_fixture'
    package.mkdir()
    shutil.copyfile(IMPORTER, package / '__init__.py')
    (package / 'ChosenTests.py').write_text(
        'import unittest\nclass ChosenTests(unittest.TestCase):\n'
        '    def test_core(self): self.assertEqual(2 + 2, 4)\n')
    (package / 'BrokenTests.py').write_text('raise AssertionError("unrelated test imported")\n')
    suite = unittest.TestLoader().discover(temporary, pattern='ChosenTests.py')
    result = unittest.TestResult()
    suite.run(result)
    assert result.testsRun == 1, result.testsRun
    assert result.wasSuccessful(), (result.errors, result.failures)
    assert 'pattern_fixture.ChosenTests' in sys.modules
    assert 'pattern_fixture.BrokenTests' not in sys.modules
'''
        code = textwrap.dedent(code).replace('IMPORTER', repr(str(root/'McUtils/ci/tests/__init__.py')))
        environment = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=str(root))
        child = subprocess.run([sys.executable, '-B', '-c', code], cwd=root,
                               env=environment, capture_output=True, text=True, timeout=60)
        self.assertEqual(child.returncode, 0, child.stdout+child.stderr)


if __name__ == "__main__":
    unittest.main()
