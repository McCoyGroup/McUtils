"""Regression coverage for public mixed periodic tensor-grid interpolation."""
import unittest
import numpy as np
from McUtils.Zachary import Interpolator, ProductGridInterpolator, PointMesh


class InterpolatorPeriodicityTests(unittest.TestCase):
    def test_mixed_axes_and_derivatives(self):
        r = np.linspace(2., 5., 5)
        phi = np.linspace(0., 2*np.pi, 17)
        z = np.linspace(-1., 1., 5)
        grid = np.stack(np.meshgrid(r, phi, z, indexing='ij'), axis=-1)
        vals = grid[..., 0]**2 + (1-grid[..., 2]**2)*np.cos(grid[..., 1])
        interp = Interpolator(grid, vals, periodic=np.array([False, True, False]))
        np.testing.assert_array_equal(PointMesh(grid).subgrids[1], phi)
        points = np.array([[3.1, .21, -.4], [4.2, 1.2, .6]])
        shifted = points+np.array([0., 8*np.pi, 0.])
        np.testing.assert_allclose(interp(points), interp(shifted), atol=1.e-11)
        expected = points[:, 0]**2+(1-points[:, 2]**2)*np.cos(points[:, 1])
        np.testing.assert_allclose(interp(points), expected, atol=1.e-4)
        for order in ([0, 0, 0], [0, 1, 0], [0, 2, 0], [1, 0, 0]):
            f = interp.derivative(order)
            np.testing.assert_allclose(f(points), f(shifted), atol=1.e-10)
            seam = np.array([[3., 0., .2], [3., 2*np.pi, .2]])
            np.testing.assert_allclose(f(seam)[0], f(seam)[1], atol=1.e-10)
        np.testing.assert_allclose(interp.derivative([1,0,0])(points), 2*points[:,0], atol=1.e-10)
        outside = points.copy(); outside[:,0] += 3
        self.assertGreater(float(np.max(abs(interp(outside)-interp(points)))), 15)

    def test_one_dimension_and_boundary_conditions(self):
        x = np.linspace(0, 2*np.pi, 17)
        f = Interpolator(x, np.sin(x), periodic=True)
        for order in (0,1,2):
            d = f.derivative(order)
            np.testing.assert_allclose(d(.37), d(.37+6*np.pi), atol=1.e-12)
        x = np.linspace(0, 1, 5)
        f = Interpolator(x, x**3, boundary_conditions=([(1,0.)],[(1,3.)]))
        np.testing.assert_allclose(f.derivative(1)([0,1]), [0,3], atol=1.e-12)

    def test_invalid_periodic_axis_specs(self):
        x = np.linspace(0,1,5)
        for flags in ([True, False], [1], []):
            with self.assertRaisesRegex(ValueError, 'one boolean per grid axis'):
                ProductGridInterpolator(x,x,periodic=flags)
        with self.assertRaises(ValueError):
            ProductGridInterpolator(x,x,periodic=True)


if __name__ == '__main__':
    unittest.main()
