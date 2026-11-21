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
        with mock.patch.object(solver.native_spec, 'get_expansion', wraps=solver.native_spec.get_expansion) as native:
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

if __name__ == '__main__':
    unittest.main()
