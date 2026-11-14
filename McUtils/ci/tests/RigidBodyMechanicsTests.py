"""Generic mechanics tests use McUtils directly, with no Psience imports."""
import unittest
import numpy as np
from scipy.spatial.transform import Rotation
from McUtils import Numputils as nput


class RigidBodyMechanicsTests(unittest.TestCase):
    coordinates = np.array([[0., 0., 0.], [1.2, .1, 0.], [-.2, .8, .2], [.1, -.2, 1.1]])
    masses = np.array([2., 3., 4., 5.])

    def test_reference_frame_reuses_inertia_and_embedding_conventions(self):
        moments, frame = nput.rigid_body_frame(self.coordinates, self.masses)
        center = np.average(self.coordinates, weights=self.masses, axis=0)
        inertia = sum(m*(np.dot(r, r)*np.eye(3)-np.outer(r, r)) for r, m in zip(self.coordinates-center, self.masses))
        np.testing.assert_allclose(moments, np.linalg.eigvalsh(inertia))
        np.testing.assert_allclose(frame.com, center)
        np.testing.assert_allclose(frame.coords @ frame.axes.T + frame.com, self.coordinates, atol=2.e-14)
        np.testing.assert_allclose(np.linalg.det(frame.axes), 1., atol=2.e-14)
        from McUtils.Numputils.CoordinateFrames import principle_axis_embedded_coords
        legacy = principle_axis_embedded_coords(self.coordinates, self.masses)
        np.testing.assert_allclose(legacy.coords, frame.coords)

    def test_orientation_and_placement_for_point_linear_planar_and_general_bodies(self):
        references = [np.zeros((1, 3)), np.array([[-1., 0., 0.], [2., 0., 0.]]),
                      np.array([[0., 0., 0.], [1., 0., 0.], [.3, .7, 0.]]), self.coordinates]
        transform = Rotation.from_rotvec([.4, -.7, .2]).as_matrix()
        for reference in references:
            masses = np.arange(len(reference))+1.
            moments, frame = nput.rigid_body_frame(reference, masses)
            moved = reference @ transform.T + np.array([3., -2., 1.])
            rotation = nput.rigid_body_orientations(frame.coords, moved, masses, moments=moments)
            result = nput.rigid_body_coordinates(frame.coords, np.average(moved, weights=masses, axis=0), rotation)
            np.testing.assert_allclose(result, moved, atol=3.e-14)

    def test_velocity_projection_matches_existing_frame_projector(self):
        velocities = np.random.default_rng(81).normal(size=self.coordinates.shape)
        # Existing frame projector removes rigid modes; its complement retains them.
        removed = nput.translation_rotation_projector(self.coordinates, self.masses)
        expected = ((np.eye(12)-removed) @ velocities.ravel()).reshape(4, 3)
        actual = nput.rigid_body_velocity_projection(self.coordinates, velocities, self.masses)
        np.testing.assert_allclose(actual, expected, atol=3.e-14)

    def test_wrench_distribution_preserves_virtual_work_and_momenta(self):
        force, torque = np.array([.2, -.3, .1]), np.array([-.5, .7, .2])
        site_force = nput.rigid_body_force_distribution(self.coordinates, force, torque, self.masses)
        f, t = nput.rigid_body_wrench(self.coordinates, site_force, self.masses)
        np.testing.assert_allclose(f, force, atol=2.e-14)
        np.testing.assert_allclose(t, torque, atol=2.e-14)
        linear, omega = np.array([.1, .2, -.3]), np.array([.2, -.1, .4])
        velocities = nput.rigid_body_velocities(self.coordinates, linear, omega, self.masses)
        np.testing.assert_allclose(nput.rigid_body_angular_velocity(self.coordinates, velocities, self.masses), omega, atol=2.e-14)
        np.testing.assert_allclose(np.sum(site_force*velocities), np.dot(force, linear)+np.dot(torque, omega), atol=2.e-14)

    def test_free_rotation_batches_point_linear_and_nonlinear_bodies(self):
        moments = np.array([[0., 0., 0.], [0., 2., 2.], [1.2, 2., 2.7]])
        momentum = np.array([[0., 0., 0.], [0., 0., 1.4], [.2, -.3, .7]])
        rotation = np.broadcast_to(np.eye(3), (3, 3, 3)).copy()
        for _ in range(50):
            rotation = nput.rigid_body_free_rotation(rotation, momentum, moments, .01)
        np.testing.assert_allclose(rotation[0], np.eye(3))
        np.testing.assert_allclose(rotation[1], Rotation.from_rotvec([0., 0., .35]).as_matrix(), atol=2.e-14)
        for _ in range(50):
            rotation = nput.rigid_body_free_rotation(rotation, momentum, moments, -.01)
        np.testing.assert_allclose(rotation, np.broadcast_to(np.eye(3), rotation.shape), atol=5.e-14)

    def test_invalid_and_unobservable_states(self):
        with self.assertRaises(ValueError): nput.rigid_body_frame(self.coordinates, [1., 0., 1., 1.])
        with self.assertRaises(ValueError): nput.rigid_body_coordinates([[0., 0., 0.]], [0., 0., 0.], np.diag([-1., 1., 1.]))
        with self.assertRaisesRegex(ValueError, 'unobservable'):
            nput.rigid_body_force_distribution([[-1., 0., 0.], [1., 0., 0.]], [0., 0., 0.], [1., 0., 0.])
        with self.assertRaisesRegex(ValueError, 'unobservable'):
            nput.rigid_body_free_rotation(np.eye(3), [1., 0., 0.], [0., 0., 0.], .1)


if __name__ == '__main__':
    unittest.main()
