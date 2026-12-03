import uuid
import inspect
import numpy as np

from .CoordinateSystem import CoordinateSystem
from .CoordinateSystemConverter import CoordinateSystemConverter
from .CoordinateUtils import coordinate_shape, _flat_derivatives, _restore_derivatives
from ... import Numputils as nput
import weakref

__all__ = [
    "CompositeCoordinateSystem",
    "CompositeCoordinateSystemConverter",
    # "TransformedCoordinateSystem",
    # "TransformedCoordinateSystemConverter",
]

#TODO: these should all be metaclasses but :shrag:
class CompositeCoordinateSystem(CoordinateSystem):
    """
    Defines a coordinate system that comes from applying a transformation
    to another coordinate system
    """

    _register_cache = weakref.WeakValueDictionary()
    def __init__(self,
                 base_system,
                 conversion,
                 inverse_conversion=None,
                 jacobian=None,
                 inverse_jacobian=None,
                 name=None, batched=None, pointwise=True,
                 # max_expansion_order=0,
                 **opts):
        self.base_system = base_system
        self.conversion = conversion
        self.inverse_conversion = inverse_conversion
        self.pointwise = pointwise
        self.batched = batched if batched is not None else not pointwise
        # self.max_expansion_order = max_expansion_order
        super().__init__(**opts)
        self.name = self.canonical_name(name, conversion)
        self.fwd_jacobian = jacobian
        self.inverse_jacobian = inverse_jacobian
    @classmethod
    def canonical_name(cls, name, conversion):
        if name is None:
            if hasattr(conversion, 'name'):
                name = conversion.name
            else:
                name = str(uuid.uuid4()).replace("-", "")
        return name
        #
        #     return type('CompositeCoordinateSystem' + name, (cls,),
        #                 {'base_system': base_system, 'conversion': conversion, 'inverse': inverse})
        # # if self.base_system is None:
        # #     raise ValueError('{name} is a factory class and {name}.{method} should be used to register coordinate systems'.format(
        # #         name=type(self).__name__,
        # #         method='register'
        # #     ))
        # # super().__init__()

    @classmethod
    def register(cls, base_system, conversion, inverse_conversion=None, name=None, batched=None, pointwise=True, **opts):
        if (base_system, conversion) not in cls._register_cache:
            system_class = cls(base_system, conversion, inverse_conversion=inverse_conversion, name=name,
                               batched=batched, pointwise=pointwise, **opts)
            CompositeCoordinateSystemConverter(system_class).register()
            if system_class.inverse_conversion is not None:
                CompositeCoordinateSystemConverter(system_class, direction='inverse').register()
            cls._register_cache[(base_system, conversion)] = system_class
        return cls._register_cache[(base_system, conversion)]
    def unregister(self):
        raise NotImplementedError("destructor not here yet")

    def preregister_converters(self):
        # Molecular and other instance-specific base systems install their
        # graph edges lazily. A composite must expose those edges too.
        if not self._preregistered:
            self._owns_base_registration = not self.base_system._preregistered
            self.base_system.preregister_converters()
        super().preregister_converters()

    def deregister_converters(self):
        owns = self._preregistered and getattr(self, '_owns_base_registration', False)
        super().deregister_converters()
        if owns:
            self.base_system.deregister_converters()
    def __repr__(self):
        return "{}({}, {})".format(
            type(self).__name__,
            self.base_system,
            self.name
        )


