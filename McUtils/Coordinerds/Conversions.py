import numpy as np
from .. import Numputils as nput
from ..Numputils import TensorDerivatives as td


__all__ = [
    "convert_cartesian_to_zmatrix",
    "convert_zmatrix_to_cartesians",
    "ZMatrixCoordinateConversion",
    "zmatrix_coordinate_conversion"
]

def get_dists(points, centers):
    """
    **LLM Docstring**

    Compute the Euclidean distance from each `center` to the corresponding `point` using `Numputils.pts_norms`.

    The arguments are passed in reversed order to `pts_norms` (`centers` first, then `points`), matching that routine's origin/endpoint convention. Leading batch dimensions are handled by the delegated Numputils routine.

    :param points: Endpoint Cartesian coordinates.
    :type points: np.ndarray
    :param centers: Origin Cartesian coordinates broadcast-compatible with `points`.
    :type centers: np.ndarray
    :return: Distances between corresponding centers and points.
    :rtype: np.ndarray
    """
    return nput.pts_norms(centers, points)

def get_angles(lefts, centers, rights):
    """
    **LLM Docstring**

    Compute angles for triples `(left, center, right)`.

    This is a thin wrapper around `Numputils.pts_angles` that suppresses the auxiliary cross-product vectors by setting `return_crosses=False`.

    :param lefts: Cartesian coordinates of the first endpoint of each angle.
    :type lefts: np.ndarray
    :param centers: Cartesian coordinates of the angle vertices.
    :type centers: np.ndarray
    :param rights: Cartesian coordinates of the second endpoint of each angle.
    :type rights: np.ndarray
    :return: Angle values for the supplied triples.
    :rtype: np.ndarray
    """
    return nput.pts_angles(lefts, centers, rights, return_crosses=False)

def get_diheds(points, centers, seconds, thirds):
    """
    **LLM Docstring**

    Compute signed dihedral angles for quadruples `(point, center, second, third)`.

    The coordinates are forwarded directly to `Numputils.pts_dihedrals`, which determines batching and angular units.

    :param points: Cartesian coordinates of the first atom in each dihedral.
    :type points: np.ndarray
    :param centers: Cartesian coordinates of the second atom.
    :type centers: np.ndarray
    :param seconds: Cartesian coordinates of the third atom.
    :type seconds: np.ndarray
    :param thirds: Cartesian coordinates of the fourth atom.
    :type thirds: np.ndarray
    :return: Dihedral-angle values for the supplied quadruples.
    :rtype: np.ndarray
    """
    return nput.pts_dihedrals(points, centers, seconds, thirds)


def tile_order_list(ol, ncoords):
    """
    **LLM Docstring**

    Repeat a Z-matrix ordering block until it contains one row per coordinate and offset atom-index columns in each repetition.

    The first four columns are treated as atom indices. For repetition `k`, all four are increased by `k * len(ol)`. Any columns after the fourth are copied unchanged as flags. `ncoords` must be an exact multiple of the number of rows in `ol`.

    :param ol: Two-dimensional ordering template with four index columns and optional trailing flag columns.
    :type ol: np.ndarray
    :param ncoords: Required number of rows in the expanded ordering.
    :type ncoords: int
    :return: Ordering array of shape `(ncoords, ol.shape[1])`.
    :rtype: np.ndarray
    :raises ValueError: If `ncoords` is not divisible by `len(ol)`.
    """
    nol = len(ol)
    ncol = len(ol[0])
    fsteps = ncoords / nol
    steps = int(fsteps)
    if steps != fsteps:
        raise ValueError(
            "Number of coordinates {} and number of specifed elements {} misaligned".format(
                ncoords,
                nol
            )
        )
    # broadcasts a single order spec to be a multiple order spec
    base_tile = np.broadcast_to(ol[:, :4], (steps, nol, 4))
    shift = np.reshape(np.arange(0, ncoords, nol), (steps, 1, 1))
    ol_tiled = base_tile + shift
    # now we add on extra flags
    if ncol > 4:
        flags_tiled = np.broadcast_to(ol[:, 4:], (steps, nol, ncol - 4))
        ol_tiled = np.concatenate([ol_tiled, flags_tiled], axis=-1)
    return np.reshape(ol_tiled, (ncoords, ncol))

