"""Intrinsic function constraints, implicit curvature, and shared conversion work."""
import inspect
import math
import unittest
from unittest import mock

import numpy as np
from McUtils import Numputils as nput, Coordinerds as co
from McUtils.Zachary import CoordinateFunction, PolynomialFunction


class InternalConstraintDerivativeTests(unittest.TestCase):
    @staticmethod
    def circle(radius=2., order=6):
        return [np.array([[radius], [0.]]), np.eye(2)[..., None]] + [0] * (order - 2)

    def assertResiduals(self, transformation, constraints, atol=2.e-10):
        for residual in nput.tensor_reexpand(transformation, constraints, len(transformation)):
            np.testing.assert_allclose(residual, 0, atol=atol, rtol=0)

    def test_circle_curvature_through_sixth_order(self):
        constraints = self.circle()
        transformation, info = nput.constrained_coordinate_derivatives(constraints, return_info=True)
        self.assertEqual(info['constraint_rank'], 1)
        self.assertEqual(info['tangent_dimension'], 1)
        expected = ([0, 1], [-.5, 0], [0, 0], [-3/8, 0], [0, 0], [-45/32, 0])
        for degree, (actual, wanted) in enumerate(zip(transformation, expected), 1):
            self.assertEqual(actual.shape, (1,) * degree + (2,))
            np.testing.assert_allclose(actual.reshape(2), wanted, atol=2.e-13)
        self.assertResiduals(transformation, constraints)

    def test_full_metric_projector_and_tangent_normalization(self):
        constraints = self.circle(order=4)
        metric = np.array([[3., .4], [.4, 2.]])
        transformation, info = nput.constrained_coordinate_derivatives(constraints, metric=metric, return_info=True)
        c = constraints[0].T
        correction = np.linalg.solve(metric, c.T)
        expected = np.eye(2) - correction @ np.linalg.solve(c @ correction, c)
        np.testing.assert_allclose(info['projector'], expected.T, atol=2.e-14)
        tangent = info['tangent_basis']
        np.testing.assert_allclose(tangent.T @ metric @ tangent, np.eye(1), atol=2.e-14)
        np.testing.assert_allclose(info['projector'] @ constraints[0], 0, atol=2.e-14)
        self.assertResiduals(transformation, constraints)
        diagonal = nput.constrained_coordinate_derivatives(constraints, metric=[4., 9.])
        np.testing.assert_allclose(diagonal[1].reshape(2), [-1/18, 0], atol=2.e-14)

    def test_dependent_constraints_and_hidden_nonlinear_conditions(self):
        base = self.circle(order=4)
        redundant = [np.concatenate((t, 2*t, -3*t), axis=-1) if isinstance(t, np.ndarray) else t for t in base]
        transformation, info = nput.constrained_coordinate_derivatives(redundant, return_info=True)
        self.assertEqual(info['constraint_rank'], 1)
        self.assertResiduals(transformation, redundant)
        first = np.array([[1., 1.], [0., 0.]])
        second = np.zeros((2, 2, 2))
        second[1, 1, 1] = 2
        with self.assertRaisesRegex(ValueError, 'inconsistent at degree 2'):
            nput.constrained_coordinate_derivatives([first, second])
        flat_first = np.zeros((1, 1))
        nput.constrained_coordinate_derivatives([flat_first, 0])
        with self.assertRaisesRegex(ValueError, 'inconsistent at degree 4'):
            nput.constrained_coordinate_derivatives([flat_first, 0, 0, np.full((1, 1, 1, 1, 1), 24.)])
        with self.assertRaisesRegex(ValueError, 'inconsistent at degree 2'):
            nput.constrained_coordinate_derivatives([np.zeros((1, 1)), np.ones((1, 1, 1))])
        # A large, independently correct residual must not hide a smaller
        # inconsistent constraint in the same batch/order.
        first = np.array([[1., 1., 0.], [0., 0., 0.], [0., 0., 1.]])
        second = np.zeros((3, 3, 3))
        second[1, 1] = [0., 2., 2.e12]
        with self.assertRaisesRegex(ValueError, 'inconsistent at degree 2'):
            nput.constrained_coordinate_derivatives([first, second])

    def test_batches_no_constraints_and_no_free_coordinates(self):
        constraints = [np.array([[[1.], [0.]], [[2.], [0.]]]),
                       np.broadcast_to(np.eye(2)[..., None], (2, 2, 2, 1)), 0]
        transformation, info = nput.constrained_coordinate_derivatives(constraints, return_info=True)
        self.assertEqual(transformation[2].shape, (2, 1, 1, 1, 2))
        self.assertResiduals(transformation, constraints)
        for matrix, free in ((np.empty((3, 0)), 3), (np.eye(3), 0)):
            result = nput.constrained_coordinate_derivatives([matrix, 0, 0])
            for degree, tensor in enumerate(result, 1):
                self.assertEqual(tensor.shape, (free,) * degree + (3,))
            for tensor in result[1:]:
                np.testing.assert_array_equal(tensor, 0)
        with self.assertRaisesRegex(ValueError, 'different tangent dimensions'):
            nput.constrained_coordinate_derivatives([np.array([[[1.]], [[0.]]])])

    def test_reused_chart_decomposes_only_once(self):
        expansion = [np.array([2., 0.]), np.eye(2), 0, 0, 0]
        with mock.patch.object(np.linalg, 'svd', wraps=np.linalg.svd) as svd:
            chart = nput.constrained_coordinate_derivatives(self.circle(order=4), return_info=True)
            first = nput.constrain_coordinate_expansion(expansion, transformation=chart)
            second = nput.constrain_coordinate_expansion(expansion, transformation=chart)
        self.assertEqual(svd.call_count, 1)
        for actual, expected in zip(first[1:], chart[0]):
            np.testing.assert_allclose(actual, expected, atol=2.e-14)
        for actual, expected in zip(first, second):
            np.testing.assert_array_equal(actual, expected)

    def test_core_never_augments_higher_constraint_outputs_to_a_square_chart(self):
        module = inspect.getmodule(nput.inverse_transformation)
        first = np.eye(8)[:, :2]
        second = np.zeros((8, 8, 2))
        second[3, 3, 0] = 1
        second[4, 4, 1] = 1
        with mock.patch.object(module, '_inverse_transformation_terms',
                               wraps=module._inverse_transformation_terms) as recurrence:
            result = nput.constrained_coordinate_derivatives([first, second, 0, 0])
        self.assertEqual(recurrence.call_count, 1)
        arguments = recurrence.call_args.args
        self.assertEqual(arguments[0][0].shape, (8, 2))
        self.assertEqual(arguments[0][1].shape, (8, 8, 2))
        self.assertTrue(callable(arguments[3]))
        self.assertEqual(result[-1].shape, (6, 6, 6, 6, 8))

    def test_constraint_provider_shapes_and_missing_orders(self):
        q = np.ones((2, 3))
        def scalar(x, order=0):
            return [np.sum(x, axis=-1), np.ones_like(x)] + [0] * max(0, order - 1)
        jet = nput.constraint_expansion(scalar, q, order=3)
        self.assertEqual([t.shape for t in jet[:2]], [(2, 1), (2, 3, 1)])
        self.assertEqual(jet[2:], [0, 0])
        with self.assertRaisesRegex(ValueError, 'every requested'):
            nput.constraint_expansion(lambda x, order: [0], q, order=2)
        with self.assertRaisesRegex(ValueError, 'positive requested order'):
            nput.constrained_coordinate_derivatives([np.eye(3)], order=2)
        with self.assertRaisesRegex(ValueError, 'positive'):
            nput.constrained_coordinate_derivatives([np.eye(3)], metric=[1., 0., 1.])
        with self.assertRaisesRegex(ValueError, 'symmetric'):
            nput.constrained_coordinate_derivatives([np.eye(2)], metric=[[1., 1.], [0., 1.]])
        with self.assertRaisesRegex(ValueError, 'real'):
            nput.constrained_coordinate_derivatives([np.array([[1.j]])])

    def test_composed_functions_include_mixed_chain_rule_terms(self):
        module = inspect.getmodule(PolynomialFunction)
        x2 = PolynomialFunction.from_coefficients([np.zeros(1), np.ones((1, 1))], center=np.zeros(1), inds=[0])
        y2 = PolynomialFunction.from_coefficients([np.zeros(1), np.ones((1, 1))], center=np.zeros(1), inds=[2])
        function = module.FunctionComposition(self.product(), [x2, y2])
        q = np.array([[2., 1., 3.], [.3, -.2, .4]])
        jet = function(q, order=4)
        for degree, actual in enumerate(jet):
            expected = np.zeros((2,) + (3,) * degree)
            import itertools
            for slots in itertools.product(range(3), repeat=degree):
                counts = [slots.count(i) for i in range(3)]
                if counts[1] or counts[0] > 2 or counts[2] > 2:
                    continue
                value = (math.factorial(2) / math.factorial(2 - counts[0]) * q[:, 0] ** (2 - counts[0])
                         * math.factorial(2) / math.factorial(2 - counts[2]) * q[:, 2] ** (2 - counts[2]))
                expected[(slice(None),) + slots] = value
            np.testing.assert_allclose(actual, expected, atol=2.e-13)

    @staticmethod
    def product():
        return PolynomialFunction.from_coefficients(
            [np.zeros(2), np.array([[0., .5], [.5, 0.]])], center=np.zeros(2), ref=0.)

    @staticmethod
    def native_last(q, order=0):
        result = [q[..., -1]]
        if order:
            gradient = np.zeros_like(q)
            gradient[..., -1] = 1
            result += [gradient] + [0] * (order - 1)
        return result

    def test_polynomial_values_and_derivatives_do_not_depend_on_requested_order(self):
        function = self.product()
        q = np.array([[2., 3.], [4., 5.]])
        for order in range(7):
            jet = function(q, order=order)
            np.testing.assert_allclose(jet[0], [6., 20.])
            if order:
                np.testing.assert_allclose(jet[1], q[..., ::-1])
            if order > 1:
                np.testing.assert_allclose(jet[2], np.broadcast_to([[0., 1.], [1., 0.]], (2, 2, 2)))
            for tensor in jet[3:]:
                np.testing.assert_array_equal(tensor, 0)
        function = PolynomialFunction.from_coefficients(
            [np.zeros(1), np.zeros((1, 1)), np.ones((1, 1, 1)), 2*np.ones((1, 1, 1, 1))],
            center=np.array([.2]), ref=3.)
        q = np.array([[-.3], [1.1]])
        v = q[:, 0] - .2
        expected = [3 + v**3 + 2*v**4, 3*v**2 + 8*v**3,
                    6*v + 24*v**2, 6 + 48*v, np.full(2, 48.), np.zeros(2), np.zeros(2)]
        for order in range(7):
            for degree, term in enumerate(function(q, order=order)):
                np.testing.assert_allclose(term if np.isscalar(term) else term.reshape(2), expected[degree], atol=4.e-14)

    def test_coordinate_function_interface_and_pooled_zmatrix_constraints(self):
        q = np.array([1.1, 1.3, 1.7, 1.2, 1.9, .7])
        ordering = co.chain_zmatrix(4)
        target = co.ZMatrixCoordinateConversion(ordering, [(0, 1, 3)])
        geometry = co.ZMatrixCoordinateConversion(ordering, [(0, 3), (0, 2)])
        constraint = CoordinateFunction(geometry, self.product())
        # Output is the square of a different derived internal, so this also
        # exercises pooling across two distinct canonicalized converters.
        square = PolynomialFunction.from_coefficients([np.zeros(1), np.ones((1, 1))], center=np.zeros(1))
        function = CoordinateFunction(target, square)
        module = inspect.getmodule(co.ZMatrixCoordinateConversion)
        original = module._ZMatrixCoordinateDerivatives.evaluate
        with mock.patch.object(module._ZMatrixCoordinateDerivatives, 'evaluate', autospec=True,
                               side_effect=original) as evaluations, \
             mock.patch.object(co, 'zmatrix_to_cartesian', side_effect=AssertionError('Cartesian intermediate')), \
             mock.patch.object(nput, 'internal_conversion_function', side_effect=AssertionError('Cartesian derivatives')):
            result, info = function.constrained_expansion(q, [constraint, self.native_last], order=4, return_info=True)
        self.assertEqual(evaluations.call_count, 1)
        self.assertEqual(info['tangent_dimension'], 4)
        self.assertAlmostEqual(result[0], function.get_expansion(q, order=0)[0])
        chart = info['transformation']
        self.assertResiduals(chart, constraint.get_constraint_expansion(q, order=4)[1:])
        self.assertResiduals(chart, nput.constraint_expansion(self.native_last, q, order=4)[1:])
        transformed = function.get_expansion(q, order=4, transformation=chart)
        for a, b in zip(result, transformed):
            np.testing.assert_allclose(a, b, atol=2.e-10)

    def test_frozen_omitted_internals_and_nested_batches(self):
        q = np.array([1.1, 1.3, 1.7, 1.2, 1.9, .7])
        conversion = co.ZMatrixCoordinateConversion(co.chain_zmatrix(4), [(0, 3), (0, 2), (0, 1, 3)])
        batch = np.broadcast_to(q, (2, 2, 6)).copy()
        batch[1, 1, -1] += .1
        result, info = conversion.constrained_expansion(batch, [(0, 3)], order=3, return_info=True)
        self.assertEqual(info['tangent_dimension'], 5)
        for degree, tensor in enumerate(result[1:], 1):
            self.assertEqual(tensor.shape, (2, 2) + (5,) * degree + (3,))
            np.testing.assert_allclose(tensor[..., 0], 0, atol=3.e-10)

    def test_function_constraint_itself_is_constant_to_fourth_order(self):
        q = np.array([1.1, 1.3, 1.7, 1.2, 1.9, .7])
        geometry = co.ZMatrixCoordinateConversion(co.chain_zmatrix(4), [(0, 3), (0, 2)])
        function = CoordinateFunction(geometry, self.product())
        coordinate_expansion, expected = function(q, order=4)
        np.testing.assert_allclose(function.get_expansion(q, order=4)[0], expected[0])
        with mock.patch.object(type(geometry), '__call__', side_effect=AssertionError('unused precomputed conversion')):
            reused = function.get_expansion(q, order=4, coordinate_expansion=coordinate_expansion)
        for a, b in zip(reused, expected):
            np.testing.assert_allclose(a, b, atol=2.e-13)
        constrained = function.constrained_expansion(q, function, order=4)
        for tensor in constrained[1:]:
            np.testing.assert_allclose(tensor, 0, atol=3.e-10)
        np.testing.assert_allclose(function.constrained_expansion(q, function, order=0)[0], expected[0])
        np.testing.assert_allclose(geometry.constrained_expansion(q, [(0, 3)], order=0)[0], coordinate_expansion[0])

    def test_existing_zmatrix_solver_native_derivatives_use_shared_intrinsic_core(self):
        ordering = co.chain_zmatrix(4)
        matrix = np.array([[1.1, 0., 0.], [1.3, 1.7, 0.], [1.2, 1.9, .7]])
        module = inspect.getmodule(co.zmatrix_indices)
        solver = module._ZMatrixConstraintSolver(matrix, ordering, {(0, 3): {'fixed': True}})
        with mock.patch.object(solver, '_cartesians', side_effect=AssertionError('Cartesian derivative intermediate')), \
             mock.patch.object(nput, 'constrained_coordinate_derivatives',
                               wraps=nput.constrained_coordinate_derivatives) as core:
            derivatives, info = solver.derivatives(matrix, 3)
        self.assertEqual(core.call_count, 1)
        self.assertEqual(info['constraint_derivative_backend'], 'internal')
        slots = solver.slots
        selected = [t.reshape((matrix.size,) * degree + (matrix.size,))[
                        np.ix_(*([slots] * (degree + 1)))]
                    for degree, t in enumerate(derivatives, 1)]
        q = matrix.ravel()[slots]
        conversion = co.ZMatrixCoordinateConversion(ordering, [(0, 3)])
        self.assertResiduals(selected, conversion(q, order=3)[1:])


if __name__ == '__main__':
    unittest.main()
