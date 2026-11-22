"""Sparse neighborhood searches for points and axis-aligned bounding boxes."""
import numpy as np
from ..Misc import njit

__all__ = ['BoundingVolumeHierarchy', 'NeighborList']


@njit(cache=True)
def _bounds_distance_squared(a0, a1, b0, b1, box):
    total = 0.
    for axis in range(len(a0)):
        gap = max(a0[axis] - b1[axis], b0[axis] - a1[axis], 0.)
        if box[axis] > 0:
            for sign in (-1, 1):
                shift = sign * box[axis]
                gap = min(gap, max(a0[axis] - b1[axis] - shift,
                                   b0[axis] + shift - a1[axis], 0.))
        total += gap * gap
    return total


@njit(cache=True)
def _bounds_pairs(lower, upper, node_lower, node_upper, nodes, order, radius, box):
    # A depth-first traversal needs less than twice the node count of storage.
    stack = np.empty((2 * len(nodes), 2), dtype=np.int64)
    top = 1
    stack[0, 0] = stack[0, 1] = 0
    result = []
    while top:
        top -= 1
        a, b = stack[top]
        if _bounds_distance_squared(node_lower[a], node_upper[a], node_lower[b], node_upper[b], box) > radius * radius:
            continue
        al, ar, start_a, count_a = nodes[a]
        bl, br, start_b, count_b = nodes[b]
        if count_a and count_b:
            for ia in range(start_a, start_a + count_a):
                i = order[ia]
                for ib in range(start_b, start_b + count_b):
                    j = order[ib]
                    if a == b and i >= j:
                        continue
                    if _bounds_distance_squared(lower[i], upper[i], lower[j], upper[j], box) <= radius * radius:
                        result.append((min(i, j), max(i, j)))
        elif a == b:
            stack[top, 0], stack[top, 1] = al, al
            stack[top+1, 0], stack[top+1, 1] = al, ar
            stack[top+2, 0], stack[top+2, 1] = ar, ar
            top += 3
        elif not count_a and (count_b or np.max(node_upper[a] - node_lower[a]) >= np.max(node_upper[b] - node_lower[b])):
            stack[top, 0], stack[top, 1] = al, b
            stack[top+1, 0], stack[top+1, 1] = ar, b
            top += 2
        else:
            stack[top, 0], stack[top, 1] = a, bl
            stack[top+1, 0], stack[top+1, 1] = a, br
            top += 2
    pairs = np.empty((len(result), 2), dtype=np.int64)
    for k, pair in enumerate(result):
        pairs[k, 0], pairs[k, 1] = pair
    return pairs


def _box_lengths(box, dimension):
    if box is None:
        return np.zeros(dimension)
    box = np.asarray(box, dtype=float)
    if box.ndim == 0:
        box = np.full(dimension, float(box))
    if box.shape != (dimension,) or not np.all(np.isfinite(box)) or np.any(box <= 0):
        raise ValueError('box must be a positive scalar or orthorhombic lengths per dimension')
    return box.copy()


class BoundingVolumeHierarchy:
    """Median-split AABB tree, reusable for mesh primitives or particle boxes.

    ``query_pairs`` returns unique original-index pairs whose boxes are within
    ``cutoff`` of one another. This is an exact box query, and only a broad
    phase for extended objects. For point boxes it is an exact radius search.
    Refit preserves the topology; rebuild by constructing a new tree when
    large deformations make the original split inefficient.
    """
    def __init__(self, lower, upper=None, *, leaf_size=8):
        if isinstance(leaf_size, (bool, np.bool_)) or not isinstance(leaf_size, (int, np.integer)) or leaf_size < 1:
            raise ValueError('leaf_size must be a positive integer')
        lower, upper = self._bounds(lower, upper)
        self.lower, self.upper = lower.copy(), upper.copy()
        self.leaf_size = int(leaf_size)
        centers = lower / 2 + upper / 2
        lows, highs, nodes, order = [], [], [], []
        def build(indices):
            index = len(nodes)
            nodes.append(None)
            lows.append(lower[indices].min(axis=0))
            highs.append(upper[indices].max(axis=0))
            if len(indices) <= leaf_size:
                nodes[index] = [-1, -1, len(order), len(indices)]
                order.extend(indices.tolist())
            else:
                axis = np.ptp(centers[indices], axis=0).argmax()
                indices = indices[np.argsort(centers[indices, axis], kind='stable')]
                middle = len(indices) // 2
                left, right = build(indices[:middle]), build(indices[middle:])
                nodes[index] = [left, right, 0, 0]
            return index
        if len(lower):
            build(np.arange(len(lower)))
        self.node_lower = np.asarray(lows, dtype=float).reshape(-1, lower.shape[1])
        self.node_upper = np.asarray(highs, dtype=float).reshape(-1, lower.shape[1])
        self.nodes = np.asarray(nodes, dtype=np.int64).reshape(-1, 4)
        self.order = np.asarray(order, dtype=np.int64)

    @staticmethod
    def _bounds(lower, upper):
        lower = np.asarray(lower, dtype=float)
        upper = lower if upper is None else np.asarray(upper, dtype=float)
        if (lower.ndim != 2 or lower.shape[1] == 0 or upper.shape != lower.shape
                or not np.all(np.isfinite(lower)) or not np.all(np.isfinite(upper)) or np.any(upper < lower)):
            raise ValueError('bounds must be finite (n, dimension) arrays with lower <= upper')
        return lower, upper

    def refit(self, lower, upper=None):
        lower, upper = self._bounds(lower, upper)
        if lower.shape != self.lower.shape:
            raise ValueError('refit must preserve the number and dimension of boxes')
        self.lower[:], self.upper[:] = lower, upper
        for k in range(len(self.nodes) - 1, -1, -1):
            left, right, start, count = self.nodes[k]
            if count:
                indices = self.order[start:start+count]
                self.node_lower[k] = lower[indices].min(axis=0)
                self.node_upper[k] = upper[indices].max(axis=0)
            else:
                self.node_lower[k] = np.minimum(self.node_lower[left], self.node_lower[right])
                self.node_upper[k] = np.maximum(self.node_upper[left], self.node_upper[right])
        return self

    def query_pairs(self, cutoff=0., *, box=None):
        cutoff = float(cutoff)
        if not np.isfinite(cutoff) or cutoff < 0:
            raise ValueError('cutoff must be finite and nonnegative')
        lengths = _box_lengths(box, self.lower.shape[1])
        if box is not None and (np.any(self.lower < 0) or np.any(self.upper > lengths)):
            raise ValueError('periodic boxes must lie within the primary cell')
        if len(self.lower) < 2:
            return np.empty((0, 2), dtype=np.int64)
        pairs = _bounds_pairs(self.lower, self.upper, self.node_lower, self.node_upper,
                              self.nodes, self.order, cutoff, lengths)
        if len(pairs):
            pairs = pairs[np.lexsort((pairs[:, 1], pairs[:, 0]))]
        return pairs


