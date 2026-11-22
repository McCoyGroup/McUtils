"""
Convenience functions that are inefficient, but are maybe a bit easier to work with?
"""

from collections import namedtuple
import numpy as np

from .CoordinateSystems import *

__all__ = [
    "cartesian_to_zmatrix",
    "zmatrix_to_cartesian"
]

zm_type = namedtuple("zms", ["coords", "ordering", "origins", "axes"])
def cartesian_to_zmatrix(coords, ordering=None, use_rad=True, *, constraints=None, constraint_options=None):
    """
    Converts Cartesians to Z-Matrix coords and returns the underlying arrays

    :param coords: input Cartesians
    :type coords: np.ndarray
    :param ordering: the Z-matrix ordering as a list of lists
    :type ordering:
    :return: Z-matrix coords
    :rtype: Iterable[np.ndarray | list]
    """

    zms = CoordinateSet(coords, system=CartesianCoordinates3D).convert(
        ZMatrixCoordinates, ordering=ordering, use_rad=use_rad,
        constraints=constraints, constraint_options=constraint_options
    )
    return zm_type(np.asarray(zms), zms.converter_options['ordering'], zms.converter_options['origins'], zms.converter_options['axes'])

def zmatrix_to_cartesian(coords, ordering=None, origins=None, axes=None, use_rad=True, *,
                        constraints=None, constraint_options=None):
    """
    Converts Z-maztrix coords to Cartesians

    :param coords:
    :type coords: np.ndarray
    :param ordering:
    :type ordering:
    :param origins:
    :type origins:
    :param axes:
    :type axes:
    :param use_rad:
    :type use_rad:
    :return:
    :rtype:
    """
    carts = CoordinateSet(coords, ZMatrixCoordinates).convert(
        CartesianCoordinates3D,
        ordering=ordering, origins=origins, axes=axes, use_rad=use_rad,
        constraints=constraints, constraint_options=constraint_options
    )
    return np.asarray(carts)
