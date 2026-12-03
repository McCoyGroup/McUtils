"""Analytic constrained Z-matrix projection, including a real 18-crown-6."""
import inspect
import json
from pathlib import Path
import unittest
from unittest import mock

import numpy as np
from McUtils import Coordinerds as co, Numputils as nput
from McUtils import Zachary


class ConstrainedZMatrixTests(unittest.TestCase):
    xyz = np.array([[0., 0., 0.], [1.4, 0., 0.], [1.8, 1.3, 0.],
                    [2.1, 1.8, 1.2], [1.2, 2.6, 1.4], [.2, 1.9, .8]])

    def setUp(self):
        self.ordering = co.chain_zmatrix(6)
        self.z = co.cartesian_to_zmatrix(self.xyz, self.ordering)

    def coordinates(self, values=None, ordering=None, **opts):
        return co.CoordinateSet(
            self.z.coords if values is None else values, co.ZMatrixCoordinates,
            converter_options=dict(ordering=self.ordering if ordering is None else ordering,
                                   origins=self.z.origins, axes=self.z.axes, **opts)
        )

    def assert_constraints(self, values, ordering, constraints, use_rad=True):
        xyz = co.zmatrix_to_cartesian(values, ordering=ordering, use_rad=use_rad)
        actual = co.InternalSpec(list(constraints), canonicalize=False).get_expansion(xyz, order=0)[0]
        for (c, expected), observed in zip(constraints.items(), actual):
            difference = observed - (expected if use_rad or len(c) == 2 else np.deg2rad(expected))
            if len(c) == 4:
                difference = (difference + np.pi) % (2 * np.pi) - np.pi
            self.assertLess(abs(difference), 2.e-8, (c, observed, expected))

    def test_closure_with_fixed_and_bounded_native_values(self):
        source = self.coordinates()
        before = np.array(source)
        constraints = {(0, 5): 1.5, (0, 1): {'fixed': True},
                       (2, 1, 0): {'delta_bounds': (-.01, .01)}}
        with mock.patch.object(Zachary, 'FiniteDifferenceDerivative',
                               side_effect=AssertionError('solver used finite differences')):
            solved = source.convert(co.ZMatrixCoordinates, constraints=constraints)
        info = solved.converter_options['constraint_result']
        self.assertTrue(info['converged'])
        self.assertLess(info['optimality'], 1.e-6)
        self.assertEqual(solved[0, 0], before[0, 0])
        self.assertLessEqual(abs(solved[1, 1] - before[1, 1]), .01 + 1.e-12)
        np.testing.assert_array_equal(source, before)
        np.testing.assert_array_equal(solved.converter_options['ordering'], self.ordering)
        self.assertNotIn('constraints', solved.converter_options)
        self.assert_constraints(solved, self.ordering, {(0, 5): 1.5})

    def test_public_constraint_operation_and_embedding_reference_hook(self):
        constraints = {(0, 5): 1.5, (0, 1): {'fixed': True}}
        callbacks = []

        def reference(values):
            callbacks.append(np.array(values))
            return co.zmatrix_to_cartesian(values, self.ordering,
                                            origins=self.z.origins, axes=self.z.axes)

        values, options = co.ZMatrixCoordinates.constrain_coords(
            self.z.coords, ordering=self.ordering, constraints=constraints,
            reference_coordinates=reference
        )
        self.assertEqual(callbacks, [])
        projected, local = co.ZMatrixCoordinates.constrain_coords(
            self.z.coords, ordering=self.ordering, constraints=constraints,
            reference_coordinates=reference, order=[1, 2], derivative_kind='cartesian'
        )
        self.assertEqual(len(callbacks), 1)
        np.testing.assert_allclose(callbacks[0], projected, atol=1.e-12)
        np.testing.assert_allclose(values, projected, atol=1.e-12)
        self.assertTrue(options['constraint_result']['converged'])
        self.assertEqual(len(local['derivs']), 2)
        cartesian_reference = local['constraint_result']['cartesians']
        expansion = co.InternalSpec(list(constraints)).get_expansion(
            cartesian_reference, order=2, orthogonalize=False
        )
        tensors = [e.reshape((values.size,) * n + (cartesian_reference.size,))
                   for n, e in enumerate(local['derivs'], 1)]
        for residual in nput.tensor_reexpand(tensors, expansion[1:], 2):
            np.testing.assert_allclose(residual, 0., atol=2.e-9)

    def test_chain_rule_matches_independent_numerical_check(self):
        module = inspect.getmodule(co.zmatrix_indices)
        constraints = {(0, 5): 1.5, (1, 4, 5): 1.2, (0, 2, 3, 5): .3}
        for degrees in (False, True):
            values = np.array(self.z.coords)
            supplied = dict(constraints)
            if degrees:
                values[:, 1:] = np.rad2deg(values[:, 1:])
                supplied = {c: v if len(c) == 2 else np.rad2deg(v) for c, v in supplied.items()}
            solver = module._ZMatrixConstraintSolver(values, self.ordering, supplied, use_rad=not degrees)
            u = np.zeros(len(solver.free))
            jacobian = solver._evaluate(u)[2]
            numerical = np.zeros_like(jacobian)
            for j in range(len(u)):
                delta = np.zeros_like(u)
                delta[j] = 1.e-5
                numerical[:, j] = (solver._evaluate(u + delta)[1] - solver._evaluate(u - delta)[1]) / 2.e-5
            np.testing.assert_allclose(jacobian, numerical, atol=2.e-8, rtol=2.e-8)

    def test_conversion_entry_points_and_batch(self):
        constraints = {(0, 5): 1.5}
        projected = self.coordinates().convert(co.ZMatrixCoordinates, constraints=constraints)
        expected = co.zmatrix_to_cartesian(projected, self.ordering,
                                           origins=self.z.origins, axes=self.z.axes)
        result = self.coordinates().convert(co.CartesianCoordinates3D, constraints=constraints)
        np.testing.assert_allclose(result, expected, atol=1.e-10)
        low, _ = co.convert_zmatrix_to_cartesians(
            self.z.coords, ordering=self.ordering, origins=self.z.origins, axes=self.z.axes,
            constraints=constraints
        )
        np.testing.assert_allclose(low, expected, atol=1.e-10)
        np.testing.assert_allclose(co.zmatrix_to_cartesian(
            self.z.coords, self.ordering, self.z.origins, self.z.axes, constraints=constraints
        ), expected, atol=1.e-10)
        extracted = co.CoordinateSet(self.xyz, co.CartesianCoordinates3D).convert(
            co.ZMatrixCoordinates, ordering=self.ordering, constraints=constraints
        )
        np.testing.assert_allclose(extracted, projected, atol=1.e-10)
        low, _ = co.convert_cartesian_to_zmatrix(self.xyz, ordering=self.ordering, constraints=constraints)
        np.testing.assert_allclose(low, projected, atol=1.e-10)
        many = self.coordinates(np.stack([self.z.coords, self.z.coords])).convert(
            co.ZMatrixCoordinates, constraints=constraints
        )
        np.testing.assert_allclose(many, np.stack([projected, projected]), atol=1.e-10)
        extracted = co.CoordinateSet(np.stack([self.xyz, self.xyz]), co.CartesianCoordinates3D).convert(
            co.ZMatrixCoordinates, ordering=self.ordering, constraints=constraints
        )
        np.testing.assert_allclose(extracted, many, atol=1.e-10)
        for target in (co.ZMatrixCoordinates, co.CartesianCoordinates3D):
            nested = self.coordinates(np.broadcast_to(self.z.coords, (2, 2) + self.z.coords.shape)).convert(
                target, constraints=constraints
            )
            self.assertEqual(nested.converter_options['constraint_result'].shape, (2, 2))
            expected_values = projected if target is co.ZMatrixCoordinates else expected
            np.testing.assert_allclose(nested, np.broadcast_to(expected_values, (2, 2) + expected_values.shape), atol=1.e-10)

    def test_degrees_and_atom_permutations(self):
        constraints = {(0, 5): 1.5, (0, 2, 3, 5): 1.0}
        radians = self.coordinates().convert(co.ZMatrixCoordinates, constraints=constraints)
        values = self.z.coords.copy()
        values[:, 1:] = np.rad2deg(values[:, 1:])
        degrees = self.coordinates(values, use_rad=False).convert(
            co.ZMatrixCoordinates,
            constraints={c: v if len(c) == 2 else np.rad2deg(v) for c, v in constraints.items()}
        )
        degrees = np.array(degrees)
        degrees[:, 1:] = np.deg2rad(degrees[:, 1:])
        np.testing.assert_allclose(degrees, radians, atol=2.e-8)
        permutation = np.array([3, 5, 1, 4, 0, 2])
        order = co.reindex_zmatrix(self.ordering, permutation)
        permuted = self.coordinates(ordering=order).convert(
            co.ZMatrixCoordinates,
            constraints={tuple(permutation[list(c)]): v for c, v in constraints.items()}
        )
        np.testing.assert_allclose(permuted, radians, atol=2.e-8)
        reduced = np.array(self.ordering)[1:, 1:]
        result = self.coordinates(ordering=reduced).convert(co.ZMatrixCoordinates, constraints=constraints)
        np.testing.assert_allclose(result, radians, atol=2.e-8)

    def test_known_triangle_solution_and_infeasible_constraints(self):
        order = co.chain_zmatrix(3)
        values = np.array([[1., 0., 0.], [1., 1.3, 0.]])
        source = co.CoordinateSet(values, co.ZMatrixCoordinates, converter_options={'ordering': order})
        constraints = {(0, 1): {'fixed': True}, (1, 2): {'fixed': True}, (0, 2): 1.}
        result = source.convert(co.ZMatrixCoordinates, constraints=constraints)
        self.assertAlmostEqual(result[1, 1], np.pi / 3, places=8)
        constant = source.convert(co.ZMatrixCoordinates, constraints=constraints, order=2)
        for derivative in constant.converter_options['derivs']:
            np.testing.assert_array_equal(derivative, 0.)
        for target in (3.,):
            impossible = dict(constraints, **{})
            impossible[(0, 2)] = target
            with self.assertRaisesRegex(ValueError, 'constraint solve failed'):
                source.convert(co.ZMatrixCoordinates, constraints=impossible)
            failed = source.convert(co.ZMatrixCoordinates, constraints=impossible,
                                    constraint_options={'raise_on_failure': False})
            self.assertFalse(failed.converter_options['constraint_result']['converged'])

    def test_angular_wrap_and_intersected_native_bounds(self):
        values = np.array(self.z.coords)
        values[2, 2] = np.deg2rad(-179.)
        source = self.coordinates(values)
        result = source.convert(co.ZMatrixCoordinates,
                                constraints={(3, 2, 1, 0): np.deg2rad(179.)})
        delta = result[2, 2] - values[2, 2]
        self.assertAlmostEqual(delta, np.deg2rad(-2.), places=10)
        unchanged = source.convert(co.ZMatrixCoordinates, constraints={
            (3, 2, 1, 0): {'bounds': (np.deg2rad(170.), np.deg2rad(-170.))}
        })
        np.testing.assert_array_equal(unchanged, values)
        result = source.convert(co.ZMatrixCoordinates, constraints={
            (0, 1): {'bounds': (1.0, 1.3), 'delta_bounds': (-.2, .2)}
        })
        self.assertEqual(result[0, 0], 1.3)

    def test_redundant_and_conflicting_equalities(self):
        constraints = {(0, 5): 1.5, (5, 0): 1.5}
        result = self.coordinates().convert(co.ZMatrixCoordinates, constraints=constraints)
        self.assertTrue(result.converter_options['constraint_result']['converged'])
        constraints[(5, 0)] = 1.6
        with self.assertRaisesRegex(ValueError, 'contradictory'):
            self.coordinates().convert(co.ZMatrixCoordinates, constraints=constraints)
        with self.assertRaisesRegex(ValueError, 'contradictory'):
            self.coordinates().convert(co.ZMatrixCoordinates,
                                        constraints={(0, 1): 1., (1, 0): 2.})

    def test_invalid_inputs_and_constrained_derivative_requests(self):
        for constraints in ({(0, 99): 1.}, {(0, 0): 1.}, {(0, 5): float('nan')},
                            {(0, 1): {'bounds': (2., 1.)}}, {(0, 1): {'unknown': True}}):
            with self.subTest(constraints=constraints), self.assertRaises(ValueError):
                self.coordinates().convert(co.ZMatrixCoordinates, constraints=constraints)
        for target in (co.ZMatrixCoordinates, co.CartesianCoordinates3D):
            result = self.coordinates().convert(target, constraints={(0, 5): 1.5}, return_derivs=True)
            self.assertEqual(len(result.converter_options['derivs']), 1)
        baseline = self.coordinates().convert(co.CartesianCoordinates3D)
        np.testing.assert_allclose(baseline, self.xyz, atol=1.e-12)
        invalid_ordering = np.array(self.ordering)
        invalid_ordering[3, 1] = 5
        with self.assertRaises(ValueError):
            self.coordinates(ordering=invalid_ordering).convert(co.ZMatrixCoordinates, constraints={(0, 5): 1.5})

    def test_constraint_curvature_is_removed_through_third_order(self):
        constraints = {(0, 5): 1.5, (0, 1): {'fixed': True}}
        source = self.coordinates()
        with mock.patch.object(Zachary, 'FiniteDifferenceDerivative',
                               side_effect=AssertionError('local derivatives used finite differences')):
            solved = source.convert(co.CartesianCoordinates3D, constraints=constraints, order=3)
        expansion = co.InternalSpec(list(constraints), canonicalize=False).get_expansion(
            solved, order=3, orthogonalize=False
        )
        tensors = [e.reshape((source.size,) * n + (solved.size,))
                   for n, e in enumerate(solved.converter_options['derivs'], 1)]
        for residual in nput.tensor_reexpand(tensors, expansion[1:], 3):
            np.testing.assert_allclose(residual, 0., atol=2.e-9)
        linear_only = nput.tensor_reexpand(tensors[:1], expansion[1:], [2])[0]
        self.assertGreater(np.max(np.abs(linear_only)), 1.e-3)
        direction = np.random.default_rng(372).normal(size=source.size)
        direction /= np.linalg.norm(direction)
        directional = []
        for n, tensor in enumerate(tensors, 1):
            for _ in range(n):
                tensor = np.tensordot(direction, tensor, axes=[0, 0])
            directional.append(tensor.reshape(solved.shape))
        errors = []
        for step in (.03, .015):
            linear = solved + step * directional[0]
            curved = linear + step ** 2 / 2 * directional[1] + step ** 3 / 6 * directional[2]
            spec = co.InternalSpec(list(constraints), canonicalize=False)
            linear_error = np.max(np.abs(spec.get_expansion(linear, order=0)[0] - expansion[0]))
            curved_error = np.max(np.abs(spec.get_expansion(curved, order=0)[0] - expansion[0]))
            self.assertGreater(linear_error, 100 * curved_error)
            errors.append(curved_error)
        self.assertGreater(errors[0], 8 * errors[1])

    def test_derivative_reference_is_solved_and_fixed_values_are_constant(self):
        source = self.coordinates()
        constraints = {(0, 5): 1.5}
        result = source.convert(co.ZMatrixCoordinates, constraints=constraints, order=2)
        repeated = self.coordinates(np.array(result)).convert(
            co.ZMatrixCoordinates, constraints=constraints, order=2
        )
        self.assertEqual(result.converter_options['constraint_result']['derivative_reference'], 'solved')
        for a, b in zip(result.converter_options['derivs'], repeated.converter_options['derivs']):
            np.testing.assert_allclose(a, b, atol=2.e-9)
        for restriction in ({'fixed': True}, {'delta_bounds': (-.2, -.1)}):
            fixed = source.convert(co.ZMatrixCoordinates, constraints={(0, 1): restriction}, order=2)
            for n, e in enumerate(fixed.converter_options['derivs'], 1):
                flat = e.reshape((source.size,) * n + (source.size,))
                np.testing.assert_array_equal(flat[..., 0], 0.)
                np.testing.assert_array_equal(flat[0], 0.)

    def test_local_derivative_units_permutations_and_jacobian_api(self):
        source = self.coordinates()
        constraints = {(0, 5): 1.5, (0, 1): {'fixed': True}}
        radians = source.convert(co.CartesianCoordinates3D, constraints=constraints, order=2)
        values = np.array(self.z.coords)
        values[:, 1:] = np.rad2deg(values[:, 1:])
        degrees = self.coordinates(values, use_rad=False).convert(
            co.CartesianCoordinates3D, constraints=constraints, order=2
        )
        factors = np.tile([1., np.pi / 180, np.pi / 180], len(values))
        for n, (a, b) in enumerate(zip(radians.converter_options['derivs'], degrees.converter_options['derivs']), 1):
            expected = a.reshape((source.size,) * n + (radians.size,)).copy()
            for axis in range(n):
                expected *= factors.reshape((1,) * axis + (source.size,) + (1,) * (n - axis))
            np.testing.assert_allclose(b.reshape(expected.shape), expected, atol=2.e-9)
        permutation = np.array([3, 5, 1, 4, 0, 2])
        order = co.reindex_zmatrix(self.ordering, permutation)
        permuted = self.coordinates(ordering=order).convert(
            co.CartesianCoordinates3D,
            constraints={tuple(permutation[list(c)]): v for c, v in constraints.items()}, order=2
        )
        for a, b in zip(radians.converter_options['derivs'], permuted.converter_options['derivs']):
            np.testing.assert_allclose(a, b[..., permutation, :], atol=2.e-9)
        jacobians = source.jacobian(co.CartesianCoordinates3D, order=[1, 2],
                                   converter_options={'constraints': constraints}, allow_fd=False)
        for a, b in zip(jacobians, radians.converter_options['derivs']):
            np.testing.assert_allclose(a, b, atol=2.e-9)

    def test_cartesian_to_zmatrix_curvature_against_triangle_identity(self):
        order = co.chain_zmatrix(3)
        values = np.array([[1., 0., 0.], [1., 1.3, 0.]])
        xyz = co.zmatrix_to_cartesian(values, order)
        result = co.CoordinateSet(xyz, co.CartesianCoordinates3D).convert(
            co.ZMatrixCoordinates, ordering=order,
            constraints={(0, 1): {'fixed': True}, (0, 2): 1.}, order=2
        )
        a, b, theta = result[0, 0], result[1, 0], result[1, 1]
        gradient = np.array([2 * a - 2 * b * np.cos(theta), 2 * b - 2 * a * np.cos(theta),
                             2 * a * b * np.sin(theta)])[:, np.newaxis]
        hessian = np.array([[2., -2 * np.cos(theta), 2 * b * np.sin(theta)],
                            [-2 * np.cos(theta), 2., 2 * a * np.sin(theta)],
                            [2 * b * np.sin(theta), 2 * a * np.sin(theta), 2 * a * b * np.cos(theta)]])[..., np.newaxis]
        native = [e.reshape((xyz.size,) * n + (values.size,))[..., [0, 3, 4]]
                  for n, e in enumerate(result.converter_options['derivs'], 1)]
        for residual in nput.tensor_reexpand(native, [gradient, hessian], 2):
            np.testing.assert_allclose(residual, 0., atol=2.e-9)

    def test_inactive_bounds_leave_the_local_chart_free(self):
        result = self.coordinates().convert(co.ZMatrixCoordinates,
                                            constraints={(0, 5): {'bounds': (1., 3.)}}, order=2)
        slots = np.delete(np.arange(result.size), [1, 2, 5])
        first, second = result.converter_options['derivs']
        np.testing.assert_allclose(first.reshape(result.size, result.size)[np.ix_(slots, slots)],
                                   np.eye(len(slots)), atol=2.e-9)
        np.testing.assert_allclose(second, 0., atol=2.e-9)
        bound = self.coordinates().convert(co.CartesianCoordinates3D,
                                           constraints={(0, 5): {'bounds': (1.3, 1.5)}}, order=2)
        expansion = co.InternalSpec([(0, 5)]).get_expansion(bound, order=2, orthogonalize=False)
        tensors = [e.reshape((self.z.coords.size,) * n + (bound.size,))
                   for n, e in enumerate(bound.converter_options['derivs'], 1)]
        for residual in nput.tensor_reexpand(tensors, expansion[1:], 2):
            np.testing.assert_allclose(residual, 0., atol=2.e-9)

    def test_inverse_expansion_retains_only_selected_coordinate_axes(self):
        forward = [np.array([[2., .3], [-.2, 1.5]]),
                   np.array([[[.4, .2], [.2, -.1]], [[.2, -.1], [.1, .3]]]),
                   np.full((2, 2, 2, 2), .02)]
        full = nput.inverse_transformation(forward, order=3)
        for selected in ([1], [1, 0]):
            for supplied in (None, full[:2]):
                subset = nput.inverse_transformation(forward, order=3, reverse_expansion=supplied,
                                                     coordinate_selection=selected)
                for n, (a, b) in enumerate(zip(full, subset), 1):
                    np.testing.assert_allclose(b, a[np.ix_(*([selected] * n + [np.arange(2)]))], atol=1.e-12)

    def test_nested_batches_preserve_local_derivative_axes(self):
        constraints = {(0, 5): 1.5, (0, 1): {'fixed': True}}
        for source_system, target, values in (
                (co.ZMatrixCoordinates, co.ZMatrixCoordinates, self.z.coords),
                (co.ZMatrixCoordinates, co.CartesianCoordinates3D, self.z.coords),
                (co.CartesianCoordinates3D, co.ZMatrixCoordinates, self.xyz)):
            source = co.CoordinateSet(values, source_system, converter_options={'ordering': self.ordering})
            single = source.convert(target, constraints=constraints, order=2)
            batch = co.CoordinateSet(np.broadcast_to(values, (2, 2) + values.shape), source_system,
                                     converter_options={'ordering': self.ordering})
            result = batch.convert(target, constraints=constraints, order=2)
            for n, (a, b) in enumerate(zip(single.converter_options['derivs'], result.converter_options['derivs']), 1):
                self.assertEqual(b.shape, (2, 2) + values.shape * n + single.shape)
                np.testing.assert_allclose(b, np.broadcast_to(a, (2, 2) + a.shape), atol=2.e-9)
            jacobians = batch.jacobian(target, order=[1, 2],
                                      converter_options={'constraints': constraints}, allow_fd=False)
            for a, b in zip(jacobians, result.converter_options['derivs']):
                np.testing.assert_allclose(a, b, atol=2.e-9)

    def test_redundancy_beyond_reversed_specs_and_backend_selection(self):
        order = co.chain_zmatrix(3)
        values = np.array([[1., 0., 0.], [1., 1.3, 0.]])
        source = co.CoordinateSet(values, co.ZMatrixCoordinates, converter_options={'ordering': order})
        # With both native lengths fixed, these distinct closure coordinates
        # provide two consistent equations for the one remaining bend.
        constraints = {(0, 1): {'fixed': True}, (1, 2): {'fixed': True},
                       (0, 2): 1., (0, 2, 1): np.pi / 3}
        for method in ('slsqp', 'trust-constr'):
            result = source.convert(co.ZMatrixCoordinates, constraints=constraints,
                                    constraint_options={'method': method})
            self.assertAlmostEqual(result[1, 1], np.pi / 3, places=8)
            self.assertTrue(result.converter_options['constraint_result']['converged'])

    def test_geometric_bounds_and_reference_relative_restrictions(self):
        original_distance = np.linalg.norm(self.xyz[0] - self.xyz[5])
        source = self.coordinates()
        for settings, expected in (({'bounds': (1.3, 1.5)}, 1.5),
                                   ({'delta_bounds': (-.1, -.05)}, original_distance - .05)):
            solved = source.convert(co.ZMatrixCoordinates, constraints={(0, 5): settings})
            self.assert_constraints(solved, self.ordering, {(0, 5): expected})
            self.assertTrue(solved.converter_options['constraint_result']['converged'])
        solved = source.convert(co.ZMatrixCoordinates, constraints={
            (0, 5): {'fixed': True}, (0, 1): 1.5
        })
        self.assert_constraints(solved, self.ordering, {(0, 5): original_distance, (0, 1): 1.5})

    def test_metric_is_invariant_to_length_units(self):
        result = self.coordinates().convert(co.ZMatrixCoordinates, constraints={(0, 5): 1.5})
        scaled = np.array(self.z.coords)
        scaled[:, 0] *= 10.
        changed_units = self.coordinates(scaled).convert(co.ZMatrixCoordinates, constraints={(0, 5): 15.})
        changed_units = np.array(changed_units)
        changed_units[:, 0] /= 10.
        np.testing.assert_allclose(changed_units, result, atol=2.e-8)

    def crown_case(self, full_molecule, derivative_order=0):
        data = json.loads((Path(__file__).parent / 'TestData/18_crown_6.json').read_text())
        xyz = np.array(data['coords'])
        if full_molecule:
            order = data['zmatrix']
            bonds = data['bonds']
        else:
            xyz = xyz[:18]
            order = co.chain_zmatrix(18)
            bonds = [[i, (i + 1) % 18] for i in range(18)]
        reference = co.cartesian_to_zmatrix(xyz, order)
        native = co.extract_zmatrix_internals(order, canonicalize=False)
        closure = [c for c in co.extract_zmatrix_constraints(
            order, bonds, include_angles=True, include_dihedrals=True
        ) if all(a < 18 for a in c)]
        targets = co.InternalSpec(closure, canonicalize=False).get_expansion(xyz, order=0)[0]
        constraints = dict(zip(closure, targets))
        constraints.update({c: {'fixed': True} for c in native if len(c) < 4})
        perturbed = np.array(reference.coords)
        perturbed[2:, 2] += np.random.default_rng(8273).normal(0., .015, len(perturbed) - 2)
        source = co.CoordinateSet(perturbed, co.ZMatrixCoordinates,
                                  converter_options={'ordering': order})
        before = np.array(source)
        with mock.patch.object(Zachary, 'FiniteDifferenceDerivative',
                               side_effect=AssertionError('solver used finite differences')):
            solved = source.convert(co.ZMatrixCoordinates, constraints=constraints, order=derivative_order)
        info = solved.converter_options['constraint_result']
        self.assertTrue(info['converged'])
        self.assertGreater(info['iterations'], 0)
        self.assertLess(info['optimality'], 1.e-6)
        self.assertGreaterEqual(len(closure), 6)
        known_feasible_change = (reference.coords[2:, 2] - perturbed[2:, 2] + np.pi) % (2 * np.pi) - np.pi
        self.assertLessEqual(info['displacement_norm'], np.linalg.norm(known_feasible_change) + 1.e-8)
        np.testing.assert_array_equal(source, before)
        np.testing.assert_array_equal(solved[:, :2], before[:, :2])
        self.assert_constraints(solved, order, dict(zip(closure, targets)))
        return solved, order, closure, targets

    def test_18_crown_6_ring(self):
        self.crown_case(False)

    def test_18_crown_6_full_42_atom_molecule(self):
        self.crown_case(True)

    def test_18_crown_6_full_42_atom_constraint_curvature(self):
        solved, ordering, closure, targets = self.crown_case(True, derivative_order=2)
        self.assertLess(max(solved.converter_options['constraint_result']['constraint_derivative_errors']), 2.e-8)
        direction = np.zeros(solved.shape)
        direction[2:, 2] = np.random.default_rng(217).normal(size=len(solved) - 2)
        direction /= np.linalg.norm(direction)
        first, second = solved.converter_options['derivs']
        d1 = np.tensordot(direction.ravel(), first.reshape(solved.size, solved.size), axes=[0, 0])
        d2 = np.einsum('i,j,ijk->k', direction.ravel(), direction.ravel(),
                       second.reshape((solved.size,) * 3))
        reference = co.InternalSpec(closure, canonicalize=False)
        baseline = reference.get_expansion(co.zmatrix_to_cartesian(solved, ordering), order=0)[0]
        errors = []
        for step in (.05, .025):
            linear = np.array(solved) + step * d1.reshape(solved.shape)
            curved = linear + step ** 2 / 2 * d2.reshape(solved.shape)
            values = reference.get_expansion(co.zmatrix_to_cartesian(curved, ordering), order=0)[0]
            linear_values = reference.get_expansion(co.zmatrix_to_cartesian(linear, ordering), order=0)[0]
            difference, linear_difference = values - baseline, linear_values - baseline
            angular = np.array([len(c) == 4 for c in closure])
            difference[angular] = (difference[angular] + np.pi) % (2 * np.pi) - np.pi
            linear_difference[angular] = (linear_difference[angular] + np.pi) % (2 * np.pi) - np.pi
            error = np.max(np.abs(difference))
            self.assertGreater(np.max(np.abs(linear_difference)), 5 * error)
            errors.append(error)
        self.assertGreater(errors[0], 5 * errors[1])

    def test_constraint_jacobian_omits_only_reference_independent_rows(self):
        module = inspect.getmodule(co.extract_zmatrix_internals)
        xyz = np.concatenate([self.xyz, [[3.0, 2.0, 1.0]]])
        ordering = co.chain_zmatrix(7)
        source = co.cartesian_to_zmatrix(xyz, ordering)
        target = float(nput.pts_norms(xyz[6], xyz[5])) + .02
        solver = module._ZMatrixConstraintSolver(
            source.coords, ordering, {(0, 5): 1.5, (6, 5): target}
        )
        outside = np.flatnonzero([c[0] == 6 for c in solver.native_coords])
        self.assertTrue(len(outside) == 3)
        self.assertFalse(np.isin(outside, solver.geometry_native_indices).any())
        # Only the explicitly fixed distance is removed from optimization.
        self.assertTrue(np.isin(outside[1:], solver.free).all())
        values, jacobian = solver._geometry(solver.q0)
        np.testing.assert_array_equal(jacobian[:, outside], 0.)
        perturbed = solver.q0.copy()
        perturbed[outside[1:]] += .001
        np.testing.assert_allclose(solver._geometry(perturbed)[0], values, atol=1.e-13)
        matrix, info = solver.solve()
        self.assertTrue(info['converged'])
        self.assert_constraints(matrix, ordering, {(0, 5): 1.5, (6, 5): target})

    def test_stationarity_certificate_avoids_unnecessary_secondary_optimizer(self):
        module = inspect.getmodule(co.extract_zmatrix_internals)
        native = co.extract_zmatrix_internals(self.ordering, canonicalize=False)
        restrictions = {c: {'delta_bounds': (-3.e-5, 3.e-5) if len(c) == 2 else (-.1, .1)}
                        for c in native}
        target = float(nput.pts_norms(self.xyz[0], self.xyz[5])) + .02
        restrictions[(0, 5)] = target
        solver = module._ZMatrixConstraintSolver(self.z.coords, self.ordering, restrictions)
        with mock.patch('scipy.optimize.lsq_linear', side_effect=AssertionError('unneeded dual iteration')):
            matrix, info = solver.solve()
        self.assertTrue(info['converged'])
        self.assertLessEqual(info['optimality'], solver.optimality_tol)
        self.assert_constraints(matrix, self.ordering, {(0, 5): target})

    def test_stationarity_fallback_cannot_certify_a_nonstationary_bound(self):
        from scipy.optimize import lsq_linear
        module = inspect.getmodule(co.extract_zmatrix_internals)
        coord = tuple(self.ordering[1][:2])
        solver = module._ZMatrixConstraintSolver(
            self.z.coords, self.ordering, {coord: {'delta_bounds': (-.1, .1)}}
        )
        u = np.zeros(len(solver.free))
        index = int(np.flatnonzero(solver.free == solver.native_map[module.canonicalize_internal(coord)])[0])
        u[index] = solver.uupper[index]
        with mock.patch('scipy.optimize.lsq_linear', wraps=lsq_linear) as bounded:
            error = solver._optimality(u, np.empty(0), np.empty((0, len(u))))
        self.assertGreater(error, solver.optimality_tol)
        self.assertEqual(bounded.call_args.kwargs['method'], 'bvls')
        self.assertEqual(bounded.call_args.kwargs['max_iter'], 100)


    def test_optimizer_tolerance_is_independent_of_acceptance(self):
        module = inspect.getmodule(co.extract_zmatrix_internals)
        # Check the standard public conversion forwards the stopping option.
        with mock.patch.object(module.nput, 'scipy_minimize', wraps=module.nput.scipy_minimize) as minimize:
            solved = self.coordinates().convert(
                co.ZMatrixCoordinates, constraints={(0, 5): 1.5},
                constraint_options={'optimizer_tolerance': 1.e-10}
            )
        self.assertEqual(minimize.call_args.kwargs['tol'], 1.e-10)
        info = solved.converter_options['constraint_result']
        self.assertEqual(info['tolerances']['feasibility'], 1.e-8)
        self.assertEqual(info['tolerances']['stationarity'], 1.e-6)
        self.assertEqual(info['tolerances']['optimizer'], 1.e-10)
        self.assertEqual(info['failed_checks'], [])
        native = module._ZMatrixConstraintSolver(self.z.coords, self.ordering, {}, tol=1.e-11)
        self.assertAlmostEqual(native.optimizer_tol, 1.e-13)
        for bad in (0., -1., np.nan, np.inf):
            with self.assertRaisesRegex(ValueError, 'optimizer_tolerance'):
                module._ZMatrixConstraintSolver(self.z.coords, self.ordering, {}, optimizer_tolerance=bad)

    def test_failed_checks_explain_rejection_after_optimizer_success(self):
        module = inspect.getmodule(co.extract_zmatrix_internals)
        target = float(nput.pts_norms(self.xyz[0], self.xyz[5])) + .02
        solver = module._ZMatrixConstraintSolver(
            self.z.coords, self.ordering, {(0, 5): target}, raise_on_failure=False
        )
        # A successful optimizer status alone cannot certify unchanged, infeasible input.
        class Result:
            nit = 0
            message = 'synthetic successful stopping status'
        with mock.patch.object(module.nput, 'scipy_minimize',
                               side_effect=lambda u, *a, **k: (True, u, Result())):
            matrix, info = solver.solve()
        self.assertTrue(info['optimizer_success'])
        self.assertFalse(info['converged'])
        self.assertIn('constraints', info['failed_checks'])
        self.assertGreater(info['residuals'][(0, 5)], info['constraint_tolerances'][(0, 5)])


    def test_lazy_constraint_values_upgrade_cached_jacobian(self):
        module = inspect.getmodule(co.extract_zmatrix_internals)
        solver = module._ZMatrixConstraintSolver(self.z.coords, self.ordering, {(0, 5): 1.5})
        u = np.clip(np.zeros(len(solver.free)), solver.ulower, solver.uupper)
        local_spec = solver.local_native_spec
        with mock.patch.object(local_spec, 'get_expansion', wraps=local_spec.get_expansion) as native:
            q, values, jacobian = solver._evaluate(u, derivatives=False)
            self.assertIsNone(jacobian)
            self.assertEqual(native.call_count, 0)
            q2, values2, jacobian2 = solver._evaluate(u)
            self.assertIsNotNone(jacobian2)
            self.assertEqual(native.call_count, 1)
            np.testing.assert_array_equal(q2, q)
            np.testing.assert_allclose(values2, values, atol=1.e-14, rtol=0.)
            solver._evaluate(u)
            solver._evaluate(u, derivatives=False)
            self.assertEqual(native.call_count, 1)

    def test_slsqp_stops_at_native_acceptance_without_faking_scipy_success(self):
        module = inspect.getmodule(co.extract_zmatrix_internals)
        original = module.nput.scipy_minimize
        def optimize(*args, **kwargs):
            self.assertIn('callback', kwargs['optimizer_settings'])
            result = original(*args, **kwargs)
            # SciPy may translate the callback stop into a status-99 result.
            self.assertFalse(result[-1].success)
            self.assertEqual(result[-1].status, 99)
            return result
        with mock.patch.object(module.nput, 'scipy_minimize', side_effect=optimize):
            solved = self.coordinates().convert(co.ZMatrixCoordinates, constraints={(0, 5): 1.5})
        info = solved.converter_options['constraint_result']
        self.assertTrue(info['converged'])
        self.assertFalse(info['optimizer_success'])
        self.assertEqual(info['failed_checks'], [])
        self.assert_constraints(solved, self.ordering, {(0, 5): 1.5})

    def test_early_acceptance_rejects_bad_stationarity_and_unrelated_stop(self):
        module = inspect.getmodule(co.extract_zmatrix_internals)
        with mock.patch.object(module._ZMatrixConstraintSolver, '_optimality', return_value=.1):
            solved = self.coordinates().convert(co.ZMatrixCoordinates, constraints={(0, 5): 1.5},
                constraint_options={'raise_on_failure': False, 'max_iterations': 3})
        self.assertFalse(solved.converter_options['constraint_result']['converged'])
        self.assertIn('stationarity', solved.converter_options['constraint_result']['failed_checks'])
        with mock.patch.object(module.nput, 'scipy_minimize', side_effect=StopIteration):
            with self.assertRaises(StopIteration):
                self.coordinates().convert(co.ZMatrixCoordinates, constraints={(0, 5): 1.5})

    def test_early_acceptance_can_be_disabled(self):
        module = inspect.getmodule(co.extract_zmatrix_internals)
        original = module.nput.scipy_minimize
        def optimize(*args, **kwargs):
            self.assertNotIn('callback', kwargs['optimizer_settings'])
            return original(*args, **kwargs)
        with mock.patch.object(module.nput, 'scipy_minimize', side_effect=optimize):
            solved = self.coordinates().convert(co.ZMatrixCoordinates, constraints={(0, 5): 1.5},
                constraint_options={'early_convergence': False})
        self.assertTrue(solved.converter_options['constraint_result']['converged'])
        for bad in (1, None, 'yes'):
            with self.assertRaisesRegex(ValueError, 'early_convergence'):
                module._ZMatrixConstraintSolver(self.z.coords, self.ordering, {}, early_convergence=bad)

    def test_feasible_constraints_do_not_need_a_jacobian(self):
        module = inspect.getmodule(co.extract_zmatrix_internals)
        target = float(np.linalg.norm(self.xyz[0] - self.xyz[5]))
        solver = module._ZMatrixConstraintSolver(self.z.coords, self.ordering, {(0, 5): target})
        with mock.patch.object(solver.native_spec, 'get_expansion', wraps=solver.native_spec.get_expansion) as native:
            values, info = solver.solve()
        self.assertTrue(info['converged'])
        self.assertEqual(info['iterations'], 0)
        self.assertTrue(all(call.kwargs['order'] == 0 for call in native.call_args_list))
        np.testing.assert_array_equal(values, self.z.coords)
        self.assert_constraints(values, self.ordering, {(0, 5): target})

    def test_cached_cartesians_are_local_exact_and_defensive(self):
        module = inspect.getmodule(co.extract_zmatrix_internals)
        solver = module._ZMatrixConstraintSolver(self.z.coords, self.ordering, {})
        original = solver._cartesians(solver.q0)
        modified = solver._cartesians(solver.q0)
        modified[:] = 999.
        np.testing.assert_array_equal(solver._cartesians(solver.q0), original)
        trial = solver.q0.copy()
        trial[0] += .01
        self.assertGreater(np.linalg.norm(solver._cartesians(trial) - original), .005)
        np.testing.assert_array_equal(solver._cartesians(solver.q0), original)
        other = module._ZMatrixConstraintSolver(self.z.coords, self.ordering, {}, origins=np.ones(3))
        np.testing.assert_allclose(other._cartesians(other.q0), original + 1., atol=1.e-13)


