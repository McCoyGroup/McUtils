"""
Function fingerprints (`McUtils.Devutils.fingerprint`) must not change when the function runs:
`marshal.dumps` of a code object does (nested code objects are written with a reference flag once
something else holds them), which broke in-process resumes of checkpointed composite profiles.
"""
import unittest

from McUtils.Devutils import fingerprint


def _work(values, scale=2):
    total = 0
    for v in values:
        total += scale * v
    return {'total': total, 'count': len(values)}


def _make_adder(x):
    return lambda y: x + y


def _other_work(values, scale=2):
    total = 0
    for v in values:
        total -= scale * v
    return {'total': total, 'count': len(values)}


class FunctionFingerprintTests(unittest.TestCase):

    def test_stable_after_running(self):
        before = fingerprint(_work)
        for i in range(200):  # long enough for CPython to specialize the bytecode
            _work(list(range(i % 7)))
        self.assertEqual(fingerprint(_work), before)

    def test_stable_while_nested_code_is_in_use(self):
        before = fingerprint(_make_adder)
        adder = _make_adder(1)  # holds the nested code object
        self.assertEqual(fingerprint(_make_adder), before)
        self.assertEqual(adder(2), 3)

    def test_sensitive_to_code_defaults_and_closures(self):
        self.assertNotEqual(fingerprint(_work), fingerprint(_other_work))
        def make(k):
            def f(x):
                return k * x
            return f
        self.assertEqual(fingerprint(make(2)), fingerprint(make(2)))
        self.assertNotEqual(fingerprint(make(2)), fingerprint(make(3)))
        def g(x, y=1):
            return x + y
        h = g
        self.assertEqual(fingerprint(g), fingerprint(h))


if __name__ == '__main__':
    unittest.main()