class CompositeCoordinateSystemConverter(CoordinateSystemConverter):
    def __init__(self, system:CompositeCoordinateSystem, direction='forward'):
        self.system = system
        self.direction = direction
    @property
    def types(self):
        if self.direction == 'inverse':
            return (self.system, self.system.base_system)
        else:
            return (self.system.base_system, self.system)
    def get_conversion(self):
        if self.direction == 'forward':
            convertser = self.system.conversion
        elif self.direction == 'inverse':
            convertser = self.system.inverse_conversion
        else:
            raise NotImplementedError("bad value for '{}': {}".format('direction', self.direction))
        return convertser
    @staticmethod
    def _requested_order(order, return_derivs):
        def maximum(value):
            if value is None or value is False:
                return 0
            if isinstance(value, (int, np.integer)):
                return int(value)
            return max(value, default=0)
        result = max(maximum(order), maximum(return_derivs))
        if result < 0:
            raise ValueError('derivative order must be nonnegative')
        return result

    def convert(self, coords, order=0, derivs=None, return_derivs=None, **kw):
        requested = self._requested_order(order, return_derivs)
        function = self.get_conversion()
        controls = dict(order=requested, return_derivs=bool(requested))
        try:
            signature = inspect.signature(function)
            accepts_all = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in signature.parameters.values())
            controls = {k:v for k,v in controls.items() if accepts_all or k in signature.parameters}
        except (TypeError, ValueError):
            controls = {}
        call_options = dict(kw, **controls)
        if self.system.pointwise:
            def component_function(*parts, **options):
                value = function(*parts, **options)
                if isinstance(value, tuple) and len(value) == 2 and isinstance(value[1], dict):
                    return np.asarray(value[0]), value[1]
                return np.asarray(value), {}
            result = nput.apply_by_coordinates(component_function, coords, reroll=True, **call_options)
        else:
            result = function(coords, **call_options)
        if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
            base, opts = result
            opts = dict(opts)
        else:
            base, opts = result, {}
        base = np.asarray(base)
        # An upstream jet is not a local derivative of this conversion.
        if not requested:
            opts.pop('derivs', None)
            return base, opts
        source = coordinate_shape(coords, self.types[0])
        target = coordinate_shape(base, self.types[1])
        batch = np.shape(coords)[:-len(source)]
        local = opts.get('derivs')
        supplied = (1 if isinstance(local, np.ndarray) else len(local)) if local is not None else 0
        if supplied < requested:
            direct = self.system.inverse_jacobian if self.direction == 'inverse' else self.system.fwd_jacobian
            opposite = self.system.fwd_jacobian if self.direction == 'inverse' else self.system.inverse_jacobian
            if direct is not None:
                local = direct(coords, order=requested, **kw)
            elif opposite is not None:
                if np.prod(source) != np.prod(target):
                    raise ValueError('rectangular composite conversions need derivatives in both directions')
                other = opposite(base, order=requested, **kw)
                local = nput.inverse_transformation(_flat_derivatives(other, target, source, batch), requested)
        if local is not None:
            flat = _flat_derivatives(local, source, target, batch)
            opts['derivs'] = _restore_derivatives(flat, source, target, batch)
        return base, opts

    def convert_many(self, coords, **options):
        if self.system.pointwise or self.system.batched:
            return self.convert(coords, **options)
        result = [self.convert(frame, **options) for frame in coords]
        values = np.stack([item[0] for item in result])
        opts = dict(result[0][1])
        if all('derivs' in item[1] for item in result):
            opts['derivs'] = [np.stack([item[1]['derivs'][degree] for item in result])
                             for degree in range(len(result[0][1]['derivs']))]
        return values, opts


# class TransformedCoordinateSystemConverter(CompositeCoordinateSystem):
#
#     def __init__(self, base_system, forward_transformation, reverse_transformation=None,
#                  name=None,
#                  batched=True, pointwise=False,
#                  **opts):
#         self.transformations = self.prep_transformations(forward_transformation, reverse_transformation)
#         super().__init__(base_system, self.apply_transformation, self.invert_transformation,
#                          name=name, batched=batched, pointwise=pointwise, **opts
#                          )
#
#     def prep_transformations(self):
#
#         if nput.is_numeric_array_like(forward_transformations):
#             forward_transformations = np.asanyarray(forward_transformations)
#             if forward_transformations.ndim == 2:
#                 forward_transformations = [forward_transformations]
#
#         if reverse_transformation is None:
#             reverse_transformation = nput.inverse_transformation(forward_transformations, len(forward_transformations))