class NeighborList:
    """BVH-built Verlet list for one configuration of points.

    Candidates extend to cutoff + skin. A list is rebuilt when any particle
    has moved more than skin/2 from its reference location. ``geometry``
    filters candidates at the physical cutoff and returns pairs, r_i-r_j,
    and distances. Coordinates may be unwrapped; a fixed orthorhombic box
    applies minimum-image displacements. No dense distance matrix is built.
    """
    def __init__(self, cutoff, *, skin=0., box=None, leaf_size=8):
        self.cutoff, self.skin = float(cutoff), float(skin)
        if not np.isfinite(self.cutoff) or self.cutoff <= 0 or not np.isfinite(self.skin) or self.skin < 0:
            raise ValueError('cutoff must be positive and skin nonnegative, both finite')
        self.box = None if box is None else np.array(box, dtype=float, copy=True)
        self.leaf_size = leaf_size
        self.reference = None
        self.pairs = np.empty((0, 2), dtype=np.int64)
        self.rebuilds = 0
        self._config = None

    def update(self, positions):
        positions = np.asarray(positions, dtype=float)
        if positions.ndim != 2 or positions.shape[1] == 0 or not np.all(np.isfinite(positions)):
            raise ValueError('positions must be a finite (n, dimension) array')
        if not np.isfinite(self.cutoff) or self.cutoff <= 0 or not np.isfinite(self.skin) or self.skin < 0:
            raise ValueError('cutoff must be positive and skin nonnegative, both finite')
        lengths = _box_lengths(self.box, positions.shape[1])
        if self.box is not None and self.cutoff > lengths.min() / 2:
            raise ValueError('minimum-image cutoff must not exceed half the shortest box length')
        wrapped = positions if self.box is None else positions % lengths
        config = (self.cutoff, self.skin, tuple(lengths), self.leaf_size)
        rebuild = self.reference is None or self.reference.shape != positions.shape or self._config != config
        if not rebuild:
            delta = wrapped - self.reference
            if self.box is not None:
                delta -= lengths * np.rint(delta / lengths)
            rebuild = bool(np.any(np.sum(delta * delta, axis=-1) > (self.skin / 2) ** 2))
        if rebuild:
            tree = BoundingVolumeHierarchy(wrapped, leaf_size=self.leaf_size)
            self.pairs = tree.query_pairs(self.cutoff + self.skin, box=self.box)
            self.reference = wrapped.copy()
            self._config = config
            self.rebuilds += 1
        return self

    def geometry(self, positions):
        positions = np.asarray(positions, dtype=float)
        self.update(positions)
        lengths = _box_lengths(self.box, positions.shape[1])
        # Subtract wrapped coordinates to avoid cancellation for large images.
        current = positions if self.box is None else positions % lengths
        delta = current[self.pairs[:, 0]] - current[self.pairs[:, 1]]
        if self.box is not None:
            delta -= lengths * np.rint(delta / lengths)
        distances = np.linalg.norm(delta, axis=-1)
        active = distances < self.cutoff
        return self.pairs[active], delta[active], distances[active]
