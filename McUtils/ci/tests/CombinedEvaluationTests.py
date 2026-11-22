"""Combined value-and-gradient evaluation (`func_and_jacobian`) in the step finders."""
import unittest

import numpy as np
from numpy.testing import assert_array_equal

import inspect

from McUtils.Numputils import (
    iterative_step_minimize, SphericalGradientFollowingStepFinder, GradientFollowingStepFinder,
    EigenvalueFollowingStepFinder, QuasiNewtonStepFinder
)

get_step_finder = inspect.getmodule(iterative_step_minimize).get_step_finder


def counted_surface():
    """A curved 3-D surface whose value, gradient and combined callbacks count their calls.
    A combined call counts only as `fj`."""
    calls = dict(f=0, j=0, fj=0)

    def value(points, mask=None):
        x, y, z = np.moveaxis(points, -1, 0)
        return (x ** 2 - 1) ** 2 + 2 * (y - .6 * x ** 2) ** 2 + z ** 2 + .3 * x * z

    def gradient(points, mask=None):
        x, y, z = np.moveaxis(points, -1, 0)
        return np.stack([4 * x * (x ** 2 - 1) - 4.8 * x * (y - .6 * x ** 2) + .3 * z,
                         4 * (y - .6 * x ** 2), 2 * z + .3 * x], axis=-1)

    def f(points, mask=None):
        calls['f'] += 1
        return value(points)

    def j(points, mask=None):
        calls['j'] += 1
        return gradient(points)

    def fj(points, mask=None):
        calls['fj'] += 1
        return value(points), gradient(points)

    return calls, f, j, fj


START = np.array([[.5, .25, -.3], [1.3, .2, .4]])