class LocalConstraintSupportTests(unittest.TestCase):
    @staticmethod
    def solver(n, constraints, ordering=None):
        module = inspect.getmodule(co.extract_zmatrix_internals)
        z = co.chain_zmatrix(n) if ordering is None else ordering
        values = np.zeros((n - 1, 3))
        values[:, 0] = 1.5
        values[1:, 1] = 1.9
        values[2:, 2] = .9
        return module._ZMatrixConstraintSolver(values, z, constraints)

    def test_remote_ring_keeps_only_its_internal_shape(self):
        for n, start in ((16, 5), (40, 25), (80, 65)):
            solver = self.solver(n, {(start, start + 5): 3.})
            self.assertEqual(len(solver.geometry_native_indices), 12)
            self.assertTrue(all(start <= a <= start + 5
                for i in solver.geometry_native_indices for a in solver.native_spec.coords[i].inds))
            u = np.zeros(len(solver.free))
            jacobian = solver._evaluate(u)[2]
            outside = sorted(set(range(len(u))) - set(solver.geometry_native_indices))
            np.testing.assert_array_equal(jacobian[:, outside], 0.)
            for j in (0, len(u) // 3, *solver.geometry_native_indices):
                delta = np.zeros_like(u); delta[j] = 1.e-5
                numerical = (solver._evaluate(u + delta, derivatives=False)[1]
                             - solver._evaluate(u - delta, derivatives=False)[1]) / 2.e-5
                np.testing.assert_allclose(jacobian[:, j], numerical, atol=2.e-8, rtol=2.e-8)

    def test_separated_rings_do_not_share_the_chain_between_them(self):
        solver = self.solver(80, {(5, 10): 3., (55, 60): 3.})
        self.assertEqual(len(solver.geometry_blocks), 2)
        self.assertEqual(len(solver.geometry_native_indices), 24)
        jacobian = solver._evaluate(np.zeros(len(solver.free)))[2]
        for i, block in enumerate(solver.geometry_blocks):
            outside = sorted(set(range(len(solver.q0))) - set(block['native_indices']))
            np.testing.assert_array_equal(jacobian[i, outside], 0.)

    def test_nonlocal_reference_that_changes_shape_is_retained(self):
        ordering = np.array(co.chain_zmatrix(40))
        ordering[28, 2:] = [1, 0]
        solver = self.solver(40, {(25, 30): 3.}, ordering=ordering)
        self.assertGreater(len(solver.geometry_native_indices), 12)
        u = np.zeros(len(solver.free)); jacobian = solver._evaluate(u)[2]
        upstream = [i for i, c in enumerate(solver.native_spec.coords) if c.inds[0] < 25]
        self.assertGreater(np.max(abs(jacobian[:, upstream])), 1.e-4)
        for j in upstream + list(solver.geometry_native_indices[-12:]):
            delta = np.zeros_like(u); delta[j] = 1.e-5
            numerical = (solver._evaluate(u + delta, derivatives=False)[1]
                         - solver._evaluate(u - delta, derivatives=False)[1]) / 2.e-5
            np.testing.assert_allclose(jacobian[:, j], numerical, atol=2.e-8, rtol=2.e-8)


class UnconstrainedPacketTests(unittest.TestCase):
    def setUp(self):
        from McUtils.ExternalPrograms import ConformerEncoder
        self.encoder = ConformerEncoder(16)
        self.z = co.chain_zmatrix(6)
        self.flat = co.extract_zmatrix_values(co.cartesian_to_zmatrix(
            ConstrainedZMatrixTests.xyz, self.z).coords, partial_embedding=True)
        self.bonds = [(i, i + 1) for i in range(5)]
        self.packet = self.encoder.encode(self.flat, zmatrix=self.z, bonds=self.bonds, pack_angles=True)

    def test_no_closures_use_plain_placement_and_exact_code_check(self):
        module = inspect.getmodule(co.extract_zmatrix_internals)
        with mock.patch.object(module, '_ZMatrixConstraintSolver', side_effect=AssertionError('unneeded solver')):
            result, constraints = self.encoder.decode(self.packet, zmatrix=self.z, bonds=self.bonds,
                return_cartesians=True, record_timing=True)
        self.assertEqual(constraints, {})
        self.assertTrue(result.converter_options['encoding_cells_verified'])
        self.assertNotIn('encoding_intervals', result.converter_options)
        self.assertEqual(result.converter_options['decoding_timings']['interval_recovery_seconds'], 0.)
        for encoder in (self.encoder.bond_encoder, self.encoder.angle_encoder, self.encoder.dihedral_encoder):
            self.assertEqual(encoder._interval_tables, {})
        decoded = self.encoder.decode(self.packet, zmatrix=self.z, bonds=self.bonds)[0]
        plain = co.zmatrix_to_cartesian(co.zmatrix_from_values(decoded, partial_embedding=True), self.z)
        np.testing.assert_array_equal(result, plain)

    def test_periodic_endpoint_aliases_do_not_trigger_a_solver(self):
        module = inspect.getmodule(co.extract_zmatrix_internals)
        distances, angles, dihedrals = self.encoder.stream_packer.split_interleaved_streams(self.flat)
        for pack_angles in (False, True):
            for endpoint in (0., -1.e-10):
                flat = self.encoder.stream_packer.interleave_coordinate_streams(
                    distances, angles, np.full_like(dihedrals, endpoint))
                packet = self.encoder.encode(flat, zmatrix=self.z, bonds=self.bonds, pack_angles=pack_angles)
                with mock.patch.object(module, '_ZMatrixConstraintSolver', side_effect=AssertionError('endpoint alias needs no solver')):
                    result, _ = self.encoder.decode(packet, zmatrix=self.z, bonds=self.bonds, return_cartesians=True)
                self.assertTrue(result.converter_options['encoding_cells_verified'])

    def test_header_modes_and_model_pointer_use_the_selected_forward_encoder(self):
        shared = dict(include_bonds=True, include_angles=False, include_dihedrals=False,
                      pack_angles=True, pack_constraints=True)
        for include_settings in (False, True):
            for include_model in (False, True):
                packet = self.encoder.encode(self.flat, zmatrix=self.z, bonds=self.bonds,
                    pack_angles=True, include_settings=include_settings, include_model=include_model, model_id=3)
                result, _ = self.encoder.decode(packet, zmatrix=self.z, bonds=self.bonds,
                    include_settings=include_settings, include_model=include_model, settings=shared,
                    models={3: self.encoder}, model_id=3, return_cartesians=True)
                self.assertTrue(result.converter_options['encoding_cells_verified'])

    def test_invalid_zero_length_is_rejected_without_bypassing_native_checks(self):
        flat = self.flat.copy(); flat[0] = 0.
        packet = self.encoder.encode(flat, zmatrix=self.z, bonds=self.bonds, pack_angles=True)
        with self.assertRaises(ValueError):
            self.encoder.decode(packet, zmatrix=self.z, bonds=self.bonds, return_cartesians=True)

    def test_interval_metadata_is_explicitly_available(self):
        result, _ = self.encoder.decode(self.packet, zmatrix=self.z, bonds=self.bonds,
            return_cartesians=True, return_intervals=True)
        self.assertIn('encoding_intervals', result.converter_options)
        self.assertIn('source_error_bounds', result.converter_options)
        module = inspect.getmodule(co.extract_zmatrix_internals)
        with mock.patch.object(module, '_ZMatrixConstraintSolver', side_effect=AssertionError('metadata needs no solver')):
            flat, constraints, settings, intervals = self.encoder.decode(self.packet, zmatrix=self.z, bonds=self.bonds, return_intervals=True)
        self.assertEqual(len(intervals), len(flat))
        self.assertEqual(constraints, {})
        with self.assertRaisesRegex(ValueError, 'return_intervals'):
            self.encoder.decode(self.packet, return_intervals=True)

    def test_inaccurate_inverse_uses_bounded_path_instead_of_accepting_wrong_cell(self):
        original = self.encoder.angle_encoder.data_values
        with mock.patch.object(self.encoder.angle_encoder, 'data_values',
                               side_effect=lambda quantiles: original(quantiles) + .01):
            result, _ = self.encoder.decode(self.packet, zmatrix=self.z, bonds=self.bonds,
                return_cartesians=True, record_timing=True)
        self.assertTrue(result.converter_options['constraint_result']['converged'])
        self.assertLess(result.converter_options['encoding_interval_violation'], 1.e-10)
        self.assertGreater(result.converter_options['decoding_timings']['unconstrained_trial_seconds'], 0.)


class InternalSpecBatchTests(unittest.TestCase):
    xyz = ConstrainedZMatrixTests.xyz
    specifications = [(0, 1), (3, 2, 1), (5, 4, 3, 2),
                      (1, 2), (1, 3, 4), (2, 3, 4, 5)]

    def assert_scalar_equivalent(self, spec, xyz, order, **opts):
        actual = spec.get_direct_derivatives(xyz, order=order, **opts)
        scalar = spec.get_direct_derivatives(xyz, order=order, combine_expansions=False,
            **{k: v for k, v in opts.items() if k not in ('base_transformation', 'reference_internals')})
        expected = nput.combine_coordinate_deriv_expansions(scalar, order=order, base_dim=xyz.ndim - 2,
            **{k: v for k, v in opts.items() if k in ('base_transformation', 'reference_internals')})
        for a, b in zip(actual, expected):
            np.testing.assert_allclose(a, b, atol=2.e-12, rtol=2.e-12)
        return actual

    def test_values_and_first_derivatives_keep_mixed_coordinate_order(self):
        spec = co.InternalSpec(self.specifications, canonicalize=False)
        for xyz in (self.xyz, np.stack([self.xyz, self.xyz + 1.]),
                    np.broadcast_to(self.xyz, (2, 2) + self.xyz.shape)):
            for order in (0, 1):
                for reproject in (False, True):
                    self.assert_scalar_equivalent(spec, xyz, order, reproject=reproject)

    def test_selected_terms_and_reference_transformations(self):
        spec = co.InternalSpec(self.specifications, canonicalize=False)
        for terms in (None, {0, 2, 4, 5}, {1, 2, 3, 5}):
            count = len(self.specifications) if terms is None else len(terms)
            for order in (0, 1):
                self.assert_scalar_equivalent(spec, self.xyz, order, terms=terms,
                    reference_internals=np.linspace(0, .2, count),
                    base_transformation=[np.eye(count) * 1.3])

    def test_explicit_caches_and_special_options_use_original_path(self):
        spec = co.InternalSpec(self.specifications, canonicalize=False)
        for opts in ({'cache': {}}, {'fixed_atoms': None}):
            with mock.patch.object(spec.coords[0], 'get_expansion', wraps=spec.coords[0].get_expansion) as scalar:
                self.assert_scalar_equivalent(spec, self.xyz, 1, **opts)
                self.assertEqual(scalar.call_count, 2)
            if 'cache' in opts:
                self.assertTrue(opts['cache'])

    def test_overridden_coordinate_kernel_is_not_bypassed(self):
        spec = co.InternalSpec(self.specifications, canonicalize=False)
        kernel = mock.Mock(wraps=spec.coords[0].forward_conversion)
        spec.coords[0].forward_conversion = kernel
        self.assert_scalar_equivalent(spec, self.xyz, 1)
        self.assertEqual(kernel.call_count, 2)

    def test_values_and_gradients_near_linear_and_planar_geometries(self):
        spec = co.InternalSpec(self.specifications + [(0, 1, 2), (0, 1, 2, 3)], canonicalize=False)
        for epsilon in (1.e-3, 1.e-6, 1.e-9):
            xyz = self.xyz.copy()
            xyz[0] = [-1., 0., 0.]
            xyz[1] = [0., 0., 0.]
            xyz[2] = [1., epsilon, 0.]
            for order in (0, 1):
                try:
                    spec.get_direct_derivatives(xyz, order=order, combine_expansions=False)
                except ValueError as exc:
                    with self.assertRaises(type(exc)) as rejected:
                        spec.get_direct_derivatives(xyz, order=order)
                    self.assertEqual(str(rejected.exception), str(exc))
                else:
                    self.assert_scalar_equivalent(spec, xyz, order)
        xyz = self.xyz.copy()
        xyz[:, 2] *= 1.e-10
        for order in (0, 1):
            self.assert_scalar_equivalent(spec, xyz, order)

    def test_zero_length_bonds_remain_errors(self):
        spec = co.InternalSpec([(0, 1), (1, 2)], canonicalize=False)
        xyz = self.xyz.copy()
        xyz[0] = xyz[1]
        for order in (0, 1):
            for combined in (True, False):
                with self.assertRaises(ValueError):
                    spec.get_direct_derivatives(xyz, order=order, combine_expansions=combined)

    def test_higher_derivatives_match_the_scalar_path(self):
        spec = co.InternalSpec(self.specifications, canonicalize=False)
        for order in (2, 3, 4):
            for xyz in (self.xyz, np.stack([self.xyz, self.xyz + .1])):
                self.assert_scalar_equivalent(spec, xyz, order)


class QuantizedConstraintAcceptanceTests(unittest.TestCase):
    def solver(self, mode='bounds', width=.01):
        xyz = ConstrainedZMatrixTests.xyz
        ordering = co.chain_zmatrix(len(xyz))
        z = co.cartesian_to_zmatrix(xyz, ordering).coords
        module = inspect.getmodule(co.extract_zmatrix_internals)
        native = co.extract_zmatrix_internals(ordering, canonicalize=False)
        values = co.InternalSpec(native, canonicalize=False).get_expansion(xyz, order=0)[0]
        constraints = {c: {'bounds': (v-width, v+width)} for c, v in zip(native, values)}
        closure = np.linalg.norm(xyz[0]-xyz[-1])
        constraints[(0, len(xyz)-1)] = {'bounds': (closure-width, closure+width)}
        return module._ZMatrixConstraintSolver(z, ordering, constraints,
            placement_check=mode, placement_tolerance=1.e-10,
            tol=1.e-11, optimizer_tolerance=1.e-12, raise_on_failure=False)

    def test_interval_acceptance_does_not_require_a_particular_native_point(self):
        for mode in ('bounds', 'point'):
            solver = self.solver(mode)
            original = solver._cartesians
            def shifted(q, **kwargs):
                xyz = original(q, **kwargs).copy()
                xyz[-1, 2] += 1.e-4
                return xyz
            with mock.patch.object(solver, '_cartesians', side_effect=shifted):
                matrix, info = solver.solve()
            self.assertGreater(info['placement_error'], 1.e-6)
            self.assertEqual(info['converged'], mode == 'bounds')
            if mode == 'bounds':
                self.assertEqual(info['geometry_evaluation'], 'local')
                self.assertNotIn('local_iterations', info)
                coordinates = [r['coordinate'] for r in solver.records]
                measured = co.InternalSpec(coordinates, canonicalize=False).get_expansion(
                    info['cartesians'], order=0, orthogonalize=False)[0]
                for r, actual in zip(solver.records, measured):
                    self.assertGreaterEqual(actual, r['lower'] - 1.e-10)
                    self.assertLessEqual(actual, r['upper'] + 1.e-10)
                    self.assertAlmostEqual(info['constraint_values'][r['coordinate']], actual, places=12)

    def test_actual_out_of_interval_coordinates_remain_failures(self):
        solver = self.solver(width=1.e-5)
        original = solver._cartesians
        def distorted(q, **kwargs):
            xyz = original(q, **kwargs).copy()
            xyz[-1, 2] += .01
            return xyz
        with mock.patch.object(solver, '_cartesians', side_effect=distorted):
            matrix, info = solver.solve()
        self.assertFalse(info['converged'])
        self.assertIn('constraints', info['failed_checks'])
        self.assertGreater(max(info['residuals'].values()), 1.e-5)

    def test_bounds_refinement_retains_the_structural_variable_support(self):
        solver = LocalConstraintSupportTests.solver(16, {(5, 10): 3.})
        solver.placement_check = 'bounds'
        solver.placement_tol = 1.e-10
        original = solver._convergence_checks
        def check(*args, **kwargs):
            result = original(*args, **kwargs)
            if solver._use_local_geometry:
                result.update(converged=False, failed_checks=['constraints'],
                              acceptance=dict(result['acceptance'], constraints=False))
            return result
        with mock.patch.object(solver, '_convergence_checks', side_effect=check):
            matrix, info = solver.solve()
        self.assertTrue(info['converged'])
        self.assertFalse(info['reduction_fallback'])
        self.assertEqual(info['optimizer_component_sizes'], [12])
        self.assertEqual(info['local_optimizer_components'][0]['variables'], 12)
        self.assertEqual(info['refinement_reason'], 'Cartesian interval feasibility')

    def test_bounds_placement_is_value_only_and_options_are_validated(self):
        z = co.cartesian_to_zmatrix(ConstrainedZMatrixTests.xyz, co.chain_zmatrix(6))
        with self.assertRaisesRegex(ValueError, 'derivatives require'):
            co.CoordinateSet(z.coords, co.ZMatrixCoordinates).convert(
                co.CartesianCoordinates3D, ordering=co.chain_zmatrix(6),
                constraints={(0, 5): 1.5}, return_derivs=True,
                constraint_options=dict(placement_check='bounds'))
        for options in (dict(placement_check='unknown'), dict(placement_tolerance=0.),
                        dict(placement_tolerance=np.nan)):
            module = inspect.getmodule(co.extract_zmatrix_internals)
            with self.assertRaises(ValueError):
                module._ZMatrixConstraintSolver(z.coords, co.chain_zmatrix(6), {}, **options)

    def test_bounds_diagnostics_keep_degree_units(self):
        original = self.solver()
        values = original.original.copy()
        values[:, 1:] = np.rad2deg(values[:, 1:])
        constraints = {
            r['coordinate']: {'bounds': tuple(v if len(r['coordinate']) == 2 else np.rad2deg(v)
                                              for v in (r['lower'], r['upper']))}
            for r in original.records
        }
        module = inspect.getmodule(co.extract_zmatrix_internals)
        solver = module._ZMatrixConstraintSolver(values, original.ordering, constraints,
            use_rad=False, placement_check='bounds', placement_tolerance=1.e-10)
        matrix, info = solver.solve()
        self.assertTrue(info['converged'])
        coords = list(constraints)
        actual = co.InternalSpec(coords, canonicalize=False).get_expansion(
            info['cartesians'], order=0, orthogonalize=False)[0]
        for coord, value in zip(coords, actual):
            self.assertAlmostEqual(info['constraint_values'][coord],
                value if len(coord) == 2 else np.rad2deg(value), places=10)

    def test_upstream_motion_changes_positions_but_not_a_downstream_closure(self):
        solver = LocalConstraintSupportTests.solver(80, {(65, 70): 3.})
        initial = solver.q0.copy()
        changed = initial.copy()
        index = next(i for i, c in enumerate(solver.native_coords)
                     if len(c) == 4 and c[0] == 10)
        self.assertNotIn(index, solver.geometry_native_indices)
        changed[index] += .7
        first, second = solver._cartesians(initial), solver._cartesians(changed)
        self.assertGreater(np.max(abs(first[65:71]-second[65:71])), .1)
        self.assertAlmostEqual(np.linalg.norm(first[65]-first[70]),
                               np.linalg.norm(second[65]-second[70]), places=12)
        np.testing.assert_array_equal(solver._geometry(initial, derivatives=False)[0],
                                      solver._geometry(changed, derivatives=False)[0])


class LocalConstraintPlacementTests(unittest.TestCase):
    def test_sensitive_full_placement_retries_original_global_frame(self):
        solver = LocalConstraintSupportTests.solver(16, {(5, 10): 3.})
        original = solver._convergence_checks
        seen = []
        def check(*args, **kwargs):
            result = original(*args, **kwargs)
            seen.append(solver._use_local_geometry)
            if solver._use_local_geometry:
                result = dict(result, converged=False, failed_checks=['placement'],
                    acceptance=dict(result['acceptance'], placement=False), placement_error=1.e-6)
            return result
        before = solver.q0.copy()
        with mock.patch.object(solver, '_convergence_checks', side_effect=check):
            values, info = solver.solve()
        self.assertTrue(info['converged'])
        self.assertEqual(info['geometry_evaluation'], 'global placement fallback')
        self.assertIn(True, seen); self.assertIn(False, seen)
        self.assertGreater(info['local_iterations'], 0)
        np.testing.assert_array_equal(solver.q0, before)
        self.assertLess(info['placement_error'], solver.tol)
        xyz = co.zmatrix_to_cartesian(values, solver.ordering)
        self.assertAlmostEqual(np.linalg.norm(xyz[5] - xyz[10]), 3., places=8)

    def test_full_frame_retry_never_accepts_an_unresolved_placement(self):
        solver = LocalConstraintSupportTests.solver(16, {(5, 10): 3.})
        solver.raise_on_failure = False
        original = solver._convergence_checks
        def check(*args, **kwargs):
            result = original(*args, **kwargs)
            return dict(result, converged=False, failed_checks=['placement'],
                acceptance=dict(result['acceptance'], placement=False), placement_error=1.e-6)
        with mock.patch.object(solver, '_convergence_checks', side_effect=check):
            _, info = solver.solve()
        self.assertFalse(info['converged'])
        self.assertEqual(info['failed_checks'], ['placement'])
        self.assertEqual(info['geometry_evaluation'], 'global placement fallback')

    def test_bonds_angles_dihedrals_match_full_cartesian_evaluation(self):
        solver = LocalConstraintSupportTests.solver(80,
            {(65, 70): 3., (65, 67, 70): 1.2, (65, 67, 69, 70): .3})
        u = np.zeros(len(solver.free))
        values, jacobian = solver._geometry(solver.q0)
        full = solver.geometry_spec.get_expansion(solver._cartesians(solver.q0),
            order=0, orthogonalize=False)[0]
        delta = values - full
        delta[solver.geometry_kinds == 2] = solver._wrap(delta[solver.geometry_kinds == 2])
        np.testing.assert_allclose(delta, 0., atol=2.e-13)
        for j in solver.geometry_native_indices:
            step = np.zeros_like(u); step[j] = 1.e-5
            observed = []
            for sign in (1, -1):
                q = solver.q0 + sign * step * solver.scales
                observed.append(solver.geometry_spec.get_expansion(solver._cartesians(q),
                    order=0, orthogonalize=False)[0])
            difference = observed[0] - observed[1]
            difference[solver.geometry_kinds == 2] = solver._wrap(difference[solver.geometry_kinds == 2])
            np.testing.assert_allclose(jacobian[:, j], difference / 2.e-5, atol=2.e-8, rtol=2.e-8)

    def test_value_jacobian_upgrade_and_rigid_upstream_changes_reuse_local_placement(self):
        solver = LocalConstraintSupportTests.solver(80, {(65, 70): 3.})
        block = solver.geometry_blocks[0]
        self.assertEqual(block['atoms'], tuple(range(65, 71)))
        local = solver.local_native_spec
        converter = type(co.ZMatrixCoordinates.converter(co.CartesianCoordinates3D))
        original = converter.convert_many
        sizes = []
        def convert(instance, values, **opts):
            sizes.append(values.shape[-2] + 1)
            return original(instance, values, **opts)
        u = np.zeros(len(solver.free)); u[block['native_indices'][-1]] = .001
        with mock.patch.object(solver, '_cartesians', side_effect=AssertionError('full placement during iteration')):
            with mock.patch.object(converter, 'convert_many', autospec=True, side_effect=convert):
                with mock.patch.object(local, 'get_expansion', wraps=local.get_expansion) as native:
                    before = solver._evaluate(u, derivatives=False)[1].copy()
                    self.assertEqual(native.call_count, 0)
                    after = solver._evaluate(u)[1].copy()
                    self.assertEqual(native.call_count, 1)
                    u[0] += .01
                    np.testing.assert_array_equal(solver._evaluate(u)[1], after)
                    self.assertEqual(native.call_count, 1)
        np.testing.assert_array_equal(before, after)
        self.assertEqual(sizes, [6])

    def test_disconnected_local_blocks_only_recompute_changed_component(self):
        solver = LocalConstraintSupportTests.solver(80, {(5, 10): 3., (55, 60): 3.})
        solver._geometry(solver.q0)
        left, right = solver.geometry_blocks
        left_cache = left['cache']
        with mock.patch.object(solver.local_geometry_spec, 'get_expansion', wraps=solver.local_geometry_spec.get_expansion) as measured:
            trial = solver.q0.copy(); trial[right['native_indices'][-1]] += .01
            values, jac = solver._geometry(trial)
            self.assertIs(left['cache'], left_cache)
            self.assertEqual(measured.call_count, 1)
            self.assertEqual(measured.call_args.kwargs['terms'], frozenset(right['local_geometry_indices']))
            values[:] = 999.; jac[:] = 999.
            stable, gradient = solver._geometry(trial)
            self.assertLess(np.max(abs(stable)), 10.)
            self.assertLess(np.max(abs(gradient)), 100.)

    def test_cartesian_conversion_reuses_the_final_full_placement(self):
        solver = LocalConstraintSupportTests.solver(80, {(65, 70): 3.})
        converter = type(co.ZMatrixCoordinates.converter(co.CartesianCoordinates3D))
        original = converter.convert_many
        sizes = []
        def convert(instance, values, **opts):
            if opts.get('constraints') is None:
                sizes.append(values.shape[-2] + 1)
            return original(instance, values, **opts)
        with mock.patch.object(converter, 'convert_many', autospec=True, side_effect=convert):
            result = co.CoordinateSet(solver.original, co.ZMatrixCoordinates).convert(
                co.CartesianCoordinates3D, ordering=solver.ordering, constraints={(65, 70): 3.})
        self.assertEqual(sizes.count(80), 1)
        self.assertTrue(all(n in (6, 80) for n in sizes))
        self.assertAlmostEqual(np.linalg.norm(result[65] - result[70]), 3., places=8)
        np.testing.assert_array_equal(result, result.converter_options['constraint_result']['cartesians'])


class ReducedConstraintOptimizerTests(unittest.TestCase):
    @staticmethod
    def solver(n, constraints, **options):
        module = inspect.getmodule(co.extract_zmatrix_internals)
        ordering = options.pop('ordering', co.chain_zmatrix(n))
        values = np.zeros((n - 1, 3))
        values[:, 0], values[1:, 1], values[2:, 2] = 1.5, 1.9, .9
        return module._ZMatrixConstraintSolver(values, ordering, constraints, **options)

    def test_omitted_native_bounds_have_exact_independent_minima_and_full_axes(self):
        restrictions = {(7, 6): {'bounds': (1.6, 1.7)},
                        (5, 4, 3): {'delta_bounds': (.01, .03)},
                        (4, 3, 2, 1): {'bounds': (2.2, 2.3)}}
        solver = self.solver(8, restrictions, weights={'dist': 3., 'bend': 2.},
                             scales={'dist': 1.2, 'bend': .8})
        module = inspect.getmodule(co.extract_zmatrix_internals)
        with mock.patch.object(module.nput, 'scipy_minimize',
                               side_effect=AssertionError('independent bounds need no optimizer')):
            matrix, info = solver.solve()
        expected = np.clip(solver.q0, solver.lower, solver.upper)
        np.testing.assert_array_equal(matrix.ravel()[solver.slots], expected)
        self.assertTrue(info['converged'])
        self.assertEqual(info['optimizer_variable_count'], 0)
        self.assertEqual(info['iterations'], 0)
        self.assertAlmostEqual(info['displacement_norm'] ** 2,
            np.dot(solver.weights, ((expected - solver.q0) / solver.scales) ** 2), places=13)
        self.assertEqual(len(info['active_bounds']), 3)
        derivatives, metadata = solver.derivatives(matrix, 1)
        self.assertEqual(derivatives[0].shape, matrix.shape + matrix.shape)
        self.assertEqual(metadata['tangent_dimension'], len(solver.q0) - 3)
        self.assertGreater(np.max(abs(derivatives[0])), .5)

    def test_fixed_influencing_coordinates_and_omitted_active_bounds_remain_present(self):
        solver = self.solver(16, {(5, 10): 3., (1, 0): {'fixed': True},
                                  (15, 14): {'bounds': (1.6, 1.7)}})
        matrix, info = solver.solve()
        self.assertTrue(info['converged'])
        self.assertEqual(info['optimizer_component_sizes'], [12])
        self.assertEqual(matrix[0, 0], 1.5)
        self.assertEqual(matrix[-1, 0], 1.6)
        self.assertIn((1, 0), info['fixed_coordinates'])
        self.assertIn((15, 14), info['active_bounds'])
        xyz = co.zmatrix_to_cartesian(matrix, solver.ordering)
        self.assertAlmostEqual(np.linalg.norm(xyz[5] - xyz[10]), 3., places=8)

    def test_disjoint_components_match_the_full_weighted_problem(self):
        initial = self.solver(80, {(5, 10): 3., (55, 60): 3.})
        targets = initial._geometry(initial.q0, derivatives=False)[0] + [.02, -.03]
        restrictions = dict(zip(((5, 10), (55, 60)), targets))
        options = dict(weights={'dist': 1.7, 'bend': .8, 'dihedral': 2.},
                       scales={'dist': 1.3, 'bend': .9, 'dihedral': 1.2}, tol=1.e-10)
        full = self.solver(80, restrictions, reduce_variables=False, **options)
        _, original = full.solve()
        default = self.solver(80, restrictions, **options)
        self.assertEqual([len(v) for v, c in default.optimization_components], [24])
        module = inspect.getmodule(co.extract_zmatrix_internals)
        for split in (False, True):
            reduced = self.solver(80, restrictions, split_components=split, **options)
            with mock.patch.object(module.nput, 'scipy_minimize', wraps=module.nput.scipy_minimize) as minimize:
                matrix, info = reduced.solve()
            self.assertTrue(info['converged'])
            self.assertEqual([len(c.args[0]) for c in minimize.call_args_list],
                             [12, 12] if split else [24])
            self.assertEqual(info['unreduced_variable_count'], 234)
            self.assertEqual(info['optimizer_variable_count'], 24)
            self.assertAlmostEqual(info['displacement_norm'] ** 2,
                                   original['displacement_norm'] ** 2, places=9)
            np.testing.assert_allclose(matrix, original['zmatrix'], atol=3.e-6, rtol=0.)

    def test_feasible_component_is_not_optimized(self):
        initial = self.solver(80, {(5, 10): 3., (55, 60): 3.})
        targets = initial._geometry(initial.q0, derivatives=False)[0] + [.02, 0.]
        solver = self.solver(80, dict(zip(((5, 10), (55, 60)), targets)), split_components=True)
        module = inspect.getmodule(co.extract_zmatrix_internals)
        with mock.patch.object(module.nput, 'scipy_minimize', wraps=module.nput.scipy_minimize) as minimize:
            matrix, info = solver.solve()
        self.assertTrue(info['converged'])
        self.assertEqual(minimize.call_count, 1)
        self.assertEqual(len(minimize.call_args.args[0]), 12)
        self.assertEqual(sorted(r['optimized'] for r in info['optimizer_components']), [False, True])

    def test_only_shared_free_coordinates_connect_constraint_groups(self):
        constraints = {(5, 10): 3., (8, 13): 3.}
        shared = self.solver(20, constraints, split_components=True)
        self.assertEqual(len(shared.optimization_components), 1)
        left, right = shared.geometry_blocks
        overlap = set(left['native_indices']) & set(right['native_indices'])
        self.assertTrue(overlap)
        restrictions = dict(constraints)
        restrictions.update({shared.native_coords[i]: {'fixed': True} for i in overlap})
        separate = self.solver(20, restrictions, split_components=True)
        self.assertEqual(len(separate.optimization_components), 2)
        a, b = [set(v) for v, c in separate.optimization_components]
        self.assertFalse(a & b)

    def test_sampled_zero_derivatives_do_not_remove_structural_dependencies(self):
        solver = self.solver(16, {(5, 10): 3.})
        trial = solver.q0.copy()
        trial[solver.kinds == 2] = 0.
        _, jacobian = solver._geometry(trial)
        support = solver.geometry_native_indices
        self.assertTrue(np.any(abs(jacobian[:, support]) < 1.e-12))
        self.assertEqual(len(solver.optimization_components[0][0]), 12)

    def test_genuine_nonlocal_reference_is_retained_by_optimizer_reduction(self):
        ordering = np.array(co.chain_zmatrix(40))
        ordering[28, 2:] = [1, 0]
        solver = self.solver(40, {(25, 30): 3.}, ordering=ordering)
        self.assertGreater(len(solver.optimization_components[0][0]), 12)
        selected = solver.free[solver.optimization_components[0][0]]
        self.assertTrue(any(solver.native_coords[i][0] < 25 for i in selected))

    def test_packed_packet_keeps_every_coordinate_in_its_exact_interval(self):
        from McUtils.ExternalPrograms import ConformerEncoder
        xyz = ConstrainedZMatrixTests.xyz
        ordering = co.chain_zmatrix(len(xyz))
        bonds = [(i, i + 1) for i in range(len(xyz) - 1)] + [(0, len(xyz) - 1)]
        values = co.extract_zmatrix_values(co.cartesian_to_zmatrix(xyz, ordering).coords,
                                          partial_embedding=True)
        encoder = ConformerEncoder(16)
        packet = encoder.encode(values, zmatrix=ordering, bonds=bonds, pack_angles=True)
        for reduced in (False, True):
            result, _ = encoder.decode(packet, zmatrix=ordering, bonds=bonds,
                return_cartesians=True, constraint_options=dict(
                    reduce_variables=reduced, tol=1.e-11, optimizer_tolerance=1.e-12))
            intervals = result.converter_options['encoding_intervals']
            coordinates, bounds = list(intervals), np.array(list(intervals.values()))
            actual = co.InternalSpec(coordinates, canonicalize=False).get_expansion(
                np.asarray(result), order=0, orthogonalize=False, cache={})[0]
            periodic = np.array([len(c) == 4 for c in coordinates])
            actual[periodic] += 2 * np.pi * np.round(
                (bounds[periodic].mean(axis=1) - actual[periodic]) / (2 * np.pi))
            self.assertLessEqual(np.maximum(bounds[:, 0] - actual, actual - bounds[:, 1]).max(), 1.e-10)

    def test_sensitive_full_frame_retry_restores_the_unreduced_optimizer(self):
        solver = self.solver(16, {(5, 10): 3.})
        original = solver._convergence_checks
        def check(*args, **kwargs):
            result = original(*args, **kwargs)
            if solver._use_local_geometry:
                result.update(converged=False, failed_checks=['placement'],
                              acceptance=dict(result['acceptance'], placement=False))
            return result
        with mock.patch.object(solver, '_convergence_checks', side_effect=check):
            matrix, info = solver.solve()
        self.assertTrue(info['converged'])
        self.assertTrue(info['reduction_fallback'])
        self.assertEqual(info['optimizer_component_sizes'], [42])
        self.assertEqual(info['local_optimizer_components'][0]['variables'], 12)

    def test_iteration_budget_is_shared_between_components(self):
        solver = self.solver(80, {(5, 10): 3., (55, 60): 3.},
                             max_iterations=1, raise_on_failure=False, split_components=True)
        module = inspect.getmodule(co.extract_zmatrix_internals)
        class Result:
            nit, message = 1, 'iteration budget test'
        with mock.patch.object(module.nput, 'scipy_minimize',
                               side_effect=lambda u, *a, **k: (False, u, Result())) as minimize:
            matrix, info = solver.solve()
        self.assertEqual(minimize.call_count, 1)
        self.assertEqual(info['iterations'], 1)
        self.assertFalse(info['converged'])
        self.assertIn('constraints', info['failed_checks'])

    def test_reduction_options_require_booleans(self):
        for name in ('reduce_variables', 'split_components'):
            for value in (None, 1, 'yes'):
                with self.subTest(name=name, value=value), self.assertRaisesRegex(ValueError, name):
                    self.solver(8, {}, **{name: value})


class ExactIntervalTableTests(unittest.TestCase):
    @staticmethod
    def encoder(bits=16, distribution=None, bounded=True):
        from McUtils.ExternalPrograms import ConformerEncoder
        module = inspect.getmodule(ConformerEncoder)
        return module.DistributionDataEncoder((0., np.pi), bits, distribution=distribution, assume_in_range=bounded)

    def test_dense_matches_sparse_boundaries_bit_for_bit(self):
        for bits, offset in ((16, -1), (16, 0), (32, -1), (32, 0), (64, -1)):
            dense, sparse = self.encoder(bits), self.encoder(bits)
            x = np.array([0., 1.e-12, .1, 1., 1.7, np.pi - 1.e-12, np.pi])
            codes = dense.encode(x, packing_offset=offset)
            actual = dense.decode_intervals(codes, packing_offset=offset)
            expected = sparse.decode_intervals(codes, packing_offset=offset, precompute=False)
            np.testing.assert_array_equal(actual.view(np.uint64), expected.view(np.uint64))
            if (bits == 16 or (bits == 32 and offset == 0)):
                self.assertEqual(len(dense._interval_tables), 1)
                with mock.patch.object(dense, '_float_code_intervals', side_effect=AssertionError('table miss')):
                    np.testing.assert_array_equal(dense.decode_intervals(codes, packing_offset=offset), actual)
            else:
                self.assertEqual(dense._interval_tables, {})

    def test_fitted_and_periodic_tables_keep_exact_preimages(self):
        from McUtils.Zachary import MixtureDistribution, DistributionKernel
        for periodic in (False, True):
            kernels = ([DistributionKernel.resolve('vonmises', .6, 20.), DistributionKernel.resolve('vonmises', 2.1, 12.)]
                       if periodic else [DistributionKernel.resolve('normal', .6, .17), DistributionKernel.resolve('normal', 2.1, .28)])
            distribution = MixtureDistribution(kernels=kernels, weights=np.array([.3, .7]))
            dense, sparse = self.encoder(distribution=distribution), self.encoder(distribution=distribution)
            x = np.linspace(0., np.pi, 101)
            for offset in (0, -1):
                codes = dense.encode(x, packing_offset=offset)
                actual = dense.decode_intervals(codes, packing_offset=offset)
                expected = sparse.decode_intervals(codes, packing_offset=offset, precompute=False)
                np.testing.assert_array_equal(actual.view(np.uint64), expected.view(np.uint64))
                np.testing.assert_array_equal(dense.encode(actual[:,0], packing_offset=offset), codes)
                np.testing.assert_array_equal(dense.encode(actual[:,1], packing_offset=offset), codes)

    def test_bond_primary_and_floating_escape_preimages_are_unchanged(self):
        from McUtils.ExternalPrograms import ConformerEncoder
        encoder = inspect.getmodule(ConformerEncoder).DistributionDataEncoder
        dense = encoder((.5, 2.), 16)
        sparse = encoder((.5, 2.), 16)
        codes = dense.encode(np.array([0., .1, .5, 1., 1.8, 2., 20.]))
        a = dense.decode_intervals(codes)
        b = sparse.decode_intervals(codes, precompute=False)
        np.testing.assert_array_equal(a.view(np.uint64), b.view(np.uint64))
        self.assertEqual(len(dense._interval_tables), 1)
        self.assertTrue(dense._interval_cache)

    def test_empty_preimages_are_not_filled_by_a_table(self):
        dense, sparse = self.encoder(), self.encoder()
        step = lambda x: (np.asarray(x) > 1.).astype(float)
        for encoder in (dense, sparse):
            encoder.quantiles = step
        for encoder, precompute in ((dense, True), (sparse, False)):
            endpoints = encoder.decode_intervals(np.array([0, 65535], dtype=np.uint16), precompute=precompute)
            self.assertTrue(np.all(np.isfinite(endpoints)))
            with self.assertRaisesRegex(ValueError, 'no source values'):
                encoder.decode_intervals(np.array([1], dtype=np.uint16), precompute=precompute)


class GeneralTensorDerivativeTests(unittest.TestCase):

    def test_scalar_dihedral_accepts_cached_norms_with_raw_or_unit_bond_expansions(self):
        rng=np.random.default_rng(91865)
        a=[np.array([1.,.2,.3]),rng.normal(size=(2,3))*.2]
        b=[np.array([.6,1.7,.1]),rng.normal(size=(2,3))*.2]
        c=[np.array([.3,.5,1.]),rng.normal(size=(2,3))*.2]
        for scale in (1.,1/np.linalg.norm(b[0])):
            bond=[scale*x for x in b]
            norms,unit=nput.vec_norm_unit_deriv(bond,4)
            before=[x.copy()if isinstance(x,np.ndarray)else x for x in norms]
            raw=nput.vec_dihed_deriv(a,bond,c,order=4,B_norms=norms)
            normalized=nput.vec_dihed_deriv(a,unit,c,order=4,B_norms=norms)
            for x,y in zip(raw,normalized):np.testing.assert_allclose(x,y,atol=2.e-11,rtol=2.e-11)
            for x,y in zip(norms,before):np.testing.assert_array_equal(x,y)

    def test_identity_tensor_power_preserves_original_order_on_nonsymmetric_cores(self):
        module=inspect.getmodule(nput.nca_symmetrize)
        rng=np.random.default_rng(128953)
        jacobian=np.broadcast_to(np.eye(3),(2,3,3))
        for dtype in (np.float32,np.complex64):
            values=[rng.normal(size=(2,)+(3,)*degree+(2,2)).astype(dtype)for degree in range(1,5)]
            actual=nput.tensor_reexpand([jacobian],values,[4])[0]
            with mock.patch.object(module,'_nca_affine_pullback',return_value=None),mock.patch.object(module,'_nca_selector_dot',return_value=None):
                expected=nput.tensor_reexpand([jacobian],values,[4])[0]
            self.assertEqual(actual.dtype,expected.dtype)
            np.testing.assert_array_equal(actual,expected)

    def test_norm_only_signed_sine_keeps_general_up_vector_options(self):
        rng=np.random.default_rng(156163)
        a=[np.array([1.,.2,-.3]),rng.normal(size=(2,3))]
        b=[np.array([.2,1.,.4]),rng.normal(size=(2,3))]
        up=np.array([.3,-.2,1.])
        full=nput.vec_anglesin_deriv(a,b,4,up_vector=up,return_unit_vectors=True)
        norms=nput.vec_anglesin_deriv(a,b,4,up_vector=up,return_unit_vectors=False)
        for actual,expected in zip(norms,full[0]):np.testing.assert_array_equal(actual,expected)

    def test_nonsymmetric_vector_jets_retain_original_ordered_constructions(self):
        module=inspect.getmodule(nput.nca_symmetrize)
        rng=np.random.default_rng(891531)
        expansions=[]
        for value in ([1.,.2,.3],[.1,1.,.2],[.3,.5,1.]):
            expansions.append([np.array(value)]+[rng.normal(size=(3,)*degree+(3,)) for degree in range(1,5)])
        def ordered_cross(a,b,order):
            shared=a[0].ndim-1
            epsilon=np.broadcast_to(module.perms.levi_cevita3.reshape((1,)*shared+(3,3,3)),a[0].shape[:-1]+(3,3,3))
            return nput.tensorops_deriv(b,[-1,shared],[epsilon],[-1,-1],a,order=order,shared=shared)
        for function,args in ((nput.vec_angle_deriv,expansions[:2]),(nput.vec_dihed_deriv,expansions)):
            with mock.patch.object(module,'vec_parallel_cross_norm_deriv',side_effect=AssertionError('undeclared coordinate symmetry')):
                with mock.patch.object(module,'tensorops_deriv',wraps=module.tensorops_deriv)as original:
                    actual=function(*args,order=4)
                self.assertGreater(original.call_count,0)
                with mock.patch.object(module,'vec_cross_deriv',side_effect=ordered_cross):
                    expected=function(*args,order=4)
            for a,b in zip(actual,expected):np.testing.assert_allclose(a,b,atol=2.e-11,rtol=2.e-12)

    def test_direct_weighted_nca_products_match_explicit_ordered_matrix_sums(self):
        module = inspect.getmodule(nput.nca_symmetrize)
        rng = np.random.default_rng(915931)
        vectors = np.array([[1, 2, -1], [-2, 1, 1], [1, -1, 2]])
        for dtype_a, dtype_b in ((np.float32, np.float32), (np.float32, np.float64),
                                 (np.complex64, np.complex64), (np.complex128, np.float64)):
            expansions=[]
            for dtype in (dtype_a, dtype_b):
                matrices=rng.normal(size=(3,2,2,2)).astype(dtype)
                if np.issubdtype(dtype,np.complexfloating):
                    matrices += 1j*rng.normal(size=matrices.shape)
                expansion=[]
                for degree in range(7):
                    tensor=0
                    for vector,matrix in zip(vectors,matrices):
                        coefficients=np.array(1,dtype=dtype)
                        for _ in range(degree):coefficients=np.multiply.outer(coefficients,vector.astype(dtype))
                        tensor=tensor+matrix.reshape((2,)+(1,)*degree+(2,2))*coefficients.reshape((1,)+(3,)*degree+(1,1))
                    expansion.append(tensor)
                expansions.append(expansion)
            a,b=expansions
            single_precision = dtype_a in (np.float32, np.complex64)
            if dtype_a == np.float32 and dtype_b == np.float32:
                # The first sixth-order split stays float32; later splits
                # require promotion of the owned representative accumulator.
                a[5] = a[5].astype(np.float64)
            for degree in (3,4,5,6):
                weights=[2*k-degree for k in range(degree+1)]
                actual=module.nca_op_order_deriv(module._contract,degree,a,b,2,[2],[1],True,1,False,weights=weights)
                with mock.patch.object(module,'_nca_symmetric_coordinate_block',return_value=False):
                    expected=sum(weights[k]*module.apply_nca_op(module._contract,degree,k,a,b,2,[2],[1],True,1,False)
                                 for k in range(degree+1))
                self.assertEqual(actual.dtype,expected.dtype)
                np.testing.assert_allclose(actual,expected,rtol=3.e-5 if single_precision else 3.e-12,atol=2.e-3 if single_precision else 2.e-9)
                direct=module._nca_symmetric_product_order(module._contract,degree,a,b,2,[2],[1],True,1,weights,None)
                if degree == 6:
                    self.assertIsNotNone(direct)
                if direct is not None:
                    np.testing.assert_array_equal(direct,actual)
            self.assertGreater(np.max(abs(a[0]@b[0]-b[0]@a[0])),.1)

    def test_symmetric_affine_nca_pullback_matches_full_tensor_contractions(self):
        module=inspect.getmodule(nput.nca_symmetrize)
        rng=np.random.default_rng(168619)
        jacobian=np.zeros((2,7,3),dtype=complex)
        for row in range(7):
            jacobian[:,row,row%3]=rng.normal(size=2)+1j*rng.normal(size=2)
            jacobian[:,row,(row+1)%3]=rng.normal(size=2)+1j*rng.normal(size=2)
        values=[]
        for degree in range(1,7):
            coefficient=np.arange(3.)+1
            tensor=np.array(1.)
            for _ in range(degree):tensor=np.multiply.outer(tensor,coefficient)
            tensor=tensor.reshape((1,)+(3,)*degree+(1,1))*rng.normal(size=(2,)+(1,)*degree+(2,2))
            values.append(tensor[...,::-1]); values[-1].setflags(write=False)
        before=[v.copy()for v in values]
        actual=nput.tensor_reexpand([jacobian],values,[6])
        with mock.patch.object(module,'_nca_affine_pullback',return_value=None),mock.patch.object(module,'_nca_selector_dot',return_value=None):
            expected=nput.tensor_reexpand([jacobian],values,[6])
        np.testing.assert_allclose(actual[0],expected[0],atol=2.e-8,rtol=3.e-12)
        self.assertEqual(actual[0].dtype,expected[0].dtype)
        for old,value in zip(before,values):np.testing.assert_array_equal(old,value)
        nonsymmetric=rng.normal(size=(2,3,3,3,3,3,3))
        self.assertIsNone(module._nca_affine_pullback(jacobian,nonsymmetric,6,1))

    def test_explicit_atan2_nca_identity_recovers_nonlinear_phase_through_eighth(self):
        module=inspect.getmodule(nput.nca_symmetrize)
        phase=[np.array(.37),np.array([1.,-2.,.5]),np.array([[.1,.2,0.],[.2,-.3,.1],[0.,.1,.2]])]
        sine=module.scalarfunc_deriv(lambda x,n:np.sin(x+n*np.pi/2),phase,8)
        cosine=module.scalarfunc_deriv(lambda x,n:np.cos(x+n*np.pi/2),phase,8)
        radius=[np.array(1.7),np.array([.2,.1,-.1])]
        sine=nput.scalarprod_deriv(radius,sine,8)
        cosine=nput.scalarprod_deriv(radius,cosine,8)
        result=module._arctan2_deriv(sine,cosine,8,symmetric_coordinates=True)
        for degree,tensor in enumerate(result):
            expected=phase[degree]if degree<len(phase)else 0.
            np.testing.assert_allclose(tensor,expected,atol=2.e-7 if degree>=7 else 2.e-9,rtol=2.e-11)

    def test_norm_only_reuses_native_recurrence_and_preserves_mask_and_dtype(self):
        for dtype in (np.float32,np.float64):
            a=np.array([[0.,0.,0.],[1.2,.4,-.7]],dtype=dtype)
            jacobian=np.broadcast_to(np.eye(3),(2,3,3))
            complete=nput.vec_norm_unit_deriv([a,jacobian],6)
            norms,units=nput.vec_norm_unit_deriv([a,jacobian],6,return_unit_vectors=False)
            self.assertIsNone(units)
            self.assertEqual(norms[0].dtype,complete[0][0].dtype)
            for actual,expected in zip(norms,complete[0]):np.testing.assert_array_equal(actual,expected)
            selected=nput.vec_norm_unit_deriv([a,jacobian],[6,0,3,6],return_unit_vectors=False)
            self.assertIsNone(selected[1])
            for actual,degree in zip(selected[0],(6,0,3,6)):np.testing.assert_array_equal(actual,norms[degree])

    def test_near_planar_dihedral_derivatives_follow_analytic_atan_through_sixth(self):
        import math
        for displacement in (-1.e-2,-1.e-4,-1.e-6,-1.e-9,0.,1.e-9,1.e-6,1.e-4,1.e-2):
            xyz=np.array([[0.,1.,0.],[0.,0.,0.],[1.,0.,0.],[1.,-1.,displacement]])
            actual=nput.dihed_vec(xyz,0,1,2,3,order=6)
            for degree in range(1,7):
                expected=-((-1)**(degree-1))*math.factorial(degree-1)*np.imag((displacement-1j)**(-degree))
                np.testing.assert_allclose(actual[degree][(11,)*degree],expected,atol=2.e-9,rtol=2.e-11)
            if abs(displacement)==1.e-6:
                cached=nput.dihed_vec(xyz,0,1,2,3,order=4,cache={})
                for degree in range(1,5):
                    np.testing.assert_allclose(cached[degree],actual[degree],atol=2.e-10,rtol=2.e-10)


    def test_sparse_leibniz_terms_preserve_zero_addition_promotion_and_signed_zeros(self):
        module = inspect.getmodule(nput.nca_symmetrize)
        for dtype in (bool, np.float16, np.float32, np.float64, np.complex64, np.int32):
            value = np.array(1, dtype=dtype)
            derivative = np.ones(2, dtype=dtype)
            for a, b in (([value], [value, derivative]), ([value, derivative], [value])):
                actual = module.nca_op_order_deriv(module._scalar_prod, 1, a, b,
                                                   0, [], [], False, 0, False)
                expected = derivative + 0
                self.assertEqual(actual.dtype, expected.dtype)
                np.testing.assert_array_equal(actual, expected)
        # A missing final split still adds positive zero, even when an owned
        # accumulator is reused for a large derivative tensor.
        expansion = [np.array(1.), np.full((32,), -0.), np.full((32, 32), -0.),
                     np.full((32, 32, 32), -0.)]
        before = [x.copy() for x in expansion]
        actual = module.nca_op_order_deriv(module._scalar_prod, 3, expansion, expansion[:3],
                                           0, [], [], False, 0, False)
        np.testing.assert_array_equal(actual, 0.)
        self.assertFalse(np.any(np.signbit(actual)))
        for a, b in zip(expansion, before):
            np.testing.assert_array_equal(a, b)
            np.testing.assert_array_equal(np.signbit(a), np.signbit(b))

    def test_explicit_nca_permutation_executor_matches_original_sum_bit_for_bit(self):
        module = inspect.getmodule(nput.nca_symmetrize)
        rng = np.random.default_rng(691842)
        for dtype in (np.float32, np.float64, np.complex64, np.complex128, np.int32, np.uint64, bool, np.float16, object):
            data = rng.integers(0, 7, size=(2, 2) + (4,) * 6 + (2, 2)).astype(dtype)
            if np.issubdtype(dtype, np.complexfloating):
                data += 1j * rng.normal(size=data.shape).astype(dtype)
            elif np.issubdtype(dtype, np.floating):
                data += rng.normal(size=data.shape).astype(dtype)
            elif dtype == np.uint64:
                data *= np.uint64(2 ** 63 - 1)
            data = data[..., ::-1]
            original = data.copy()
            data.setflags(write=False)
            for partition, identical, reweight in (((3, 3), False, None), ((2, 2, 2), True, None), ((2, 4), False, False)):
                with self.subTest(dtype=dtype, partition=partition, identical=identical):
                    permutations, scaling = module._nca_symmetrization_plan(
                        partition, data.ndim, 2, identical, True, True, False, reweight)
                    scaled = data * scaling if scaling is not None else data
                    expected = sum(scaled.transpose(p) for p in permutations)
                    actual = nput.nca_symmetrize(data, partition, shared=2,
                                                identical=identical, reweight=reweight)
                    self.assertEqual(actual.dtype, expected.dtype)
                    np.testing.assert_array_equal(actual, expected)
                    np.testing.assert_array_equal(data, original)


    def test_explicit_permutation_executor_preserves_ieee_values_and_numpy_fallback(self):
        module = inspect.getmodule(nput.nca_symmetrize)
        data = np.zeros((4,) * 6 + (8,))
        data.reshape(-1)[::7] = -0.
        data.reshape(-1)[1] = np.nan
        data.reshape(-1)[3] = np.inf
        data.reshape(-1)[5] = -np.inf
        with np.errstate(invalid='ignore'):
            actual = nput.nca_symmetrize(data, (3, 3))
            permutations, _ = module._nca_symmetrization_plan(
                (3, 3), data.ndim, None, False, True, True, False, None)
            expected = sum(data.transpose(p) for p in permutations)
        np.testing.assert_array_equal(actual, expected)
        np.testing.assert_array_equal(np.signbit(actual), np.signbit(expected))
        # Unequal axis sizes retain the original broadcast/sum semantics.
        small = np.arange(3.).reshape(1, 3)
        np.testing.assert_array_equal(nput.nca_symmetrize(small, (1, 1)), small + small.T)
        large = np.arange(256 * 32.).reshape(1, 256, 32)
        np.testing.assert_array_equal(nput.nca_symmetrize(large, (1, 1)),
                                      large + large.swapaxes(0, 1))
        empty = np.empty((0, 0, 3))
        np.testing.assert_array_equal(nput.nca_symmetrize(empty, (1, 1),
                                      symmetric_coordinates=True), empty)
        class CustomAddition(np.ndarray):
            __array_priority__ = 1000
            def __add__(self, other):
                return np.asarray(self) + np.asarray(other) + 3
            def __radd__(self, other):
                return np.asarray(other) + np.asarray(self) + 5
        custom = np.ones((64, 64, 4)).view(CustomAddition)
        permutations, _ = module._nca_symmetrization_plan(
            (1, 1), custom.ndim, None, False, True, True, False, None)
        expected = sum(custom.transpose(p) for p in permutations)
        np.testing.assert_array_equal(nput.nca_symmetrize(custom, (1, 1)), expected)


    def test_original_identical_nca_behavior_keeps_nonintegrable_jets_and_noncommuting_cores(self):
        module = inspect.getmodule(nput.nca_symmetrize)
        rng = np.random.default_rng(691842)
        for dtype in (float, complex):
            vector = [rng.normal(size=(3,) * degree + (2,)).astype(dtype) for degree in range(7)]
            if dtype is complex:
                vector = [v + 1j * rng.normal(size=v.shape) for v in vector]
            for degree in range(7):
                actual = nput.tensordot_deriv(vector, vector, [degree], axes=[-1, -1], identical=True)[0]
                expected = nput.tensordot_deriv(vector, vector, [degree], axes=[-1, -1], identical=False)[0]
                np.testing.assert_allclose(actual, expected, atol=2.e-11, rtol=2.e-12)
            scalar = [v[..., 0] for v in vector]
            for degree in range(7):
                actual = module.nca_op_order_deriv(module._scalar_prod, degree, scalar, scalar,
                                                  0, [], [], False, 0, True)
                expected = module.nca_op_order_deriv(module._scalar_prod, degree, scalar, scalar,
                                                    0, [], [], False, 0, False)
                np.testing.assert_allclose(actual, expected, atol=2.e-11, rtol=2.e-12)
        matrices = [rng.normal(size=(3,) * degree + (2, 2)) for degree in range(5)]
        for degree in range(5):
            actual = nput.tensordot_deriv(matrices, matrices, [degree], axes=[-1, 0], identical=True)[0]
            expected = nput.tensordot_deriv(matrices, matrices, [degree], axes=[-1, 0], identical=False)[0]
            np.testing.assert_array_equal(actual, expected)


    def test_selector_contractions_preserve_dense_chain_rule_order_dtype_and_ownership(self):
        module = inspect.getmodule(nput.nca_symmetrize)
        rng = np.random.default_rng(691842)
        for dtype in (np.float32, np.float64, np.complex64):
            for identity in (False, True):
                matrix = np.eye(5) if identity else np.zeros((7, 5))
                if not identity:
                    matrix[np.arange(5), [3, 0, 2, 2, 4]] = [1., -1., 2.5, -1., .4]
                matrix = np.broadcast_to(matrix, (2, 2) + matrix.shape)
                values = [rng.normal(size=(2, 2) + (5,) * degree + (2, 3)).astype(dtype)
                          for degree in range(1, 6)]
                original = [x.copy() for x in values]
                for x in values:
                    x.setflags(write=False)
                actual = nput.tensor_reexpand([matrix], values, [5])
                with mock.patch.object(module, '_nca_selector_dot', return_value=None):
                    expected = nput.tensor_reexpand([matrix], values, [5])
                for a, b in zip(actual, expected):
                    self.assertEqual(a.dtype, b.dtype)
                    self.assertEqual(a.shape, b.shape)
                    np.testing.assert_allclose(a, b, atol=2.e-12, rtol=2.e-12)
                    a[:] = 999.
                for x, old in zip(values, original):
                    np.testing.assert_array_equal(x, old)
        values[-1] = values[-1].copy()
        values[-1].reshape(-1)[0] = np.nan
        with np.errstate(invalid='ignore'):
            actual = nput.tensor_reexpand([matrix], values, [5])
            with mock.patch.object(module, '_nca_selector_dot', return_value=None):
                expected = nput.tensor_reexpand([matrix], values, [5])
        np.testing.assert_array_equal(actual, expected)


    def test_direct_symmetric_nca_construction_keeps_ordered_matrix_cores(self):
        rng = np.random.default_rng(91694)
        a, b = [rng.normal(size=(5, 5, 2, 2)) for _ in range(2)]
        a = a + a.swapaxes(0, 1)
        b = b + b.swapaxes(0, 1)
        # Coordinate blocks are symmetric; matrix factors retain A-before-B
        # order in every explicit NCA term.
        tensor = np.einsum('ijac,klcb->ijklab', a, b)
        expected = nput.nca_symmetrize(tensor, (2, 2), identical=False)
        # Repeat a batch to exercise direct construction at its working-set size.
        tensor = np.broadcast_to(tensor, (8,) + tensor.shape)
        actual = nput.nca_symmetrize(tensor, (2, 2), shared=1,
                                      symmetric_coordinates=True)
        np.testing.assert_allclose(actual, np.broadcast_to(expected, actual.shape),
                                   atol=2.e-12, rtol=2.e-12)
        for axis in range(2, 5):
            np.testing.assert_array_equal(actual, actual.swapaxes(1, axis))
        self.assertGreater(np.max(abs(actual[..., 0, 1] - actual[..., 1, 0])), .01)
        module = inspect.getmodule(nput.nca_symmetrize)
        self.assertFalse(module._nca_symmetric_coordinate_block(rng.normal(size=(3, 3, 3)), 2, 0))


    def test_single_precision_angles_use_consistent_normalization_in_existing_pipeline(self):
        xyz = np.array([[0., .2, -.1], [1.4, -.1, .3], [2., 1.1, -.2]], dtype=np.float32)
        reference = xyz.astype(float)
        reference[0] = xyz[0] - xyz[1]
        reference[2] = xyz[2] - xyz[1]
        reference[1] = 0.
        actual = nput.angle_vec(xyz, 0, 1, 2, order=6)
        expected = nput.angle_vec(reference, 0, 1, 2, order=6)
        for degree, (a, b) in enumerate(zip(actual, expected)):
            np.testing.assert_allclose(a, b, atol=2.e-8 if degree >= 5 else 2.e-10, rtol=2.e-10)
        # A consistent derivative calculation does not promote the public
        # zeroth-order norm away from its established dtype/value convention.
        norm, unit = nput.vec_norm_unit_deriv([xyz[0], np.eye(3)], 4)
        self.assertEqual(norm[0].dtype, np.dtype(np.float32))
        np.testing.assert_array_equal(norm[0], np.linalg.norm(xyz[0]))


    def test_selector_executor_leaves_array_subclasses_on_original_contractions(self):
        module = inspect.getmodule(nput.nca_symmetrize)
        rng = np.random.default_rng(915863)
        matrix = np.asmatrix(np.eye(5))
        values = [rng.normal(size=(5,) * degree + (2,)) for degree in range(1, 7)]
        self.assertIsNone(module._nca_selector_dot(matrix, values[-1], 0, 0))
        actual = nput.tensor_reexpand([matrix], values, [6])
        with mock.patch.object(module, '_nca_selector_dot', return_value=None):
            expected = nput.tensor_reexpand([matrix], values, [6])
        np.testing.assert_array_equal(actual, expected)


    def test_coordinate_derivatives_stay_on_existing_explicit_nca_pipeline(self):
        module = inspect.getmodule(nput.nca_symmetrize)
        coord_module = inspect.getmodule(nput.dist_vec)
        self.assertFalse(hasattr(module, '_SymmetricDerivativeExpansion'))
        self.assertFalse(hasattr(module, '_coordinate_taylor_expansion'))
        xyz = np.array([[0., .2, -.1], [1.4, -.1, .3], [2., 1.1, -.2], [2.8, 1.5, 1.2]])
        for kernel, indices in ((nput.dist_vec, (0, 1)), (nput.angle_vec, (0, 1, 2)),
                                 (nput.dihed_vec, (0, 1, 2, 3))):
            with mock.patch.object(module, 'nca_op_order_deriv', wraps=module.nca_op_order_deriv) as construction:
                with mock.patch.object(coord_module, 'prep_disp_expansion',
                                       wraps=coord_module.prep_disp_expansion) as preparation:
                    kernel(xyz, *indices, order=4)
            self.assertGreater(construction.call_count, 0)
            self.assertGreater(preparation.call_count, 0)


    def test_norm_and_unit_derivatives_on_circle_through_eighth_order(self):
        for dimension in (2, 3, 7):
            for batch in ((), (2, 3)):
                phase = np.linspace(.2, .7, int(np.prod(batch)) if batch else 1).reshape(batch)
                expansion = []
                for order in range(9):
                    value = np.zeros(batch + (dimension,))
                    value[..., 0] = np.cos(phase + order * np.pi / 2)
                    value[..., 1] = np.sin(phase + order * np.pi / 2)
                    if dimension > 2 and order == 0:
                        value[..., 2] = .5
                    expansion.append(value.reshape(batch + (1,) * order + (dimension,)))
                norm, unit = nput.vec_norm_unit_deriv(expansion, 8)
                radius = np.sqrt(1.25) if dimension > 2 else 1.
                np.testing.assert_allclose(norm[0], radius, atol=2.e-14, rtol=2.e-14)
                for order in range(1, 9):
                    np.testing.assert_allclose(norm[order], 0., atol=2.e-11, rtol=0.)
                for actual, expected in zip(unit, expansion):
                    np.testing.assert_allclose(actual, expected / radius, atol=2.e-11, rtol=2.e-11)
                selected = nput.vec_norm_unit_deriv(expansion, [8, 0, 5, 8])
                for actual, expected in zip(selected, (norm, unit)):
                    for a, order in zip(actual, (8, 0, 5, 8)):
                        np.testing.assert_allclose(a, expected[order], atol=2.e-13, rtol=2.e-13)

    def test_operation_chains_preserve_noncommuting_products_at_every_order(self):
        import itertools
        import math
        rng = np.random.default_rng(392513)
        factors = [(rng.normal(size=(2, 2)), rng.normal(size=(2, 2))) for _ in range(5)]
        arguments = []
        for base, slope in factors:
            if arguments:
                arguments.append([-1, 0])
            arguments.append([base, slope[np.newaxis]])
        actual = nput.tensorops_deriv(*arguments, order=[6, 0, 4, 1, 3, 5, 2])
        for tensor, order in zip(actual, (6, 0, 4, 1, 3, 5, 2)):
            expected = np.zeros((2, 2))
            for differentiated in itertools.combinations(range(len(factors)), order):
                product = np.eye(2)
                for i, (base, slope) in enumerate(factors):
                    product = product @ (slope if i in differentiated else base)
                expected += math.factorial(order) * product
            np.testing.assert_allclose(tensor, expected.reshape((1,) * order + (2, 2)),
                                       atol=2.e-10, rtol=2.e-11)

    def test_real_geometry_accepts_complex_coordinate_derivatives(self):
        expansion = []
        for order in range(7):
            value = np.array([np.cos(.3 + order * np.pi / 2),
                              np.sin(.3 + order * np.pi / 2), .5 if order == 0 else 0.])
            if order:
                value = value * (1j ** order)
            expansion.append(value.reshape((1,) * order + (3,)))
        norm, unit = nput.vec_norm_unit_deriv(expansion, 6)
        np.testing.assert_allclose(norm[0], np.sqrt(1.25), atol=2.e-14, rtol=2.e-14)
        for order in range(1, 7):
            np.testing.assert_allclose(norm[order], 0., atol=2.e-11, rtol=0.)
        for actual, vector in zip(unit, expansion):
            np.testing.assert_allclose(actual, vector / np.sqrt(1.25), atol=2.e-11, rtol=2.e-11)

    def test_symmetry_plans_do_not_reuse_geometry_values(self):
        rng = np.random.default_rng(39529)
        for dtype in (np.float32, np.float64, np.complex128):
            for _ in range(5):
                a = rng.normal(size=(2, 3, 3, 3)).astype(dtype)
                if np.issubdtype(dtype, np.complexfloating):
                    a += 1j * rng.normal(size=a.shape)
                a = a + np.swapaxes(a, -1, -2)
                tensor = np.einsum('...ij,...kl->...ijkl', a, a)
                expected = (tensor + np.einsum('...ik,...jl->...ijkl', a, a)
                            + np.einsum('...il,...jk->...ijkl', a, a))
                actual = nput.nca_symmetrize(tensor, (2, 2), shared=2, identical=True)
                np.testing.assert_allclose(actual, expected, atol=2.e-5, rtol=2.e-6)


class DecodeCostTests(unittest.TestCase):
    def test_fused_placement_matches_rotation_path(self):
        rng = np.random.default_rng(918341)
        for batch in ((), (7,), (2, 5)):
            for dihedrals in (False, True):
                xa, xb, xc = (rng.normal(size=batch + (3,)) for _ in range(3))
                r = np.asarray(rng.uniform(.8, 2., size=batch))[..., None]
                a = rng.uniform(-np.pi, np.pi, size=batch)
                d = rng.uniform(-np.pi, np.pi, size=batch) if dihedrals else None
                for psi in (False, np.zeros(batch, dtype=bool)) if dihedrals else (False,):
                    actual = nput.cartesian_from_rad(xa, xb, xc, r, a, d, psi=psi)
                    expected = nput.cartesian_from_rad(xa, xb, xc, r, a, d, psi=psi,
                                                      use_rotation_matrices=True)
                    np.testing.assert_allclose(actual[0], expected[0], atol=3.e-14, rtol=3.e-14)
                    self.assertIsNone(actual[1])

    def test_placement_metadata_and_delicate_frames_keep_original_arithmetic(self):
        for dtype in (np.float32, np.float64):
            for offset in (.2, 1.e-8, 0.):
                xa = np.array([[0., 0., 0.]], dtype=dtype)
                xb = np.array([[1., 0., 0.]], dtype=dtype)
                xc = np.array([[2., offset, 0.]], dtype=dtype)
                r = np.array([[1.3]], dtype=dtype)
                a, d = np.array([1.9], dtype=dtype), np.array([.7], dtype=dtype)
                for components in (False, True):
                    actual = nput.cartesian_from_rad(xa, xb, xc, r, a, d, return_comps=components)
                    expected = nput.cartesian_from_rad(xa, xb, xc, r, a, d,
                        return_comps=components, use_rotation_matrices=True)
                    if offset < 1.e-3 or components or dtype == np.float32:
                        np.testing.assert_array_equal(actual[0], expected[0])
                    if components:
                        for x, y in zip(actual[1], expected[1]):
                            if x is None:
                                self.assertIsNone(y)
                            else:
                                np.testing.assert_array_equal(x, y)

    def test_global_subset_preserves_every_original_placement_reference(self):
        for nonlocal_reference in (False, True):
            ordering = np.array(co.chain_zmatrix(80))
            if nonlocal_reference:
                ordering[28, 2:] = [1, 0]
            solver = LocalConstraintSupportTests.solver(80,
                {(25, 30): 3., (25, 27, 30): 1.2, (25, 27, 29, 30): .3}, ordering)
            solver._use_local_geometry = False
            for delta in (0., .003):
                q = solver.q0.copy(); q[0] += delta
                full = solver._cartesians(q)
                subset = solver._cartesians(q, geometry_only=True)
                atoms = solver._global_placement_plan[0]
                self.assertLess(len(atoms), solver.natoms)
                np.testing.assert_array_equal(subset[atoms], full[atoms])
                actual = solver._global_geometry(q)
                with mock.patch.object(solver, '_cartesians', return_value=full):
                    expected = solver._global_geometry(q)
                for x, y in zip(actual, expected):
                    np.testing.assert_array_equal(x, y)
                # Sparse iteration coordinates must never poison final placement.
                np.testing.assert_array_equal(solver._cartesians(q), full)
                self.assertTrue(np.all(np.linalg.norm(full[31:], axis=1) > 0.))


class DisplacementStencilTests(unittest.TestCase):
    def test_scalar_stencils_match_index_array_path_bit_for_bit(self):
        module = inspect.getmodule(nput.dist_vec)
        rng = np.random.default_rng(18256)
        for batch in ((), (2,), (2, 3)):
            for atoms in ((1, 5), (5, 1, 3), (6, 2, 5, 1)):
                i, j = atoms[0], atoms[1]
                xyz = rng.normal(size=batch + (8, 3))
                p, d = module.disp_deriv_mat(xyz, i, j, atoms)
                expected = module.disp_deriv_mat(xyz, np.array([i]), np.array([j]),
                                               [np.array([a]) for a in atoms])
                for actual, value in zip((p, d), expected):
                    value = np.squeeze(value, axis=len(batch))
                    np.testing.assert_array_equal(actual, value)
                    self.assertTrue(actual.flags.writeable)
                # An arbitrary iterable still follows the original general
                # implementation, without being consumed by fast-path checks.
                for actual, value in zip(module.disp_deriv_mat(xyz, i, j, iter(atoms)), (p, d)):
                    np.testing.assert_array_equal(actual, value)
                # Changing a returned stencil cannot affect subsequent calls.
                p[:] = 999.; d[:] = 999.
                p2, d2 = module.disp_deriv_mat(xyz, i, j, atoms)
                self.assertLessEqual(np.max(abs(p2), initial=0.), 1.)
                self.assertLessEqual(np.max(abs(d2), initial=0.), 1.)


if __name__ == '__main__':
    unittest.main()
