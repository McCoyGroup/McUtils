"""Public spherical conversions preserve quadrants, frames, units, and shape."""
import unittest
import numpy as np
from McUtils.Coordinerds import CoordinateSet,CartesianCoordinates3D,SphericalCoordinates

class SphericalCoordinateConversionTests(unittest.TestCase):
    def test_known_cartesian_axes_and_quadrants(self):
        xyz=np.array([[1,0,0],[0,1,0],[-1,0,0],[0,-1,0],[0,0,1],[0,0,-1],[0,0,0]],float)
        q=np.asarray(CoordinateSet(xyz,CartesianCoordinates3D).convert(SphericalCoordinates,
            axes=[[1,0,0],[0,0,-1]]))
        np.testing.assert_allclose(q[:,0],[1,1,1,1,1,1,0],atol=1.e-14)
        np.testing.assert_allclose(q[:,1]%(2*np.pi),[0,np.pi/2,np.pi,3*np.pi/2,0,0,0],atol=1.e-14)
        np.testing.assert_allclose(q[:,2],[np.pi/2]*4+[0,np.pi,0],atol=1.e-14)

    def test_single_point_and_batched_cartesian_roundtrips(self):
        rng=np.random.default_rng(638)
        for shape in [(1,3),(9,3),(2,4,3)]:
            xyz=rng.normal(size=shape)
            for axes in [None,[[1,0,0],[0,0,-1]],[[0,2,0],[0,0,3]]]:
                for use_rad in [True,False]:
                    with self.subTest(shape=shape,axes=axes,radians=use_rad):
                        options=dict(origin=[.3,-.4,.7],use_rad=use_rad)
                        if axes is not None:options['axes']=axes
                        q=CoordinateSet(xyz,CartesianCoordinates3D).convert(SphericalCoordinates,**options)
                        back=q.convert(CartesianCoordinates3D,**options)
                        self.assertEqual(back.shape,xyz.shape)
                        np.testing.assert_allclose(back,xyz,atol=3.e-14,rtol=0)
                        # Retained frame metadata must survive another round trip.
                        again=back.convert(SphericalCoordinates,use_rad=use_rad).convert(CartesianCoordinates3D,use_rad=use_rad)
                        self.assertEqual(again.shape,xyz.shape)
                        np.testing.assert_allclose(again,xyz,atol=3.e-14,rtol=0)

    def test_signed_spherical_angles_in_a_rotated_frame(self):
        q=np.array([[1.1,-2.9,.2],[2.4,-.3,1.4],[3.1,.9,2.8],[1.3,2.6,.7]])
        options=dict(origin=[.2,.4,-.3],axes=[[0,0,2],[3,0,0]])
        xyz=CoordinateSet(q,SphericalCoordinates).convert(CartesianCoordinates3D,**options)
        back=np.asarray(xyz.convert(SphericalCoordinates,**options))
        np.testing.assert_allclose(back[:,0],q[:,0],atol=1.e-14)
        np.testing.assert_allclose(np.arctan2(np.sin(back[:,1]-q[:,1]),np.cos(back[:,1]-q[:,1])),0,atol=1.e-14)
        np.testing.assert_allclose(back[:,2],q[:,2],atol=1.e-14)

if __name__=='__main__':unittest.main()
