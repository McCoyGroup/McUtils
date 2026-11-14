"""Numba cache recovery belongs to the test context, with no runtime patch."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest


@unittest.skipUnless(importlib.util.find_spec('numba') is not None, 'requires numba')
class NumbaTestContextTests(unittest.TestCase):
    root = Path(__file__).resolve().parents[3].parent

    def run_child(self, code, directory, *arguments):
        script = Path(directory)/'runner.py'
        script.write_text(textwrap.dedent(code))
        environment = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONNOUSERSITE='1',
                           PYTHONPATH=str(self.root), NUMBA_NUM_THREADS='2',
                           NUMBA_CACHE_DIR=str(Path(directory)/'cache'))
        child = subprocess.run([sys.executable, '-B', str(script), *arguments],
                               cwd=self.root, env=environment, capture_output=True,
                               text=True, timeout=60)
        self.assertEqual(child.returncode, 0, child.stdout+child.stderr)
        return child.stdout

    def check_cache_recovery(self, decorator, scalar=False, existing=False):
        fixture = '''
import numpy as np
from numba import jit, njit, prange
from McUtils.Misc import jit as library_jit
class Kernels:
    @staticmethod
    @DECORATOR
    def kernel(values):
        result = np.empty_like(values)
        for index in prange(len(values)):
            result[index] = values[index] + 1
        return result
'''
        if scalar:
            fixture = fixture[:fixture.index('    def kernel(values):')] + '''    def kernel(values):
        return values + 1
'''
        fixture = fixture.replace('DECORATOR', decorator)
        code = '''
import contextlib
import importlib.util
import json
from pathlib import Path
import sys
import numpy as np
import numba
from numba.core import decorators
from numba.core.dispatcher import Dispatcher
from Peeves.ci.TestContexts import numba_test_context
mode, scalar, existing = sys.argv[1:]
scalar = scalar == 'True'
existing = existing == 'True'
original = numba.jit
original_alias = decorators.jit
def load():
    name = '_old_test_cache_identity' if mode == 'build' else '_current_test_cache_identity'
    path = Path(__file__).with_name('fixture.py')
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module
module = load() if existing and mode == 'recover' else None
context = numba_test_context() if mode == 'recover' else contextlib.nullcontext()
with context:
    if module is None:
        module = load()
    kernel = module.Kernels.kernel
    assert isinstance(kernel, Dispatcher)
    values = 4 if scalar else np.arange(8, dtype=np.int64)
    np.testing.assert_array_equal(kernel(values), values + 1)
    hits = sum(kernel.stats.cache_hits.values())
    misses = sum(kernel.stats.cache_misses.values())
    assert (hits, misses) == ((1, 0) if mode == 'reload' else (0, 1)), (hits, misses)
    if mode == 'recover':
        assert 'load_overload' in vars(kernel._cache)
assert numba.jit is original
assert decorators.jit is original_alias
assert 'load_overload' not in vars(kernel._cache)
print(json.dumps(dict(mode=mode, cache_hits=hits, cache_misses=misses)))
'''
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory)/'fixture.py').write_text(fixture)
            for mode in ('build', 'recover', 'reload'):
                result = json.loads(self.run_child(code, directory, mode, str(scalar), str(existing)))
                self.assertEqual(result['mode'], mode)

    def test_parallel_staticmethod_recovers_cache_and_runtime_reuses_it(self):
        self.check_cache_recovery('jit(nopython=True, parallel=True, cache=True)')

    def test_mcutils_jit_uses_the_test_context(self):
        self.check_cache_recovery('library_jit(nopython=True, parallel=True, cache=True)')

    def test_preimported_dispatcher_recovers_only_inside_test_context(self):
        self.check_cache_recovery('jit(nopython=True, parallel=True, cache=True)', existing=True)

    def test_njit_delegates_to_the_decorated_jit(self):
        self.check_cache_recovery('njit(parallel=True, cache=True)')

    def test_explicit_signature_recovers_during_decoration(self):
        self.check_cache_recovery('jit("int64(int64)", cache=True)', scalar=True)

    def test_nested_context_and_exception_restore_runtime_behavior(self):
        code = '''
import numba
from numba.core import decorators
from Peeves.ci.TestContexts import numba_test_context
original, alias = numba.jit, decorators.jit
try:
    with numba_test_context():
        decorated_jit = numba.jit
        assert decorated_jit is not original
        with numba_test_context():
            assert numba.jit is decorated_jit
            @numba.jit(cache=True)
            def square(value):
                return value * value
            @numba.jit(cache=True)
            def caller(value):
                return square(value) + 1
            assert caller(3) == 10
            late_decorator = numba.jit(cache=True)
        assert numba.jit is decorated_jit
        assert 'load_overload' in vars(square._cache)
        raise RuntimeError('test failure')
except RuntimeError as error:
    assert str(error) == 'test failure'
assert numba.jit is original
assert decorators.jit is alias
assert 'load_overload' not in vars(square._cache)
assert 'load_overload' not in vars(caller._cache)
def later(value):
    return value + 2
direct = decorated_jit(later, cache=True)
pending = late_decorator(later)
assert 'load_overload' not in vars(direct._cache)
assert 'load_overload' not in vars(pending._cache)
assert direct(1) == pending(1) == 3
'''
        with tempfile.TemporaryDirectory() as directory:
            self.run_child(code, directory)

    def test_compiler_errors_and_missing_dependencies_are_not_retried(self):
        code = '''
import numba
from numba.core.errors import TypingError
from unittest.mock import patch
from Peeves.ci.TestContexts import numba_test_context
with numba_test_context():
    @numba.jit(cache=True)
    def bad(value):
        return value.no_such_attribute
    try:
        bad(2)
    except TypingError:
        pass
    else:
        raise AssertionError('typing error was swallowed')
    @numba.jit(cache=True)
    def dependency(value):
        return value + 1
    error = ModuleNotFoundError('missing compiler dependency', name='real_dependency')
    with patch.object(dependency._compiler, 'compile', side_effect=error):
        with patch.object(dependency._cache, 'flush', side_effect=AssertionError('unexpected cache reset')):
            try:
                dependency(1)
            except ModuleNotFoundError as caught:
                assert caught is error
            else:
                raise AssertionError('missing compiler dependency was swallowed')
'''
        with tempfile.TemporaryDirectory() as directory:
            self.run_child(code, directory)

    def test_uncached_and_disabled_jit_keep_original_semantics(self):
        code = '''
import numba
from unittest.mock import patch
from numba.core.dispatcher import Dispatcher
from Peeves.ci.TestContexts import numba_test_context
with numba_test_context():
    @numba.jit(cache=False)
    def uncached(value):
        return value + 1
    assert isinstance(uncached, Dispatcher)
    assert 'load_overload' not in vars(uncached._cache)
    assert uncached(1) == 2
    with patch.object(numba.config, 'DISABLE_JIT', True):
        def plain(value):
            return value + 1
        assert numba.jit(plain, cache=True) is plain
        assert numba.jit(cache=True)(plain) is plain
'''
        with tempfile.TemporaryDirectory() as directory:
            self.run_child(code, directory)

    def test_peeves_registration_is_idempotent_and_scoped(self):
        code = '''
import numba
from Peeves.TestUtils import TestManager
from Peeves.ci.TestContexts import register_test_contexts, numba_test_context
original = numba.jit
register_test_contexts(TestManager)
register_test_contexts(TestManager)
assert TestManager.test_contexts == (numba_test_context,)
with TestManager.with_manager():
    assert numba.jit is not original
    decorated = numba.jit
    with TestManager.with_manager():
        assert numba.jit is decorated
assert numba.jit is original
assert not TestManager.current_stack
'''
        with tempfile.TemporaryDirectory() as directory:
            self.run_child(code, directory)

    def test_missing_numba_keeps_context_optional(self):
        code = '''
import builtins
import sys
from unittest.mock import patch
from Peeves.ci.TestContexts import numba_test_context
original = builtins.__import__
def without_numba(name, *args, **kwargs):
    if name == 'numba':
        raise ModuleNotFoundError('numba not installed', name='numba')
    return original(name, *args, **kwargs)
with patch.object(builtins, '__import__', without_numba):
    with numba_test_context():
        assert 'numba' not in sys.modules
'''
        with tempfile.TemporaryDirectory() as directory:
            self.run_child(code, directory)


if __name__ == '__main__':
    unittest.main()
