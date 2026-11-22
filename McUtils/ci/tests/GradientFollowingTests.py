"""Arc-length gradient following through the existing iterative optimizer."""
import inspect
import unittest

import numpy as np
from numpy.testing import assert_allclose

from McUtils.Numputils import GradientFollowingStepFinder, iterative_step_minimize


def quadratic(points, mask=None):
    return np.sum(points ** 2, axis=-1) / 2


def gradient(points, mask=None):
    return points.copy()


def curved_well(points, mask=None):
    x, y = np.moveaxis(points, -1, 0)
    return (x ** 2 - 1) ** 2 + 2 * (y - .6 * x ** 2) ** 2


def curved_gradient(points, mask=None):
    x, y = np.moveaxis(points, -1, 0)
    return np.stack([4 * x * (x ** 2 - 1) - 4.8 * x * (y - .6 * x ** 2),
                     4 * (y - .6 * x ** 2)], axis=-1)


def follow(start, value=quadratic, jacobian=gradient, tol=1e-6,
           max_iterations=500, **finder_options):
    """Collect a single path from the optimizer's existing trajectory result."""
    finder = GradientFollowingStepFinder(
        value, jacobian, gradient_tolerance=tol, **finder_options
    )
    result, trajectory = iterative_step_minimize(
        start, finder, tol=tol, max_iterations=max_iterations,
        return_trajectory=True, logger=False
    )
    points = [np.asarray(start)] + [positions[0] for mask, positions in trajectory]
    return np.asarray(points), result


