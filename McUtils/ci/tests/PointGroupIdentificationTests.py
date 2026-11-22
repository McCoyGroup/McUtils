"""
Point-group identification on idealized structures, plus the point-group data it relies on:
rotational symmetry numbers, chirality, full element sets, and the improper-rotation matrices.
Structures are built from symmetry orbits (Bohr), so they are exact to round-off.
"""
import unittest

import numpy as np

from McUtils.Symmetry import (
    PointGroup, PointGroupIdentifier, SymmetryElement, ImproperRotationElement,
    RotorTypes, identify_rotor_type
)

MASSES = {'H': 1.00782503, 'B': 11.0093054, 'C': 12., 'N': 14.0030740, 'O': 15.9949146,
          'F': 18.9984032, 'S': 31.9720707, 'Cl': 34.9688527, 'Br': 78.9183371, 'Fe': 55.9349363}


def _rz(theta):
    c, s = np.cos(theta), np.sin(theta)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.]])


def _orbit(op, p, n):
    pts = [np.asarray(p, dtype=float)]
    for _ in range(n - 1):
        pts.append(op @ pts[-1])
    return pts


def _ring(n, r, z=0., phase=0.):
    return [[r * np.cos(phase + 2 * np.pi * k / n), r * np.sin(phase + 2 * np.pi * k / n), z] for k in range(n)]


def _structures():
    s = {}
    s['C1'] = (['C', 'H', 'F', 'Cl', 'Br'],
               [[0, 0, 0], [0, 0, 2.06], [1.94, 0, -.69], [-1.65, 2.86, -.69], [-1.77, -3.07, -.69]])
    s['Cs_planar'] = (['O', 'H', 'Cl'], [[0, 0, 0], [1.83, 0, 0], [-.7, 3.1, 0]])
    s['Cs'] = (['C', 'F', 'Cl', 'H', 'H'],
               [[0, 0, 0], [0, 1.6, 1.9], [0, 1.9, -2.6], [1.7, -1.0, 0.3], [-1.7, -1.0, 0.3]])
    ps = [[1.1, .2, .3], [.2, 1.5, -.4], [-.3, .4, 1.7]]
    s['Ci'] = (['F', 'Cl', 'Br'] * 2, ps + [[-x for x in p] for p in ps])
    s['C2'] = (['O', 'O', 'H', 'H'],  # H2O2, 112 degree dihedral
               [[0, 1.37, 0], [0, -1.37, 0]] +
               [list(_rz(np.pi) @ p) if i else p for i, p in enumerate([[1.75, 1.6, .55]] * 2)])
    s['C2v'] = (['O', 'H', 'H'], [[0, 0, .22], [0, 1.43, -.88], [0, -1.43, -.88]])
    s['C3'] = (['N'] + ['H'] * 3 + ['F'] * 3,
               [[0, 0, 0]] + _orbit(_rz(2 * np.pi / 3), [1.9, 0, .6], 3) + _orbit(_rz(2 * np.pi / 3), [2.4, 1.1, 1.7], 3))
    s['C3v'] = (['N'] + ['H'] * 3, [[0, 0, .21]] + _ring(3, 1.77, -.5))
    s['D2h'] = (['C', 'C'] + ['H'] * 4,
                [[0, 0, 1.26], [0, 0, -1.26], [1.75, 0, 2.33], [-1.75, 0, 2.33], [1.75, 0, -2.33], [-1.75, 0, -2.33]])
    s['D2d'] = (['C'] * 3 + ['H'] * 4,
                [[0, 0, 0], [0, 0, 2.48], [0, 0, -2.48],
                 [1.75, 0, 3.5], [-1.75, 0, 3.5], [0, 1.75, -3.5], [0, -1.75, -3.5]])
    pts = _orbit(_rz(2 * np.pi / 3), [2.6, .9, 1.3], 3)
    c2x = np.diag([1., -1., -1.])
    s['D3'] = (['Fe'] + ['O'] * 6, [[0, 0, 0]] + pts + [list(c2x @ p) for p in pts])
    s['D3d'] = (['C', 'C'] + ['H'] * 6,
                [[0, 0, 1.45], [0, 0, -1.45]] + _ring(3, 1.95, 2.13) + _ring(3, 1.95, -2.13, np.pi / 3))
    s['D3h'] = (['B'] + ['F'] * 3, [[0, 0, 0]] + _ring(3, 2.48))
    s['D6h'] = (['C'] * 6 + ['H'] * 6, _ring(6, 2.64) + _ring(6, 4.69))
    s4 = np.array([[0, 1, 0], [-1, 0, 0], [0, 0, -1.]])
    s['S4'] = (['C'] + ['F'] * 4 + ['Cl'] * 4,
               [[0, 0, 0]] + _orbit(s4, [2.3, .6, 1.5], 4) + _orbit(s4, [.8, 3.6, -2.1], 4))
    s['Td'] = (['C'] + ['H'] * 4, [[0, 0, 0], [1.19, 1.19, 1.19], [-1.19, -1.19, 1.19], [-1.19, 1.19, -1.19], [1.19, -1.19, -1.19]])
    s['Oh'] = (['S'] + ['F'] * 6, [[0, 0, 0]] + [list(sg * 2.95 * e) for e in np.eye(3) for sg in (1, -1)])
    phi = (1 + np.sqrt(5)) / 2
    ico = []
    for a in (1, -1):
        for b in (phi, -phi):
            ico += [[0, a, b], [a, b, 0], [b, 0, a]]
    s['Ih'] = (['B'] * 12, [list(1.6 * np.array(p)) for p in ico])
    s['Cinfv'] = (['H', 'C', 'N'], [[0, 0, -3.18], [0, 0, -1.17], [0, 0, 1.0]])
    s['Dinfh'] = (['O', 'C', 'O'], [[0, 0, -2.19], [0, 0, 0], [0, 0, 2.19]])
    return s


