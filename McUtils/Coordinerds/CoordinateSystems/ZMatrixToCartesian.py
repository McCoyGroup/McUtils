from .CoordinateSystemConverter import CoordinateSystemConverter
from .CommonCoordinateSystems import CartesianCoordinates3D, ZMatrixCoordinates
from ...Numputils import *
import numpy as np

class ZMatrixToCartesianConverter(CoordinateSystemConverter):
    """
    A converter class for going from ZMatrix coordinates to Cartesian coordinates
    """

    @property
    def types(self):
        return (ZMatrixCoordinates, CartesianCoordinates3D)

    def default_ordering(self, coordlist):
        if coordlist.shape[-1] == 6:
            ordering = coordlist[:, :, (0, 2, 4)]
            coordlist = coordlist[:, :, (1, 3, 5)]
        else:
            r = np.arange(len(coordlist[0]))
            ordering = np.broadcast_to(
                np.array([r, np.roll(r, 1), np.roll(r, 2)]).T[np.newaxis],
                coordlist.shape[:2] + (3,)
            )
        return ordering, coordlist

    @staticmethod
    def _placement_expansion(values, ordering, atom_ordering, origins, axes, order,
                             use_rad=True, coordinate_expansion=None):
        """Propagate local jets through the same sequential placement as values."""
        batch, shape = values.shape[:-2], values.shape[-2:]
        size = int(np.prod(shape))
        if coordinate_expansion is None:
            coordinate_expansion = [np.broadcast_to(np.eye(size), batch + (size, size)).reshape(
                batch + (size,) + shape)] + [0] * (order - 1)
        size = coordinate_expansion[0].shape[len(batch)]
        def constant(value):
            return [value] + [0] * order
        def scalar(row, col):
            jet = [values[..., row, col]] + [
                0 if is_zero(t) else t[..., row, col] for t in coordinate_expansion[:order]]
            return scale_expansion(jet, np.pi/180) if col and not use_rad else jet
        def gather(points, indices):
            frames = np.arange(len(values))
            result = []
            for degree in range(order + 1):
                tensor = np.stack([np.broadcast_to(p[degree], batch + (size,)*degree + (3,))
                                   for p in points], axis=-2)
                result.append(tensor[frames, ..., indices, :])
            return result
        x = constant(origins + vec_normalize(axes[..., 0, :]))
        y = constant(origins + vec_normalize(axes[..., 1, :]))
        points = [constant(origins)]
        points.append(cartesian_from_rad_expansion(points[0], x, y, scalar(0, 0), order=order))
        for row in range(1, shape[0]):
            xa = gather(points, ordering[:, row, 0].astype(int))
            xb = gather(points, ordering[:, row, 1].astype(int))
            xc = y if row == 1 else gather(points, ordering[:, row, 2].astype(int))
            points.append(cartesian_from_rad_expansion(xa, xb, xc, scalar(row, 0), scalar(row, 1),
                                                       None if row == 1 else scalar(row, 2), order=order))
        jets = []
        for degree in range(order + 1):
            tensor = np.stack([np.broadcast_to(p[degree], batch + (size,)*degree + (3,))
                               for p in points], axis=-2)
            if atom_ordering is not None:
                # Take-along keeps the batch axis ahead of all derivative axes.
                indices = np.argsort(atom_ordering, axis=-1).reshape(batch + (1,)*degree + (-1, 1))
                tensor = np.take_along_axis(tensor, indices, axis=-2)
            jets.append(tensor if degree == 0 else tensor.reshape(batch + (size,)*degree + (-1,)))
        return jets

    def convert_many(self,
                     coordlist, *,
                     ordering, origins=None, axes=None, use_rad=True,
                     return_derivs=False,
                     order=None,
                     check_overlapping=False,
                     check_angles=True,
                     check_ordering=False,
                     use_rotation_matrices=False,
                     use_direct_expansions=False,
                     coordinate_expansion=None,
                     orthogonalize_derivatives=True,
                     spec=None,
                     constraints=None,
                     constraint_options=None,
                     **kw
                     ):
        """Expects to get a list of configurations
        These will look like:
            [
                [dist, angle, dihedral]
                ...
            ]
        and ordering will be
            [
                [pos, point, line, plane]
                ...
            ]
        **For efficiency it is assumed that all configurations have the same length**

        :param coordlist:
        :type coordlist:
        :param origins:
        :type origins:
        :param axes:
        :type axes:
        :param use_rad:
        :type use_rad:
        :param kw:
        :type kw:
        :param ordering:
        :type ordering:
        :param return_derivs:
        :type return_derivs:
        :return:
        :rtype:
        """
        constraint_result = None
        constrained_derivatives = None
        cached_cartesians = None
        original_ordering = ordering
        if constraints is not None:
            coordlist, projection_options = ZMatrixCoordinates.constrain_coords(
                coordlist, ordering=ordering, constraints=constraints,
                origins=origins, axes=axes, use_rad=use_rad,
                constraint_options=constraint_options, return_derivs=return_derivs,
                order=order, derivative_kind='cartesian'
            )
            constraint_result = projection_options['constraint_result']
            constrained_derivatives = projection_options.get('derivs')
            # The solver's final placement check already constructed these
            # coordinates in the requested frame and atom order. Reuse that
            # accepted reference rather than place the whole molecule again.
            if not check_overlapping:
                records = np.asarray(constraint_result, dtype=object).reshape(-1)
                cached_cartesians = np.stack([record['cartesians'] for record in records])
            check_angles = False
            return_derivs, order = False, None
        #TODO: introduce fast derivs back into this coordinate system by extracting "specs" from the ordering
        #      and then partially inverting
        # if return_derivs: raise NotImplementedError("analytic derivatives need maintenance")

        # make sure we have the ordering stuff in hand
        if ordering is None:
           ordering, coordlist = self.default_ordering(coordlist)
        else:
            ordering = np.asanyarray(ordering)
        coordlist = np.asarray(coordlist)

        # if np.min(ordering) > 0:
        #     ordering = ordering - 1
        # dim_diff = coordlist.ndim - ordering.ndim
        # if dim_diff > 0:
        #     missing = coordlist.shape[:dim_diff]
        #     ordering = np.broadcast_to(ordering, missing + ordering.shape )

        sysnum = len(coordlist)
        coordnum = len(coordlist[0])
        if ordering.ndim == 2:
            ordering = np.repeat(ordering[np.newaxis], sysnum, axis=0)

        if check_ordering:
            from ..ZMatrices import validate_zmatrix
            for o in ordering:
                validate_zmatrix(o)


        if ordering.shape[-1] > 3:
            atom_ordering = ordering[:, :, 0]
            ordering = ordering[:, 1:, 1:]
            # TODO: figure out what else I changed that required this...
            reord = np.argsort(atom_ordering, axis=-1)
            ordering = np.array([
                r[o]
                for o, r in zip(ordering, reord)
            ])
        else:
            atom_ordering = None

        total_points = (np.zeros((sysnum, coordnum+1, 3))
                        if cached_cartesians is None else cached_cartesians)
        if return_derivs:
            if order is not None:
                return_deriv_order = order
                if not is_int(return_deriv_order): return_deriv_order = return_deriv_order[-1] # order can be a list
            elif (
                    return_derivs is not True
                    and return_derivs is not False
                    and is_int(return_derivs)
            ):
                return_deriv_order = return_derivs
                return_derivs = True
            else:
                return_deriv_order = 1
        # first we put the origin whereever the origins are specified
        if origins is None:
            origins = [0, 0, 0]
        origins = np.asarray(origins)
        if len(origins.shape) < 2:
            origins = np.broadcast_to(origins, (sysnum, 3))
        if cached_cartesians is None:
            total_points[:, 0] = origins

        # set up the next points by just setting them along the x-axis by default
        if axes is None:
            axes = [1, 0, 0]
        axes = np.asarray(axes)
        if axes.ndim == 1:
            axes = np.array([
                axes,
                [0, 1, 0]
            ])  # np.concatenate((np.random.uniform(low=.5, high=1, size=(2,)), np.zeros((1,)) ))])
        if axes.ndim == 2:
            axes = np.broadcast_to(axes[np.newaxis], (sysnum, 2, 3))
        x_pts = origins + vec_normalize(axes[:, 0])
        y_pts = origins + vec_normalize(axes[:, 1])

        if cached_cartesians is not None:
            converter_opts = dict(use_rad=use_rad, ordering=original_ordering,
                origins=origins, axes=axes, constraint_result=constraint_result)
            if constrained_derivatives is not None:
                converter_opts['derivs'] = constrained_derivatives
            return cached_cartesians, converter_opts

        if return_derivs and not use_direct_expansions:
            expansion = self._placement_expansion(coordlist, ordering, atom_ordering,
                origins, axes, return_deriv_order, use_rad=use_rad,
                coordinate_expansion=coordinate_expansion)
            return expansion[0], dict(use_rad=use_rad, ordering=original_ordering,
                origins=origins, axes=axes, derivs=expansion[1:])

        dists = coordlist[:, 0, 0]
        ref_points_1, _ = cartesian_from_rad(origins, x_pts, y_pts, dists, None, None,
                                            use_rotation_matrices=use_rotation_matrices)
        total_points[:, 1] = ref_points_1

        # print(">> z2c >> ordering", ordering[0])

         # iteratively build the rest of the coords with one special cases for n=2
        for i in range(1, coordnum):
            # Get the distances away

            ref_coords1 = ordering[:, i, 0] # reference atom numbers for first coordinate
            refs1 = total_points[np.arange(sysnum), ref_coords1.astype(int)] # get the actual reference coordinates
            dists = np.reshape(coordlist[:, i, 0], (sysnum, 1)) # pull the requisite distances

            ref_coords2 = ordering[:, i, 1] # reference atom numbers for second coordinate
            refs2 = total_points[np.arange(sysnum), ref_coords2.astype(int)] # get the actual reference coordinates for the angle
            angle = coordlist[:, i, 1] # pull the requisite angle values
            if check_angles:
                mask = np.where(np.abs(angle - np.pi) < 1e-8)
                if len(mask[0]) > 0:
                    angle = angle.copy()
                    angle[mask] = np.pi - 1e-4
            if not use_rad:
                angle = np.deg2rad(angle)

            if i == 1:
                refs3 = y_pts
                dihed = None
                ref_coords3 = np.full((len(dists),), -1, dtype=int)
                psi_flag = False
            else:
                ref_coords3 = ordering[:, i, 2] # reference atom numbers for dihedral ref coordinate
                refs3 = total_points[np.arange(sysnum), ref_coords3.astype(int)] # get the actual reference coordinates for the dihed
                dihed = coordlist[:, i, 2] # pull proper dihedral values
                if not use_rad:
                    dihed = np.deg2rad(dihed)
                if ordering.shape[-1] == 4:
                    raise ValueError("Unclear if there is a difference between tau and psi")
                    psi_flag = ordering[:, i, 3] == 1
                    # dihed[psi_flag] = -dihed[psi_flag]
                else:
                    psi_flag = False

            #TODO: add coplanar check
            if check_overlapping:
                bad_vs = np.linalg.norm(refs2 - refs1, axis=-1) < 1e-8
                if np.any(bad_vs):
                    refs2[..., bad_vs, :] = refs1[..., bad_vs, :] + x_pts[0][np.newaxis, np.newaxis, :] # eh
                bad_us = np.linalg.norm(refs3 - refs2, axis=-1) < 1e-8
                if np.any(bad_us):
                    refs3[..., bad_us, :] = refs2[..., bad_us, :] + y_pts[0][np.newaxis, np.newaxis, :] # eh
            ref_points_1, _ = cartesian_from_rad(refs1, refs2, refs3, dists, angle, dihed,
                psi=psi_flag, use_rotation_matrices=use_rotation_matrices)
            total_points[:, i+1] = ref_points_1

        if atom_ordering is not None:
            rev_ord = np.argsort(atom_ordering, axis=1)
            total_points = total_points[np.arange(len(atom_ordering))[:, np.newaxis], rev_ord] #wat?

        converter_opts = dict(use_rad=use_rad, ordering=ordering)
        if constraint_result is not None:
            converter_opts.update(ordering=original_ordering, origins=origins, axes=axes,
                                  constraint_result=constraint_result)
            if constrained_derivatives is not None:
                converter_opts['derivs'] = constrained_derivatives
        if return_derivs:
            if use_direct_expansions:
                if spec is None:
                    raise ValueError("`spec` is required to handle re-expansion")
                #TODO: handle multiple different orderings...
                _, inv = spec.get_expansion(total_points,
                                            order=return_deriv_order,
                                            orthogonalize=orthogonalize_derivatives,
                                            return_inverse=use_direct_expansions)
                converter_opts['derivs'] = inv

        return total_points, converter_opts

    def convert(self, coords, **kw):
        """dipatches to convert_many but only pulls the first"""
        total_points, opts = self.convert_many(coords[np.newaxis], **kw)
        if 'derivs' in opts:
            opts['derivs'] = [o[0] for o in opts['derivs']]
        if 'constraint_result' in opts:
            opts['constraint_result'] = opts['constraint_result'][0]
        return total_points[0], opts

__converters__ = [ ZMatrixToCartesianConverter() ]
