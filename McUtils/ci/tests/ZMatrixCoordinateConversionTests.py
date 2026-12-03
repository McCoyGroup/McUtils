"""Z-matrix chart conversions checked against independent geometry and series."""
import inspect
import itertools
import math
import unittest
from unittest import mock

import numpy as np
from McUtils import Coordinerds as co, Numputils as nput
from McUtils.Coordinerds import ZMatrixCoordinateConversion, zmatrix_coordinate_conversion


class ZMatrixCoordinateConversionTests(unittest.TestCase):
    xyz = np.array([[.1, -.2, .3], [1.3, .2, -.1], [1.8, 1.3, .5],
                    [2.6, .8, 1.6], [1., 2., 2.2], [-.2, 1., 1.4]])
    chain = ((0,), (1, 0), (2, 1, 0), (3, 2, 1, 0), (4, 3, 2, 1), (5, 4, 3, 2))
    branch = ((0,), (1, 0), (2, 0, 1), (3, 0, 2, 1), (4, 1, 0, 3), (5, 2, 3, 4))
    skipped = ((0,), (1, 0), (2, 1, 0), (3, 0, 1, 2), (4, 2, 0, 3), (5, 4, 1, 3))

    @staticmethod
    def geometry(xyz, coordinates):
        result = []
        for c in coordinates:
            if len(c) == 2:
                result.append(nput.pts_norms(xyz[c[0]], xyz[c[1]]))
            elif len(c) == 3:
                result.append(nput.pts_angles(*(xyz[i] for i in c), return_crosses=False))
            else:
                result.append(nput.pts_dihedrals(*(xyz[i] for i in c)))
        return np.asarray(result)

    def values(self, ordering):
        coordinates = [row[:k + 2] for row in ordering[1:] for k in range(len(row) - 1)]
        return self.geometry(self.xyz, coordinates)

    @staticmethod
    def padded(ordering):
        return [tuple(row) + (-1,) * (4 - len(row)) for row in ordering]

    @staticmethod
    def matrix(q, ordering):
        values = np.zeros((len(ordering) - 1, 3))
        offset = 0
        for i, row in enumerate(ordering[1:]):
            count = len(row) - 1
            values[i, :count] = q[offset:offset + count]
            offset += count
        return values

    def reference(self, q, ordering, coordinates):
        xyz = co.zmatrix_to_cartesian(self.matrix(q, ordering), self.padded(ordering))
        return self.geometry(xyz, coordinates)

    def assertCoordinates(self, actual, expected, coordinates, atol=2.e-11):
        delta = np.asarray(actual) - expected
        for i, coord in enumerate(coordinates):
            if len(coord) == 4:
                delta[..., i] = np.arctan2(np.sin(delta[..., i]), np.cos(delta[..., i]))
        np.testing.assert_allclose(delta, 0, atol=atol, rtol=0)

    def test_all_coordinate_orderings_across_chains_branches_and_skipped_references(self):
        coordinates = [c for count in (2, 3, 4)
                       for c in itertools.permutations(range(6), count)]
        expected = self.geometry(self.xyz, coordinates)
        for ordering in (self.chain, self.branch, self.skipped):
            with self.subTest(ordering=ordering):
                q = self.values(ordering)
                result = zmatrix_coordinate_conversion(ordering, q, coordinates)
                self.assertCoordinates(result, expected, coordinates)

    def test_array_tree_and_nonsequential_atom_labels(self):
        coordinates = ((0, 5), (1, 3, 5), (4, 2, 0, 5))
        q = self.values(self.skipped)
        expected = self.geometry(self.xyz, coordinates)
        tree = {row[0]: row[1:] for row in self.skipped}
        existing_tree = {i: {'parents': parents, 'children': set()} for i, parents in tree.items()}
        padded = np.asarray(self.padded(self.skipped))
        for ordering in (padded, padded[1:, 1:], tree, existing_tree):
            self.assertCoordinates(zmatrix_coordinate_conversion(ordering, q, coordinates), expected, coordinates)
        labels = {i: j for i, j in enumerate((13, 7, 42, 3, 90, 21))}
        relabeled = [tuple(labels[i] for i in row) for row in self.skipped]
        targets = [tuple(labels[i] for i in c) for c in coordinates]
        self.assertCoordinates(zmatrix_coordinate_conversion(relabeled, q, targets), expected, targets)

    def test_native_coordinate_identity_and_derivative_axis_order(self):
        q = self.values(self.branch)
        conversion = ZMatrixCoordinateConversion(self.branch)
        expected = tuple(row[:k + 2] for row in self.branch[1:] for k in range(len(row) - 1))
        self.assertEqual(conversion.input_coordinates, expected)
        result = conversion(q, order=3)
        np.testing.assert_allclose(result[0], q, atol=2.e-15)
        np.testing.assert_array_equal(result[1], np.eye(len(q)))
        for degree in (2, 3):
            self.assertEqual(result[degree].shape, (len(q),) * (degree + 1))
            np.testing.assert_array_equal(result[degree], 0)

    def test_batches_matrix_formats_and_reuse(self):
        coordinates = ((0, 5), (1, 3, 5), (4, 2, 0, 5))
        conversion = ZMatrixCoordinateConversion(self.skipped, coordinates)
        q = self.values(self.skipped)
        batch = np.broadcast_to(q, (2, 2, len(q))).copy()
        batch[0, 1, -1] += .1
        batch[1, 0, 0] += .03
        before = batch.copy()
        expected = [[conversion(row, order=2) for row in config] for config in batch]
        full = conversion(batch, order=2)
        for degree in range(3):
            np.testing.assert_allclose(full[degree], np.array([[r[degree] for r in config] for config in expected]),
                                       atol=3.e-10)
            self.assertEqual(full[degree].shape, (2, 2) + (len(q),) * degree + (len(coordinates),))
        matrices = np.array([[self.matrix(row, self.skipped) for row in config] for config in batch])
        for matrix in (matrices, np.pad(matrices, ((0, 0), (0, 0), (1, 0), (0, 0)))):
            actual = conversion(matrix, order=2, value_format='matrix')
            for x, y in zip(actual, full):
                np.testing.assert_allclose(x, y, atol=3.e-10)
        np.testing.assert_array_equal(batch, before)
        np.testing.assert_allclose(zmatrix_coordinate_conversion(conversion, q), conversion(q))
        self.assertIsInstance(conversion(q, order=0), list)
        self.assertEqual(len(conversion(q, order=0)), 1)

    def test_jacobian_and_hessian_against_independent_cartesian_finite_differences(self):
        ordering = self.skipped[:5]
        coordinates = ((0, 4), (1, 3, 4), (2, 0, 3, 4))
        q = self.values(ordering)
        value, jacobian, hessian = zmatrix_coordinate_conversion(ordering, q, coordinates, order=2)
        reference = lambda x: self.reference(x, ordering, coordinates)
        self.assertCoordinates(value, reference(q), coordinates)
        directions = np.eye(len(q))
        h = 1.e-5
        numerical_jacobian = np.array([(reference(q + h * e) - reference(q - h * e)) / (2 * h)
                                       for e in directions])
        np.testing.assert_allclose(jacobian, numerical_jacobian, atol=2.e-8, rtol=2.e-8)
        h = 2.e-4
        numerical_hessian = np.empty_like(hessian)
        for i, ei in enumerate(directions):
            for j, ej in enumerate(directions):
                numerical_hessian[i, j] = (reference(q + h * (ei + ej))
                    - reference(q + h * (ei - ej)) - reference(q + h * (ej - ei))
                    + reference(q - h * (ei + ej))) / (4 * h * h)
        np.testing.assert_allclose(hessian, numerical_hessian, atol=3.e-6, rtol=3.e-6)

    @staticmethod
    def chain_series(q, direction, order):
        # Independent one-variable Taylor arithmetic for closed-form four-atom
        # distance and angle identities. No production derivative operations.
        def mul(a, b):
            return np.convolve(a, b)[:order + 1]

        def power(a, exponent):
            delta = a / a[0]
            delta = delta.copy()
            delta[0] = 0
            term = np.zeros(order + 1, dtype=a.dtype)
            term[0] = 1
            result = term.copy()
            coefficient = 1
            for k in range(1, order + 1):
                term = mul(term, delta)
                coefficient *= (exponent - k + 1) / k
                result += coefficient * term
            return result * a[0] ** exponent

        def trig(index, cosine=False):
            function = np.cos if cosine else np.sin
            return np.array([function(q[index] + n * np.pi / 2) * direction[index] ** n / math.factorial(n)
                             for n in range(order + 1)])

        variables = np.zeros((6, order + 1))
        variables[:, 0] = q
        variables[:, 1] = direction
        a, b, A, c, B, tau = variables
        ca, sa, cb, sb, ct = trig(2, True), trig(2), trig(4, True), trig(4), trig(5, True)
        outer_cos = mul(ca, cb) - mul(mul(sa, sb), ct)
        a2, b2, c2 = mul(a, a), mul(b, b), mul(c, c)
        square = a2 + b2 + c2 - 2 * mul(mul(a, b), ca) - 2 * mul(mul(b, c), cb) + 2 * mul(mul(a, c), outer_cos)
        distance = power(square, .5)
        bb = b2 + c2 - 2 * mul(mul(b, c), cb)
        dot = mul(mul(a, b), ca) - mul(mul(a, c), outer_cos)
        sine = power(mul(a2, bb) - mul(dot, dot), .5)
        z = dot + 1j * sine
        delta = z / z[0]
        delta[0] = 0
        term = np.zeros(order + 1, dtype=complex)
        term[0] = 1
        logarithm = np.zeros_like(term)
        logarithm[0] = np.log(z[0])
        for k in range(1, order + 1):
            term = mul(term, delta)
            logarithm += (-1) ** (k + 1) * term / k
        return np.stack((distance, logarithm.imag, -tau), axis=-1)

    def test_every_tensor_degree_through_four_against_independent_taylor_series(self):
        q = np.array([1.1, 1.3, 1.7, 1.2, 1.9, .7])
        targets = ((0, 3), (0, 1, 3), (0, 2, 1, 3))
        result = zmatrix_coordinate_conversion(self.chain[:4], q, targets, order=4)
        rng = np.random.default_rng(983)
        for direction in rng.normal(size=(5, 6)) * .2:
            expected = self.chain_series(q, direction, 4)
            for degree, tensor in enumerate(result):
                directional = tensor
                for _ in range(degree):
                    directional = np.tensordot(direction, directional, axes=(0, 0))
                np.testing.assert_allclose(directional / math.factorial(degree), expected[degree],
                                           atol=3.e-11, rtol=3.e-10)
        expected = np.zeros(6)
        expected[-1] = -1
        np.testing.assert_allclose(result[1][..., 2], expected, atol=3.e-12)
        for degree in (2, 3, 4):
            np.testing.assert_allclose(result[degree][..., 2], 0, atol=3.e-11)
            for axis in range(1, degree):
                np.testing.assert_allclose(result[degree], np.swapaxes(result[degree], 0, axis), atol=3.e-11)

    def test_signed_torsion_derivatives_at_planarity_and_wrap(self):
        q = np.array([1.1, 1.3, 1.7, 1.2, 1.9, .7])
        coordinates = ((0, 2, 1, 3), (3, 2, 1, 0))
        conversion = ZMatrixCoordinateConversion(self.chain[:4], coordinates)
        for torsion in (0., np.pi, -np.pi, 1.e-10, np.pi - 1.e-8):
            q[-1] = torsion
            value, gradient, hessian = conversion(q, order=2)
            self.assertCoordinates(value, np.array([-torsion, torsion]), coordinates)
            np.testing.assert_allclose(gradient[-1], [-1., 1.], atol=2.e-12)
            np.testing.assert_allclose(gradient[:-1], 0, atol=2.e-12)
            np.testing.assert_allclose(hessian, 0, atol=2.e-11)

    def test_no_cartesian_or_completion_fallback(self):
        q = self.values(self.skipped)
        coordinates = ((0, 5), (1, 3, 5), (4, 2, 0, 5))
        expected = self.geometry(self.xyz, coordinates)
        with mock.patch.object(co, 'zmatrix_to_cartesian', side_effect=AssertionError('Cartesian fallback')), \
             mock.patch.object(inspect.getmodule(zmatrix_coordinate_conversion), 'convert_zmatrix_to_cartesians',
                               side_effect=AssertionError('Cartesian conversion')), \
             mock.patch.object(co, 'find_internal_conversion', side_effect=AssertionError('completion search')), \
             mock.patch.object(nput, 'internal_coordinate_tensors', side_effect=AssertionError('Cartesian derivatives')), \
             mock.patch.object(nput, 'cartesian_from_rad', side_effect=AssertionError('Cartesian reconstruction')), \
             mock.patch.object(nput, 'dihedron_property_function', side_effect=AssertionError('dihedron search')):
            result = zmatrix_coordinate_conversion(self.skipped, q, coordinates, order=2)
        self.assertCoordinates(result[0], expected, coordinates)

    def test_empty_targets_and_small_charts(self):
        for ordering, q in (((0,),), np.empty(0)), (self.chain[:2], np.array([1.2])):
            result = zmatrix_coordinate_conversion(ordering, q, [], order=2)
            for degree in range(3):
                self.assertEqual(result[degree].shape, (len(q),) * degree + (0,))
        value, gradient = zmatrix_coordinate_conversion(self.chain[:2], [1.2], [(0, 1)], order=1)
        np.testing.assert_array_equal(value, [1.2])
        np.testing.assert_array_equal(gradient, [[1.]])

    def test_local_queries_on_a_long_chain(self):
        count = 1500
        ordering = co.chain_zmatrix(count)
        q = np.r_[1.2, 1.2, 1.9, np.tile([1.2, 1.9, .7], count - 3)]
        conversion = ZMatrixCoordinateConversion(ordering, [(count - 3, count - 1)])
        expected = np.sqrt(2 * 1.2 ** 2 * (1 - np.cos(1.9)))
        np.testing.assert_allclose(conversion(q), [expected], atol=2.e-14)

    def test_input_contract_and_singular_targets(self):
        conversion = ZMatrixCoordinateConversion(self.chain[:4], [(0, 3)])
        for order in (-1, 1.5, [1, 2]):
            with self.assertRaisesRegex(ValueError, 'derivative order'):
                conversion(np.ones(6), order=order)
        with self.assertRaisesRegex(ValueError, 'nonembedding'):
            conversion(np.ones(5))
        with self.assertRaisesRegex(ValueError, 'distinct atoms'):
            ZMatrixCoordinateConversion(self.chain[:4], [(0, 1, 0)])
        with self.assertRaisesRegex(ValueError, 'outside'):
            ZMatrixCoordinateConversion(self.chain[:4], [(0, 8)])
        with self.assertRaisesRegex(ValueError, 'already fixed'):
            zmatrix_coordinate_conversion(conversion, np.ones(6), [(0, 1)])
        q = np.array([1., 1., np.pi / 2, 1., np.pi / 2, 0., 1., np.pi / 2, 0.])
        np.testing.assert_allclose(zmatrix_coordinate_conversion(self.chain[:5], q, [(0, 4)]), 0, atol=2.e-7)
        with self.assertRaisesRegex(ValueError, 'singular'):
            zmatrix_coordinate_conversion(self.chain[:5], q, [(0, 4)], order=1)


if __name__ == '__main__':
    unittest.main()