class GradientFollowingTests(unittest.TestCase):
    def test_public_export_and_existing_method_dispatch(self):
        module = inspect.getmodule(iterative_step_minimize)
        self.assertIs(module.lookup_method_name('gradient-following'), GradientFollowingStepFinder)
        endpoint, converged, _ = iterative_step_minimize(
            [.12], quadratic, jacobian=gradient, method='gradient-following',
            max_iterations=50, logger=False
        )
        self.assertTrue(converged)
        assert_allclose(endpoint, [0.], atol=1e-8)
        self.assertNotIn('irc_follow', module.__all__)
        self.assertNotIn('IRCStepFinder', module.__all__)

    def test_existing_step_spec_carries_integration_options(self):
        endpoint, converged, _ = iterative_step_minimize(
            [.123], dict(method='gradient-following', func=quadratic,
                         jacobian=gradient, step_size=.02,
                         gradient_tolerance=1e-12),
            tol=1e-12, max_iterations=100, logger=False
        )
        self.assertTrue(converged)
        assert_allclose(endpoint, [0.], atol=1e-12)

    def test_arc_length_steps_are_not_scaled_by_gradient_magnitude(self):
        path, _ = follow([2.], max_iterations=3, step_size=.05)
        scaled_path, _ = follow(
            [2.], value=lambda points, mask: 100 * quadratic(points, mask),
            jacobian=lambda points, mask: 100 * gradient(points, mask),
            max_iterations=3, step_size=.05
        )
        assert_allclose(np.diff(path[:, 0]), -.05, atol=1e-12)
        assert_allclose(path, scaled_path, atol=1e-12)

    def test_curved_paths_reach_minima_and_remain_downhill(self):
        for sign in (-1, 1):
            with self.subTest(sign=sign):
                path, (_, converged, (error, _)) = follow(
                    [.01 * sign, 0.], curved_well, curved_gradient,
                    tol=1e-5, max_iterations=1500, integration_tolerance=2e-5
                )
                self.assertTrue(converged, (path[-1], error))
                assert_allclose(path[-1], [sign, .6], atol=1e-5)
                self.assertTrue(np.all(np.diff(curved_well(path)) <= 1e-14))
                self.assertGreater(np.max(np.abs(path[:, 1] - .6 * np.abs(path[:, 0]))), .05)

    def test_coordinate_scaling_uses_the_metric_supplied_by_the_caller(self):
        # q=sqrt(m)*x, m=(1,4), dx/dy=4*x/y, so x=y**4.
        root_mass = np.array([1., 2.])
        q_path, _ = follow(
            root_mass,
            value=lambda q, mask: quadratic(q / root_mass, mask),
            jacobian=lambda q, mask: gradient(q / root_mass, mask) / root_mass,
            max_iterations=100, step_size=.04, integration_tolerance=1e-5
        )
        path = q_path / root_mass
        assert_allclose(path[:, 0], path[:, 1] ** 4, atol=3e-5)
        cartesian, _ = follow([1., 1.], max_iterations=10)
        assert_allclose(cartesian[:, 0], cartesian[:, 1], atol=1e-12)

    def test_integration_refinement_improves_curve_accuracy(self):
        errors = []
        root_mass = np.array([1., 2.])
        for tolerance in (1e-3, 1e-5):
            q_path, _ = follow(
                root_mass,
                value=lambda q, mask: quadratic(q / root_mass, mask),
                jacobian=lambda q, mask: gradient(q / root_mass, mask) / root_mass,
                max_iterations=1500, tol=1e-4, integration_tolerance=tolerance
            )
            path = q_path / root_mass
            errors.append(np.max(np.abs(path[:, 0] - path[:, 1] ** 4)))
        self.assertLess(errors[1], errors[0] / 10)

    def test_existing_batch_masks_and_trajectory_format(self):
        seen = []
        def jacobian(points, mask):
            self.assertEqual(len(points), len(mask))
            seen.append(tuple(mask))
            return points.copy()
        start = np.array([[[0., 0.]], [[.2, .1]], [[.5, .3]]])
        finder = GradientFollowingStepFinder(quadratic, jacobian, gradient_tolerance=1e-6)
        (endpoint, converged, (_, iterations)), trajectory = iterative_step_minimize(
            start, finder, tol=1e-6, max_iterations=200,
            return_trajectory=True, logger=False
        )
        self.assertTrue(converged)
        self.assertEqual(endpoint.shape, start.shape)
        self.assertEqual(iterations.shape, start.shape[:-1])
        self.assertEqual(iterations[0, 0], 0)
        self.assertIn((1, 2), seen)
        assert_allclose(endpoint, np.zeros_like(endpoint), atol=1e-6)
        for mask, positions in trajectory:
            self.assertNotIn(0, mask)
            self.assertEqual(positions.shape, (len(mask), 2))

    def test_predictor_can_land_exactly_on_stationary_endpoint(self):
        path, (endpoint, _, _) = follow([.05], max_iterations=1, step_size=.05)
        self.assertEqual(len(path), 2)
        assert_allclose(endpoint, [0.], atol=1e-12)
        assert_allclose(path[-1], endpoint)

    def test_fixed_projector_uses_existing_optimizer_contract(self):
        finder = GradientFollowingStepFinder(quadratic, gradient)
        step, grad = finder(np.array([[1., 2.]]), np.array([7]), projector=np.diag([1., 0.]))
        assert_allclose(grad, [[1., 0.]])
        assert_allclose(step, [[-.05, 0.]])

    def test_invalid_options_are_rejected(self):
        for options in (dict(step_size=0), dict(step_size=np.inf),
                        dict(integration_tolerance=-1), dict(min_step=1.),
                        dict(max_backtracks=0), dict(gradient_tolerance=0)):
            with self.subTest(options=options), self.assertRaises(ValueError):
                GradientFollowingStepFinder(quadratic, gradient, **options)

    def test_nonfinite_and_inconsistent_callbacks_fail_explicitly(self):
        with self.assertRaisesRegex(ValueError, 'nonfinite gradient'):
            follow([1.], jacobian=lambda points, mask: points * np.nan)
        with self.assertRaisesRegex(ValueError, 'nonfinite energy'):
            follow([1.], value=lambda points, mask: np.full(len(points), np.nan))
        with self.assertRaisesRegex(RuntimeError, 'downhill step'):
            follow([1.], jacobian=lambda points, mask: -points, max_backtracks=3)


if __name__ == '__main__':
    unittest.main()
