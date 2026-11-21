"""GS2 sphere constraints, path accuracy, batch independence, and driver dispatch."""
import inspect
import unittest

import numpy as np
from numpy.testing import assert_allclose

from McUtils.Numputils import (
    SphericalGradientFollowingStepFinder, GradientDescentStepFinder,
    iterative_step_minimize
)


def value(points, mask=None):
    return np.sum(points ** 2 * np.array([1., 4.]), axis=-1) / 2


def gradient(points, mask=None):
    return points * np.array([1., 4.])


def curved_value(points, mask=None):
    x, y = np.moveaxis(points, -1, 0)
    return (x ** 2 - 1) ** 2 + 2 * (y - .6 * x ** 2) ** 2


def curved_gradient(points, mask=None):
    x, y = np.moveaxis(points, -1, 0)
    return np.stack([4 * x * (x ** 2 - 1) - 4.8 * x * (y - .6 * x ** 2),
                     4 * (y - .6 * x ** 2)], axis=-1)


class SphericalGradientFollowingTests(unittest.TestCase):
    def test_public_method_resolution_uses_existing_driver(self):
        module = inspect.getmodule(iterative_step_minimize)
        for name in ('gs2', 'spherical-gradient-following', 'gonzalez-schlegel'):
            self.assertIs(module.lookup_method_name(name), SphericalGradientFollowingStepFinder)
        point, converged, _ = iterative_step_minimize(
            [.5, .25], value, jacobian=gradient, method='gs2',
            max_iterations=100, logger=False
        )
        self.assertTrue(converged)
        assert_allclose(point, [0., 0.], atol=1e-8)

    def test_corrected_point_lies_on_pivot_sphere_and_has_tangent_stationarity(self):
        start = np.array([[1., 1.]])
        grad = gradient(start)
        tangent = -grad / np.linalg.norm(grad, axis=-1)[:, None]
        finder = SphericalGradientFollowingStepFinder(value, gradient, step_size=.2,
                                                      correction_tolerance=1e-8, logger=False)
        step, returned_gradient = finder(start, np.array([0]))
        endpoint = start + step
        pivot = start + .1 * tangent
        unit = (endpoint - pivot) / .1
        assert_allclose(np.linalg.norm(endpoint - pivot, axis=-1), [.1], atol=1e-12)
        final_gradient = gradient(endpoint)
        residual = final_gradient - unit * np.sum(final_gradient * unit, axis=-1)[:, None]
        self.assertLess(np.linalg.norm(residual), 1e-8)
        assert_allclose(returned_gradient, grad)
        self.assertLess(value(endpoint)[0], value(start)[0])
        self.assertGreater(np.sum(unit * tangent), 0)

    def test_zero_correction_residual_is_not_outer_convergence(self):
        f = lambda x, mask: np.sum(x ** 2, axis=-1) / 2
        g = lambda x, mask: x.copy()
        finder = SphericalGradientFollowingStepFinder(f, g, step_size=.1, logger=False)
        step, grad = finder(np.array([[1.]]), np.array([0]))
        assert_allclose(step, [[-.1]])
        assert_allclose(grad, [[1.]])
        _, converged, (error, _) = iterative_step_minimize(
            [1.], finder, max_iterations=1, logger=False
        )
        self.assertFalse(converged)
        self.assertGreater(float(error), .5)

    def test_shrinks_step_before_crossing_a_minimum(self):
        f = lambda x, mask: np.sum(x ** 2, axis=-1) / 2
        g = lambda x, mask: x.copy()
        finder = SphericalGradientFollowingStepFinder(f, g, step_size=.1, logger=False)
        step, _ = finder(np.array([[.02]]), np.array([0]))
        assert_allclose(step, [[-.0125]], atol=1e-14)
        self.assertGreater(.02 + step[0, 0], 0)

    def test_curved_saddle_branches_converge_to_distinct_minima(self):
        for sign in (-1, 1):
            finder = SphericalGradientFollowingStepFinder(
                curved_value, curved_gradient, gradient_tolerance=1e-5,
                correction_tolerance=1e-7, logger=False
            )
            (point, converged, _), trajectory = iterative_step_minimize(
                [.01 * sign, 0.], finder, tol=1e-5, max_iterations=100,
                return_trajectory=True, logger=False
            )
            self.assertTrue(converged)
            assert_allclose(point, [sign, .6], atol=1e-5)
            path = np.asarray([[.01 * sign, 0.]] + [p[0] for _, p in trajectory])
            self.assertTrue(np.all(np.diff(curved_value(path)) <= 1e-13))

    def test_second_order_refinement_against_analytic_metric_curve(self):
        root = np.array([1., 2.])
        f = lambda q, mask: np.sum((q / root) ** 2, axis=-1) / 2
        g = lambda q, mask: q / root ** 2
        errors = []
        for size in (.1, .05, .025):
            finder = SphericalGradientFollowingStepFinder(
                f, g, step_size=size, gradient_tolerance=1e-5,
                correction_tolerance=1e-8, logger=False
            )
            (_, converged, _), trajectory = iterative_step_minimize(
                root, finder, tol=1e-5, max_iterations=300,
                return_trajectory=True, logger=False
            )
            self.assertTrue(converged)
            path = np.asarray([root] + [p[0] for _, p in trajectory]) / root
            errors.append(np.max(np.abs(path[:, 0] - path[:, 1] ** 4)))
        self.assertLess(errors[1], .4 * errors[0])
        self.assertLess(errors[2], .4 * errors[1])

    def test_original_masks_survive_corrector_batch_shrinkage(self):
        seen = []
        def checked_gradient(points, mask):
            self.assertEqual(len(points), len(mask))
            self.assertTrue(set(mask).issubset({3, 8}))
            seen.append(tuple(mask))
            return gradient(points)
        finder = SphericalGradientFollowingStepFinder(value, checked_gradient, logger=False)
        start = np.array([[1., 0.], [1., 1.]])
        step, grad = finder(start, np.array([3, 8]))
        self.assertIn((8,), seen)
        assert_allclose(grad, gradient(start))
        self.assertTrue(np.all(value(start + step) < value(start)))

    def test_independent_unit_sphere_batches_and_converged_member(self):
        targets = np.array([[1., 0.], [1., 0.], [0., -1.]])
        start = np.array([[1., 0.], [0., 1.], [1., 1.] / np.sqrt(2)])
        f = lambda x, mask: -np.sum(x * targets[mask], axis=-1)
        g = lambda x, mask: -targets[mask]
        finder = GradientDescentStepFinder(f, g, line_search=False, damping_parameter=.3)
        point, converged, (_, iterations) = iterative_step_minimize(
            start, finder, unitary=True, prevent_oscillations=False,
            tol=1e-7, max_iterations=200, logger=False
        )
        self.assertTrue(converged)
        assert_allclose(point, targets, atol=1e-7)
        assert_allclose(np.linalg.norm(point, axis=-1), 1., atol=1e-13)
        self.assertEqual(iterations[0], 0)
        self.assertGreater(iterations[1], 0)

    def test_fixed_and_batched_allowed_subspaces(self):
        f = lambda x, mask: np.sum(x ** 2, axis=-1) / 2
        g = lambda x, mask: x.copy()
        finder = SphericalGradientFollowingStepFinder(f, g, logger=False)
        start = np.array([[1., 1., 2.], [1., 1., 2.]])
        projectors = np.array([np.diag([1., 0., 0.]), np.diag([0., 1., 0.])])
        step, grad = finder(start, np.array([0, 1]), projector=projectors)
        assert_allclose(step, [[-.05, 0., 0.], [0., -.05, 0.]], atol=1e-13)
        assert_allclose(grad, [[1., 0., 0.], [0., 1., 0.]])

    def test_failed_corrector_cannot_report_convergence(self):
        finder = SphericalGradientFollowingStepFinder(
            value, gradient, step_size=.2, min_step=.2,
            correction_tolerance=1e-16, max_correction_iterations=1,
            max_backtracks=1, logger=False
        )
        with self.assertRaisesRegex(RuntimeError, 'correction failed'):
            finder(np.array([[1., 1.]]), np.array([5]))

    def test_invalid_options_and_nonfinite_callbacks(self):
        for options in (dict(step_size=0), dict(correction_tolerance=0),
                        dict(max_correction_iterations=0), dict(max_backtracks=0),
                        dict(min_step=1.), dict(gradient_tolerance=np.nan)):
            with self.subTest(options=options), self.assertRaises(ValueError):
                SphericalGradientFollowingStepFinder(value, gradient, **options)
        with self.assertRaisesRegex(ValueError, 'nonfinite gradient'):
            SphericalGradientFollowingStepFinder(value, lambda p, m: p * np.nan)(
                np.ones((1, 2)), np.array([0]))
        with self.assertRaisesRegex(ValueError, 'nonfinite energy'):
            SphericalGradientFollowingStepFinder(lambda p, m: np.full(len(p), np.nan), gradient)(
                np.ones((1, 2)), np.array([0]))


if __name__ == '__main__':
    unittest.main()
