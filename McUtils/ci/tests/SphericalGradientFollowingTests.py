"""GS2 sphere constraints, path accuracy, batch independence, and driver dispatch."""
import inspect
import unittest

import numpy as np
from numpy.testing import assert_allclose

from McUtils.Numputils import (
    SphericalGradientFollowingStepFinder, GradientDescentStepFinder, GradientFollowingStepFinder,
    iterative_step_minimize, ConvergenceCheck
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



def _bowl(points, mask=None):
    return np.sum(points ** 2, axis=-1) / 2


def _bowl_gradient(points, mask=None):
    return np.array(points, dtype=float)


def _well(points, mask=None):
    x, y = np.moveaxis(points, -1, 0)
    return (x ** 2 - 1) ** 2 + 2 * (y - .6 * x ** 2) ** 2


def _well_gradient(noise=0., seed=3):
    rng = np.random.default_rng(seed)

    def grad(points, mask=None):
        x, y = np.moveaxis(points, -1, 0)
        g = np.stack([4 * x * (x ** 2 - 1) - 4.8 * x * (y - .6 * x ** 2), 4 * (y - .6 * x ** 2)], axis=-1)
        return g + rng.normal(scale=noise, size=g.shape) if noise else g
    return grad


class StationarityAndStallTests(unittest.TestCase):
    """Stopping consistent with the outer check; noise- vs iteration-limited correctors."""

    def test_stationary_test_uses_every_gradient_criterion(self):
        # every component 1.5e-6: max passes 2e-6 but RMS fails 1e-6, so a max-only
        # stationary test takes zero steps forever at a point the outer check rejects
        outer = ConvergenceCheck.resolve({"criteria": {"grad_max": 2e-6, "grad_rms": 1e-6}})
        start = np.full((1, 4), 1.5e-6)
        def run(**opts):
            return iterative_step_minimize(start, dict(method="gs2", func=_bowl, jacobian=_bowl_gradient,
                                                       step_size=.05, **opts),
                                           convergence_check=outer, max_iterations=20, logger=False)
        point, converged, (_, its) = run(gradient_tolerance=2e-6)
        self.assertFalse(converged)
        self.assertEqual(int(its[0]), 20)
        assert_allclose(point, start)
        point, converged, (_, its) = run(gradient_check=outer.gradient_check())
        self.assertTrue(converged)
        self.assertLess(np.max(np.abs(point)), 1e-6)

    def test_gradient_following_takes_a_gradient_check(self):
        outer = ConvergenceCheck.resolve({"criteria": {"grad_max": 2e-6, "grad_rms": 1e-6}})
        finder = GradientFollowingStepFinder(_bowl, _bowl_gradient, step_size=.05,
                                             gradient_check=outer.gradient_check())
        step, _ = finder(np.full((1, 4), 1.5e-6), np.arange(1))
        self.assertGreater(np.linalg.norm(step), 0)

    def test_noise_limited_needs_an_in_solve_stall(self):
        finder = SphericalGradientFollowingStepFinder(_well, _well_gradient(1e-6), step_size=.05,
                                                      correction_tolerance=1e-8)
        self.assertEqual(finder.max_correction_iterations, 1000)
        with self.assertRaisesRegex(RuntimeError, "noise-limited") as ctx:
            finder(np.array([[.05, 0.]]), np.arange(1))
        details = ctx.exception.details[0]
        self.assertTrue(details["inner_stalled"])
        # stalled solves stop early rather than running to the 1000-iteration cap
        self.assertLess(details["inner_iterations"], 50 * details["backtracks"])

    def test_capped_converging_solve_is_iteration_limited(self):
        finder = SphericalGradientFollowingStepFinder(_well, _well_gradient(), step_size=.2,
                                                      correction_tolerance=1e-12, max_correction_iterations=2,
                                                      max_backtracks=3)
        with self.assertRaises(RuntimeError) as ctx:
            finder(np.array([[.5, .1]]), np.arange(1))
        self.assertIn("iteration-limited", str(ctx.exception))
        self.assertNotIn("noise-limited", str(ctx.exception))
        self.assertFalse(ctx.exception.details[0]["inner_stalled"])

    def test_noise_below_the_floor_converges(self):
        # gradient noise 5e-8 under a 2e-6 floor (UMA at the very-tight default)
        check = ConvergenceCheck.resolve({"criteria": {"grad_max": 2e-6}}).residual_check(rel=1e-3)
        finder = SphericalGradientFollowingStepFinder(_well, _well_gradient(5e-8), step_size=.05,
                                                      correction_check=check)
        step, _ = finder(np.array([[.05, 0.]]), np.arange(1))
        self.assertTrue(np.all(np.isfinite(step)))


if __name__ == '__main__':
    unittest.main()


def _stiff_valley(m=8, kappa=1e3, scale=1.):
    """A curved double well in (q0, q1) with m spectators of stiffness 1..kappa pulled along
    the path; returns the combined callback, its call counter and the saddle Hessian."""
    k = np.logspace(0, np.log10(kappa), m)
    c = .2 * np.where(np.arange(m) % 2 == 0, 1., -1.)
    calls = [0]

    def both(q, mask=None):
        calls[0] += 1
        q0, q1, s = q[..., 0], q[..., 1], q[..., 2:]
        d = s - c * q0[..., None] ** 2
        e = (q0 ** 2 - 1) ** 2 + 2 * (q1 - .6 * q0 ** 2) ** 2 + .5 * np.sum(k * d ** 2, axis=-1)
        g0 = 4 * q0 * (q0 ** 2 - 1) - 4.8 * q0 * (q1 - .6 * q0 ** 2) - 2 * q0 * np.sum(k * c * d, axis=-1)
        g = np.concatenate([g0[..., None], (4 * (q1 - .6 * q0 ** 2))[..., None], k * d], axis=-1)
        return scale * e, scale * g
    return both, calls, scale * np.diag(np.concatenate([[-4., 4.], k]))


def _follow(both, steps=5, **opts):
    outer = ConvergenceCheck.resolve({"criteria": {"grad_max": 2e-6}})
    start = np.zeros((1, 10))
    start[0, 0] = .01
    spec = dict(method='gs2', func=lambda q, mask=None: both(q)[0], jacobian=lambda q, mask=None: both(q)[1],
                func_and_jacobian=both, step_size=.05, correction_check=outer.residual_check(rel=1e-3), **opts)
    point, _, _ = iterative_step_minimize(start, spec, max_iterations=steps, convergence_check=outer,
                                          prevent_oscillations=False, logger=False)
    return point[0]


class PreconditionedCorrectorTests(unittest.TestCase):
    """A surface Hessian carried along the path starts and preconditions the corrector."""

    def test_exact_hessian_of_a_quadratic_needs_no_inner_iterations(self):
        rng = np.random.default_rng(1)
        rot, _ = np.linalg.qr(rng.normal(size=(4, 4)))
        hess = rot @ np.diag([1., 5., 30., 200.]) @ rot.T
        calls = [0]

        def f(x, mask=None):
            return .5 * np.einsum('...i,ij,...j->...', x, hess, x)

        def g(x, mask=None):
            calls[0] += 1
            return x @ hess
        start = np.array([[1., -1., .5, .2]])
        counts = {}
        for name, opts in [('plain', {}), ('hessian', dict(initial_hessian=hess))]:
            calls[0] = 0
            finder = SphericalGradientFollowingStepFinder(f, g, step_size=.1, correction_tolerance=1e-10, **opts)
            step, _ = finder(start, np.arange(1))
            counts[name] = calls[0]
            endpoint = start + step
            unit = (endpoint - start) - .05 * (-g(start) / np.linalg.norm(g(start)))
            unit = unit / np.linalg.norm(unit)
            final = g(endpoint)
            self.assertLess(np.linalg.norm(final - unit * np.sum(final * unit)), 1e-10)
        # the gradient at the start, at the model's solution (already converged) and at the endpoint
        self.assertEqual(counts['hessian'], 3)
        self.assertGreater(counts['plain'], counts['hessian'])

    def test_saddle_hessian_makes_a_stiff_corrector_cheap_and_unit_free(self):
        counts = {}
        points = {}
        for scale in (1., 1e-2):
            both, calls, hess = _stiff_valley(scale=scale)
            for name, opts in [('plain', {}), ('bofill', dict(initial_hessian=hess)),
                               ('fixed', dict(initial_hessian=hess, hessian_update=None))]:
                calls[0] = 0
                points[name, scale] = _follow(both, **opts)
                counts[name, scale] = calls[0]
        for scale in (1., 1e-2):
            self.assertLess(counts['bofill', scale], counts['plain', scale] / 2)
            self.assertLessEqual(counts['bofill', scale], counts['fixed', scale])
            for name in ('bofill', 'fixed'):
                assert_allclose(points[name, scale], points['plain', scale], atol=2e-4)
        # the preconditioned cost does not depend on the units of the energy
        self.assertEqual(counts['bofill', 1.], counts['bofill', 1e-2])

    def test_carried_hessian_takes_the_secant_of_each_step(self):
        hess0 = np.diag([-4., 4.])
        finder = SphericalGradientFollowingStepFinder(_well, _well_gradient(), step_size=.1,
                                                      correction_tolerance=1e-10, initial_hessian=hess0)
        start = np.array([[.05, 0.]])
        step, _ = finder(start, np.array([7]))
        carried = finder.surface_hessians[7][0]
        grad = _well_gradient()
        assert_allclose(carried @ step[0], grad(start + step)[0] - grad(start)[0], atol=1e-10)
        fixed = SphericalGradientFollowingStepFinder(_well, _well_gradient(), step_size=.1,
                                                     correction_tolerance=1e-10, initial_hessian=hess0,
                                                     hessian_update=None)
        fixed(start, np.array([7]))
        assert_allclose(fixed.surface_hessians[7][0], hess0)

    def test_batched_hessians_and_allowed_subspaces(self):
        f = lambda x, mask: np.sum(x ** 2, axis=-1) / 2
        g = lambda x, mask: x.copy()
        start = np.array([[1., 1., 2.], [1., 1., 2.]])
        projectors = np.array([np.diag([1., 0., 0.]), np.diag([0., 1., 0.])])
        for hess in (np.eye(3), np.array([np.eye(3), 2 * np.eye(3)]), lambda x, mask: np.array([np.eye(3)] * len(x))):
            finder = SphericalGradientFollowingStepFinder(f, g, initial_hessian=hess, logger=False)
            step, grad = finder(start, np.array([0, 1]), projector=projectors)
            assert_allclose(step, [[-.05, 0., 0.], [0., -.05, 0.]], atol=1e-13)

    def test_invalid_preconditioner_options(self):
        for options in (dict(initial_hessian=np.eye(2), correction_method='conjugate-gradient'),
                        dict(initial_hessian=np.ones(2)),
                        dict(initial_hessian=np.full((2, 2), np.nan)),
                        dict(initial_hessian=np.eye(2), hessian_update='newton')):
            with self.subTest(options=options), self.assertRaises(ValueError):
                SphericalGradientFollowingStepFinder(_well, _well_gradient(), **options)