class CombinedEvaluationTests(unittest.TestCase):

    def assert_combined_saves_calls(self, separate, combined):
        # every gradient evaluation becomes a combined one, and each of those replaces
        # one value evaluation at the same point (phi(0) of the line search, or the
        # energy the step finder needed anyway)
        self.assertEqual(combined['j'], 0)
        self.assertEqual(combined['fj'], separate['j'])
        self.assertEqual(combined['f'], separate['f'] - separate['j'])

    def test_line_search_methods(self):
        for method in ('gradient-descent', 'quasi-newton', 'conjugate-gradient'):
            for check in (dict(tol=1e-8), dict(convergence_check='gau_tight')):
                with self.subTest(method=method, check=check):
                    sep, f, j, fj = counted_surface()
                    a, ca, (ea, ia) = iterative_step_minimize(START.copy(), f, jacobian=j, method=method,
                                                              max_iterations=200, logger=False, **check)
                    com, f, j, fj = counted_surface()
                    b, cb, (eb, ib) = iterative_step_minimize(START.copy(), f, jacobian=j, method=method,
                                                              func_and_jacobian=fj, max_iterations=200,
                                                              logger=False, **check)
                    assert_array_equal(a, b)
                    assert_array_equal(ia, ib)
                    self.assertEqual(ca, cb)
                    self.assertGreater(sep['j'], 0)
                    self.assert_combined_saves_calls(sep, com)

    def test_no_line_search_without_values_is_unchanged(self):
        # without a line search or energy criterion there is nothing to combine
        sep, f, j, fj = counted_surface()
        a = iterative_step_minimize(START.copy(), dict(method='gradient-descent', func=f, jacobian=j,
                                                       line_search=False), logger=False, max_iterations=50,
                                    max_displacement_norm=.05)
        com, f, j, fj = counted_surface()
        b = iterative_step_minimize(START.copy(), dict(method='gradient-descent', func=f, jacobian=j,
                                                       line_search=False, func_and_jacobian=fj),
                                    logger=False, max_iterations=50, max_displacement_norm=.05)
        assert_array_equal(a[0], b[0])
        self.assertEqual(sep, com)

    def test_spherical_gradient_following(self):
        start = np.array([[.05, 0., 0.]])
        sep, f, j, fj = counted_surface()
        a = SphericalGradientFollowingStepFinder(f, j, step_size=.05)(start, np.arange(1))
        com, f, j, fj = counted_surface()
        finder = SphericalGradientFollowingStepFinder(f, j, step_size=.05)
        finder.func_and_jacobian = fj
        b = finder(start, np.arange(1))
        assert_array_equal(a[0], b[0])
        assert_array_equal(a[1], b[1])
        self.assert_combined_saves_calls(sep, com)

    def test_gradient_following(self):
        # only the value and gradient at the guess are needed together; the Heun trial
        # points need gradients and energies at different points
        start = np.array([[.05, 0., 0.]])
        sep, f, j, fj = counted_surface()
        a = GradientFollowingStepFinder(f, j, step_size=.05)(start, np.arange(1))
        com, f, j, fj = counted_surface()
        finder = GradientFollowingStepFinder(f, j, step_size=.05)
        finder.func_and_jacobian = fj
        b = finder(start, np.arange(1))
        assert_array_equal(a[0], b[0])
        self.assertEqual(com, dict(f=sep['f'] - 1, j=sep['j'] - 1, fj=1))

    def test_wrapped_finders_forward_the_combined_callable(self):
        calls, f, j, fj = counted_surface()
        finder = get_step_finder(dict(method='quasi-newton', func=f, jacobian=j, func_and_jacobian=fj))
        self.assertIsInstance(finder, QuasiNewtonStepFinder)
        self.assertIs(finder.func_and_jacobian, fj)
        self.assertIs(finder.hess_appx.func_and_jacobian, fj)
        finder = get_step_finder(f, method='conjugate-gradient', jacobian=j, func_and_jacobian=fj)
        self.assertIs(finder.step_appx.func_and_jacobian, fj)

    def test_bare_function_spec_is_rejected(self):
        calls, f, j, fj = counted_surface()
        with self.assertRaises(ValueError):
            get_step_finder(f, func_and_jacobian=fj)

    def test_no_caching(self):
        # repeated steps from the same guess re-evaluate every time
        calls, f, j, fj = counted_surface()
        finder = get_step_finder(dict(method='gradient-descent', func=f, jacobian=j, func_and_jacobian=fj))
        first = finder(START.copy(), np.arange(len(START)))
        per_call = dict(calls)
        second = finder(START.copy(), np.arange(len(START)))
        assert_array_equal(first[0], second[0])
        self.assertEqual(calls, {k: 2 * v for k, v in per_call.items()})

    def test_eigenvector_following(self):
        # a quadratic saddle; EF has no line search, so values are only needed (and the
        # combined callable only used) when the convergence check needs energies
        H = np.array([[-1., .2, 0.], [.2, 2., 0.], [0., 0., 1.]])
        calls = dict(f=0, j=0, fj=0)

        def f(points, mask=None):
            calls['f'] += 1
            return np.einsum('...i,ij,...j->...', points, H, points) / 2

        def j(points, mask=None):
            calls['j'] += 1
            return points @ H

        def fj(points, mask=None):
            calls['fj'] += 1
            return np.einsum('...i,ij,...j->...', points, H, points) / 2, points @ H

        def hessian(points, mask=None):
            return np.broadcast_to(H, points.shape + (3,))

        start = np.array([[.2, .1, -.1]])
        check = {'criteria': {'grad_max': 1e-10, 'energy_change': 1e-12}}
        runs = {}
        for combined in (False, True):
            for k in calls:
                calls[k] = 0
            finder = EigenvalueFollowingStepFinder(f, j, hessian, target_mode=np.array([1., 0., 0.]))
            if combined:
                finder.func_and_jacobian = fj
            res = iterative_step_minimize(start.copy(), finder, max_iterations=50, logger=False,
                                          convergence_check=check)
            runs[combined] = (res, dict(calls))
        (a, sep), (b, com) = runs[False], runs[True]
        self.assertTrue(a[1])
        assert_array_equal(a[0], b[0])
        self.assertGreater(sep['j'], 0)
        self.assert_combined_saves_calls(sep, com)

if __name__ == "__main__":
    unittest.main()