# name, rotational symmetry number, chirality
EXPECTED = {
    'C1': ('C1', 1, True), 'Cs_planar': ('Cs', 1, False), 'Cs': ('Cs', 1, False), 'Ci': ('S2', 1, False),
    'C2': ('C2', 2, True), 'C2v': ('C2v', 2, False), 'C3': ('C3', 3, True), 'C3v': ('C3v', 3, False),
    'D2h': ('D2h', 4, False), 'D2d': ('D2d', 4, False), 'D3': ('D3', 6, True), 'D3d': ('D3d', 6, False),
    'D3h': ('D3h', 6, False), 'D6h': ('D6h', 12, False), 'S4': ('S4', 2, False), 'Td': ('Td', 12, False),
    'Oh': ('Oh', 24, False), 'Ih': ('Ih', 60, False), 'Cinfv': ('C-1', 1, False), 'Dinfh': ('D-1', 2, False)
}


class PointGroupIdentificationTests(unittest.TestCase):

    def _identify(self, key):
        atoms, coords = _structures()[key]
        masses = np.array([MASSES[a] for a in atoms])
        rng = np.random.default_rng(13)
        rot, _ = np.linalg.qr(rng.normal(size=(3, 3)))  # arbitrary lab orientation
        coords = np.asarray(coords, dtype=float) @ rot.T + np.array([.3, -1.2, .7])
        _, pg = PointGroupIdentifier(coords, masses).identify_point_group()
        return pg

    def test_identification(self):
        for key, (name, sigma, chiral) in EXPECTED.items():
            with self.subTest(structure=key):
                pg = self._identify(key)
                self.assertEqual(pg.name, name)
                self.assertEqual(pg.rotational_symmetry_number, sigma)
                self.assertEqual(pg.chiral, chiral)

    def test_noisy_structures(self):
        # displacements well inside the default tolerance (1e-2) must not change the group; the
        # moment tolerances used to classify rotors are derived from `tol`, so this includes the
        # spherical tops and linear molecules
        rng = np.random.default_rng(29)
        for key, (name, sigma, chiral) in EXPECTED.items():
            atoms, coords = _structures()[key]
            masses = np.array([MASSES[a] for a in atoms])
            for _ in range(3):
                with self.subTest(structure=key):
                    x = np.asarray(coords, dtype=float) + rng.normal(scale=1e-3, size=np.shape(coords))
                    _, pg = PointGroupIdentifier(x, masses).identify_point_group()
                    self.assertEqual(pg.name, name)

    def test_distorted_spherical_tops(self):
        # moments equal within tolerance but cubic/icosahedral elements failing used to raise;
        # these now come out as lower-symmetry groups
        rng = np.random.default_rng(5)
        for key in ['Td', 'Oh', 'Ih']:
            atoms, coords = _structures()[key]
            masses = np.array([MASSES[a] for a in atoms])
            for _ in range(10):
                with self.subTest(structure=key):
                    x = np.asarray(coords, dtype=float) + rng.normal(scale=1e-2, size=np.shape(coords))
                    _, pg = PointGroupIdentifier(x, masses, tol=1e-1, grouping_tol=1e-1).identify_point_group()
                    self.assertGreaterEqual(pg.rotational_symmetry_number, 1)

    def test_atom_rejected(self):
        self.assertEqual(identify_rotor_type(np.zeros(3))[0], RotorTypes.Atom)
        with self.assertRaises(ValueError):
            PointGroupIdentifier(np.zeros((1, 3)), np.array([39.96])).identify_point_group()

    def test_group_orders(self):
        # the full element set has the group order, and its proper rotations number sigma
        cases = [('Td', None, 24, 12), ('Oh', None, 48, 24), ('Th', None, 24, 12), ('T', None, 12, 12),
                 ('O', None, 24, 24), ('I', None, 60, 60), ('Ih', None, 120, 60), ('Cs', None, 2, 1),
                 ('Dh', 2, 8, 4), ('Dh', 6, 24, 12), ('Dd', 2, 8, 4), ('Dd', 3, 12, 6), ('Cv', 3, 6, 3),
                 ('S', 2, 2, 1), ('S', 4, 4, 2), ('S', 6, 6, 3), ('D', 3, 6, 6), ('C', 1, 1, 1)]
        for name, n, order, sigma in cases:
            with self.subTest(group=(name, n)):
                pg = PointGroup.from_name(name, n)
                mats = pg.get_all_character_matrices()
                self.assertEqual(len(mats), order)
                proper = int(np.sum(np.linalg.det(mats) > 0))
                self.assertEqual(proper, sigma)
                self.assertEqual(pg.rotational_symmetry_number, sigma)
                self.assertEqual(pg.chiral, proper == order)

    def test_element_matrices_round_trip(self):
        for name, n in [('Dh', 6), ('Dd', 3), ('Dd', 2), ('S', 4), ('S', 6), ('Th', None), ('Oh', None), ('Ih', None)]:
            for x in PointGroup.from_name(name, n).get_all_character_matrices():
                e = SymmetryElement.from_transformation_matrix(x)
                np.testing.assert_allclose(e.get_transformation(), x, atol=1e-8)

    def test_improper_rotation_matrix(self):
        s4 = ImproperRotationElement(4, [0, 0, 1.]).get_transformation()
        np.testing.assert_allclose(s4, [[0, -1, 0], [1, 0, 0], [0, 0, -1]], atol=1e-12)
        ax = np.array([1., 2., -.5]) / np.linalg.norm([1., 2., -.5])
        s6 = ImproperRotationElement(6, ax).get_transformation()
        np.testing.assert_allclose(s6 @ ax, -ax, atol=1e-12)
        np.testing.assert_allclose(np.linalg.matrix_power(s6, 6), np.eye(3), atol=1e-12)

    def test_linear_groups_transform(self):
        for name, sigma in [('C', 1), ('D', 2)]:
            pg = PointGroup.from_name(name, -1, axes=np.eye(3))
            rot, _ = np.linalg.qr(np.random.default_rng(3).normal(size=(3, 3)))
            moved = pg.transform(rot)
            np.testing.assert_allclose(moved.axes, rot, atol=1e-12)
            self.assertEqual(moved.rotational_symmetry_number, sigma)
            self.assertFalse(moved.chiral)


if __name__ == '__main__':
    unittest.main()