def convert_cartesian_to_zmatrix(coords, *, ordering, use_rad=True, return_derivs=None, order=None,
            strip_embedding=False,
            derivative_method='new', constraints=None, constraint_options=None):
    """The ordering should be specified like:

    [
        [n1],
        [n2, n1]
        [n3, n1/n2, n1/n2]
        [n4, n1/n2/n3, n1/n2/n3, n1/n2/n3]
        [n5, ...]
        ...
    ]

    :param coords:    array of cartesian coordinates
    :type coords:     np.ndarray
    :param use_rad:   whether to user radians or not
    :type use_rad:    bool
    :param ordering:  optional ordering parameter for the z-matrix
    :type ordering:   None or tuple of ints or tuple of tuple of ints
    :param kw:        ignored key-word arguments
    :type kw:
    :return: z-matrix coords
    :rtype: np.ndarray
    """

    if constraints is not None:
        from .CoordinateSystems.CartesianToZMatrix import CartesianToZMatrixConverter
        converter = CartesianToZMatrixConverter()
        method = converter.convert_many if np.ndim(coords) > 2 else converter.convert
        return method(np.asarray(coords), ordering=ordering, use_rad=use_rad,
                      return_derivs=return_derivs, order=order,
                      strip_embedding=strip_embedding, derivative_method=derivative_method,
                      constraints=constraints, constraint_options=constraint_options)
    if coords.ndim > 2:
        base_shape = coords.shape
        new_coords = np.reshape(coords, (np.prod(base_shape[:-1]),) + base_shape[-1:])
        new_coords, ops = convert_cartesian_to_zmatrix(new_coords,
                                                       ordering=ordering,
                                                       use_rad=use_rad,
                                                       return_derivs=return_derivs,
                                                       order=order,
                                                       strip_embedding=strip_embedding,
                                                       derivative_method=derivative_method)
        single_coord_shape = (base_shape[-2] - 1, new_coords.shape[-1])
        new_shape = base_shape[:-2] + single_coord_shape
        new_coords = np.reshape(new_coords, new_shape)
        if return_derivs:
            ders = ops['derivs']
            # we assume we get a list of derivatives?
            reshaped_ders = [None] * len(ders)
            for i, v in enumerate(ders):
                single_base_shape = (base_shape[-2], new_coords.shape[-1])
                ders_shape = coords.shape + single_base_shape * i + single_coord_shape
                v = v.reshape(ders_shape)
                reshaped_ders[i] = v
                ops['derivs'] = reshaped_ders
        return new_coords, ops

    else:
        if return_derivs is None and order is not None and order > 0:
            return_derivs = True

        ncoords = len(coords)
        orig_ol = np.asanyarray(ordering)#ZMatrixCoordinates.canonicalize_order_list(ncoords, ordering)
        ol = orig_ol
        nol = len(ol)
        ncol = len(ol[0])
        fsteps = ncoords / nol
        steps = int(round(fsteps))

        # print(">> c2z >> ordering:", ol)

        multiconfig = nol < ncoords
        if multiconfig:
            ol = tile_order_list(ol, ncoords)
            mc_ol = ol.copy()

        # we define an order map that we'll index into to get the new indices for a
        # given coordinate
        om = 1 + np.argsort(ol[:, 0])
        if return_derivs and derivative_method != "old":
            og_ord = None
            if order is None:
                order = 1
            elif isinstance(order, list):
                og_ord = order
                order = max(order)

            if strip_embedding:
                specs = [
                    p
                    for n, (i, j, k, l) in enumerate(ordering[1:])
                    for p in (
                        [(i, j), (i, j, k), (i, j, k, l)]
                        if n > 1 else
                        [(i, j), (i, j, k)]
                        if n > 0 else
                        [(i, j)]
                    )
                ]
                if len(specs) > 3:
                    ix = np.concatenate([[0, 1], np.arange(3, len(specs), 3)])
                    jx = np.concatenate([[2], np.arange(4, len(specs), 3)])
                    kx = np.arange(5, len(specs), 3)
                elif len(specs) > 1:
                    ix = np.array([0, 1])
                    jx = np.array([2])
                    kx = None
                else:
                    ix = np.array([0])
                    jx = None
                    kx = None
            else:
                specs = [
                    p
                    for n, (i, j, k, l) in enumerate(ordering[1:])
                    for p in (
                        [(i, j), (i, j, k), (i, j, k, l)]
                    )
                ]
                ix = np.arange(0, len(specs), 3)
                jx = np.arange(1, len(specs), 3)
                kx = np.arange(2, len(specs), 3)

            crd = coords.reshape((steps, nol, 3))
            base_conv = nput.internal_coordinate_tensors(crd, specs, order=order, angle_ordering='ijk')
            if strip_embedding:
                dists = base_conv[0][..., ix]
                if jx is None:
                    angles = np.zeros((len(base_conv), 1))
                else:
                    angles = np.array([
                        np.concatenate([[0], a])
                        for a in base_conv[0][..., jx]
                    ])
                if kx is None:
                    diheds = np.zeros((len(base_conv), 2))
                else:
                    diheds = np.array([
                        np.concatenate([[0], d])
                        for d in base_conv[0][..., kx]
                    ])
            else:
                dists = base_conv[0][..., ix]
                angles = base_conv[0][..., jx]
                diheds = base_conv[0][..., kx]

            base_derivs = base_conv[1:]
            derivs = []
            nats = nol
            for n, d in enumerate(base_derivs):
                deriv = np.zeros(
                    (steps,)
                    + ((nats) * 3,) * (n + 1)
                    + ((nats - 1) * 3,)
                )
                if strip_embedding:
                    deriv[..., np.arange(0, deriv.shape[-1], 3)] = d[..., ix]
                    if jx is not None:
                        deriv[..., np.arange(1, deriv.shape[-1], 3)] = np.pad(
                            d[..., jx],
                            [[0, 0]] * (d.ndim - 1) + [[1, 0]]
                        )
                    if kx is not None:
                        deriv[..., np.arange(2, deriv.shape[-1], 3)] = np.pad(
                            d[..., kx],
                            [[0, 0]] * (d.ndim - 1) + [[2, 0]]
                        )
                else:
                    deriv[..., np.arange(0, deriv.shape[-1], 3)] = d[..., ix]
                    if jx is not None:
                        deriv[..., np.arange(1, deriv.shape[-1], 3)] = d[..., jx]
                    if kx is not None:
                        deriv[..., np.arange(2, deriv.shape[-1], 3)] = d[..., kx]
                derivs.append(deriv)

            if og_ord is not None:
                derivs = [derivs[o - 1] for o in og_ord]
        else:
            # need to check against the cases of like 1, 2, 3 atom molecules
            # annoying but not hard
            if return_derivs:
                derivs = [
                    np.zeros(coords.shape + (nol - 1, 3)),
                    np.zeros(coords.shape + (nol, 3) + (nol - 1, 3))
                ]
            if not multiconfig:
                ix = ol[1:, 0]
                jx = ol[1:, 1]
                dists = get_dists(coords[ix], coords[jx])
                if return_derivs:
                    _dists, dist_derivs, dist_derivs_2 = nput.dist_deriv(coords, ix, jx, order=2)
                    drang = np.arange(len(ix))
                    derivs[0][ix, :, drang, 0] = dist_derivs[0]
                    derivs[0][jx, :, drang, 0] = dist_derivs[1]

                    for i, x1 in enumerate([ix, jx]):
                        for j, x2 in enumerate([ix, jx]):
                            # print(i, j, x1, x2,
                            #       # dist_derivs_2[i, j][0, 0],
                            #       drang
                            #       )
                            derivs[1][x1, :, x2, :, drang, 0] = dist_derivs_2[i, j]

                if len(ol) > 2:
                    ix = ol[2:, 0]
                    jx = ol[2:, 1]
                    kx = ol[2:, 2]
                    angles = np.concatenate((
                        [0], get_angles(coords[ix], coords[jx], coords[kx])
                    ))
                    if not use_rad:
                        angles = np.rad2deg(angles)
                    if return_derivs:
                        _angles, angle_derivs, angle_derivs_2 = nput.angle_deriv(coords, jx, ix, kx, order=2)
                        drang = 1 + np.arange(len(ix))
                        # print(">>>>", np.max(np.abs(angle_derivs)))
                        derivs[0][jx, :, drang, 1] = angle_derivs[0]
                        derivs[0][ix, :, drang, 1] = angle_derivs[1]
                        derivs[0][kx, :, drang, 1] = angle_derivs[2]

                        for i, x1 in enumerate([jx, ix, kx]):
                            for j, x2 in enumerate([jx, ix, kx]):
                                derivs[1][x1, :, x2, :, drang, 1] = angle_derivs_2[i, j]
                else:
                    angles = np.array([0.])
                if len(ol) > 3:
                    ix = ol[3:, 0]
                    jx = ol[3:, 1]
                    kx = ol[3:, 2]
                    lx = ol[3:, 3]
                    if ol.shape[1] == 5:
                        raise NotImplementedError("psi angles might be unnecessary")
                        ix = ix.copy()
                        jx = jx.copy()
                        kx = kx.copy()
                        lx = lx.copy()
                        fx = ol[3:, 4]
                        swap_pos = np.where(fx == 1)
                        swap_i = ix[swap_pos]
                        swap_j = jx[swap_pos]
                        swap_k = kx[swap_pos]
                        swap_l = lx[swap_pos]
                        ix[swap_pos] = swap_l
                        jx[swap_pos] = swap_i
                        kx[swap_pos] = swap_j
                        lx[swap_pos] = swap_k

                    diheds = np.concatenate((
                        [0, 0],
                        get_diheds(coords[ix], coords[jx], coords[kx], coords[lx])
                    ))
                    if not use_rad:
                        diheds = np.rad2deg(diheds)
                    if return_derivs:
                        _diheds, dihed_derivs, dihed_derivs_2 = nput.dihed_deriv(coords, ix, jx, kx, lx, order=2)
                        drang = 2 + np.arange(len(ix))
                        derivs[0][ix, :, drang, 2] = dihed_derivs[0]
                        derivs[0][jx, :, drang, 2] = dihed_derivs[1]
                        derivs[0][kx, :, drang, 2] = dihed_derivs[2]
                        derivs[0][lx, :, drang, 2] = dihed_derivs[3]

                        for i, x1 in enumerate([ix, jx, kx, lx]):
                            for j, x2 in enumerate([ix, jx, kx, lx]):
                                derivs[1][x1, :, x2, :, drang, 2] = dihed_derivs_2[i, j]
                else:
                    diheds = np.array([0, 0])
                ol = ol[1:]

            else:  # multiconfig

                # we do all of this stuff with masking operations in the multiconfiguration cases
                mask = np.repeat(True, ncoords)
                mask[np.arange(0, ncoords, nol)] = False
                ix = ol[mask, 0]
                jx = ol[mask, 1]
                dists = get_dists(coords[ix], coords[jx])
                if return_derivs:
                    _, dist_derivs, dist_derivs_2 = nput.dist_deriv(coords, ix, jx, order=2)
                    drang = np.arange(nol - 1)
                    nreps = int(len(ix) / (nol - 1))
                    drang = np.broadcast_to(drang[np.newaxis], (nreps,) + drang.shape).flatten()
                    derivs[0][ix, :, drang, 0] = dist_derivs[0]
                    derivs[0][jx, :, drang, 0] = dist_derivs[1]

                    for i, x1 in enumerate([ix, jx]):
                        for j, x2 in enumerate([ix, jx]):
                            derivs[1][x1, :, x2 % nol, :, drang, 0] = dist_derivs_2[i, j]

                if nol > 2:
                    # set up the mask to drop all of the first bits
                    mask[np.arange(1, ncoords, nol)] = False
                    ix = ol[mask, 0]
                    jx = ol[mask, 1]
                    kx = ol[mask, 2]
                    angles = get_angles(coords[ix], coords[jx], coords[kx])
                    angles = np.append(angles, np.zeros(steps))
                    insert_pos = np.arange(0, ncoords - 1 * steps - 1, nol - 2)
                    angles = np.insert(angles, insert_pos, 0)
                    angles = angles[:ncoords - steps]
                    if not use_rad:
                        angles = np.rad2deg(angles)
                    if return_derivs:
                        # we might need to mess with the masks akin to the insert call...
                        _, angle_derivs, angle_derivs_2 = nput.angle_deriv(coords, jx, ix, kx, order=2)
                        drang = 1 + np.arange(nol - 2)
                        nreps = int(len(ix) / (nol - 2))
                        drang = np.broadcast_to(drang[np.newaxis], (nreps,) + drang.shape).flatten()
                        derivs[0][jx, :, drang, 1] = angle_derivs[0]
                        derivs[0][ix, :, drang, 1] = angle_derivs[1]
                        derivs[0][kx, :, drang, 1] = angle_derivs[2]

                        for i, x1 in enumerate([ix, jx, kx]):
                            for j, x2 in enumerate([ix, jx, kx]):
                                derivs[1][x1, :, x2 % nol, :, drang, 0] = angle_derivs_2[i, j]
                else:
                    angles = np.zeros(ncoords - steps)

                if nol > 3:
                    # set up mask to drop all of the second atom bits (wtf it means 'second')
                    mask[np.arange(2, ncoords, nol)] = False
                    ix = ol[mask, 0]
                    jx = ol[mask, 1]
                    kx = ol[mask, 2]
                    lx = ol[mask, 3]
                    if ol.shape[1] == 5:
                        raise ValueError("Unclear if there is a difference between tau and psi")
                        ix = ix.copy()
                        jx = jx.copy()
                        kx = kx.copy()
                        lx = lx.copy()
                        fx = ol[mask, 4]
                        swap_pos = np.where(fx == 1)
                        swap_i = ix[swap_pos]
                        swap_j = jx[swap_pos]
                        swap_k = kx[swap_pos]
                        swap_l = lx[swap_pos]
                        ix[swap_pos] = swap_l
                        jx[swap_pos] = swap_i
                        kx[swap_pos] = swap_j
                        lx[swap_pos] = swap_k
                    # print(ol)

                    diheds = get_diheds(coords[ix], coords[jx], coords[kx], coords[lx])
                    # pad diheds to be the size of ncoords
                    diheds = np.append(diheds, np.zeros(2 * steps))

                    # insert zeros where undefined
                    diheds = np.insert(diheds, np.repeat(np.arange(0, ncoords - 2 * steps - 1, nol - 3), 2), 0)
                    # take only as many as actually used
                    diheds = diheds[:ncoords - steps]
                    if not use_rad:
                        diheds = np.rad2deg(diheds)
                    if return_derivs:
                        # Negative sign because my dihed_deriv code is for slightly different
                        # ordering than expected
                        _, dihed_derivs, dihed_derivs_2 = nput.dihed_deriv(coords, ix, jx, kx, lx, order=2)
                        drang = 2 + np.arange(nol - 3)
                        nreps = int(len(ix) / (nol - 3))
                        drang = np.broadcast_to(drang[np.newaxis], (nreps,) + drang.shape).flatten()
                        derivs[0][ix, :, drang, 2] = dihed_derivs[0]
                        derivs[0][jx, :, drang, 2] = dihed_derivs[1]
                        derivs[0][kx, :, drang, 2] = dihed_derivs[2]
                        derivs[0][lx, :, drang, 2] = dihed_derivs[3]

                        for i, x1 in enumerate([ix, jx, kx, lx]):
                            for j, x2 in enumerate([ix, jx, kx, lx]):
                                derivs[1][x1, :, x2 % nol, :, drang, 0] = dihed_derivs_2[i, j]

                else:
                    diheds = np.zeros(ncoords - steps)

                # after the np.insert calls we have the right number of final elements, but too many
                # ol and om elements and they're generally too large
                # so we need to shift them down and mask out the elements we don't want
                mask = np.repeat(True, ncoords)
                mask[np.arange(0, ncoords, nol)] = False
                ol = np.reshape(ol[mask], (steps, nol - 1, ncol)) - np.reshape(np.arange(steps), (steps, 1, 1))
                ol = np.reshape(ol, (ncoords - steps, ncol))
                om = np.reshape(om[mask], (steps, nol - 1)) - nol * np.reshape(np.arange(steps), (steps, 1)) - 1
                om = np.reshape(om, (ncoords - steps,))

        final_coords = np.array(
            [
                dists, angles, diheds
            ]
        ).T

        if multiconfig:
            # figure out what to use for the axes
            origins = coords[mc_ol[1::nol, 1]]
            x_axes = coords[mc_ol[1::nol, 0]] - origins  # the first displacement vector
            y_axes = coords[mc_ol[
                2::nol, 0]] - origins  # the second displacement vector (just defines the x-y plane, not the real y-axis)
            axes = np.array([x_axes, y_axes]).transpose((1, 0, 2))
        else:
            origins = coords[ol[0, 1]]
            axes = np.array([coords[ol[0, 0]] - origins, coords[ol[1, 0]] - origins])

        ol = orig_ol
        om = om - 1
        if ncol == 5:
            ordering = np.array([
                np.argsort(ol[:, 0]), om[ol[:, 1]], om[ol[:, 2]], om[ol[:, 3]], ol[:, 4]
            ]).T
        else:
            ordering = np.array([
                np.argsort(ol[:, 0]), om[ol[:, 1]], om[ol[:, 2]], om[ol[:, 3]]
            ]).T
        opts = dict(use_rad=use_rad, ordering=ordering, origins=origins, axes=axes)

        # if we're returning derivs, we also need to make sure that they're ordered the same way the other data is...
        if return_derivs:
            opts['derivs'] = derivs  # [:1]

        return final_coords, opts


