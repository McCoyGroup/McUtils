"""GS2 corrector failure reports: residuals in the check's coordinates, inner-solve convergence."""
import unittest

import numpy as np
from numpy.testing import assert_allclose

from McUtils.Numputils import SphericalGradientFollowingStepFinder


def curved_well(points, mask=None):
    px, py = np.moveaxis(points, -1, 0)
    return (px ** 2 - 1) ** 2 + 2 * (py - .6 * px ** 2) ** 2


def noisy_gradient(seed=3, scale=1e-6):
    rng = np.random.default_rng(seed)

    def grad(points, mask=None):
        px, py = np.moveaxis(points, -1, 0)
        g = np.stack([4 * px * (px ** 2 - 1) - 4.8 * px * (py - .6 * px ** 2), 4 * (py - .6 * px ** 2)], axis=-1)
        return g + rng.normal(scale=scale, size=g.shape)
    return grad


START = np.array([[.05, .0]])


def failure(**options):
    finder = SphericalGradientFollowingStepFinder(curved_well, noisy_gradient(), step_size=.05, **options)
    try:
        finder(START, np.arange(1))
    except RuntimeError as error:
        return error
    raise AssertionError("expected the corrector to fail")


class CorrectorReportTests(unittest.TestCase):

    def test_best_residual_is_in_the_checks_coordinates(self):
        # a transform scaling residuals by 10 (as a mass-weighted -> Cartesian map would)
        # must scale the reported residual with the threshold it is compared against
        def scaled(state):
            state = dict(state)
            for key in ('residual', 'gradient', 'initial_gradient'):
                if state.get(key) is not None:
                    state[key] = 10 * np.asarray(state[key])
            return state

        # one corrector solve each, so both see the same evaluations
        plain = failure(correction_check={"criteria": {"residual": 1e-8}}, max_correction_iterations=20,
                        max_backtracks=1)
        scaled_error = failure(correction_check={"criteria": {"residual": 1e-8}, "coordinate_transform": scaled},
                               max_correction_iterations=20, max_backtracks=1)
        a, b = plain.details[0], scaled_error.details[0]
        self.assertEqual(a["threshold"], b["threshold"])
        self.assertGreater(b["best_residual"], b["threshold"])
        assert_allclose(b["best_residual"], 10 * a["best_residual"], rtol=1e-6)

    def test_inner_solve_convergence_is_reported(self):
        error = failure(correction_tolerance=1e-8, max_correction_iterations=2)
        self.assertFalse(error.details[0]["inner_converged"])
        self.assertIn("max_correction_iterations", str(error))


if __name__ == "__main__":
    unittest.main()
