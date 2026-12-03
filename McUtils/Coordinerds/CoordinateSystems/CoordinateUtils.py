"""
Little utils that both CoordinateSet and CoordinateSystem needed
"""

import numpy as np

__all__ = [
    "is_multiconfig",
    "mc_safe_apply",
    "coordinate_shape"
]

def coordinate_shape(coords, system=None):
    """Resolve one configuration's actual shape without mutating its system."""
    shape = getattr(system, 'coordinate_shape', None)
    if shape is None:
        shape = getattr(system, 'dimension', None)
    if isinstance(shape, (int, np.integer)):
        shape = (int(shape),)
    if shape is None:
        shape = (None, None) if np.ndim(coords) > 1 else (None,)
    shape = tuple(shape)
    if np.ndim(coords) < len(shape):
        raise ValueError('coordinate array has fewer axes than its coordinate system')
    actual = np.shape(coords)[-len(shape):] if shape else ()
    # Shapes declare configuration rank. Some existing systems also accept
    # alternate layouts (e.g. packed six-column Z-matrices); their converters
    # validate the actual trailing dimensions.
    return actual


def _flat_derivatives(derivatives, source, target, batch):
    """Normalize local input-first jets before generic series composition."""
    if isinstance(derivatives, np.ndarray):
        derivatives = [derivatives]
    nin, nout = int(np.prod(source)), int(np.prod(target))
    result = []
    for degree, tensor in enumerate(derivatives, 1):
        expected = source * degree + target
        if np.ndim(tensor) == 0 and tensor == 0:
            result.append(0)
            continue
        tensor = np.asarray(tensor)
        if tensor.shape == expected:
            tensor = np.broadcast_to(tensor, batch + expected)
        elif tensor.shape == batch + (nin,) * degree + (nout,):
            result.append(tensor)
            continue
        if tensor.shape != batch + expected:
            raise ValueError(f'derivative {degree} has shape {tensor.shape}; expected {batch + expected}')
        result.append(tensor.reshape(batch + (nin,) * degree + (nout,)))
    return result


def _restore_derivatives(derivatives, source, target, batch):
    return [np.broadcast_to(t, batch + source * degree + target)
            if np.ndim(t) == 0 else np.asarray(t).reshape(batch + source * degree + target)
            for degree, t in enumerate(derivatives, 1)]

def is_multiconfig(coords, coord_shape=None):
    if coord_shape is None:
        coord_shape = (None, None)
    return len(coords.shape) > len(coord_shape)

def mc_safe_apply(fun, coords, coord_shape=None):
    """Applies fun to the coords in such a way that it will apply to an array of valid
    coordinates (as determined by dimension of the basis). This will either be a single configuration
    or multiple configurations

    :param fun:
    :type fun:
    :return:
    :rtype:
    """

    if coord_shape is None:
        coord_shape = (None, None)
    if is_multiconfig(coords, coord_shape):
        base_shape = coords.shape
        rank = len(coord_shape)
        batch = base_shape[:-rank]
        new_shape = (int(np.prod(batch)),) + base_shape[-rank:]
        coords = np.reshape(coords, new_shape)
        new_coords = fun(coords)
        rest = None
        if not isinstance(new_coords, np.ndarray):
            rest = new_coords[1:]
            new_coords = new_coords[0]
        revert_shape = batch + new_coords.shape[1:]
        new_coords = np.reshape(new_coords, revert_shape)
        if rest is not None:
            if len(rest) == 1 and isinstance(rest[0], dict):
                opts = dict(rest[0])
                if 'derivs' in opts:
                    jets = opts['derivs']
                    if isinstance(jets, np.ndarray):
                        jets = [jets]
                    opts['derivs'] = [np.asarray(t).reshape(batch + np.shape(t)[1:])
                                      if np.ndim(t) and np.shape(t)[0] == new_shape[0] else t
                                      for t in jets]
                result = opts.get('constraint_result')
                if isinstance(result, np.ndarray) and result.shape[:1] == new_shape[:1]:
                    opts['constraint_result'] = result.reshape(batch + result.shape[1:])
                rest = (opts,)
            new_coords = (new_coords,) + rest
    else:
        new_coords = fun(coords)
    return new_coords