def convert_zmatrix_to_cartesians(
        coordlist,
        *,
        ordering,
        origins=None,
        axes=None,
        use_rad=True,
        return_derivs=None,
        order=None,
        constraints=None,
        constraint_options=None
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
    if constraints is not None:
        from .CoordinateSystems.ZMatrixToCartesian import ZMatrixToCartesianConverter
        converter = ZMatrixToCartesianConverter()
        method = converter.convert_many if np.ndim(coordlist) > 2 else converter.convert
        return method(np.asarray(coordlist), ordering=ordering, use_rad=use_rad,
                      origins=origins, axes=axes, return_derivs=return_derivs,
                      order=order, constraints=constraints, constraint_options=constraint_options)
    # TODO: introduce fast derivs back into this coordinate system by extracting "specs" from the ordering
    #      and then partially inverting
    if return_derivs: raise NotImplementedError("analytic derivatives need maintenance")

    # make sure we have the ordering stuff in hand
    ordering = np.asanyarray(ordering)
    coordlist = np.asanyarray(coordlist)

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

    if ordering.shape[-1] > 3:
        atom_ordering = ordering[:, :, 0]
        ordering = ordering[:, 1:, 1:]
    else:
        atom_ordering = None

    total_points = np.empty((sysnum, coordnum + 1, 3))
    return_deriv_order = order
    if return_deriv_order is None:
        if return_derivs is not True and return_derivs is not False and isinstance(return_derivs, int):
            return_derivs = True
            return_deriv_order = return_derivs
        elif return_derivs:
            return_deriv_order = 2
    if return_derivs is None:
        return_derivs = return_deriv_order is not None

    if return_derivs:
        derivs = [
            None,  # no need to stoare a copy of total_points here...
            np.zeros((sysnum, coordnum, 3, coordnum + 1, 3)),
            np.zeros((sysnum, coordnum, 3, coordnum, 3, coordnum + 1, 3))
        ]

    # first we put the origin whereever the origins are specified
    if origins is None:
        origins = [0, 0, 0]
    origins = np.asarray(origins)
    if len(origins.shape) < 2:
        origins = np.broadcast_to(origins, (sysnum, 3))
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
    x_pts = origins + nput.vec_normalize(axes[:, 0])
    y_pts = origins + nput.vec_normalize(axes[:, 1])

    dists = coordlist[:, 0, 0]
    if return_derivs:
        raise NotImplementedError('old Z-matrix derivatives disabled for instabilities')
        der_stuff = cartesian_from_rad_derivatives(origins,
                                                   x_pts, y_pts, dists,
                                                   None, None,
                                                   0,
                                                   np.full((len(dists),), -1, dtype=int),
                                                   np.full((len(dists),), -1, dtype=int),
                                                   np.full((len(dists),), -1, dtype=int),
                                                   derivs,
                                                   order=return_deriv_order
                                                   )
        total_points[:, 1] = der_stuff[0]
        if return_deriv_order > 0:
            derivs[1][np.arange(sysnum), :1, :, 1, :] = der_stuff[1]
        if return_deriv_order > 1:
            derivs[2][np.arange(sysnum), :1, :, :1, :, 1, :] = der_stuff[2]

    else:
        ref_points_1, _ = nput.cartesian_from_rad(origins, x_pts, y_pts, dists, None, None)
        total_points[:, 1] = ref_points_1

    # print(">> z2c >> ordering", ordering[0])

    # iteratively build the rest of the coords with one special cases for n=2
    for i in range(1, coordnum):
        # Get the distances away

        ref_coords1 = ordering[:, i, 0]  # reference atom numbers for first coordinate
        refs1 = total_points[np.arange(sysnum), ref_coords1.astype(int)]  # get the actual reference coordinates
        dists = np.reshape(coordlist[:, i, 0], (sysnum, 1))  # pull the requisite distances

        ref_coords2 = ordering[:, i, 1]  # reference atom numbers for second coordinate
        refs2 = total_points[
            np.arange(sysnum), ref_coords2.astype(int)]  # get the actual reference coordinates for the angle
        angle = coordlist[:, i, 1]  # pull the requisite angle values
        if not use_rad:
            angle = np.deg2rad(angle)

        if i == 1:
            refs3 = y_pts
            dihed = None
            ref_coords3 = np.full((len(dists),), -1, dtype=int)
            psi_flag = False
        else:
            ref_coords3 = ordering[:, i, 2]  # reference atom numbers for dihedral ref coordinate
            refs3 = total_points[
                np.arange(sysnum), ref_coords3.astype(int)]  # get the actual reference coordinates for the dihed
            dihed = coordlist[:, i, 2]  # pull proper dihedral values
            if not use_rad:
                dihed = np.deg2rad(dihed)
            if ordering.shape[-1] == 4:
                raise ValueError("Unclear if there is a difference between tau and psi")
                psi_flag = ordering[:, i, 3] == 1
                # dihed[psi_flag] = -dihed[psi_flag]
            else:
                psi_flag = False

        if return_derivs:
            if ordering.shape[-1] == 4:
                raise NotImplementedError("don't have derivatives for case with psi angles")
            der_stuff = nput.cartesian_from_rad_derivatives(
                refs1, refs2, refs3,
                dists, angle, dihed,
                i,
                ref_coords1,
                ref_coords2,
                ref_coords3,
                derivs,
                order=return_deriv_order
            )
            # crd, d1, d2 = stuff

            total_points[:, i + 1] = der_stuff[0]
            if return_deriv_order > 0:
                derivs[1][np.arange(sysnum), :i + 1, :, i + 1, :] = der_stuff[1]
            if return_deriv_order > 1:
                derivs[2][np.arange(sysnum), :i + 1, :, :i + 1, :, i + 1, :] = der_stuff[2]
        else:
            ref_points_1, _ = nput.cartesian_from_rad(refs1, refs2, refs3, dists, angle, dihed, psi=psi_flag)
            total_points[:, i + 1] = ref_points_1

    if atom_ordering is not None:
        rev_ord = atom_ordering  # np.argsort(atom_ordering, axis=1)
        total_points = total_points[np.arange(len(atom_ordering))[:, np.newaxis], rev_ord]  # wat?

    converter_opts = dict(use_rad=use_rad, ordering=ordering)
    if return_derivs:
        if return_deriv_order > 0:
            converter_opts['derivs'] = derivs[1:][:return_deriv_order]

    return total_points, converter_opts


class ZMatrixCoordinateConversion:
    """A reusable internal-coordinate conversion from a valid Z-matrix.

    ``zmatrix`` is a topologically ordered sequence of rows ``(atom, bond_ref,
    angle_ref, dihedral_ref)``. Initial rows may be shortened or padded with
    negative references. An existing three-column reference-only array is also
    accepted, with implicit atoms 0, 1, ... . Alternatively supply an insertion-
    ordered mapping ``atom: parents`` (or ``atom: {'parents': parents}``).

    This is a *construction chart*, not an arbitrary collection of internals:
    references precede the atom they place, lengths are positive, bends are in
    (0, pi), and reference triples used by later rows are noncollinear. The
    topology is assumed valid; no rigidity, completion, or branch search runs.

    Values use the nonembedding row order: the second atom's distance, the
    third atom's distance and bend, then distance/bend/torsion triples. Angles
    are in radians. ``input_coordinates`` records this exact derivative order.
    Targets are atom tuples of length 2, 3, or 4, in the desired output order.

    The compiled plan contains tree paths and scalar dot/triple contractions.
    It never constructs atomic positions, component vectors, or Cartesian
    derivatives. Evaluation caches are local to each call, so a plan can be
    reused for different values, batches, and derivative orders.
    """

    def __init__(self, zmatrix, coordinates=None):
        if hasattr(zmatrix, 'items'):
            rows = [(i,) + tuple(p['parents'] if isinstance(p, dict) else p)
                    for i, p in zmatrix.items()]
        else:
            rows = list(zmatrix)
            if rows and all(len(r) == 3 for r in rows):
                rows = [(0,)] + [(i + 1,) + tuple(r) for i, r in enumerate(rows)]
        self.ordering = tuple(tuple(int(a) for a in row[:min(n + 1, 4)])
                              for n, row in enumerate(rows))
        if not self.ordering:
            raise ValueError('a Z-matrix must contain a root atom')
        self.atoms = tuple(row[0] for row in self.ordering)
        self.input_coordinates = tuple(row[:k + 2]
            for row in self.ordering[1:] for k in range(len(row) - 1))
        self._value_slots = tuple((n, k) for n, row in enumerate(self.ordering)
                                  for k in range(len(row) - 1))
        self._inputs = {}
        offset = 0
        for edge, row in enumerate(self.ordering[1:]):
            self._inputs[edge] = tuple(range(offset, offset + len(row) - 1))
            offset += len(row) - 1
        self._parents = {row[0]: (row[1], n - 1)
                         for n, row in enumerate(self.ordering) if n}
        self._depths = {self.atoms[0]: 0}
        for atom, parent, *_ in self.ordering[1:]:
            self._depths[atom] = self._depths[parent] + 1
        self._paths = {}
        self._references = {}
        for edge, row in enumerate(self.ordering[1:]):
            if edge >= 2:
                atom, c, b, a = row
                self._references[edge] = (self._path(a, b), self._path(b, c))
        native = {self._canonical(c): i for i, c in enumerate(self.input_coordinates)}
        if coordinates is None:
            coordinates = self.input_coordinates
        else:
            coordinates = tuple(coordinates)
            if coordinates and nput.is_int(coordinates[0]):
                coordinates = (coordinates,)
        self.coordinates = tuple(tuple(int(i) for i in c) for c in coordinates)
        self._targets = []
        roots = set()
        for coord in self.coordinates:
            if not 2 <= len(coord) <= 4 or len(set(coord)) != len(coord):
                raise ValueError(f'expected 2, 3, or 4 distinct atoms, got {coord}')
            if any(i not in self.atoms for i in coord):
                raise ValueError(f'target contains an atom outside the Z-matrix: {coord}')
            direct = native.get(self._canonical(coord))
            if direct is not None:
                self._targets.append((direct, ()))
                continue
            if len(coord) == 2:
                paths = (self._path(*coord),)
            elif len(coord) == 3:
                a, b, c = coord
                paths = (self._path(b, a), self._path(b, c))
            else:
                paths = tuple(self._path(a, b) for a, b in zip(coord, coord[1:]))
            self._targets.append((None, paths))
            for left in paths:
                for right in paths:
                    roots.update(self._dot_dependencies(left, right))
            if len(coord) == 4:
                roots.update(self._triple_dependencies(*paths))
        # Explicit postorder traversal avoids recursion limits on long chains.
        schedule = []
        resolved = set()
        for root in sorted(roots):
            stack = [(root, False)]
            while stack:
                key, ready = stack.pop()
                if key in resolved:
                    continue
                if ready:
                    schedule.append(key)
                    resolved.add(key)
                else:
                    stack.append((key, True))
                    stack.extend((dep, False) for dep in sorted(self._dependencies(key), reverse=True)
                                 if dep not in resolved)
        self._schedule = tuple(schedule)

    @staticmethod
    def _canonical(coord):
        return min(coord, coord[::-1])

    def _path(self, a, b):
        key = (a, b)
        if key not in self._paths:
            left, right = a, b
            edges = []
            while left != right:
                if self._depths[left] >= self._depths[right]:
                    left, edge = self._parents[left]
                    edges.append((edge, -1))
                else:
                    right, edge = self._parents[right]
                    edges.append((edge, 1))
            path = tuple(sorted(edges))
            self._paths[key] = path
            self._paths[b, a] = tuple((i, -s) for i, s in path)
        return self._paths[key]

    @staticmethod
    def _gkey(i, j):
        return ('g', min(i, j), max(i, j))

    @staticmethod
    def _tkey(i, j, k):
        if i == j or i == k or j == k:
            return None, 0
        inversions = (i > j) + (i > k) + (j > k)
        return ('t',) + tuple(sorted((i, j, k))), (-1 if inversions % 2 else 1)

    def _dot_dependencies(self, left, right):
        return {self._gkey(i, j) for i, _ in left for j, _ in right}

    def _triple_dependencies(self, a, b, c):
        return {key for i, _ in a for j, _ in b for k, _ in c
                if (key := self._tkey(i, j, k)[0]) is not None}

    def _dependencies(self, key):
        kind, *indices = key
        if kind == 'c':
            u, v = self._references[indices[0]]
            return (self._dot_dependencies(u, u) | self._dot_dependencies(v, v)
                    | self._dot_dependencies(u, v))
        if kind == 'g':
            i, j = indices
            if i == j or self._bend_edge(i, j) is not None:
                return set()
            u, v = self._references[j]
            x = ((i, 1),)
            return ({('c', j)} | self._dot_dependencies(x, u)
                    | self._dot_dependencies(x, v) | self._triple_dependencies(x, u, v))
        i, j, k = indices
        u, v = self._references[k]
        x, y = ((i, 1),), ((j, 1),)
        return ({('c', k)} | self._triple_dependencies(x, y, u)
                | self._triple_dependencies(x, y, v)
                | self._dot_dependencies(x, u) | self._dot_dependencies(x, v)
                | self._dot_dependencies(y, u) | self._dot_dependencies(y, v))

    def _bend_edge(self, i, j):
        """Recognize a row's bend against a single existing reference edge."""
        if j == 1:
            _, center, other = self.ordering[2]
            return self._path(other, center)[0][1]
        if j >= 2:
            v = self._references[j][1]
            if len(v) == 1 and v[0][0] == i:
                return v[0][1]
        return None

    def __call__(self, values, order=None, *, value_format='flat'):
        """Evaluate all targets, or return ordinary derivative tensors through order.

        ``order=None`` returns an array of shape ``batch + (n_targets,)``.
        ``order=k`` returns ``[values, Jacobian, ..., D**k]``; degree ``d``
        has shape ``batch + (n_inputs,)*d + (n_targets,)``. Derivatives are
        ordinary partial derivatives, including every mixed partial, without
        factorial scaling. There is no fixed derivative-order cutoff.

        The default input shape is ``batch + (n_inputs,)``. Explicit
        ``value_format='matrix'`` accepts ``batch + (n_atoms-1, 3)`` (the
        existing converter layout), or ``batch + (n_atoms, 3)`` including the
        root row. Undefined embedding entries are ignored. Derivative axes
        always use the flat nonembedding input order.

        Torsion values are wrapped using atan2. Their derivatives describe
        the local continuous angular chart, including at planar geometries;
        the wrapped value has the usual branch cut at +/-pi. Singular
        reference frames and undefined target angles raise ValueError.
        """
        requested = order
        if order is None:
            order = 0
        if not nput.is_int(order) or order < 0:
            raise ValueError('derivative order must be a nonnegative integer')
        values = self._prepare_values(values, value_format)
        result = _ZMatrixCoordinateDerivatives(self, values, int(order)).evaluate()
        return result[0] if requested is None else result

    def _prepare_values(self, values, value_format='flat'):
        values = np.asarray(values, dtype=float)
        if value_format == 'matrix':
            if values.ndim < 2 or values.shape[-1] != 3 or values.shape[-2] not in (
                    len(self.atoms), len(self.atoms) - 1):
                raise ValueError('matrix values must have shape (..., n_atoms[-1], 3)')
            shift = len(self.atoms) - values.shape[-2]
            rows, cols = zip(*self._value_slots) if self._value_slots else ((), ())
            values = values[..., np.asarray(rows, dtype=int) - shift, np.asarray(cols, dtype=int)]
        elif value_format != 'flat':
            raise ValueError("value_format must be 'flat' or 'matrix'")
        if values.ndim < 1 or values.shape[-1] != len(self.input_coordinates):
            raise ValueError(f'expected {len(self.input_coordinates)} nonembedding Z-matrix values')
        return values

    def as_coordinate_system(self, reference, constraints=None, *, base_system=None,
                             value_format='matrix', chart=None, metric=None, name=None, **options):
        """Bind a finite, reduced CompositeCoordinateSystem to one reference.

        Off-manifold native proposals map to fixed free labels; lifting those
        labels retracts onto the bound constraint levels. Reuse the returned
        system for displaced geometries: rebuilding at each point would rebase
        the coordinates. Constraint functions and implicit jets stay intrinsic.
        """
        from .CoordinateSystems import CompositeCoordinateSystem, ZMatrixCoordinates, CoordinateSystem
        reference_options = dict(getattr(reference, 'converter_options', None) or {})
        if base_system is None:
            base_system = getattr(reference, 'system', None)
        raw = np.array(reference, dtype=float, copy=True)
        raw.setflags(write=False)
        q = self._prepare_values(raw, value_format)
        if q.ndim != 1:
            raise ValueError('bind a composite chart to one reference geometry')
        if base_system is None:
            base_system = (ZMatrixCoordinates if value_format == 'matrix' else
                           CoordinateSystem(dimension=(len(q),), coordinate_shape=(len(q),)))
        if value_format == 'matrix':
            layout = raw.shape
            shift = len(self.atoms) - layout[-2]
            slots = np.array([(row-shift)*3 + col for row,col in self._value_slots], dtype=int)
        else:
            layout, slots = raw.shape, np.arange(len(q))
        factor = np.array([1. if len(c) == 2 else
                           (1. if reference_options.get('use_rad', True) else np.pi/180.)
                           for c in self.input_coordinates])
        q = q * factor
        constraint_conversion = type(self)(self.ordering, ())

        def provider(values, order=0):
            return constraint_conversion.get_constraint_expansions(values, constraints, order=order)[1]

        def domain(values):
            distance = np.array([len(c) == 2 for c in self.input_coordinates])
            bend = np.array([len(c) == 3 for c in self.input_coordinates])
            return (np.all(np.isfinite(values), axis=-1)
                    & np.all(values[..., distance] > 0, axis=-1)
                    & np.all((values[..., bend] > 0) & (values[..., bend] < np.pi), axis=-1))

        if chart is None:
            chart = nput.ConstrainedCoordinateChart(q, provider, metric=metric, domain=domain, **options)
        elif len(chart.reference) != len(q):
            raise ValueError('bound chart has a different Z-matrix dimension')
        d = chart.dimension
        default_options = dict(reference_options,
            ordering=reference_options.get('ordering',
                np.asarray([row + (-1,)*(4-len(row)) for row in self.ordering])),
            use_rad=reference_options.get('use_rad', True))
        default_options.pop('derivs', None)
        default_options.pop('constraints', None)
        default_options.pop('constraint_result', None)

        def forward(values, order=0, return_derivs=None, **kwargs):
            native = self._prepare_values(values, value_format) * factor
            jet = chart.to_free(native, order=order)
            opts = dict(default_options)
            if order:
                batch = native.shape[:-1]
                first = np.zeros(batch + (raw.size, d))
                first[..., slots, :] = factor[:, None] * jet[1]
                opts['derivs'] = [first.reshape(batch + layout + (d,))]
                opts['derivs'] += [np.broadcast_to(0., batch + layout*k + (d,)) for k in range(2, order+1)]
            return jet[0], opts

        def inverse(values, order=0, return_derivs=None, **kwargs):
            jet = chart.get_expansion(values, order=order)
            batch = np.shape(values)[:-1]
            packed = np.broadcast_to(raw, batch + layout).copy().reshape(batch + (raw.size,))
            packed[..., slots] = jet[0] / factor
            opts = dict(default_options)
            if order:
                derivatives = []
                for degree, tensor in enumerate(jet[1:], 1):
                    full = np.zeros(batch + (d,)*degree + (raw.size,))
                    full[..., slots] = tensor / factor
                    derivatives.append(full.reshape(batch + (d,)*degree + layout))
                opts['derivs'] = derivatives
            return packed.reshape(batch + layout), opts

        system = CompositeCoordinateSystem.register(base_system, forward, inverse_conversion=inverse,
            jacobian=lambda values, order=1, **kw: forward(values, order=order, **kw)[1]['derivs'],
            inverse_jacobian=lambda values, order=1, **kw: inverse(values, order=order, **kw)[1]['derivs'],
            pointwise=False, batched=True, name=name, dimension=(d,), coordinate_shape=(d,))
        system.constraint_chart = chart
        system.zmatrix_conversion = self
        system.embedding_coords = None
        system.reference_values = raw.copy()
        system.converter_options = dict(default_options)
        return system

    def get_expansion(self, values, order=0, *, value_format='flat', transformation=None):
        """Full coordinate jet, optionally expressed in a precomputed free chart."""
        expansion = self(values, order=order, value_format=value_format)
        return (nput.constrain_coordinate_expansion(expansion, order=order, transformation=transformation)
                if transformation is not None else expansion)

    def get_constraint_expansion(self, values, order=1, *, value_format='flat'):
        """Use these coordinates as constraints, in canonical flat input axes."""
        values = self._prepare_values(values, value_format)
        return nput.constraint_expansion(self, values, order=order)

    def get_constraint_expansions(self, values, constraints, order=1, *, coordinate_expansion=None):
        """Pool target and function-constraint internals in one canonical plan.

        Providers are functions returning full jets, CoordinateFunctions, or
        atom tuples for frozen internals. Compatible Z-matrix converters share
        one union of dependencies; expression evaluation receives slices of the
        same precomputed jet. Return ``(target_jet, canonical_constraint_jet)``.
        """
        values = self._prepare_values(values)
        if constraints is None:
            providers = []
        elif callable(constraints) or hasattr(constraints, 'get_expansion'):
            providers = [constraints]
        else:
            providers = list(constraints)
            if providers and all(nput.is_int(i) for i in providers):
                providers = [tuple(providers)]
        # Keep one compiled pool, independent of derivative order and numerical
        # values. Finite lifts repeatedly evaluate this same constraint set.
        key = tuple(('internal', tuple(provider))
                    if isinstance(provider, (tuple, list, np.ndarray)) and all(nput.is_int(i) for i in provider)
                    else ('function', id(provider), id(getattr(provider, 'coordinate_conversion', None)))
                    for provider in providers)
        previous = getattr(self, '_constraint_plan', None)
        if previous is None or previous[0] != key:
            internals, functions = [], []
            for provider in providers:
                if isinstance(provider, (tuple, list, np.ndarray)) and all(nput.is_int(i) for i in provider):
                    internals.append(tuple(provider))
                else:
                    functions.append(provider)
            if internals:
                functions.insert(0, type(self)(self.ordering, internals))
            converters = [self]
            for provider in functions:
                conversion = (provider if isinstance(provider, ZMatrixCoordinateConversion) else
                              getattr(provider, 'coordinate_conversion', None))
                if isinstance(conversion, ZMatrixCoordinateConversion) and conversion.ordering == self.ordering:
                    converters.append(conversion)
            coordinates = list(self.coordinates)
            for conversion in converters[1:]:
                for coordinate in conversion.coordinates:
                    if coordinate not in coordinates:
                        coordinates.append(coordinate)
            merged = self if tuple(coordinates) == self.coordinates else type(self)(self.ordering, coordinates)
            extra = type(self)(self.ordering, coordinates[len(self.coordinates):])
            positions = {c: i for i, c in enumerate(coordinates)}
            selections = {id(c): [positions[x] for x in c.coordinates] for c in converters}
            # functions retain providers, so identity keys cannot be recycled.
            previous = key, (functions, merged, extra, selections)
            self._constraint_plan = previous
        functions, merged, extra, selections = previous[1]
        if coordinate_expansion is None:
            combined = merged(values, order=order)
        elif not extra.coordinates:
            combined = coordinate_expansion
        else:
            extra_jet = extra(values, order=order)
            combined = [np.concatenate((coordinate_expansion[d], extra_jet[d]), axis=-1)
                        for d in range(order + 1)]
        cache = {identity: [term[..., indices] for term in combined]
                 for identity, indices in selections.items()}
        jets = []
        for provider in functions:
            if id(provider) in cache:
                jets.append(nput.constraint_expansion(provider, values, order=order, expansion=cache[id(provider)]))
            else:
                conversion = getattr(provider, 'coordinate_conversion', None)
                kwargs = ({'coordinate_expansion': cache[id(conversion)]} if id(conversion) in cache else {})
                jets.append(nput.constraint_expansion(provider, values, order=order, **kwargs))
        if jets:
            constraints = [np.concatenate([jet[0] for jet in jets], axis=-1)]
            if order:
                constraints += nput.concatenate_expansions([jet[1:] for jet in jets])
        else:
            constraints = [np.empty(values.shape[:-1] + (values.shape[-1],) * d + (0,))
                           for d in range(order + 1)]
        return cache[id(self)], constraints

    def constrained_expansion(self, values, constraints=None, order=1, *, value_format='flat',
                              constraint_expansion=None, transformation=None,
                              return_info=False, **options):
        """Local derivatives with omitted internals or generic functions frozen.

        The reference must be feasible; constraints are frozen at their current
        values. This computes a local chart, not a finite constraint solve.
        All decomposition, curvature, and consistency checks are in Numputils.
        """
        values = self._prepare_values(values, value_format)
        if transformation is None:
            derivative_order = max(1, order)
            if constraint_expansion is None:
                expansion, constraint_expansion = self.get_constraint_expansions(values, constraints, order=derivative_order)
            else:
                if constraints is not None:
                    raise ValueError('provide constraint functions or a precomputed constraint jet, not both')
                expansion = self(values, order=order)
            return nput.constrain_coordinate_expansion(expansion, constraint_expansion[1:], order=order,
                                                       return_info=return_info, **options)
        if constraints is not None or constraint_expansion is not None:
            raise ValueError('a precomputed chart already fixes the constraints')
        return nput.constrain_coordinate_expansion(self(values, order=order), order=order,
                                                   transformation=transformation, return_info=return_info, **options)


class _ZMatrixCoordinateDerivatives:
    """Per-evaluation scalar contractions, using Numputils' derivative algebra."""

    def __init__(self, conversion, values, order):
        self.conversion = conversion
        self.values = values
        self.order = order
        self.cache = {}
        self.inputs = {}
        self.zero = [np.zeros(values.shape[:-1])] + [0] * order

    def input(self, index):
        if index not in self.inputs:
            result = [self.values[..., index]]
            if self.order:
                gradient = np.zeros_like(self.values)
                gradient[..., index] = 1
                result += [gradient] + [0] * (self.order - 1)
            self.inputs[index] = result
        return self.inputs[index]

    def add(self, *terms):
        return td.add_expansions(*terms, order=self.order) if terms else self.zero

    def scale(self, term, factor):
        return td.scale_expansion(term, factor)

    def subtract(self, a, b):
        return td.subtract_expansions(a, b, order=self.order)

    def multiply(self, a, b):
        return td.scalarprod_deriv(a, b, self.order)

    def power(self, term, exponent, context, *, allow_zero=False, roundoff_scale=None):
        value = np.asarray(term[0])
        if allow_zero and self.order == 0 and roundoff_scale is not None:
            tolerance = 64 * np.finfo(float).eps * roundoff_scale
            value = np.where((value < 0) & (value >= -tolerance), 0., value)
            term = [value]
        if np.any(~np.isfinite(value)) or np.any(value < 0) or (
                np.any(value == 0) and not (allow_zero and self.order == 0)):
            raise ValueError(f'singular {context} in Z-matrix coordinate conversion')
        return td.scalarpow_deriv(term, exponent, self.order)

    def trig(self, term, cosine=False):
        function = nput.cos_deriv if cosine else nput.sin_deriv
        return td.scalarfunc_deriv(function, term, self.order)

    def atan2(self, sine, cosine):
        if np.any((np.asarray(sine[0]) == 0) & (np.asarray(cosine[0]) == 0)):
            raise ValueError('undefined target angle in Z-matrix coordinate conversion')
        # All inputs are expansions of ordinary scalar functions. The existing
        # signed-angle recurrence applies directly, with symmetric partials.
        return td._arctan2_deriv(sine, cosine, self.order, symmetric_coordinates=True)

    def dot(self, left, right):
        c = self.conversion
        return self.add(*(self.scale(self.cache[c._gkey(i, j)], si * sj)
                          for i, si in left for j, sj in right))

    def triple(self, a, b, c):
        terms = []
        for i, si in a:
            for j, sj in b:
                for k, sk in c:
                    key, sign = self.conversion._tkey(i, j, k)
                    if sign:
                        terms.append(self.scale(self.cache[key], si * sj * sk * sign))
        return self.add(*terms)

    def coefficients(self, edge):
        u, v = self.conversion._references[edge]
        length, bend, torsion = (self.input(i) for i in self.conversion._inputs[edge])
        vv, uv, uu = self.dot(v, v), self.dot(u, v), self.dot(u, u)
        inverse_v = self.power(vv, -.5, 'reference bond')
        inverse_cross = self.power(self.subtract(self.multiply(uu, vv), self.multiply(uv, uv)),
                                   -.5, 'reference plane')
        ls = self.multiply(length, self.trig(bend))
        lsc = self.multiply(ls, self.trig(torsion, cosine=True))
        alpha = self.scale(self.multiply(self.multiply(lsc, self.multiply(vv, inverse_v)),
                                        inverse_cross), -1)
        beta = self.add(self.scale(self.multiply(self.multiply(length, self.trig(bend, cosine=True)),
                                                inverse_v), -1),
                        self.multiply(self.multiply(self.multiply(lsc, uv), inverse_v), inverse_cross))
        gamma = self.multiply(self.multiply(ls, self.trig(torsion)), inverse_cross)
        return alpha, beta, gamma

    def evaluate_invariant(self, key):
        kind, *indices = key
        c = self.conversion
        if kind == 'c':
            return self.coefficients(indices[0])
        if kind == 'g':
            i, j = indices
            if i == j:
                length = self.input(c._inputs[i][0])
                return self.multiply(length, length)
            sign = c._bend_edge(i, j)
            if sign is not None:
                left, right = self.input(c._inputs[i][0]), self.input(c._inputs[j][0])
                bend = self.input(c._inputs[j][1])
                return self.scale(self.multiply(self.multiply(left, right), self.trig(bend, cosine=True)),
                                  -sign)
            u, v = c._references[j]
            x = ((i, 1),)
            alpha, beta, gamma = self.cache['c', j]
            return self.add(self.multiply(alpha, self.dot(x, u)), self.multiply(beta, self.dot(x, v)),
                            self.multiply(gamma, self.triple(x, u, v)))
        i, j, k = indices
        u, v = c._references[k]
        x, y = ((i, 1),), ((j, 1),)
        alpha, beta, gamma = self.cache['c', k]
        determinant = self.subtract(self.multiply(self.dot(x, u), self.dot(y, v)),
                                    self.multiply(self.dot(x, v), self.dot(y, u)))
        return self.add(self.multiply(alpha, self.triple(x, y, u)),
                        self.multiply(beta, self.triple(x, y, v)), self.multiply(gamma, determinant))

    def evaluate_target(self, coord, target):
        direct, paths = target
        if direct is not None:
            term = self.input(direct)
            if len(coord) == 4:
                term = [np.arctan2(np.sin(term[0]), np.cos(term[0]))] + term[1:]
            return term
        if len(coord) == 2:
            bound = sum(np.abs(self.values[..., self.conversion._inputs[i][0]]) for i, _ in paths[0]) ** 2
            return self.power(self.dot(paths[0], paths[0]), .5, f'target distance {coord}',
                              allow_zero=True, roundoff_scale=bound)
        if len(coord) == 3:
            a, b = paths
            aa, bb, ab = self.dot(a, a), self.dot(b, b), self.dot(a, b)
            self.power(aa, .5, f'target angle {coord}')
            self.power(bb, .5, f'target angle {coord}')
            sine = self.power(self.subtract(self.multiply(aa, bb), self.multiply(ab, ab)),
                              .5, f'target angle {coord}', allow_zero=True,
                              roundoff_scale=np.abs(aa[0] * bb[0]) + ab[0] ** 2)
            return self.atan2(sine, ab)
        a, b, c = paths
        aa, bb, cc = self.dot(a, a), self.dot(b, b), self.dot(c, c)
        ab, bc, ac = self.dot(a, b), self.dot(b, c), self.dot(a, c)
        self.power(self.subtract(self.multiply(aa, bb), self.multiply(ab, ab)),
                   .5, f'first target dihedral plane {coord}')
        self.power(self.subtract(self.multiply(bb, cc), self.multiply(bc, bc)),
                   .5, f'second target dihedral plane {coord}')
        sine = self.multiply(self.power(bb, .5, f'target dihedral axis {coord}'), self.triple(a, b, c))
        cosine = self.subtract(self.multiply(ab, bc), self.multiply(bb, ac))
        return self.atan2(sine, cosine)

    def evaluate(self):
        for key in self.conversion._schedule:
            self.cache[key] = self.evaluate_invariant(key)
        targets = [self.evaluate_target(coord, target)
                   for coord, target in zip(self.conversion.coordinates, self.conversion._targets)]
        batch, dimension = self.values.shape[:-1], self.values.shape[-1]
        return [np.stack([np.broadcast_to(t[degree], batch + (dimension,) * degree)
                          for t in targets], axis=-1) if targets else
                np.empty(batch + (dimension,) * degree + (0,))
                for degree in range(self.order + 1)]


def zmatrix_coordinate_conversion(zmatrix, values, coordinates=None, order=None, *, value_format='flat'):
    """Derive a batch of distances, bends, and signed torsions from a valid Z-matrix.

    See :class:`ZMatrixCoordinateConversion` for topology/value formats and
    derivative tensor axes. Passing a compiled conversion as ``zmatrix`` reuses
    its paths and contraction schedule; in that case omit ``coordinates``.

    Examples
    --------
    ``zmatrix_coordinate_conversion(ordering, q, [(0, 4), (0, 2, 4),
    (0, 1, 3, 4)], order=3)`` returns values and every partial derivative
    through third order with respect to the nonembedding Z-matrix values.
    """
    if isinstance(zmatrix, ZMatrixCoordinateConversion):
        if coordinates is not None:
            raise ValueError('coordinates are already fixed by the compiled conversion')
        conversion = zmatrix
    else:
        conversion = ZMatrixCoordinateConversion(zmatrix, coordinates)
    return conversion(values, order=order, value_format=value_format)
