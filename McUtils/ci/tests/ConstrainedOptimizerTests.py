"""Constraint forces must not drive free quasi-Newton coordinates."""
import unittest
import numpy as np
from numpy.testing import assert_allclose
from McUtils.Numputils import iterative_step_minimize


class ConstrainedOptimizerTests(unittest.TestCase):
    def minimize(self, guesses, projector, matrix, search=False):
        def function(q, mask):
            return np.einsum('...i,ij,...j->...', q, matrix, q)/2
        def gradient(q, mask):
            return q@matrix
        return iterative_step_minimize(guesses,
            dict(method='quasi-newton', func=function, jacobian=gradient, line_search=search),
            orthogonal_projection_generator=lambda q: projector,
            prevent_oscillations=False, tol=1.e-9, max_iterations=100,
            max_displacement_norm=.2, logger=False)

    def test_coupled_constraint_force_does_not_create_a_false_free_stationary_point(self):
        matrix = np.array([[2., 2.], [2., 6.]])
        for search in (False, True):
            with self.subTest(line_search=search):
                point, converged, _ = self.minimize(np.array([1., 2.]), np.diag([0., 1.]), matrix, search)
                self.assertTrue(converged)
                assert_allclose(point, [1., -1/3], atol=1.e-9)
                self.assertGreater(abs((point@matrix)[0]), 1.)

    def test_batched_constrained_points_keep_their_own_fixed_coordinate(self):
        matrix = np.array([[2., 2.], [2., 6.]])
        guesses = np.array([[1., -1/3], [2., 3.], [-3., -2.]])
        point, converged, _ = self.minimize(guesses, np.diag([0., 1.]), matrix)
        self.assertTrue(converged)
        assert_allclose(point[:, 0], guesses[:, 0], rtol=0, atol=0)
        assert_allclose(point[:, 1], -guesses[:, 0]/3, atol=1.e-9)

    def test_rotated_constraint_subspace_has_the_same_solution(self):
        rotation = np.array([[.8, -.6], [.6, .8]])
        matrix = rotation.T@np.array([[2., 2.], [2., 6.]])@rotation
        projector = rotation.T@np.diag([0., 1.])@rotation
        point, converged, _ = self.minimize(np.array([1., 2.])@rotation, projector, matrix)
        self.assertTrue(converged)
        assert_allclose(point, np.array([1., -1/3])@rotation, atol=1.e-9)


if __name__ == '__main__':
    unittest.main()
