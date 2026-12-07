from .CoordinateSystemConverter import CoordinateSystemConverter
from .CommonCoordinateSystems import CartesianCoordinates3D, SphericalCoordinates
from ...Numputils import vec_dots, vec_crosses, vec_normalize
import numpy as np
# this import gets bound at load time, so unfortunately PyCharm can't know just yet
# what properties its class will have and will try to claim that the files don't exist

class CartesianToSphericalConverter(CoordinateSystemConverter):
    """
    Cartesian to (radius, azimuth, polar angle), inverse to SphericalToCartesian.

    The orthogonal frame directions are the zero-azimuth axis and the negative
    polar axis, matching ``polar_to_cartesian``. For the usual XYZ spherical
    chart, supply ``axes=[[1,0,0],[0,0,-1]]``. Azimuths are signed; polar angles
    lie in [0, pi]. ``use_rad=False`` returns both angles in degrees.
    """

    @property
    def types(self):
        return (CartesianCoordinates3D, SphericalCoordinates)

    def convert_many(self, coords, use_rad=True, origin=None, axes=None, **kw):
        """
        Convert points with arbitrary leading batch dimensions.
        """
        coords = np.asanyarray(coords)
        if origin is None:
            origin = [0., 0., 0.]
        origin = np.asanyarray(origin)
        origin_spec = origin
        for d in range(coords.ndim - origin.ndim):
            origin = np.expand_dims(origin, 0)
        if axes is None:
            axes = [[1., 0., 0.], [0., 0., 1.]]
        axes = np.asanyarray(axes)
        axes_spec = axes
        for d in range(coords.ndim - axes[0].ndim):
            axes = [np.expand_dims(a, 0) for a in axes]

        coords = coords - origin
        dists = np.linalg.norm(coords, axis=-1)
        x_axis = vec_normalize(axes[0])
        normal = vec_normalize(axes[1])
        y_axis = vec_crosses(x_axis, normal)
        axial = vec_dots(coords, normal)
        projected = coords - axial[..., np.newaxis]*normal
        planar_norm = np.linalg.norm(projected, axis=-1)
        angles = np.arctan2(vec_dots(coords,y_axis),vec_dots(coords,x_axis))
        angles = np.where(planar_norm == 0, 0., angles)
        if not use_rad:
            angles = np.rad2deg(angles)
        polars = np.arctan2(planar_norm, -axial)
        polars = np.where(dists == 0, 0., polars)
        if not use_rad:
            polars = np.rad2deg(polars)

        return (
            np.concatenate([np.expand_dims(x, -1) for x in [dists, angles, polars]], axis=-1),
            dict(**kw, origin=origin_spec, axes=axes_spec)
        )

    def convert(self, coords, ordering=None, use_rad=True, return_derivs=False, **kw):
        return self.convert_many(coords,use_rad=use_rad,**kw)

__converters__ = [ CartesianToSphericalConverter() ]
