"""Sampled scalar fields on affine product grids.

Temporal interpolation is pointwise linear, on the same physical grid and in
the same coordinate units. It performs no resampling, normalization, or sign
alignment. Those operations must be requested separately by the caller.
"""
import base64
import numpy as np

from .Interpolator import ProductGridInterpolator

__all__ = ["ScalarField"]


class ScalarField:
    coordinate_units = None
    default_normal_direction = 'auto'

    def __init__(self, values, origin=None, axes=None, coordinate_units=None, **interpolation_options):
        values = np.asarray(values)
        if np.iscomplexobj(values):
            raise ValueError("ScalarField requires real scalar values")
        values = np.asarray(values, dtype=float)
        if values.ndim == 0 or any(n < 2 for n in values.shape) or not np.all(np.isfinite(values)):
            raise ValueError("ScalarField requires a finite grid with at least two points per axis")
        dimension = values.ndim
        origin = np.zeros(dimension) if origin is None else np.asarray(origin, dtype=float)
        axes = np.eye(dimension) if axes is None else np.asarray(axes, dtype=float)
        if (origin.shape != (dimension,) or axes.shape != (dimension, dimension)
                or not np.all(np.isfinite(origin)) or not np.all(np.isfinite(axes))):
            raise ValueError("origin and axes must describe the scalar grid's dimension")
        if np.linalg.matrix_rank(axes) != dimension:
            raise ValueError("ScalarField grid axes must be nonsingular")
        self.values, self.origin, self.axes = values, origin, axes
        self.steps = np.asarray(values.shape, dtype=int)
        self.coordinate_units = coordinate_units
        self.interpolation_opts = interpolation_options
        self._interpolator = None

    @property
    def inverse_axes(self):
        return np.linalg.inv(self.axes)

    @property
    def element_volume(self):
        return abs(np.linalg.det(self.axes))

    @staticmethod
    def coords_from_grid(origin, axes, steps):
        indices = np.moveaxis(np.indices(tuple(steps)), 0, -1)
        return indices @ axes + origin

    @property
    def grid_coords(self):
        return self.coords_from_grid(self.origin, self.axes, self.steps)

    def embed_points(self, points):
        return (np.asarray(points) - self.origin) @ self.inverse_axes

    def unembed_points(self, points):
        return np.asarray(points) @ self.axes + self.origin

    @property
    def interpolator(self):
        if self._interpolator is None:
            self._interpolator = ProductGridInterpolator(
                [np.arange(n) for n in self.steps], self.values, **self.interpolation_opts)
        return self._interpolator

    def evaluate(self, points):
        return self.interpolator(self.embed_points(points))

    __call__ = evaluate

    def integrate(self, axis=None, *, method="trapezoid"):
        """Integrate a sampled field, returning a lower-dimensional ScalarField.

        ``axis=None`` integrates all grid axes and returns a scalar. An integer
        or tuple selects grid directions to integrate out. ``trapezoid`` treats
        samples as nodes of the bounded grid; ``sum`` treats them as equal-volume
        voxel samples (the usual cube-density sum). Signed values stay signed.

        A partial integral uses physical line/area measure along the integrated
        directions. The remaining grid is expressed in an orthonormal basis of
        their perpendicular complement. This coarea geometry preserves total
        integrals even for oblique grids; multiplying independent axis lengths
        would generally be wrong. ``result.integration_metadata`` records the
        basis mapping physical coordinates to these reduced coordinates, the
        source grid, quadrature, and measure units. ``integration_source`` retains
        the source field, including cube metadata when available.

        Only existing grid-axis directions can be integrated. Oblique affine
        grids are supported, but a new unaligned physical direction requires
        resampling and is deliberately not accepted here. No interpolation or
        regridding occurs: work is array quadrature plus a few small matrices
        whose dimension is the grid dimension, not its number of samples.
        Each integrated dimension contributes one power of ``coordinate_units``
        to the field values. Reduced coordinates are obtained from original
        physical coordinates by ``x @ coordinate_basis.T``.
        """
        import operator
        if method not in ("trapezoid", "sum"):
            raise ValueError("method must be 'trapezoid' or 'sum'")
        dimension = self.values.ndim
        if (np.iscomplexobj(self.values) or not np.all(np.isfinite(self.values))
                or np.shape(self.axes) != (dimension, dimension)
                or np.shape(self.origin) != (dimension,)
                or not np.all(np.isfinite(self.axes)) or not np.all(np.isfinite(self.origin))
                or np.linalg.matrix_rank(self.axes) != dimension):
            raise ValueError("integration requires a finite real field on a nonsingular affine grid")
        if isinstance(axis, (bool, np.bool_)):
            raise ValueError("integration axes must be integer grid-axis indices")
        if axis is None:
            integrated = tuple(range(dimension))
        else:
            try:
                requested = (operator.index(axis),)
            except TypeError:
                try:
                    requested = tuple(axis)
                except TypeError as error:
                    raise ValueError("integration axes must be integer grid-axis indices") from error
            integrated = []
            for item in requested:
                if isinstance(item, (bool, np.bool_)):
                    raise ValueError("integration axes must be integer grid-axis indices")
                try:
                    item = operator.index(item)
                except TypeError as error:
                    raise ValueError("integration axes must be integer grid-axis indices") from error
                if not -dimension <= item < dimension:
                    raise ValueError("integration axis is out of range")
                integrated.append(item % dimension)
            if len(set(integrated)) != len(integrated):
                raise ValueError("integration axes must be unique")
            integrated = tuple(sorted(integrated))
        grid = self
        if not integrated:
            return grid
        values = np.asarray(grid.values, dtype=float)
        if method == "sum":
            values = np.sum(values, axis=integrated)
        else:
            trapezoid = getattr(np, 'trapezoid', None)
            if trapezoid is None:
                trapezoid = np.trapz
            for index in reversed(integrated):
                values = trapezoid(values, dx=1., axis=index)
        if len(integrated) == dimension:
            return float(values * grid.element_volume)
        directions = grid.axes[list(integrated)]
        measure = float(np.sqrt(np.linalg.det(directions @ directions.T)))
        remaining = [i for i in range(dimension) if i not in integrated]
        integrated_basis, _ = np.linalg.qr(directions.T, mode='reduced')
        perpendicular = grid.axes[remaining] - (grid.axes[remaining] @ integrated_basis) @ integrated_basis.T
        basis, triangular = np.linalg.qr(perpendicular.T, mode='reduced')
        signs = np.where(np.diag(triangular) < 0, -1., 1.)
        basis = (basis * signs).T
        result = ScalarField(values * measure, origin=grid.origin @ basis.T,
                             axes=grid.axes[remaining] @ basis.T,
                             coordinate_units=self.coordinate_units, **grid.interpolation_opts)
        result.integration_source = self
        result.integration_metadata = dict(
            axis=integrated, remaining_axis=tuple(remaining), method=method,
            coordinate_basis=basis.tolist(), coordinate_units=self.coordinate_units,
            measure_dimension=len(integrated), element_measure=measure,
            source_origin=grid.origin.tolist(), source_axes=grid.axes.tolist(),
            source_steps=list(grid.values.shape))
        return result

    def require_compatible(self, other, *, atol=0., rtol=0.):
        if not isinstance(other, ScalarField):
            raise TypeError("field interpolation requires another ScalarField")
        if self.values.shape != other.values.shape:
            raise ValueError("scalar fields must have the same grid shape; resample explicitly first")
        if self.coordinate_units != other.coordinate_units:
            raise ValueError("scalar fields must use the same coordinate units")
        if not (np.allclose(self.origin, other.origin, atol=atol, rtol=rtol)
                and np.allclose(self.axes, other.axes, atol=atol, rtol=rtol)):
            raise ValueError("scalar fields must share the same physical grid; resample explicitly first")
        return other

    def interpolate(self, other, fraction, *, method="linear"):
        self.require_compatible(other)
        if method != "linear":
            raise ValueError("supported scalar-field interpolation method: 'linear'")
        fraction = float(fraction)
        if not np.isfinite(fraction) or not 0 <= fraction <= 1:
            raise ValueError("interpolation fraction must be finite and between zero and one")
        if fraction == 0:
            return self
        if fraction == 1:
            return other
        field = ScalarField((1 - fraction) * self.values + fraction * other.values,
                            origin=self.origin, axes=self.axes, coordinate_units=self.coordinate_units,
                            **self.interpolation_opts)
        if self.default_normal_direction == other.default_normal_direction:
            field.default_normal_direction = self.default_normal_direction
        return field

    def get_isosurface(self, isovalue, **options):
        if self.values.ndim != 3:
            raise ValueError("isosurface extraction requires a three-dimensional ScalarField")
        from .Surfaces.MarchingCubesSurface import marching_cubes
        return marching_cubes(self.values, isovalue, transformation=self.unembed_points, **options)

    def isosurface(self, isovalue, **options):
        from .Surfaces.ScalarFieldIsosurface import ScalarFieldIsosurface
        options.setdefault('normal_direction', self.default_normal_direction)
        return ScalarFieldIsosurface(self, isovalue, **options)

    def to_animation_data(self):
        """Lossless portable values; grid order is NumPy's C order (z fastest)."""
        if not np.all(np.isfinite(self.values)):
            raise ValueError("animated scalar fields must contain only finite values")
        return dict(shape=list(self.values.shape), origin=self.origin.tolist(), axes=self.axes.tolist(),
                    coordinate_units=self.coordinate_units, encoding="float64-le-base64",
                    values=base64.b64encode(np.asarray(self.values, dtype='<f8').tobytes()).decode('ascii'))
