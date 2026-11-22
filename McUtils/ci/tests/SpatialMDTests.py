import unittest
import numpy as np
from McUtils.Numputils import BoundingVolumeHierarchy, NeighborList


class SpatialMDTests(unittest.TestCase):
    @staticmethod
    def brute(lower, upper, cutoff, box=None):
        pairs = []
        for i in range(len(lower)):
            for j in range(i+1, len(lower)):
                gap = np.maximum(np.maximum(lower[i] - upper[j], lower[j] - upper[i]), 0.)
                if box is not None:
                    for shift in (-np.asarray(box), np.asarray(box)):
                        gap = np.minimum(gap, np.maximum(np.maximum(lower[i] - upper[j] - shift,
                                                                      lower[j] + shift - upper[i]), 0.))
                if np.linalg.norm(gap) <= cutoff:
                    pairs.append((i, j))
        return np.asarray(pairs, dtype=int).reshape(-1, 2)

    def test_random_boxes_and_points_against_exhaustive_search(self):
        rng = np.random.default_rng(731)
        for dimension in (2, 3, 6):
            for n in (0, 1, 2, 33, 129):
                lower = rng.normal(size=(n, dimension))
                for width in (0., .2):
                    upper = lower + width * rng.random((n, dimension))
                    for leaf_size in (1, 8):
                        tree = BoundingVolumeHierarchy(lower, upper, leaf_size=leaf_size)
                        for cutoff in (0., .7):
                            np.testing.assert_array_equal(tree.query_pairs(cutoff), self.brute(lower, upper, cutoff))

    def test_refit_and_snapshot(self):
        rng = np.random.default_rng(83)
        points = rng.normal(size=(81, 3))
        tree = BoundingVolumeHierarchy(points)
        nodes, order = tree.nodes.copy(), tree.order.copy()
        points[:] = rng.normal(size=points.shape) * 10
        tree.refit(points)
        np.testing.assert_array_equal(tree.nodes, nodes)
        np.testing.assert_array_equal(tree.order, order)
        np.testing.assert_array_equal(tree.query_pairs(3.), self.brute(points, points, 3.))
        points[:] = 0
        self.assertFalse(np.all(tree.lower == 0))

    def test_periodic_pairs_match_minimum_image_distances(self):
        rng = np.random.default_rng(52)
        box = np.array([7., 8., 9.])
        points = np.concatenate([rng.random((105, 3))*box, [[.01, .02, .03], [6.99, 7.98, 8.97]]])
        tree = BoundingVolumeHierarchy(points)
        i, j = np.triu_indices(len(points), 1)
        d = points[i] - points[j]
        d -= box * np.rint(d/box)
        for cutoff in (.1, 1.4, 4.):
            expected = np.stack([i, j], axis=-1)[np.linalg.norm(d, axis=-1) <= cutoff]
            np.testing.assert_array_equal(tree.query_pairs(cutoff, box=box), expected)

    def test_neighbor_list_skin_rebuild_and_boundary_crossing(self):
        points = np.array([[.1, 0, 0], [9.8, 0, 0], [5., 0, 0]])
        neighbors = NeighborList(1., skin=.4, box=10.)
        pairs, diffs, distances = neighbors.geometry(points)
        np.testing.assert_array_equal(pairs, [[0, 1]])
        np.testing.assert_allclose(distances, [.3])
        points[0, 0] -= .15
        neighbors.geometry(points)
        self.assertEqual(neighbors.rebuilds, 1)
        points[0, 0] -= .1
        neighbors.geometry(points)
        self.assertEqual(neighbors.rebuilds, 2)
        neighbors.cutoff = 4.
        neighbors.geometry(points)
        self.assertEqual(neighbors.rebuilds, 3)

    def test_skin_keeps_approaching_pairs_and_random_motion_exact(self):
        rng = np.random.default_rng(123)
        points = rng.uniform(-4, 4, (80, 3))
        neighbors = NeighborList(1., skin=.5)
        for _ in range(30):
            points += rng.normal(scale=.04, size=points.shape)
            actual, diffs, distances = neighbors.geometry(points)
            i, j = np.triu_indices(len(points), 1)
            expected = np.stack([i, j], axis=-1)[np.linalg.norm(points[i]-points[j], axis=-1) < 1.]
            np.testing.assert_array_equal(actual, expected)
            np.testing.assert_allclose(distances, np.linalg.norm(diffs, axis=-1))

    def test_invalid_queries(self):
        for bounds in (np.ones(3), [[float('nan'), 0]], np.empty((0, 0))):
            with self.assertRaises(ValueError): BoundingVolumeHierarchy(bounds)
        with self.assertRaises(ValueError): BoundingVolumeHierarchy([[1, 1]], [[0, 0]])
        with self.assertRaises(ValueError): BoundingVolumeHierarchy([[0, 0]], leaf_size=0)
        with self.assertRaises(ValueError): BoundingVolumeHierarchy([[0, 0]]).refit([[0, 0], [1, 1]])
        with self.assertRaises(ValueError): BoundingVolumeHierarchy([[0, 0]]).query_pairs(-1)
        with self.assertRaises(ValueError): BoundingVolumeHierarchy([[-1, 0]]).query_pairs(1, box=5)
        for box in (np.eye(3), [-1, 1, 1], [float('nan')]*3):
            with self.assertRaises(ValueError): NeighborList(1, box=box).update(np.zeros((2, 3)))
        with self.assertRaises(ValueError): NeighborList(3., box=5.).update(np.zeros((2, 3)))


if __name__ == '__main__':
    unittest.main()
