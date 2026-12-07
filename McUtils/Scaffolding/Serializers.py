"""Object codecs, flattened-tree encodings and NumpyTreeArchive.

File/record storage and indexing live in .Storage. Numerical NPZ/NPTar mapping
remains in Numputils.Serialization and is imported directly when needed.
"""

from __future__ import annotations

import abc
import base64
import collections
import enum
from collections import OrderedDict
import importlib
import inspect
import io
import json
import os
import pickle
import re
import tarfile
import tempfile
import threading
import types
import uuid
import warnings
import numpy as np
from .. import Devutils as dev
from .. import Numputils as nput
from .Storage import ArchiveMapping

__all__ = [
    "PseudoPickler", "UnsafeLoadError", "ConvertedData", "BaseSerializer", "PicklingSerializer",
    "JSONSerializer", "YAMLSerializer", "NumPySerializer", "NDarrayMarshaller",
    "HDF5Serializer", "ModuleSerializer",
    "dictify_lists", "disambiguate_tree", "flatten_tree", "merge_trees",
    "undictify_lists", "unflatten_tree", "build_jump_table", "write_flat_tree",
    "read_flat_tree", "write_flat_tree_zarr", "read_flat_tree_zarr", "NumpyTreeArchive"
]


class UnsafeLoadError(ValueError):
    """Raised when loading a spec would need `pickle` but the pickler was built with `allow_pickle=False`."""


class _PickleMemo:
    """Per-walk bookkeeping for shared references (write side)."""
    def __init__(self):
        self.done = {}      # id(obj) -> spec dict that was written for it
        self.ids = {}       # id(obj) -> reference number (only for objects that were referenced again)
        self.active = set() # ids of objects whose spec is being built (cycle detection)
        self.order = []     # ids in completion order, for rollback
        self.keep = []      # keeps objects alive so ids stay unique during the walk


class _LoadMemo:
    """Per-walk bookkeeping for shared references (read side)."""
    def __init__(self, spec):
        self.specs = {}     # reference number -> spec dict that defines it
        self.objects = {}   # reference number -> restored object
        self.active = set()
        stack = [spec]
        while stack:
            item = stack.pop()
            if isinstance(item, dict):
                if 'pseudopickle_id' in item:
                    self.specs[_as_int(item['pseudopickle_id'])] = item
                stack.extend(item.values())
            elif isinstance(item, (list, tuple)):
                stack.extend(item)


def _as_int(val):
    return int(val.item()) if isinstance(val, np.ndarray) else int(val)


def _accepts_keyword(fn, name):
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return name in params or any(p.kind == p.VAR_KEYWORD for p in params.values())


class PseudoPickler:
    """
    A simple plugin to work _like_ pickle, in that it should
    hopefully support serializing arbitrary python objects, but which
    doesn't attempt to put stuff down to a single `bytearray`, instead
    supporting objects with `to_state` and `from_state` methods by converting
    them to more primitive serializble types like arrays, strings, numbers,
    etc.
    Falls back to naive pickling when `allow_pickle=True` and nothing else works.

    Protocol 2 (written by default) stores classes by import path
    (`{"module": ..., "qualname": ...}`, with moved names handled by `register_alias`),
    writes objects that are referenced more than once a single time (later uses are
    `{"pseudopickle_ref": n}`), and records an optional `state_version` class attribute.
    Protocol 1 specs (which hold pickled classes) can still be read, but only with
    `allow_pickle=True`, and with a `DeprecationWarning`. Reference cycles can't be
    rebuilt without a two-phase `from_state`, so they raise an error (or fall back to
    pickle when that is allowed).
    """

    def __init__(self,
                 allow_pickle=False,
                 protocol=2,
                 b64encode=False
                 ):
        """
        **LLM Docstring**

        Configure pseudo-pickling fallback, protocol marker, and optional base64 encoding for embedded pickle bytes.

        :param allow_pickle: whether unsupported values may be written with pickle, and whether `pickle_data`
            (and protocol 1 class specs) may be read back
        :type allow_pickle: bool
        :param protocol: pseudo-pickle protocol marker written into specs
        :type protocol: int
        :param b64encode: whether pickle bytes are base64 encoded
        :type b64encode: bool
        :return: No explicit value; the method mutates state or performs I/O.
        :rtype: None
        """
        self.allow_pickle=allow_pickle
        self.protocol=protocol
        self.b64encode=b64encode

    _primitive_types = (int, float, bool, str,
                        np.integer, np.floating
                        )
    _list_types = (tuple, list)
    _dict_types = (dict, OrderedDict)
    _importable_types = (type, #types.MethodType, types.ModuleType,
                         bytes, bytearray, memoryview,
                         np.dtype
                         )
    _safe_modules = ["numpy", "multiprocessing"]

    _aliases = {}
    @classmethod
    def register_alias(cls, old_path, new_path):
        """
        **LLM Docstring**

        Record that the class stored as `old_path` now lives at `new_path`, so files written before a
        move or rename still load.

        :param old_path: the old location as `"module:Qual.Name"` or `"module.Name"`
        :type old_path: str
        :param new_path: the new location in the same format
        :type new_path: str
        :return: No explicit value; the alias table is updated.
        :rtype: None
        """
        cls._aliases[cls._normalize_path(old_path)] = cls._normalize_path(new_path)

    @staticmethod
    def _normalize_path(path):
        if ':' in path:
            return path
        module, _, name = path.rpartition('.')
        if not module:
            raise ValueError("expected 'module:Qual.Name' or 'module.Name', got {!r}".format(path))
        return module + ':' + name

    def _class_spec(self, cls):
        module, qualname = cls.__module__, cls.__qualname__
        if '<locals>' in qualname:
            raise ValueError("can't store {} by import path (defined inside a function)".format(cls))
        try:
            found = self._import_path(module, qualname)
        except (ImportError, AttributeError):
            found = None
        if found is not cls:
            raise ValueError("can't store {} by import path ({}:{} doesn't resolve to it)".format(cls, module, qualname))
        return {"module": module, "qualname": qualname}

    def _import_path(self, module, qualname):
        key = module + ':' + qualname
        seen = {key}
        while key in self._aliases:
            key = self._aliases[key]
            if key in seen:
                raise ImportError("alias cycle at {}".format(key))
            seen.add(key)
        module, _, qualname = key.partition(':')
        obj = importlib.import_module(module)
        for name in qualname.split('.'):
            obj = getattr(obj, name)
        return obj

    def _load_class(self, spec):
        if isinstance(spec, dict) and 'module' in spec and 'qualname' in spec:
            return self._import_path(str(spec['module']), str(spec['qualname']))
        # protocol 1 stored the class as pickle bytes
        if isinstance(spec, dict) and 'pickle_data' in spec:
            if not self.allow_pickle:
                raise UnsafeLoadError("this spec holds a pickled class (pseudopickle protocol 1), "
                                      "which can only be loaded with `allow_pickle=True`")
            warnings.warn("loading a pseudopickle protocol 1 spec; re-save it to upgrade to protocol 2",
                          DeprecationWarning, stacklevel=3)
            return self._load_pickle(spec['pickle_data'])
        raise NotImplementedError("don't know how to load a class from {}".format(spec))

    def _load_pickle(self, byte_stream):
        if not self.allow_pickle:
            raise UnsafeLoadError("this spec holds pickled data, which can only be loaded with `allow_pickle=True`")
        if not isinstance(byte_stream, bytes):
            if isinstance(byte_stream, np.ndarray):
                byte_stream = byte_stream.tolist()
                # corner case that I don't think should ever happen in the
                # use cases I've worked with...
                if isinstance(byte_stream, list):
                    byte_stream = bytes(byte_stream)
            if isinstance(byte_stream, str):
                byte_stream = byte_stream.encode('ascii')
            byte_stream = base64.b64decode(byte_stream)
        return pickle.loads(byte_stream)

    def _sanitize_key(self, key):
        """
        **LLM Docstring**

        Reject nonprimitive mapping keys so the serialized structure remains compatible with JSON-like formats.

        :param key: the storage or lookup key
        :type key: object
        :return: the validated primitive key unchanged
        :rtype: str | int | float | bool
        """
        # JSON only supports string/int/bool keys
        if not isinstance(key, (str, int, float, bool)):
            raise ValueError("serialized keys must be primitive types")
        return key

    @staticmethod
    def _is_spec(obj):
        return isinstance(obj, dict) and ('pseudopickle_protocol' in obj or 'pseudopickle_ref' in obj)

    def _spec(self, **fields):
        return dict({"pseudopickle_protocol": self.protocol}, **fields)

    def _pickle_spec(self, obj):
        try:
            dump = pickle.dumps(obj)
        except Exception as e:
            raise ValueError("unable to pickle {}; needed to be able to restore state".format(obj)) from e
        if self.b64encode:
            dump = base64.b64encode(dump).decode('ascii')
        return self._spec(pickle_data=dump)

    def _can_import(self, obj):
        """
        **LLM Docstring**

        Allow direct pickle state for objects from the configured safe top-level modules and builtin functions.

        :param obj: object to serialize or manage
        :type obj: object
        :return: Whether the tested condition is satisfied.
        :rtype: bool
        """
        return (
                type(obj).__module__.split(".")[0] in self._safe_modules
                or isinstance(obj, types.BuiltinFunctionType)
        )

    #region write
    def _walk(self, obj, memo):
        """Convert `obj` to a structure of primitives, arrays and spec dicts"""
        if obj is None or isinstance(obj, self._primitive_types):
            return obj
        if isinstance(obj, np.ndarray):
            if type(obj) is not np.ndarray and hasattr(obj, 'to_state'):
                return self._walk_object(obj, memo) # array subclass that carries more than its data
            if obj.dtype != np.dtype(object):
                return obj
            result = np.empty(obj.shape, dtype=object)
            for idx in np.ndindex(*obj.shape):
                result[idx] = self._walk(obj[idx], memo)
            return result
        if self._is_spec(obj):
            return obj # already converted (e.g. by a `to_state` that called `serializer.serialize`)
        if isinstance(obj, self._list_types):
            return type(obj)(self._walk(v, memo) for v in obj)
        if isinstance(obj, self._dict_types):
            return type(obj)((self._sanitize_key(k), self._walk(v, memo)) for k, v in obj.items())
        if isinstance(obj, enum.Enum):
            return self._spec(enum=self._class_spec(type(obj)), name=obj.name)
        if isinstance(obj, type):
            return self._spec(type=self._class_spec(obj))
        if isinstance(obj, (bytes, bytearray, memoryview)):
            kind = 'bytearray' if isinstance(obj, bytearray) else 'bytes'
            return self._spec(bytes=base64.b64encode(bytes(obj)).decode('ascii'), kind=kind)
        if isinstance(obj, np.dtype):
            if obj.names is not None or obj.hasobject:
                raise ValueError("can't store structured dtype {} directly".format(obj))
            return self._spec(dtype=obj.str)
        return self._walk_object(obj, memo)

    def _walk_object(self, obj, memo):
        oid = id(obj)
        if oid in memo.done:
            n = memo.ids.setdefault(oid, len(memo.ids))
            memo.done[oid]['pseudopickle_id'] = n
            return {"pseudopickle_ref": n}
        if oid in memo.active:
            raise ValueError("cyclic reference to {} (reference cycles can't be rebuilt without a two-phase `from_state`)".format(type(obj)))
        mark = len(memo.order)
        memo.active.add(oid)
        memo.keep.append(obj)
        try:
            try:
                spec = self._object_spec(obj, memo)
            except ValueError as err:
                for rolled in memo.order[mark:]: # forget everything the failed attempt registered
                    memo.done.pop(rolled, None)
                    memo.ids.pop(rolled, None)
                del memo.order[mark:]
                if not self.allow_pickle:
                    raise ValueError("couldn't serialize {}: {}".format(type(obj), err)) from err
                spec = self._pickle_spec(obj)
        finally:
            memo.active.discard(oid)
        memo.done[oid] = spec
        memo.order.append(oid)
        return spec

    def _object_spec(self, obj, memo):
        cls = type(obj)
        if hasattr(obj, 'to_state'):
            if _accepts_keyword(obj.to_state, 'serializer'):
                state = obj.to_state(serializer=self)
            else:
                state = obj.to_state()
            state = self._walk(state, memo) # `to_state` may hand back live objects; convert them too
        elif self._can_import(obj):
            return self._pickle_spec(obj)
        else:
            try:
                odict = dict(obj.__dict__)
            except AttributeError:
                raise ValueError("can't psuedopickle object of type {} (not a primitive nor supporting `obj.__dict__`): {}".format(cls, obj))
            state = self._walk(odict, memo)
        spec = self._spec(**{"class": self._class_spec(cls), "state": state})
        version = getattr(cls, 'state_version', None)
        if version is not None:
            spec['state_version'] = version
        return spec

    def _begin(self):
        local = self.__dict__.setdefault('_local', threading.local())
        owns = getattr(local, 'memo', None) is None
        if owns:
            local.memo = _PickleMemo()
        return local, local.memo, owns

    def to_state(self, obj, cache=None):
        """
        Extracts the state for `obj` (what goes in the `state` field of its spec), through its
        `to_state` interface or by walking its `__dict__`

        :param obj: the object to get the state of
        :type obj: object
        :param cache: unused, kept for compatibility (the walk keeps its own memo)
        :return: the converted state
        :rtype: object
        """
        local, memo, owns = self._begin()
        try:
            if obj is None or isinstance(obj, self._primitive_types + self._list_types + self._dict_types + self._importable_types + (np.ndarray,)):
                return self._walk(obj, memo)
            return self._object_spec(obj, memo)['state'] if not self._can_import(obj) or hasattr(obj, 'to_state') \
                else self._pickle_spec(obj)
        except ValueError as e:
            if self.allow_pickle:
                return self._pickle_spec(obj)
            raise ValueError("couldn't serialize {}".format(obj)) from e
        finally:
            if owns:
                local.memo = None

    def serialize(self, obj, cache=None):
        """
        Serializes an object first by checking for a `to_state`
        method, and that missing, by converting to primitive-ish types
        in a recursive strategy, falling back to `pickle` when that is allowed.
        Objects reached more than once are written once and referenced afterwards.

        :param obj: object to be serialized
        :type obj:
        :param cache: unused, kept for compatibility (the walk keeps its own memo per thread)
        :return: spec for the pseudo-pickled data
        :rtype: dict
        """
        if obj is None:
            return obj
        local, memo, owns = self._begin()
        try:
            return self._walk(obj, memo)
        finally:
            if owns:
                local.memo = None
    #endregion

    #region read
    def deserialize(self, spec):
        """
        Deserializes from an object spec. Classes are imported by path (honoring registered aliases),
        and `pickle` is only used for specs that contain pickled data when `allow_pickle=True`
        (otherwise `UnsafeLoadError`).

        :param spec: the spec produced by `serialize`
        :type spec: object
        :return: the restored object
        :rtype: object
        """
        local = self.__dict__.setdefault('_local', threading.local())
        owns = getattr(local, 'load_memo', None) is None
        if owns:
            local.load_memo = _LoadMemo(spec)
        try:
            return self._restore(spec, local.load_memo)
        finally:
            if owns:
                local.load_memo = None

    def _restore(self, spec, memo):
        if isinstance(spec, dict) and 'pseudopickle_ref' in spec:
            return self._restore_ref(_as_int(spec['pseudopickle_ref']), memo)
        if isinstance(spec, dict) and 'pseudopickle_protocol' in spec:
            n = _as_int(spec['pseudopickle_id']) if 'pseudopickle_id' in spec else None
            if n is not None:
                if n in memo.objects:
                    return memo.objects[n]
                if n in memo.active:
                    raise ValueError("cyclic reference while restoring pseudopickle object {}".format(n))
                memo.active.add(n)
            try:
                obj = self._restore_spec(spec, memo)
            finally:
                if n is not None:
                    memo.active.discard(n)
            if n is not None:
                memo.objects[n] = obj
            return obj
        elif spec is None or isinstance(spec, self._primitive_types):
            return spec
        elif isinstance(spec, np.ndarray):
            if spec.dtype == np.dtype(object):
                result = np.empty(spec.shape, dtype=object)
                for idx in np.ndindex(*spec.shape):
                    result[idx] = self._restore(spec[idx], memo)
                return result
            return spec
        elif isinstance(spec, self._list_types):
            return type(spec)(self._restore(v, memo) for v in spec)
        elif isinstance(spec, self._dict_types):
            return type(spec)((k, self._restore(v, memo)) for k, v in spec.items())
        else:
            return spec

    def _restore_ref(self, n, memo):
        if n in memo.objects:
            return memo.objects[n]
        if n not in memo.specs:
            raise ValueError("pseudopickle reference {} has no definition".format(n))
        return self._restore(memo.specs[n], memo)

    def _restore_spec(self, spec, memo):
        if 'class' in spec:
            cls = self._load_class(spec['class'])
            state = self._restore(spec['state'], memo) # nested specs first, so `from_state` sees objects
            if hasattr(cls, 'from_state'):
                kwargs = {}
                if _accepts_keyword(cls.from_state, 'serializer'):
                    kwargs['serializer'] = self
                if 'state_version' in spec and _accepts_keyword(cls.from_state, 'version'):
                    kwargs['version'] = spec['state_version']
                return cls.from_state(state, **kwargs)
            elif isinstance(state, dict):
                obj = cls.__new__(cls)
                obj.__dict__.update(state)
                return obj
            else:
                raise NotImplementedError("don't know how to rebuild {} from state {}".format(cls, type(state)))
        elif 'enum' in spec:
            return self._load_class(spec['enum'])[spec['name']]
        elif 'type' in spec:
            return self._load_class(spec['type'])
        elif 'bytes' in spec:
            data = base64.b64decode(spec['bytes'])
            return bytearray(data) if spec.get('kind') == 'bytearray' else data
        elif 'dtype' in spec:
            return np.dtype(str(spec['dtype']))
        elif 'pickle_data' in spec:
            return self._load_pickle(spec['pickle_data'])
        else:
            raise NotImplementedError("don't know how to pseudo-unpickle from {}".format(spec))
    #endregion

class ConvertedData:
    """
    Wrapper class for holding serialized data so we can be sure it's clean
    """
    def __init__(self, data, serializer):
        """
        **LLM Docstring**

        Pair already-converted payload data with the serializer that produced it.

        :param data: data to serialize, convert, or write
        :type data: object
        :param serializer: serializer instance or specification
        :type serializer: object
        :return: No explicit value; the method mutates state or performs I/O.
        :rtype: None
        """
        self.data = data
        self.serializer = serializer

class BaseSerializer(metaclass=abc.ABCMeta):
    """
    Serializer base class to define the interface
    """

    default_extension="" # mostly useful later
    binary = False

    registry_name = None
    registry = {}
    @classmethod
    def register(cls, name, serializer=None):
        """
        **LLM Docstring**

        Register a serializer class under a name, either immediately or through decorator syntax.

        :param name: registry, command, resource, or object name
        :type name: object
        :param serializer: serializer instance or specification
        :type serializer: object
        :return: No explicit value unless noted by the underlying delegated operation.
        :rtype: None | object
        """
        if serializer is not None:
            cls.registry[name] = serializer
            serializer.registry_name = name
            return serializer
        else:
            def register(serializer):
                """
                **LLM Docstring**

                Decorator closure that registers the supplied serializer under the captured name.

                :param serializer: serializer instance or specification
                :type serializer: object
                :return: No explicit value unless noted by the underlying delegated operation.
                :rtype: None | object
                """
                return cls.register(name, serializer)
            return register
    @classmethod
    def construct(cls, serializer_type, **kwargs):
        """
        **LLM Docstring**

        Return an existing serializer or instantiate one resolved from a registry name or class.

        :param serializer_type: serializer instance, registry name, or class
        :type serializer_type: object
        :param kwargs: keyword arguments forwarded to a callable
        :type kwargs: object
        :return: The resolved or newly constructed helper object.
        :rtype: object
        """
        if isinstance(serializer_type, BaseSerializer): return serializer_type
        if isinstance(serializer_type, str):
            serializer_type = cls.registry[serializer_type]
        return serializer_type(**kwargs)

    @abc.abstractmethod
    def convert(self, data):
        """
        Converts data into a serializable format
        :param data:
        :type data:
        :return:
        :rtype:
        """
        raise NotImplementedError("BaseSerializer is an abstract class")
    @abc.abstractmethod
    def deconvert(self, data):
        """
        Converts data from a serialized format into a python format
        :param data:
        :type data:
        :return:
        :rtype:
        """
        raise NotImplementedError("BaseSerializer is an abstract class")
    @abc.abstractmethod
    def serialize(self, file, data, **kwargs):
        """
        Writes the data
        :param file:
        :type file:
        :param data:
        :type data:
        :return:
        :rtype:
        """
        raise NotImplementedError("BaseSerializer is an abstract class")
    def dumps(self, data, **kwargs):
        """
        Write data to a string
        :param data:
        :param kwargs:
        :return:
        """
        if self.binary:
            mode = 'w+b'
        else:
            mode = 'w+'
        with tempfile.TemporaryFile(mode=mode) as tmp:
            self.serialize(tmp, data, **kwargs)

    @abc.abstractmethod
    def deserialize(self, file, **kwargs):
        """
        Loads data from a file
        :param file:
        :type file:
        :return:
        :rtype:
        """
        raise NotImplementedError("BaseSerializer is an abstract class")
    def loads(self, data, **kwargs):
        """
        Write data to a string
        :param data:
        :param kwargs:
        :return:
        """
        if self.binary:
            mode = 'w+b'
        else:
            mode = 'w+'
        with tempfile.TemporaryFile(mode=mode) as tmp:
            return self.deserialize(tmp, **kwargs)

@BaseSerializer.register('pickle')
class PicklingSerializer(BaseSerializer):
    """
    A serializer that makes dumping data to JSON simpler
    """
    default_extension = ".pkl"
    binary = True

    def __init__(self, allow_pickle=False, pseudopickler=None):
        """
        **LLM Docstring**

        Configure a pseudo-pickler-backed binary serializer and whether nested pseudo-pickle payloads are restored.

        :param allow_pickle: whether unsupported values may fall back to pickle
        :type allow_pickle: object
        :param pseudopickler: pseudo-pickler used for arbitrary objects
        :type pseudopickler: object
        :return: No explicit value; the method mutates state or performs I/O.
        :rtype: None
        """
        if pseudopickler is None:
            pseudopickler = PseudoPickler(b64encode=True, allow_pickle=allow_pickle)
        self.pickler = pseudopickler
        self.allow_pickle = allow_pickle
    def convert(self, data):
        """
        **LLM Docstring**

        Pseudo-pickle arbitrary input and wrap the resulting payload as converted data.

        :param data: data to serialize, convert, or write
        :type data: object
        :return: The converted representation described above.
        :rtype: object
        """
        return ConvertedData(self.pickler.serialize(data), self)
    def deconvert(self, data):
        """
        **LLM Docstring**

        Restore a pseudo-pickled payload to Python objects.

        :param data: data to serialize, convert, or write
        :type data: object
        :return: The reconstructed, loaded, or selected Python value.
        :rtype: object
        """
        return self.pickler.deserialize(data)
    def serialize(self, file, data, **kwargs):
        """
        **LLM Docstring**

        Convert input when needed and write its binary payload to the file object.

        :param file: path or file-like object
        :type file: object
        :param data: data to serialize, convert, or write
        :type data: object
        :param kwargs: keyword arguments forwarded to a callable
        :type kwargs: object
        :return: No explicit value; the method mutates state or performs I/O.
        :rtype: None
        """
        if not isinstance(data, ConvertedData):
            data = self.convert(data)
        file.write(data.data)
    def dumps(self, data, **kwargs):
        """
        **LLM Docstring**

        Return the converted binary pseudo-pickle payload directly.

        :param data: data to serialize, convert, or write
        :type data: object
        :param kwargs: keyword arguments forwarded to a callable
        :type kwargs: object
        :return: the binary pseudo-pickle payload
        :rtype: bytes | bytearray | memoryview
        """
        if not isinstance(data, ConvertedData):
            data = self.convert(data)
        return data.data
    def _deserialize_dict(self, dat, key=None):
        """
        **LLM Docstring**

        Restore a payload, optionally descend through a slash-separated key path, and perform a second pseudo-pickle restoration when enabled.

        :param dat: serialized payload to restore
        :type dat: object
        :param key: the storage or lookup key
        :type key: object
        :return: The reconstructed, loaded, or selected Python value.
        :rtype: object
        """
        dat = self.deconvert(dat)
        if key is not None:
            if '/' in key:
                key = key.split("/")
                for k in key:
                    dat = dat[k]
            else:
                dat = dat[key]

        dat = self.pickler.deserialize(dat)
        return dat
    def loads(self, data, key=None, **kwargs):
        """
        **LLM Docstring**

        Deserialize an in-memory payload and optionally select a nested key.

        :param data: data to serialize, convert, or write
        :type data: object
        :param key: the storage or lookup key
        :type key: object
        :param kwargs: keyword arguments forwarded to a callable
        :type kwargs: object
        :return: The reconstructed, loaded, or selected Python value.
        :rtype: object
        """
        dat = self.pickler.deserialize(data)
        dat = self._deserialize_dict(dat, key)
        return dat
    def deserialize(self, file, key=None, **kwargs):
        """
        **LLM Docstring**

        Read bytes from a file or path and delegate to `loads`.

        :param file: path or file-like object
        :type file: object
        :param key: the storage or lookup key
        :type key: object
        :param kwargs: keyword arguments forwarded to a callable
        :type kwargs: object
        :return: The reconstructed, loaded, or selected Python value.
        :rtype: object
        """
        dat = dev.read_file(file, mode='rb')
        return self.loads(dat, key=key, **kwargs)

@BaseSerializer.register('json')
class JSONSerializer(BaseSerializer):
    """
    A serializer that makes dumping data to JSON simpler
    """
    default_extension = ".json"
    class BaseEncoder(json.JSONEncoder):
        def __init__(self, *args, pseudopickler=None, allow_pickle=False, **kwargs):
            """
            **LLM Docstring**

            Initialize JSON encoding with NumPy handling and optional pseudo-pickle fallback for unsupported objects.

            :param pseudopickler: pseudo-pickler used for arbitrary objects
            :type pseudopickler: object
            :param allow_pickle: whether unsupported values may fall back to pickle
            :type allow_pickle: object
            :param args: positional arguments forwarded to a callable
            :type args: object
            :param kwargs: keyword arguments forwarded to a callable
            :type kwargs: object
            :return: No explicit value; the method mutates state or performs I/O.
            :rtype: None
            """
            super().__init__(*args, **kwargs)
            if pseudopickler is None:
                pseudopickler = PseudoPickler(b64encode=True, allow_pickle=allow_pickle)
            self.allow_pickle=allow_pickle
            self.pickler = pseudopickler
        def default(self, obj):
            """
            **LLM Docstring**

            Convert NumPy arrays and scalars to JSON primitives, otherwise use the base encoder or pseudo-pickle fallback.

            :param obj: object to serialize or manage
            :type obj: object
            :return: a JSON-compatible primitive, list, or pseudo-pickle state
            :rtype: object
            """
            if hasattr(obj, 'to_state') and not isinstance(obj, type):
                # checked first so array subclasses with state (e.g. `CoordinateSet`) keep it
                return self.pickler.serialize(obj)
            elif isinstance(obj, np.ndarray):
                return obj.tolist()
            elif isinstance(obj, (np.integer,)):
                return int(obj)
            elif isinstance(obj, (np.floating,)):
                return float(obj)
            else:
                try:
                    stream = json.JSONEncoder.default(self, obj)
                except TypeError:
                    stream = self.pickler.serialize(obj) # pickle only if the pickler allows it
                return stream

    def __init__(self, encoder=None, allow_pickle=False, pseudopickler=None):
        """
        **LLM Docstring**

        Configure the JSON encoder, pseudo-pickler, and unsupported-object fallback policy.

        :param encoder: JSON encoder instance
        :type encoder: object
        :param allow_pickle: whether unsupported values may fall back to pickle
        :type allow_pickle: object
        :param pseudopickler: pseudo-pickler used for arbitrary objects
        :type pseudopickler: object
        :return: No explicit value; the method mutates state or performs I/O.
        :rtype: None
        """
        if pseudopickler is None:
            pseudopickler = PseudoPickler(b64encode=True, allow_pickle=allow_pickle)
        self.pseudopickler = pseudopickler
        self.allow_pickle = allow_pickle
        if encoder is None:
            self.encoder = self.BaseEncoder(pseudopickler=pseudopickler, allow_pickle=allow_pickle)
    def convert(self, data):
        """
        **LLM Docstring**

        Encode data to a JSON string and mark it as converted.

        :param data: data to serialize, convert, or write
        :type data: object
        :return: The converted representation described above.
        :rtype: object
        """
        # one walk for the whole value, so objects that appear more than once are written once
        data = self.pseudopickler.serialize(data)
        return ConvertedData(self.encoder.encode(data), self)
    def deconvert(self, data):
        """
        **LLM Docstring**

        Return decoded JSON data unchanged before optional pseudo-pickle restoration.

        :param data: data to serialize, convert, or write
        :type data: object
        :return: The reconstructed, loaded, or selected Python value.
        :rtype: object
        """
        return data
    def serialize(self, file, data, **kwargs):
        """
        **LLM Docstring**

        JSON-encode input when needed and write the resulting text.

        :param file: path or file-like object
        :type file: object
        :param data: data to serialize, convert, or write
        :type data: object
        :param kwargs: keyword arguments forwarded to a callable
        :type kwargs: object
        :return: No explicit value; the method mutates state or performs I/O.
        :rtype: None
        """
        if not isinstance(data, ConvertedData):
            data = self.convert(data)
        file.write(data.data)
    def dumps(self, data, **kwargs):
        """
        **LLM Docstring**

        Return the JSON text representation directly.

        :param data: data to serialize, convert, or write
        :type data: object
        :param kwargs: keyword arguments forwarded to a callable
        :type kwargs: object
        :return: the JSON document text
        :rtype: str
        """
        if not isinstance(data, ConvertedData):
            data = self.convert(data)
        return data.data
    def _deserialize_dict(self, dat, key=None):
        """
        **LLM Docstring**

        Optionally select a slash-delimited key path and recursively restore pseudo-pickled objects.

        :param dat: decoded JSON value to postprocess
        :type dat: object
        :param key: the storage or lookup key
        :type key: object
        :return: The reconstructed, loaded, or selected Python value.
        :rtype: object
        """
        dat = self.deconvert(dat)
        if key is not None:
            if '/' in key:
                key = key.split("/")
                for k in key:
                    dat = dat[k]
            else:
                dat = dat[key]

        dat = self.pseudopickler.deserialize(dat)
        return dat
    def loads(self, file, key=None, **kwargs):
        """
        **LLM Docstring**

        Decode JSON text and postprocess optional key selection and pseudo-pickled values.

        :param file: path or file-like object
        :type file: object
        :param key: the storage or lookup key
        :type key: object
        :param kwargs: keyword arguments forwarded to a callable
        :type kwargs: object
        :return: The reconstructed, loaded, or selected Python value.
        :rtype: object
        """
        dat = json.loads(file)
        dat = self._deserialize_dict(dat, key)
        return dat
    def deserialize(self, file, key=None, **kwargs):
        """
        **LLM Docstring**

        Decode JSON from a file object and postprocess optional key selection and pseudo-pickled values.

        :param file: path or file-like object
        :type file: object
        :param key: the storage or lookup key
        :type key: object
        :param kwargs: keyword arguments forwarded to a callable
        :type kwargs: object
        :return: The reconstructed, loaded, or selected Python value.
        :rtype: object
        """
        dat = json.load(file)
        dat = self._deserialize_dict(dat, key)
        return dat

@BaseSerializer.register('yaml')
class YAMLSerializer(BaseSerializer):
    """
    A serializer that makes dumping data to YAML simpler.
    Doesn't support arbitrary python objects since that hasn't seemed like
    a huge need yet...
    """
    default_extension = ".yml"
    def __init__(self):
        """
        **LLM Docstring**

        Import and retain the YAML backend, raising at construction time when YAML support is unavailable.

        :return: No explicit value; the method mutates state or performs I/O.
        :rtype: None
        """
        # just checks that we do really have YAML support...
        import yaml as api
        self.api = api

    def convert(self, data):
        """
        **LLM Docstring**

        Wrap YAML-compatible data without structural conversion.

        :param data: data to serialize, convert, or write
        :type data: object
        :return: The converted representation described above.
        :rtype: object
        """
        return ConvertedData(data, self)
    def deconvert(self, data):
        """
        **LLM Docstring**

        Return YAML-loaded data unchanged.

        :param data: data to serialize, convert, or write
        :type data: object
        :return: The reconstructed, loaded, or selected Python value.
        :rtype: object
        """
        return data
    def serialize(self, file, data, **kwargs):
        """
        **LLM Docstring**

        Dump converted or raw data through the YAML API.

        :param file: path or file-like object
        :type file: object
        :param data: data to serialize, convert, or write
        :type data: object
        :param kwargs: keyword arguments forwarded to a callable
        :type kwargs: object
        :return: No explicit value; the method mutates state or performs I/O.
        :rtype: None
        """
        if not isinstance(data, ConvertedData):
            data = self.convert(data)
        data = data.data
        self.api.dump(data, file, **kwargs)
    def deserialize(self, file, key=None, **kwargs):
        """
        **LLM Docstring**

        Load YAML data, deconvert it, and optionally select a nested slash-separated key.

        :param file: path or file-like object
        :type file: object
        :param key: the storage or lookup key
        :type key: object
        :param kwargs: keyword arguments forwarded to a callable
        :type kwargs: object
        :return: The reconstructed, loaded, or selected Python value.
        :rtype: object
        """
        dat = self.api.unshare(file)
        dat = self.deconvert(dat)
        if key is not None:
            if '/' in key:
                key = key.split("/")
                for k in key:
                    dat = dat[k]
            else:
                return dat[key]
        else:
            return dat

class NDarrayMarshaller:
    """
    Support class for `HDF5Serializer` and other
    NumPy-friendly interfaces that marshalls data
    to/from NumPy arrays
    """

    def __init__(self,
                 base_serializer=None,
                 allow_pickle=False,
                 psuedopickler=None,
                 allow_records=False,
                 all_dicts=False,
                 converters=None
                 ):
        """
        **LLM Docstring**

        Configure recursive conversion to NumPy-compatible trees, pseudo-pickle fallback, record handling, and custom dispatch.

        :param base_serializer: parent serializer used during deconversion
        :type base_serializer: object
        :param allow_pickle: whether unsupported values may fall back to pickle
        :type allow_pickle: object
        :param psuedopickler: pseudo-pickler used for arbitrary objects
        :type psuedopickler: object
        :param allow_records: whether homogeneous object sequences may become NumPy record arrays
        :type allow_records: object
        :param all_dicts: whether heterogeneous sequences are encoded as dictionaries
        :type all_dicts: object
        :param converters: custom ordered conversion dispatch
        :type converters: object
        :return: No explicit value; the method mutates state or performs I/O.
        :rtype: None
        """

        self.parent=base_serializer
        self.allow_pickle = allow_pickle
        if psuedopickler is None:
            psuedopickler = PseudoPickler(b64encode=True, allow_pickle=allow_pickle)
        self._seen_cache = None
        self.psuedopickler = psuedopickler
        self.all_dicts = all_dicts
        self.allow_records = allow_records
        self._converter_dispatch = converters

    # we define a converter layer that will coerce everything to NumPy arrays
    atomic_types = PseudoPickler._primitive_types

    @classmethod
    def get_default_converters(self):
        """
        **LLM Docstring**

        Build the ordered type/duck-type dispatch table used to coerce values into NumPy-compatible forms.

        :return: an ordered converter-dispatch mapping
        :rtype: collections.OrderedDict
        """
        return OrderedDict((
            (lambda x: hasattr(x, 'to_state') and not isinstance(x, type),
             lambda x, s: s._psuedo_pickle_to_numpy(x)), # before ndarray, so array subclasses with state keep it
            ((np.ndarray,), lambda data, cls: cls._iterable_to_numpy(data)),
            ('asarray', lambda data, cls: cls._iterable_to_numpy(data.asarray())),
            ((type(None),), lambda x, cls: cls._none_to_none(x)),
            (self.atomic_types, lambda x, cls: cls._literal_to_numpy(x)),
            ((dict,), lambda data, cls: cls._dict_to_numpy(data)),
            ((list, tuple), lambda data, cls: cls._iterable_to_numpy(data))
        ))

    @property
    def converter_dispatch(self):
        """
        **LLM Docstring**

        Return the custom converter mapping or create the default ordered dispatch table.

        :return: the active ordered converter-dispatch mapping
        :rtype: collections.OrderedDict
        """
        if self._converter_dispatch is None:
            return self.get_default_converters()
        else:
            return self._converter_dispatch

    @classmethod
    def _literal_to_numpy(cls, data):
        """
        **LLM Docstring**

        Represent a scalar literal as a zero-dimensional NumPy array.

        :param data: data to serialize, convert, or write
        :type data: object
        :return: The converted representation described above.
        :rtype: object
        """
        return np.array([data]).reshape(())

    def _dict_to_numpy(self, data):
        """
        **LLM Docstring**

        Recursively convert each dictionary value while preserving keys.

        :param data: data to serialize, convert, or write
        :type data: object
        :return: The converted representation described above.
        :rtype: object
        """
        return {k: self.convert(v) for k, v in data.items()}

    def _none_to_none(self, data):
        """
        **LLM Docstring**

        Preserve `None` as the sentinel for an empty HDF5 dataset.

        :param data: data to serialize, convert, or write
        :type data: object
        :return: `None`, preserved as an HDF5 empty-dataset sentinel
        :rtype: None
        """
        return None

    def _prep_iterable(self, data):
        """
        **LLM Docstring**

        Attempt homogeneous NumPy conversion, falling back to an object array for ragged or incompatible sequences.

        :param data: data to serialize, convert, or write
        :type data: object
        :return: The converted representation described above.
        :rtype: object
        """
        if isinstance(data, np.ndarray):
            arr = data
        else:
            try:
                x0 = data[0]
            except IndexError:
                arr = np.asanyarray(data)
            else:
                try_numpy = True
                if isinstance(x0, np.ndarray):
                    l = x0.shape
                else:
                    try:
                        l = len(x0)
                    except TypeError:
                        try_numpy = False
                if try_numpy:
                    for x in data:
                        try:
                            iter(x)
                            if isinstance(x0, np.ndarray):
                                try_numpy = x.shape == l
                            else:
                                try_numpy = len(x) == l
                        except (TypeError, AttributeError):
                            try_numpy = False
                        if not try_numpy: break

                if try_numpy:
                    try:
                        warning_type = np.VisibleDeprecationWarning
                    except AttributeError:
                        warning_type = DeprecationWarning
                    try:
                        with warnings.catch_warnings(): # (this used to switch the warning to an error for the whole process)
                            warnings.simplefilter('error', category=warning_type)
                            arr = np.asanyarray(data)
                    except (ValueError, warning_type):
                        arr = np.empty(shape=(len(data),), dtype=object)
                        for i, v in enumerate(data):
                            arr[i] = v
                else:
                    arr = np.empty(shape=(len(data),), dtype=object)
                    for i, v in enumerate(data):
                        arr[i] = v

        return arr

    def _iterable_to_numpy(self, data):
        """
        **LLM Docstring**

        Convert homogeneous sequences directly and encode object sequences as records, keyed dictionaries, or recursively converted lists.

        :param data: data to serialize, convert, or write
        :type data: object
        :return: The converted representation described above.
        :rtype: object
        """
        # we do an initial pass to check if data is a numpy array
        # or if it needs to be/can conceivably be converted


        arr = self._prep_iterable(data)

        if arr.dtype == np.dtype(object):
            # map iterable into a stack of datasets :|
            records = [self.convert(v) for i, v in enumerate(data)]
            if self.allow_records and all(isinstance(v, np.ndarray) for v in records):
                # create record dtype...
                ds_dtype = [
                    ('item_{}'.format(i), v.dtype, v.shape if v.shape != (0,) else ())
                    for i, v in enumerate(records)
                ]
                ds_arr = np.recarray((1,), dtype=ds_dtype)
                for i, v in enumerate(records):
                    key = 'item_{}'.format(i)
                    if v.shape != (0,):
                        ds_arr[key] = v
                return ds_arr
            elif self.all_dicts:
                return dict(
                    {
                        '_list_item_' + str(i): v
                        for i, v in enumerate(records)
                    },
                    _list_numitems=self.convert(len(records))
                )
            else:
                return records
        else:
            return arr

    class _pickle_cache:
        def __init__(self, parent):
            """
            **LLM Docstring**

            Initialize a stack and identity set used to detect recursive object conversion.

            :param parent: owning parser or context object
            :type parent: object
            :return: No explicit value; the method mutates state or performs I/O.
            :rtype: None
            """
            self.parent = parent
            self.tree = []
            self.parents = set()
        def __call__(self, key):
            """
            **LLM Docstring**

            Push an object identity into the recursion tracker and return the tracker as a context manager.

            :param key: the storage or lookup key
            :type key: object
            :return: this recursion tracker, ready for use as a context manager
            :rtype: NDarrayMarshaller._pickle_cache
            """
            self.add(key)
            return self
        def __enter__(self):
            """
            **LLM Docstring**

            Return the active recursion tracker.

            :return: The active context object.
            :rtype: object
            """
            return self
        def __exit__(self, exc_type, exc_val, exc_tb):
            """
            **LLM Docstring**

            Pop the current object and clear the parent marshaller cache when the outermost conversion finishes.

            :param exc_type: exception type passed by the context manager protocol
            :type exc_type: object
            :param exc_val: exception instance passed by the context manager protocol
            :type exc_val: object
            :param exc_tb: traceback passed by the context manager protocol
            :type exc_tb: object
            :return: No explicit value; the method mutates state or performs I/O.
            :rtype: None
            """
            self.pop()
            if len(self.parents) == 0:
                self.parent._seen_cache = None
        def add(self, key):
            """
            **LLM Docstring**

            Record an object identity and raise `RecursionError` when conversion revisits an active object.

            :param key: the storage or lookup key
            :type key: object
            :return: No explicit value; the method mutates state or performs I/O.
            :rtype: None
            """
            if id(key) in self.parents:
                raise RecursionError("conversion on object of type {} hit an infinite recusion: {}".format(type(key), key))
            self.parents.add(id(key))
            self.tree.append(id(key))
        def pop(self):
            """
            **LLM Docstring**

            Remove the most recently tracked object identity.

            :return: No explicit value; the method mutates state or performs I/O.
            :rtype: None
            """
            self.parents.remove(self.tree.pop())
    def _psuedo_pickle_to_numpy(self, data):
        """
        **LLM Docstring**

        Pseudo-pickle an unsupported object under recursion protection and recursively convert the resulting state.

        :param data: data to serialize, convert, or write
        :type data: object
        :return: the recursively converted pseudo-pickle state
        :rtype: object
        """
        if self._seen_cache is None:
            self._seen_cache = self._pickle_cache(self)
        with self._seen_cache(data):
            data = self.psuedopickler.serialize(data)
        # return self._convert(data, allow_pickle=False)
        return self.convert(data)

    def convert(self, data, allow_pickle=None):
        """
        Recursively loop through, test data, make sure HDF5 compatible
        :param data:
        :type data:
        :return:
        :rtype:
        """

        if allow_pickle is None:
            allow_pickle = self.allow_pickle
        cur_pickle = self.allow_pickle
        try:
            self.allow_pickle = allow_pickle
            converter = None
            for k, f in self.converter_dispatch.items():
                if isinstance(k, tuple):  # check if we're dispatching based on type
                    if isinstance(data, k):
                        converter = f
                        break
                elif isinstance(k, str):  # check if we're duck typing based on attributes
                    if hasattr(data, k):
                        converter = f
                        break
                elif k(data):  # assume dispatch key is a callable that tells us if data is compatible
                    converter = f
                    break

            if converter is None:
                converter = self._default_convert # the pickler decides whether pickle is allowed

            if converter is None:
                raise TypeError("no registered converter to coerce {} into HDF5 compatible format".format(data))

            woof = converter(data, self)
            return woof

        finally:
            self.allow_pickle = cur_pickle

    @staticmethod
    def _default_convert(x, converter):
        """
        **LLM Docstring**

        Fallback converter that pseudo-pickles an otherwise unsupported value.

        :param x: unsupported value requiring pseudo-pickle conversion
        :type x: object
        :param converter: callable used to convert a command-line value
        :type converter: object
        :return: the pseudo-pickled NumPy-compatible representation
        :rtype: object
        """
        return converter._psuedo_pickle_to_numpy(x)

    def deconvert(self, data):
        """
        Reverses the conversion process
        used to marshall the data. Pseudo-pickled objects are restored once, after the
        whole tree is rebuilt, so references between them resolve.

        :param data:
        :type data:
        :return:
        :rtype:
        """
        local = self.__dict__.setdefault('_local', threading.local())
        depth = getattr(local, 'depth', 0)
        local.depth = depth + 1
        try:
            res = self._deconvert(data)
        finally:
            local.depth = depth
        if depth == 0:
            res = self.psuedopickler.deserialize(res)
        return res

    def _deconvert(self, data):
        """
        Reverses the conversion for one level of the tree, without restoring pseudo-pickled objects
        """

        # we loop through the keys and recursively build up a dict
        if hasattr(data, 'items'):
            res = {}
            for k, v in data.items():
                if self.parent is not None:
                    v = self.parent.deconvert(v)
                res[k] = v
            if '_list_numitems' in res:
                # actually an iterable but with inconsistent shape
                n_items = res['_list_numitems']
                res = [res['_list_item_' + str(i)] for i in range(n_items)]
            elif list(res.keys()) == ['_data']:  # special case for if we just saved a single array to file
                res = res['_data']
        elif not isinstance(data, np.ndarray):
            try:
                iter(data)
            except TypeError:
                res = data
            else:
                res = [self.parent.deconvert(v) if self.parent is not None else v for v in data]
        else:
            res = data

        # byte strings are how HDF5 stores text, so they come back as `str`
        if isinstance(res, np.ndarray) and res.dtype.kind == 'S':
            try:
                res = np.char.decode(res, 'utf-8')
            except UnicodeDecodeError:
                pass # not text after all

        # for primitive data...
        if isinstance(res, np.ndarray) and res.shape == ():
            res = res.tolist()

        return res

    def __call__(self, data, allow_pickle=None):
        """
        **LLM Docstring**

        Invoke recursive conversion, using the marshaller default pickle policy unless overridden.

        :param data: data to serialize, convert, or write
        :type data: object
        :param allow_pickle: whether unsupported values may fall back to pickle
        :type allow_pickle: object
        :return: the NumPy-compatible converted representation
        :rtype: object
        """
        if allow_pickle is None:
            allow_pickle = self.allow_pickle
        return self.convert(data, allow_pickle=allow_pickle)

@BaseSerializer.register('hdf5')
class HDF5Serializer(BaseSerializer):
    """
    Defines a serializer that can prep/dump python data to HDF5.
    To minimize complexity, we always use NumPy & Pseudopickle as an interface layer.
    This restricts what we can serialize, but generally in insignificant ways.
    """
    default_extension = ".hdf5"
    binary = True
    def __init__(self, allow_pickle=False, psuedopickler=None, converters=None):
        """
        **LLM Docstring**

        Initialize `h5py` and an ndarray marshaller configured to encode all nested sequences as dictionary-like HDF5 trees.

        :param allow_pickle: whether unsupported values may fall back to pickle
        :type allow_pickle: object
        :param psuedopickler: pseudo-pickler used for arbitrary objects
        :type psuedopickler: object
        :param converters: custom ordered conversion dispatch
        :type converters: object
        :return: No explicit value; the method mutates state or performs I/O.
        :rtype: None
        """
        import h5py as api
        self.api = api
        self.allow_pickle = allow_pickle
        if psuedopickler is None:
            psuedopickler = PseudoPickler(b64encode=True, allow_pickle=allow_pickle)
        self.psuedopickler = psuedopickler
        self.marshaller = NDarrayMarshaller(
            self,
            allow_pickle=allow_pickle,
            psuedopickler=psuedopickler,
            all_dicts=True,
            converters=converters
        )

    def convert(self, data):
        """
        Converts data into format that can be serialized easily

        :param data:
        :type data:
        :return:
        :rtype:
        """
        # one walk for the whole value, so objects that appear more than once are written once
        data = self.psuedopickler.serialize(data)
        return ConvertedData(self.marshaller(data), self)

    def _create_dataset(self, h5_obj, key, data):
        """
        Mostly exists to be overridden
        :param h5_obj:
        :type h5_obj:
        :param key:
        :type key:
        :param data:
        :type data:
        :return:
        :rtype:
        """

        if data is None:
            return h5_obj.create_dataset(key, data=self.api.Empty("i"))
        else:
            # try:
            return h5_obj.create_dataset(key, data=data)
            # except:
            #     raise Exception(data.dtype, data)

    def _validate_datatype(self, data):
        """
        **LLM Docstring**

        Accept only `None` or NumPy arrays as leaf HDF5 dataset values.

        :param data: data to serialize, convert, or write
        :type data: object
        :return: Whether the tested condition is satisfied.
        :rtype: bool
        """
        return (
            data is None
            or isinstance(data, np.ndarray)
        )
    def _prune_existing(self, h5_obj, key):
        """
        **LLM Docstring**

        Navigate a key path and delete the existing final HDF5 object.

        :param h5_obj: HDF5 file or group
        :type h5_obj: object
        :param key: the storage or lookup key
        :type key: object
        :return: No explicit value; the method mutates state or performs I/O.
        :rtype: None
        """
        og = h5_obj
        if isinstance(key, str):
            key = [key]
        for k in key[:-1]:
            h5_obj = h5_obj[k]
        try:
            del h5_obj[key[-1]]
        except OSError:
            raise IOError("failed to remove key {} from {}".format(key, og))
    def _destroy_and_add(self, h5_obj, key, data):
        """
        **LLM Docstring**

        Delete an incompatible object, recreate intermediate groups, and create a replacement dataset.

        :param h5_obj: HDF5 file or group
        :type h5_obj: object
        :param key: the storage or lookup key
        :type key: object
        :param data: data to serialize, convert, or write
        :type data: object
        :return: No explicit value; the method mutates state or performs I/O.
        :rtype: None
        """
        self._prune_existing(h5_obj, key)
        if isinstance(key, str):
            key = [key]
        for subk in key[:-1]:
            try:
                h5_obj = h5_obj.create_group(subk)
            except TypeError:
                raise TypeError("can't coerce {}:{} to HDF5 format".format(key, data))
        try:
            ds = self._create_dataset(h5_obj, key[-1], data)
        except TypeError:
            raise TypeError("can't coerce {}:{} to HDF5 format".format(key, data))
    def _write_data(self, h5_obj, key, data):
        """
        Writes a numpy array into a group
        :param h5_group:
        :type h5_group: h5py.Group
        :param key:
        :type key: str
        :param data:
        :type data: np.ndarray
        :return:
        :rtype:
        """
        h5py = self.api
        if not self._validate_datatype(data):
            raise TypeError('trying to write non-numpy data {} to key "{}"'.format(data, key))

        if data is not None:
            # clean up string datatypes
            dtype_name = str(data.dtype)
            if '<U' in dtype_name:
                # If so, convert the array to one with (utf-8) bytes
                data = np.char.encode(data, 'utf-8')

        if isinstance(key, str):
            key = [key]
        ds = h5_obj
        for i, subk in enumerate(key):
            try:
                ds = ds[subk] #type: h5py.Dataset
            except KeyError as e:
                if e.args[0] in {
                    "Unable to open object (bad flag combination for message)",
                    "Unable to open object (message type not found)",
                }:
                    raise KeyError("failed to load key {} in {}".format(key, ds))
                else:
                    if isinstance(ds, self.api.Dataset):
                        ds = ds.parent
                    # self._destroy_and_add(h5_obj, key, data)
                    sub = ds
                    for subk in key[i:-1]:
                        try:
                            sub = sub.create_group(subk)
                        except TypeError:
                            raise TypeError("can't coerce {}:{} to HDF5 format".format(key, data))
                    ds = self._create_dataset(sub, key[-1], data)
                    break
            except ValueError:
                if isinstance(ds, self.api.Dataset):
                    ds = ds.parent

                self._destroy_and_add(ds, key[i:], data)
                ds = ds[key[-1]]
                break

        if not isinstance(ds, h5py.Dataset):
            raise TypeError("expected {} got {}".format(h5py.Dataset.__name__, type(ds).__name__))
        # else:
        try:
            dt = ds.dtype
        except AttributeError:
            dt = None
            if data is not None:
                raise ValueError(data)
        if (
                data is None
                or dt != data.dtype and dt.names is not None
        ): # record arrays are a pain
            if data is None:
                data = self.api.Empty("i")
            self._destroy_and_add(h5_obj, key, data)
        else:
            try:
                ds[...] = data
            except (TypeError, AttributeError):
                self._destroy_and_add(h5_obj, key, data)
            except:
                raise IOError("failed to write key '{}' to HDF5 dataset {}".format(key, ds))
        # no need to return stuff, since we're just serializing
    def _write_dict(self, h5_obj, data):
        """
        Writes a dict into a group
        :param h5_group:
        :type h5_group: h5py.Group
        :param data:
        :type data: dict
        :return:
        :rtype:
        """
        for k,v in data.items():
            # print(h5_obj, k)
            # we want to either make a new Group or write the array to the key
            if isinstance(v, dict):
                sub_obj = h5_obj
                if isinstance(k, str):
                    k = [k]
                for i,subk in enumerate(k):
                    try:
                        sub_obj = sub_obj[subk]
                    except KeyError:
                        for subk in k[i:]:
                            sub_obj = sub_obj.create_group(subk)
                        break
                self._write_dict(sub_obj, v)
            else:
                self._write_data(h5_obj, k, v)

    def serialize(self, file, data, **kwargs):
        """
        **LLM Docstring**

        Convert data, open an HDF5 file or group, and update either the `_data` dataset or a nested dictionary tree.

        :param file: path or file-like object
        :type file: object
        :param data: data to serialize, convert, or write
        :type data: object
        :param kwargs: keyword arguments forwarded to a callable
        :type kwargs: object
        :return: No explicit value; the method mutates state or performs I/O.
        :rtype: None
        """
        if not isinstance(data, ConvertedData):
            data = self.convert(data)
        if not isinstance(file, (self.api.File, self.api.Group)):
            file = self.api.File(file, "a")
        data = data.data
        with file:
            if isinstance(data, np.ndarray):
                key = "_data"
                self._write_data(file, key, data)
            else:
                self._write_dict(file, data)

    def deconvert(self, data):
        """
        Converts an HDF5 Dataset into a NumPy array or Group into a dict
        :param data:
        :type data:
        :return:
        :rtype:
        """
        if isinstance(data, self.api.Dataset):
            if data.dtype == self.api.Empty("i"):
                res = None
            else:
                res = np.empty(data.shape, dtype=data.dtype)
                if data.shape != (0,):
                    data.read_direct(res)
                    names = res.dtype.names
                    if names is not None and 'item_0' in names:
                        res = [ res['item_'+str(i)][0] for i in range(len(names))]

            res = self.marshaller.deconvert(res)
        else:
            res = self.marshaller.deconvert(data)

        return res

    @classmethod
    def _extract_key(cls, dataset, key):
        """
        **LLM Docstring**

        Descend through a string key or iterable key path in an HDF5 group.

        :param dataset: HDF5 file, group, or dataset at which traversal begins
        :type dataset: object
        :param key: the storage or lookup key
        :type key: object
        :return: The concrete value described by the summary, with the exact type determined by the selected backend.
        :rtype: object
        """
        if not isinstance(key, str):
            for k in key:
                dataset = dataset[k]
        else:
            dataset = dataset[key]
        return dataset
    def deserialize(self, file, key=None, **kwargs):
        """
        **LLM Docstring**

        Open an HDF5 source, optionally select a nested object, and deconvert it to Python data.

        :param file: path or file-like object
        :type file: object
        :param key: the storage or lookup key
        :type key: object
        :param kwargs: keyword arguments forwarded to a callable
        :type kwargs: object
        :return: The reconstructed, loaded, or selected Python value.
        :rtype: object
        """
        if not isinstance(file, (self.api.File, self.api.Group)):
            if not isinstance(file, str) and hasattr(file, 'name'):
                file = self.api.File(file.name, "a")
            else:
                file = self.api.File(file, "a")
        with file as cache:
            if key is not None:
                cache = self._extract_key(cache, key)
            return self.deconvert(cache)

@BaseSerializer.register('npz')
class NumPySerializer(BaseSerializer):
    """
    A serializer that implements NPZ dumps
    """

    default_extension = ".npz"
    binary = True

    # we define a converter layer that will coerce everything to NumPy arrays
    atomic_types = (str, int, float, np.generic)
    converter_dispatch = None

    def __init__(self, allow_pickle=False, pseudopickler=None):
        """
        **LLM Docstring**

        Configure how objects that aren't arrays, scalars, lists or dicts are stored: through the pseudo-pickler
        (objects with `to_state`, or anything else when `allow_pickle` is on) as plain NumPy-compatible trees.

        :param allow_pickle: whether pseudo-pickled objects are written and restored (and whether `pickle` may be used for them)
        :type allow_pickle: bool
        :param pseudopickler: pseudo-pickler used for arbitrary objects
        :type pseudopickler: PseudoPickler | None
        :return: No explicit value; the method mutates state or performs I/O.
        :rtype: None
        """
        if pseudopickler is None:
            pseudopickler = PseudoPickler(b64encode=True, allow_pickle=allow_pickle)
        self.pickler = pseudopickler
        self.allow_pickle = allow_pickle
    @classmethod
    def get_default_converters(self):
        """
        **LLM Docstring**

        Build the ordered dispatch table for NumPy arrays, array-like objects, scalars, mappings, and sequences.

        :return: an ordered converter-dispatch mapping
        :rtype: collections.OrderedDict
        """
        return OrderedDict((
        ((type(None),), lambda data, cls: cls._none_to_numpy()),
        (lambda x: hasattr(x, 'to_state') and not isinstance(x, type),
         lambda x, cls: cls._pseudo_pickle_to_numpy(x)), # before ndarray, so array subclasses with state keep it
        ((np.ndarray,), lambda data, cls: data),
        ('asarray', lambda data, cls: data.asarray()),
        (self.atomic_types, lambda x, cls: cls._literal_to_numpy(x)),
        ((dict,), lambda data, cls: cls._dict_to_numpy(data)),
        ((list, tuple), lambda data, cls: cls._iterable_to_numpy(data))
    ))

    @classmethod
    def get_converters(self):
        """
        **LLM Docstring**

        Return the custom converter dispatch or the default converter mapping.

        :return: the active converter-dispatch mapping
        :rtype: collections.OrderedDict
        """
        if self.converter_dispatch is None:
            return self.get_default_converters()
        else:
            return self.converter_dispatch


    @classmethod
    def _literal_to_numpy(cls, data):
        """
        **LLM Docstring**

        Represent a scalar as a zero-dimensional NumPy array.

        :param data: data to serialize, convert, or write
        :type data: object
        :return: The converted representation described above.
        :rtype: object
        """
        # PCG64 state and other arbitrary-precision Python integers exceed
        # NumPy's integer range. Preserve them without object arrays/pickle.
        if isinstance(data, int) and not -(1 << 63) <= data < (1 << 64):
            return {'_bigint': np.array(str(data))}
        return np.array([data]).reshape(())

    @classmethod
    def _none_to_numpy(cls):
        """
        **LLM Docstring**

        Encode `None` as a marker entry (NPZ has no empty value).

        :return: the marker mapping
        :rtype: dict
        """
        return {'_none': np.array(True)}

    def _pseudo_pickle_to_numpy(self, data):
        """
        **LLM Docstring**

        Convert an object to its pseudo-pickle spec and then to NumPy-compatible form.

        :param data: object to store
        :type data: object
        :return: the converted spec
        :rtype: object
        """
        return self._convert(self.pickler.serialize(data))

    def _dict_to_numpy(self, data):
        """
        **LLM Docstring**

        Recursively convert dictionary values to NumPy-compatible structures.

        :param data: data to serialize, convert, or write
        :type data: object
        :return: The converted representation described above.
        :rtype: object
        """
        if len(data) == 0:
            return {'_empty_dict': np.array(True)}
        return {k: self._convert(v) for k, v in data.items()}

    def _iterable_to_numpy(self, data):
        """
        **LLM Docstring**

        Convert homogeneous sequences to arrays and encode heterogeneous sequences as numbered dictionary entries.

        :param data: data to serialize, convert, or write
        :type data: object
        :return: The converted representation described above.
        :rtype: object
        """
        try:
            arr = np.array(data)
        except ValueError: # ragged
            arr = np.empty(len(data), dtype=object)
        if arr.dtype.kind in 'US':
            # NumPy would silently turn a mix like `[1, "a"]` into strings
            try:
                flat = np.asarray(data, dtype=object).ravel()
            except ValueError:
                flat = ()
            if any(not isinstance(v, str) for v in flat):
                arr = np.empty(len(data), dtype=object)
        if arr.dtype == np.dtype(object):
            # map iterable into a stack of datasets :|
            return dict({'_list_item_' + str(i): self._convert(v) for i, v in enumerate(data)},
                        _list_numitems=self._convert(len(data)))
        else:
            return arr

    def _convert(self, data):
        """
        Recursively loop through, test data, make sure NumPy compatible
        :param data:
        :type data:
        :return:
        :rtype:
        """
        converter = None
        for k, f in self.get_converters().items():
            if isinstance(k, tuple):  # check if we're dispatching based on type
                if isinstance(data, k):
                    converter = f
                    break
            elif isinstance(k, str):  # check if we're duck typing based on attributes
                if hasattr(data, k):
                    converter = f
                    break
            elif k(data):  # assume dispatch key is a callable that tells us if data is compatible
                converter = f
                break

        if converter is None:
            converter = lambda x, cls: cls._pseudo_pickle_to_numpy(x) # the pickler decides whether pickle is allowed

        if converter is None:
            raise TypeError("no registered converter to coerce {} into NumPy compatible format".format(data))

        return converter(data, self)

    dict_key_sep="::>|<::" # we pick a somewhat goofy separator to avoid conflicts in most cases
    def _flatten_dict(self, d, sep=None):
        """
        :param d:
        :type d: dict
        :param sep:
        :type sep: str | None
        :return:
        :rtype:
        """
        if sep is None:
            sep = self.dict_key_sep
        new = {}
        for k, v in d.items():
            if isinstance(v, dict):
                d2 = self._flatten_dict(v, sep=sep)
                new.update({k+sep+k2:v2 for k2,v2 in d2.items()})
            else:
                new[k] = v
        return new

    def convert(self, data):
        """
        **LLM Docstring**

        Recursively convert data and flatten nested dictionaries into separator-delimited NPZ keys.

        :param data: data to serialize, convert, or write
        :type data: object
        :return: The converted representation described above.
        :rtype: object
        """
        # one walk for the whole value, so objects that appear more than once are written once
        data = self.pickler.serialize(data)
        first_pass = self._convert(data)
        if isinstance(first_pass, dict):
            # we need to flatten out nested dictionaries
            # we're hoping that we won't have massively nested structures
            # since those will totally wreck performance
            data = self._flatten_dict(first_pass)
        else:
            data = first_pass
        return ConvertedData(data, self)

    def _deconvert_val(self, data):
        """
        **LLM Docstring**

        Reconstruct heterogeneous lists encoded with `_list_item_` keys and recursively restore mappings.

        :param data: data to serialize, convert, or write
        :type data: object
        :return: The reconstructed, loaded, or selected Python value.
        :rtype: object
        """
        if isinstance(data, dict):
            if 'pseudopickle_protocol' in data or 'pseudopickle_ref' in data:
                # a pseudo-pickled object: back to plain python so `from_state` sees what `to_state` wrote
                # (objects are restored in one go by `deconvert`, so references between them resolve)
                return self._to_plain(data)
            # we check to make sure we don't have an implicitly encoded mixed-type list
            if '_list_numitems' in data:
                # actually an iterable but with inconsistent shape
                n_items = int(data['_list_numitems'])
                res = [ self._deconvert_val(data['_list_item_' + str(i)]) for i in range(n_items) ]
            elif list(data.keys()) == ['_none']:
                res = None
            elif list(data.keys()) == ['_empty_dict']:
                res = {}
            elif list(data.keys()) == ['_bigint']:
                res = int(np.asarray(data['_bigint']).item())
            else:
                res = {k: self._deconvert_val(v) for k,v in data.items()}
        else:
            res = data
        return res

    def _to_plain(self, data):
        """
        **LLM Docstring**

        Undo the list/`None`/empty-dict markers and turn zero-dimensional arrays back into python scalars.

        :param data: converted data
        :type data: object
        :return: the plain python structure
        :rtype: object
        """
        if isinstance(data, dict):
            if '_list_numitems' in data:
                return [self._to_plain(data['_list_item_' + str(i)]) for i in range(int(data['_list_numitems']))]
            elif list(data.keys()) == ['_none']:
                return None
            elif list(data.keys()) == ['_empty_dict']:
                return {}
            elif list(data.keys()) == ['_bigint']:
                return int(np.asarray(data['_bigint']).item())
            return {k: self._to_plain(v) for k, v in data.items()}
        elif isinstance(data, np.ndarray) and data.shape == ():
            return data.item()
        return data

    def deconvert(self, data, sep=None):
        """
        Unflattens nested dictionary structures so that the original data
        can be recovered
        :param data:
        :type data:
        :param sep:
        :type sep: str | None
        :return:
        :rtype:
        """
        if sep is None:
            sep = self.dict_key_sep
        if isinstance(data, np.ndarray):
            return data
        else:
            data = dict(data.items())
            # now we have to _unflatten_ the flattened dicts -_-
            keys = list(data.keys())
            remapping = [(k.split(sep), k) for k in keys]
            new_data = {}
            for k_list, main_key in remapping:
                where_do_i_go = new_data
                for k in k_list[:-1]:
                    if k not in where_do_i_go:
                        where_do_i_go[k] = {}
                        where_do_i_go = where_do_i_go[k]
                    else:
                        where_do_i_go = where_do_i_go[k]
                where_do_i_go[k_list[-1]] = data[main_key]
            res = self._deconvert_val(new_data)
            return self.pickler.deserialize(res)

    def serialize(self, file, data, **kwargs):
        """
        **LLM Docstring**

        Write a single array with `np.save` or a flattened mapping with `np.savez`.

        :param file: path or file-like object
        :type file: object
        :param data: data to serialize, convert, or write
        :type data: object
        :param kwargs: keyword arguments forwarded to a callable
        :type kwargs: object
        :return: No explicit value unless noted by the underlying delegated operation.
        :rtype: None | object
        """
        if not isinstance(data, ConvertedData):
            data = self.convert(data)
        data = data.data
        if isinstance(data, np.ndarray):
            return np.save(file, data)
        else:
            return np.savez(file, **data)
    def deserialize(self, file, key=None, **kwargs):
        """
        **LLM Docstring**

        Load NumPy data, reconstruct nested structures, and optionally select a slash-separated key.

        :param file: path or file-like object
        :type file: object
        :param key: the storage or lookup key
        :type key: object
        :param kwargs: keyword arguments forwarded to a callable
        :type kwargs: object
        :return: The reconstructed, loaded, or selected Python value.
        :rtype: object
        """
        dat = np.load(file)
        dat = self.deconvert(dat)
        if isinstance(dat, np.ndarray):
            return dat
        if key is not None:
            if '/' in key:
                key = key.split("/")
                for k in key:
                    dat = dat[k]
            else:
                return dat[key]
        else:
            return dat

@BaseSerializer.register('module')
class ModuleSerializer(BaseSerializer):
    """
    A somewhat hacky serializer that supports module-based serialization.
    Writes all module parameters to a dict with a given attribute.
    Serialization doesn't support loading arbitrary python code, but deserialization does.
    Use at your own risk.
    """

    default_extension = ".py"
    binary = False

    default_loader = None
    default_attr = "config"
    def __init__(self, attr=None, loader=None):
        """
        **LLM Docstring**

        Configure the target module attribute and optional module loader.

        :param attr: attribute name
        :type attr: object
        :param loader: module loader
        :type loader: object
        :return: No explicit value; the method mutates state or performs I/O.
        :rtype: None
        """
        self._loader =loader
        self._attr = attr

    @property
    def loader(self):
        """
        **LLM Docstring**

        Lazily construct or return the module loader used for deserialization.

        :return: the configured or lazily created module loader
        :rtype: object
        """
        if self._loader is None:
            if self.default_loader is None:
                self.default_loader = self._get_loader()
            return self.default_loader
        else:
            return self._loader
    @property
    def attr(self):
        """
        **LLM Docstring**

        Return the configured module attribute or the default `config` name.

        :return: the module attribute containing serialized data
        :rtype: str
        """
        if self._attr is None:
            return self.default_attr
        else:
            return self._attr
    @classmethod
    def _get_loader(cls):
        """
        **LLM Docstring**

        Create a `ModuleLoader` rooted at the `Configs` package namespace.

        :return: a module loader rooted at `Configs`
        :rtype: ModuleLoader
        """
        from McUtils.Extensions import ModuleLoader
        return ModuleLoader(rootpkg="Configs")

    def convert(self, data):
        """
        **LLM Docstring**

        Wrap module configuration data without structural conversion.

        :param data: data to serialize, convert, or write
        :type data: object
        :return: The converted representation described above.
        :rtype: object
        """
        return ConvertedData(data, self)
    def deconvert(self, data):
        """
        **LLM Docstring**

        Return the loaded module attribute unchanged.

        :param data: data to serialize, convert, or write
        :type data: object
        :return: The reconstructed, loaded, or selected Python value.
        :rtype: object
        """
        return data
    def serialize(self, file, data, **kwargs):
        """
        **LLM Docstring**

        JSON-encode data and emit a Python assignment to the configured module attribute.

        :param file: path or file-like object
        :type file: object
        :param data: data to serialize, convert, or write
        :type data: object
        :param kwargs: keyword arguments forwarded to a callable
        :type kwargs: object
        :return: No explicit value; the method mutates state or performs I/O.
        :rtype: None
        """
        if not isinstance(data, ConvertedData):
            data = self.convert(data)
        data = data.data
        jsoner = JSONSerializer()
        with io.StringIO() as fake:
            jsoner.serialize(fake, data)
            serialized = fake.getvalue()
        print(
            "{} = {}".format(self.attr, serialized),
            file=file
        )
    def deserialize(self, file, key=None, **kwargs):
        """
        **LLM Docstring**

        Execute/load the module, retrieve the configured attribute, and optionally select a nested key.

        :param file: path or file-like object
        :type file: object
        :param key: the storage or lookup key
        :type key: object
        :param kwargs: keyword arguments forwarded to a callable
        :type kwargs: object
        :return: The reconstructed, loaded, or selected Python value.
        :rtype: object
        """
        module = self.loader.load(file)
        dat = self.deconvert(getattr(module, self.attr))
        if key is not None:
            if '/' in key:
                key = key.split("/")
                for k in key:
                    dat = dat[k]
            else:
                return dat[key]
        else:
            return dat

def dictify_lists(tree:dict):
    """
    **LLM Docstring**

    Recursively replace lists of dictionaries and ragged nested sequences with numbered dictionary entries and a length marker.

    :param tree: nested structure or recursion tracker
    :type tree: dict
    :return: The converted representation described above.
    :rtype: object
    """
    tree = tree.copy()
    for key, subtree in tree.items():
        if isinstance(subtree, dict):
            tree[key] = dictify_lists(subtree)
        elif isinstance(subtree, (list, tuple)):
            record_sequence = all(isinstance(item, dict) for item in subtree)
            if not record_sequence:
                try:
                    # Leading lengths do not identify ragged derivative tensors:
                    # (n,n), (n,n,n), ... have equal leading dimensions. NumPy
                    # also handles scalar/zero-dimensional array lists directly.
                    np.asanyarray(subtree)
                except (ValueError, TypeError):
                    record_sequence = True
            if record_sequence:
                entries = dictify_lists({
                    f'_list_item_{i}': value for i, value in enumerate(subtree)
                })
                entries['_num_list_items'] = len(subtree)
                tree[key] = entries
    return tree

def disambiguate_tree(tree_obj, type_map=None, aliases=None):
    """
    **LLM Docstring**

    Assign stable key types across a nested tree, creating aliases when the same key name appears with incompatible value types.

    :param tree_obj: nested dictionary to encode
    :type tree_obj: object
    :param type_map: mapping from key names to observed value types
    :type type_map: object
    :param aliases: mapping from generated aliases to original key names
    :type aliases: object
    :return: The converted representation described above.
    :rtype: object
    """
    if type_map is None:
        type_map = {}
    if aliases is None:
        aliases = {}
    new_tree = {}
    for k,v in tree_obj.items():
        if isinstance(v, dict):
            o_type = dict
            v, _ = disambiguate_tree(v, type_map=type_map, aliases=aliases)
        elif dev.is_atomic(v) or v is None:
            o_type = type(v)
        else:
            v = np.asanyarray(v)
            o_type = v.dtype
        if k in type_map:
            needs_alias = False
            if isinstance(o_type, np.dtype):
                if not isinstance(type_map[k], np.dtype) or not np.issubdtype(o_type, type_map[k]):
                    needs_alias = True
            elif isinstance(type_map[k], np.dtype):
                needs_alias = True
            elif not issubclass(o_type, type_map[k]):
                needs_alias = True
            if needs_alias:
                for a,targ in aliases.items():
                    if targ == k:
                        type_match = True
                        if isinstance(o_type, np.dtype):
                            if not isinstance(type_map[a], np.dtype) or not np.issubdtype(o_type, type_map[a]):
                                type_match = False
                        elif isinstance(type_map[k], np.dtype):
                            type_match = False
                        elif not issubclass(o_type, type_map[k]):
                            type_match = False
                        if type_match:
                            new_alias = a
                            break
                else:
                    new_alias = k + "-" + str(uuid.uuid4())[:6]
                    while new_alias in aliases:
                        new_alias = k + "-" + str(uuid.uuid4())[:6]
                    aliases[new_alias] = k
                    type_map[new_alias] = o_type
                k = new_alias
        else:
            type_map[k] = o_type
        new_tree[k] = v
    return new_tree, aliases

# --------------------------------------------------------------------------
# Core flatten / merge
# --------------------------------------------------------------------------

def flatten_tree(tree_obj, top_level=True, prep_tree=True, allow_pickle=False):
    """
    Encode a nested dictionary as traversal metadata plus flattened value
    arrays and shape/sentinel streams.

    :param tree_obj: nested dictionary to encode
    :param top_level: whether this is the outermost flattening call
    :param prep_tree: whether list normalization and key disambiguation should run
    :param allow_pickle: whether unsupported values may fall back to pickle
    :return: flattened representation (dict of key_map / aliases / per-key (shape, values))
    """
    if prep_tree:
        tree_obj = dictify_lists(tree_obj)
        tree_obj, aliases = disambiguate_tree(tree_obj)
    else:
        aliases = {}

    subtrees = {
        'key_map': {},
        'aliases': aliases
    }
    for k, (s, v) in enumerate(tree_obj.items()):
        subtrees['key_map'][k] = s
        if isinstance(v, dict):
            subtrees[k] = flatten_tree(v, top_level=False, prep_tree=False)
        elif dev.is_atomic(v):
            subtrees[k] = ((0, -1), np.array([v]))
        elif v is None:
            subtrees[k] = ((0, -1), np.array([np.nan]))
        else:
            v = np.asanyarray(v)
            sentinel = -1
            if np.issubdtype(v.dtype, np.dtype('object')):
                if all(u is None for u in v.flatten()):
                    v = np.full(v.shape, np.nan)
                    sentinel = -2
                elif not allow_pickle:
                    raise ValueError("mixed object arrays not supported")
            if v.shape == ():
                subtrees[k] = ((0, sentinel), np.array([v]))
            else:
                subtrees[k] = (v.shape + (sentinel,), v.flatten())

    return merge_trees(subtrees, top_level=top_level)


def merge_trees(subtrees, top_level=True):
    """
    Merge recursively flattened subtrees into shared key tables, traversal
    markers, shape streams, and concatenated value arrays.
    """
    key_lists = {
        'visited_keys': subtrees.pop('visited_keys', []),
        'key_map': subtrees.pop('key_map', {}),
        'aliases': subtrees.pop('aliases', {})
    }
    key_map = key_lists['key_map']
    aliases = key_lists['aliases']
    inv_map = {k: v for v, k in key_map.items()}

    for k, s in subtrees.items():
        key_lists['visited_keys'].append(k)
        if isinstance(s, dict):
            s_map = s.pop('key_map', {})
            a_map = s.pop('aliases', {})
            renaming = {}
            for a, k in a_map.items():
                if a in aliases:
                    new_alias = a + "-" + str(uuid.uuid4())[:6]
                    aliases[new_alias] = k
                    renaming[a] = new_alias
            s_map = {
                renaming.get(vv, vv): sk
                for vv, sk in s_map.items()
            }
            for vv, sk in s_map.items():
                if sk not in inv_map:
                    n = max(key_map.keys()) + 1
                    key_map[n] = sk
                    inv_map[sk] = n
            for sk, v in s.items():
                if sk == 'visited_keys':
                    key_lists['visited_keys'].extend(
                        inv_map[s_map[vv]]
                        if vv >= 0 else
                        vv
                        for vv in v
                    )
                else:
                    sk = inv_map[s_map[sk]]
                    if sk not in key_lists:
                        key_lists[sk] = []
                    key_lists[sk].append(v)
        else:
            if k not in key_lists:
                key_lists[k] = []
            key_lists[k].append(s)
    if not top_level:
        key_lists['visited_keys'].append(-1)

    for key, value_list in key_lists.items():
        if key in {'key_map', 'visited_keys', 'aliases'}:
            key_lists[key] = value_list
            continue
        shapes = []
        for v in value_list:
            shapes.extend(v[0])
        if len(value_list) > 0:
            values = np.concatenate([v[1] for v in value_list])
        else:
            values = []
        key_lists[key] = (shapes, values)

    return key_lists

def undictify_lists(tree: dict):
    """
    Recursively reconstruct numbered dictionary encodings back into Python
    lists.
    """
    tree = tree.copy()
    for k, subtree in tree.items():
        if isinstance(subtree, dict):
            subtree = undictify_lists(subtree)
            if '_num_list_items' in subtree:
                tree[k] = [
                    subtree[f'_list_item_{i}']
                    for i in range(subtree['_num_list_items'])
                ]
            else:
                tree[k] = subtree
    return tree

# --------------------------------------------------------------------------
# Unflatten (supports full walk, or a jump-table-driven partial walk)
# --------------------------------------------------------------------------

def unflatten_tree(serial_tree,
                   unprep_tree=True,
                   max_leaf_elements=None,
                   block_pointers=None,
                   prefix_filter=None,
                   jump_table=None,
                   record=None):
    """
    Replay traversal markers and per-key shape/value pointers to rebuild
    the nested tree and restore list/`None` sentinels.

    If `jump_table` and `record` are both given, resumes the walk directly
    at that record's span instead of starting from the beginning -- no
    need to replay everything before it.

    :param serial_tree: flat-tree metadata and arrays. NOT mutated (key_map
                        is read, not popped), so this can be called
                        repeatedly against the same loaded data.
    :param unprep_tree: whether numbered list dictionaries should be restored
    :param jump_table: optional dict from build_jump_table
    :param record: optional path string to jump to (requires jump_table)
    :return: the reconstructed nested dict
    """
    tree = {}
    tree_stack = collections.deque()
    prefix = ()
    prefix_stack = collections.deque()
    skipped_stack = [False]
    key_map = serial_tree['key_map']
    if block_pointers is None:
        block_pointers = {}
    aliases = serial_tree['aliases']
    skipped_sentinel = object()

    visited_keys = serial_tree['visited_keys']
    start_index, end_index = 0, (visited_keys.shape[0] if hasattr(visited_keys, 'shape') else len(visited_keys))

    if jump_table is not None and record is not None:
        entry = jump_table[record]
        start_index = entry['start']
        end_index = entry['end']
        block_pointers = dict(entry['block_pointers'])

    # Slice the needed span once rather than indexing element-by-element.
    # This is a no-op cost difference for a plain list/ndarray, but it's
    # what makes this loop safe to run against a lazy, chunked backend
    # (e.g. a zarr.Array): one bulk read of the span instead of one
    # round trip per element.
    visited_slice = np.asarray(visited_keys[start_index:end_index])

    for offset, k in enumerate(visited_slice):
        i = start_index + offset
        k = int(k)
        if k >= 0:
            s = key_map[k]
            s = aliases.get(s, s)
            data = serial_tree.get(k)
            if data is not None:
                if k not in block_pointers:
                    block_pointers[k] = (0, 0)
                shape_pointer, array_pointer = block_pointers[k]
                shape_data, array_data = data
                shape_offset = shape_pointer
                sentinel = None
                for shape_offset in range(shape_pointer, len(shape_data)):
                    sentinel = shape_data[shape_offset]
                    if sentinel < 0:
                        break
                shape = tuple(shape_data[shape_pointer:shape_offset])
                if shape == (0,):
                    block_size = 1
                    shape = ()
                else:
                    block_size = np.prod(shape, dtype=int)
                block_pointers[k] = (shape_offset + 1, array_pointer + block_size)
                if skipped_stack[-1]:
                    continue
                try:
                    arr = array_data[array_pointer:array_pointer + block_size].reshape(shape)
                except ValueError:
                    print(k, s, block_size)
                    raise
                if arr.ndim == 0:
                    if np.issubdtype(arr.dtype, np.dtype(float)) and np.isnan(arr):
                        arr = None
                    else:
                        arr = arr.tolist()
                elif sentinel is not None and sentinel == -2:
                    if np.all(np.isnan(arr)):
                        arr = np.full(arr.shape, None)
                tree[s] = arr
            else:
                prefix_stack.append(prefix)
                prefix = prefix + (s,)
                skipped = skipped_stack[-1]
                if not skipped:
                    if prefix_filter is not None:
                        skipped = not prefix_filter(prefix)
                    else:
                        skipped = False
                    if not skipped and max_leaf_elements is not None:
                        skip_depth = len(skipped_stack) - 1
                        if skip_depth < len(max_leaf_elements):
                            max_cutoff = max_leaf_elements[skip_depth]
                            skipped = max_cutoff < len(tree)
                            if skipped and skip_depth == 0:
                                break  # fast early exit
                skipped_stack.append(skipped)
                tree[s] = {}
                tree_stack.append(tree)
                tree = tree[s]
                if skipped:
                    tree[skipped_sentinel] = True
        else:
            if len(tree_stack) == 0:
                local_i = i - start_index
                block = visited_slice[max(local_i - 6, 0):local_i]
                prev = [
                    key_map[k] if k > 0 else "<reset>"
                    for k in block
                ]
                raise ValueError(f"exhausted tree stack, previous tree entries (max 6): {prev}")
            tree = tree_stack.pop()
            for k, v in tree.items():
                if isinstance(v, dict) and skipped_sentinel in v:
                    del tree[k]
            prefix = prefix_stack.pop()
            skipped_stack.pop()

    if unprep_tree:
        tree = undictify_lists(tree)
    return tree


# --------------------------------------------------------------------------
# Jump table: index every node (or up to max_depth) by path for lazy access
# --------------------------------------------------------------------------

def build_jump_table(serial_tree, max_depth=None, path_sep='/'):
    """
    Scan `visited_keys` once and record, for every node (leaf or nested
    dict) up to `max_depth`, the (start, end) span in visited_keys and the
    block_pointers snapshot needed to resume unflatten_tree there directly.

    Each entry also carries 'key_path': the full tuple of raw key_map ids
    from the root down to that node (not just its own terminal id). This
    is what lets _encode_jump_table serialize and later reconstruct the
    exact human path ("ep_001/obs") rather than colliding on a shared
    terminal key name -- key_map ids are shared across sibling records by
    design (e.g. every episode's "obs" field uses the same id, since
    that's what lets flatten_tree concatenate them into one array), so a
    terminal id alone can't disambiguate "ep_000/obs" from "ep_001/obs",
    but the full id *path* can.

    :param serial_tree: flat-tree metadata and arrays (as returned by flatten_tree)
    :param max_depth: if set, only index nodes at depth <= max_depth
                       (0 = top-level records only). None indexes every node.
    :param path_sep: separator used to join path components into a lookup key
    :return: dict mapping path string -> {'start', 'end', 'block_pointers', 'key_path'}
    """
    key_map = serial_tree['key_map']
    aliases = serial_tree['aliases']
    visited_keys = serial_tree['visited_keys']

    block_pointers = {}
    prefix = ()
    prefix_ids = ()
    prefix_stack = collections.deque()
    prefix_ids_stack = collections.deque()
    open_entries = collections.deque()
    jump_table = {}

    for i, k in enumerate(visited_keys):
        if k >= 0:
            s = aliases.get(key_map[k], key_map[k])
            path = prefix + (s,)
            key_path = prefix_ids + (k,)
            depth = len(prefix)
            index_this = (max_depth is None or depth <= max_depth)
            data = serial_tree.get(k)

            if data is not None:
                if index_this:
                    jump_table[path_sep.join(path)] = {
                        'start': i,
                        'end': i + 1,
                        'block_pointers': dict(block_pointers),
                        'key_path': key_path,
                    }
                shape_pointer, array_pointer = block_pointers.get(k, (0, 0))
                shape_data, array_data = data
                shape_offset = shape_pointer
                sentinel = None
                for shape_offset in range(shape_pointer, len(shape_data)):
                    sentinel = shape_data[shape_offset]
                    if sentinel < 0:
                        break
                shape = tuple(shape_data[shape_pointer:shape_offset])
                block_size = 1 if shape == (0,) else np.prod(shape, dtype=int)
                block_pointers[k] = (shape_offset + 1, array_pointer + block_size)
            else:
                open_entries.append((path, key_path, i, dict(block_pointers)) if index_this else None)
                prefix_stack.append(prefix)
                prefix_ids_stack.append(prefix_ids)
                prefix = path
                prefix_ids = key_path
        else:
            prefix = prefix_stack.pop()
            prefix_ids = prefix_ids_stack.pop()
            entry = open_entries.pop()
            if entry is not None:
                path, key_path, start, bp_snapshot = entry
                jump_table[path_sep.join(path)] = {
                    'start': start,
                    'end': i + 1,
                    'block_pointers': bp_snapshot,
                    'key_path': key_path,
                }

    return jump_table

def _downcast_uint(array):
    # `initial=0` so that empty arrays (e.g. no nonzero block pointers in a small tree) don't
    # fail with "zero-size array to reduction operation maximum which has no identity"
    return array.astype(nput.infer_inds_dtype(np.max(array, initial=0)))

def _encode_jump_table(jump_table, index_remapping):
    """
    Convert an in-memory jump_table into plain arrays suitable for
    np.savez without allow_pickle:

      - jt_key_paths: (num_records, max_depth) table of key_map indices,
                      one row per record, padded with 0 past each row's
                      real length (padding is disambiguated by jt_depths,
                      not by value, since 0 is itself a valid key id).
      - jt_depths:    (num_records,) true length of each row in jt_key_paths.
      - jt_starts / jt_ends: (num_records,) span into visited_keys.
      - jt_ptr_rows / jt_ptr_cols / jt_ptr_sp / jt_ptr_ap: sparse (COO-style)
                      encoding of the block-pointers matrix. Only nonzero
                      (sp, ap) pairs are stored -- (0, 0) is indistinguishable
                      from "absent" anyway, since unflatten_tree defaults any
                      key missing from block_pointers to (0, 0) on first use.
                      This matters because the dense matrix is typically
                      >99.99% zero on large datasets (most keys are
                      irrelevant to most records).

    Every array is downcast to the smallest uint dtype that fits its own
    values.
    """
    record_names = list(jump_table.keys())
    key_paths = [jump_table[n]['key_path'] for n in record_names]

    starts = np.array([jump_table[n]['start'] for n in record_names], dtype=np.int64)
    ends = np.array([jump_table[n]['end'] for n in record_names], dtype=np.int64)
    depths = np.array([len(p) for p in key_paths], dtype=np.int64)
    max_depth = int(depths.max(initial=0))

    key_path_table = np.zeros((len(record_names), max_depth), dtype=np.int64)
    for r, kp in enumerate(key_paths):
        for d, k in enumerate(kp):
            key_path_table[r, d] = index_remapping[k]

    rows, cols, sps, aps = [], [], [], []
    for r, name in enumerate(record_names):
        for k, (sp, ap) in jump_table[name]['block_pointers'].items():
            if sp == 0 and ap == 0:
                continue
            rows.append(r)
            cols.append(index_remapping[k])
            sps.append(sp)
            aps.append(ap)

    return {
        'jt_key_paths': _downcast_uint(key_path_table),
        'jt_depths': _downcast_uint(depths),
        'jt_starts': _downcast_uint(starts),
        'jt_ends': _downcast_uint(ends),
        'jt_ptr_rows': _downcast_uint(np.array(rows, dtype=np.int64)),
        'jt_ptr_cols': _downcast_uint(np.array(cols, dtype=np.int64)),
        'jt_ptr_sp': _downcast_uint(np.array(sps, dtype=np.int64)),
        'jt_ptr_ap': _downcast_uint(np.array(aps, dtype=np.int64)),
    }


def _decode_jump_table(zdata, key_map, aliases, path_sep='/'):
    """
    Reconstruct the in-memory jump_table dict from the arrays written by
    _encode_jump_table. Dict keys are the full human path strings (e.g.
    "ep_001/obs"), rebuilt from each row's key_path ids -- no collisions
    between sibling records that happen to share a terminal field name.

    :param key_map: {id: name} as reconstructed by read_flat_tree
    :param aliases: alias-rename dict as reconstructed by read_flat_tree
    """
    key_path_table = zdata['jt_key_paths']
    depths = zdata['jt_depths']
    starts = zdata['jt_starts']
    ends = zdata['jt_ends']

    rows = zdata['jt_ptr_rows']
    cols = zdata['jt_ptr_cols']
    sps = zdata['jt_ptr_sp']
    aps = zdata['jt_ptr_ap']

    per_record_pointers = collections.defaultdict(dict)
    for r, j, sp, ap in zip(rows, cols, sps, aps):
        per_record_pointers[int(r)][int(j)] = (int(sp), int(ap))

    jump_table = {}
    for r in range(key_path_table.shape[0]):
        d = int(depths[r])
        path = tuple(
            aliases.get(key_map[int(key_path_table[r, i])], key_map[int(key_path_table[r, i])])
            for i in range(d)
        )
        jump_table[path_sep.join(path)] = {
            'start': int(starts[r]),
            'end': int(ends[r]),
            'block_pointers': per_record_pointers.get(r, {}),
        }
    return jump_table


# --------------------------------------------------------------------------
# NPZ persistence
# --------------------------------------------------------------------------

def write_flat_tree(file, tree, flatten=None, allow_pickle=False, writer=None,
                    jump_table=True, max_depth=0, **writer_options):
    """
    Flatten a tree when needed and write metadata, shape streams, value
    arrays, and (optionally) a jump table to an NPZ-style writer.

    :param jump_table: True to auto-build a jump table via build_jump_table,
                       False to skip it, or a pre-built jump_table dict to
                       use as-is.
    :param max_depth: forwarded to build_jump_table when jump_table=True.
    """
    if writer is None:
        compress = writer_options.pop('compress', False)
        writer = np.savez_compressed if compress else np.savez
    if flatten is None:
        flatten = (
                'key_map' not in tree
                or 'aliases' not in tree
                or 'visited_keys' not in tree
        )
    if flatten:
        tree = flatten_tree(tree, allow_pickle=allow_pickle)

    key_names = list(tree['key_map'].values())
    aliases = np.array(list(tree['aliases'].items()))
    index_remapping = {k: i for i, k in enumerate(tree['key_map'].keys())}
    visited_keys = [index_remapping[i] if i >= 0 else i for i in tree['visited_keys']]

    arrays = {}
    shapes = []
    array_keys = []
    for k in tree['key_map'].keys():
        if k in tree:
            shape_data, array_data = tree[k]
            shapes.append(len(shape_data))
            shapes.extend(shape_data)
            i = index_remapping[k]
            arrays[f'arr_{i}'] = array_data
            array_keys.append(i)

    jt_arrays = {}
    if jump_table:
        jt = jump_table if isinstance(jump_table, dict) else build_jump_table(tree, max_depth=max_depth)
        jt_arrays = _encode_jump_table(jt, index_remapping)

    return writer(
        file,
        shapes=shapes,
        key_names=key_names,
        aliases=aliases,
        array_keys=array_keys,
        visited_keys=visited_keys,
        **arrays,
        **jt_arrays,
        **writer_options
    )


def read_flat_tree(file, unflatten=True, reader=None, allow_pickle=False,
                   max_leaf_elements=None,
                   prefix_filter=None,
                   record=None,
                   require_aliases=True,
                   **reader_options):
    """
    Read the NPZ-style flat-tree representation, rebuild its metadata
    structure, and optionally unflatten it fully or jump straight to a
    single record/sub-record.

    :param record: if given, only unflatten this path (requires a jump
                   table to have been written). Overrides `unflatten`.
    :return: nested dict (if unflatten or record given), else (data, jump_table)
    """
    if reader is None:
        reader = np.load

    zdata = reader(file, allow_pickle=allow_pickle, **reader_options)
    key_names = zdata['key_names']
    visited_keys = zdata['visited_keys']
    shapes = zdata['shapes']
    array_keys = zdata['array_keys']
    if require_aliases:
        aliases = dict(zdata['aliases'].tolist())
    else:
        try:
            aliases = dict(zdata['aliases'].tolist())
        except KeyError:
            aliases = {}
    data = {
        'visited_keys': visited_keys,
        'key_map': {i: k for i, k in enumerate(key_names)},
        'aliases': aliases,
    }

    shape_pointer = 0
    for k in array_keys:
        ls = shapes[shape_pointer]
        new_pointer = shape_pointer + 1 + ls
        shape = shapes[shape_pointer + 1:new_pointer]
        shape_pointer = new_pointer
        data[k] = (shape, zdata[f'arr_{k}'])

    jump_table = None
    if 'jt_key_paths' in zdata.files:
        jump_table = _decode_jump_table(zdata, data['key_map'], aliases)

    if record is not None:
        if jump_table is None:
            raise ValueError("file has no jump table; can't look up a record")
        return unflatten_tree(data,
                              max_leaf_elements=max_leaf_elements,
                              prefix_filter=prefix_filter,
                              jump_table=jump_table,
                              record=record)

    if unflatten:
        return unflatten_tree(data,
                              max_leaf_elements=max_leaf_elements,
                              prefix_filter=prefix_filter)

    return data, jump_table




# --------------------------------------------------------------------------
# Zarr persistence (lazy, chunked backend)
# --------------------------------------------------------------------------
#
# Unlike np.savez, a zarr Group stores each array as its own independently
# addressable, chunked dataset. That maps naturally onto what the jump
# table already does conceptually: block_pointers identify a (start, end)
# byte range within a concatenated per-key array. With NPZ, "loading" an
# array means decompressing the *whole* thing into memory even if you only
# want one record's slice out of it -- the laziness this module provides
# is purely in the *unflattening logic*, not in disk I/O. With zarr, a
# slice like `arr_i[array_pointer:array_pointer+block_size]` only reads
# the chunk(s) covering that range, so laziness extends all the way to
# storage. This matters most for exactly the workload the sparse pointer
# encoding targets: huge datasets where you only ever want a handful of
# records at a time, possibly from a remote store (S3, GCS, ...).
#
# Metadata (key_names, aliases, array_keys, shapes, and the jump-table
# arrays) stays small regardless of dataset size, so it's read eagerly
# into memory as plain numpy/dict objects, same as the NPZ path. Only the
# genuinely large arrays -- visited_keys and each per-key arr_i -- are
# kept as zarr.Array references and left lazy; unflatten_tree's slicing
# (`array_data[a:b]`) works on those unchanged, since zarr.Array supports
# the same slicing protocol as ndarray.

def write_flat_tree_zarr(store, tree, flatten=None, allow_pickle=False,
                         jump_table=True, max_depth=0,
                         chunks='auto', compressors=None, overwrite=True):
    """
    Flatten a tree when needed and write it to a zarr group.
    """
    import zarr

    root = zarr.open_group(store, mode='w' if overwrite else 'a')

    if flatten is None:
        flatten = (
                'key_map' not in tree
                or 'aliases' not in tree
                or 'visited_keys' not in tree
        )
    if flatten:
        tree = flatten_tree(tree, allow_pickle=allow_pickle)

    key_names = list(tree['key_map'].values())
    index_remapping = {k: i for i, k in enumerate(tree['key_map'].keys())}
    visited_keys = np.array(
        [index_remapping[i] if i >= 0 else i for i in tree['visited_keys']],
        dtype=np.int64,
    )

    # Small metadata -> group attrs (plain JSON, no pickling concerns:
    # aliases' int values round-trip through JSON natively, unlike the
    # NPZ path's np.array(list(aliases.items())), which silently upcasts
    # everything to strings if the tuples are mixed str/int).
    root.attrs['key_names'] = key_names
    root.attrs['aliases'] = dict(tree['aliases'])

    shapes = []
    array_keys = []
    for k in tree['key_map'].keys():
        if k in tree:
            shape_data, array_data = tree[k]
            shapes.append(len(shape_data))
            shapes.extend(shape_data)
            i = index_remapping[k]
            arr = root.create_array(f'arr_{i}', shape=array_data.shape,
                                    dtype=array_data.dtype, chunks=chunks,
                                    compressors=compressors)
            arr[:] = array_data
            array_keys.append(i)
    root.attrs['array_keys'] = array_keys
    root.attrs['shapes'] = shapes

    vk = root.create_array('visited_keys', shape=visited_keys.shape,
                           dtype=visited_keys.dtype, chunks=chunks,
                           compressors=compressors)
    vk[:] = visited_keys

    if jump_table:
        jt = jump_table if isinstance(jump_table, dict) else build_jump_table(tree, max_depth=max_depth)
        jt_arrays = _encode_jump_table(jt, index_remapping)
        jt_group = root.create_group('jump_table')
        for name, arr in jt_arrays.items():
            # jump-table arrays are already small and pre-downcast; no
            # need for chunking/compression overhead on them.
            ds = jt_group.create_array(name, shape=arr.shape, dtype=arr.dtype)
            ds[:] = arr

    return root


def read_flat_tree_zarr(store, unflatten=True, max_leaf_elements=None,
                        prefix_filter=None, record=None, lazy=True):
    """
    Read a zarr-backed flat tree, rebuild its metadata, and either
    unflatten it fully, jump to a single record/sub-record, or return
    (data, jump_table) for repeated manual lookups.

    :param lazy: if True (default), visited_keys and each per-key value
                array stay as zarr.Array references and are only read
                (chunk-by-chunk) as unflatten_tree actually needs them --
                this is what makes single-record access on a huge on-disk
                or remote archive cheap. If False, everything is
                materialized into plain numpy arrays up front, matching
                the NPZ path's behavior exactly (e.g. useful if you know
                you'll immediately call .unpack() and want one bulk read
                instead of many small ones).
    :param record: if given, only unflatten this path (requires a jump
                   table to have been written). Overrides `unflatten`.
    """
    import zarr

    root = zarr.open_group(store, mode='r')

    key_names = root.attrs['key_names']
    aliases = {a: int(k) for a, k in root.attrs['aliases'].items()}
    array_keys = root.attrs['array_keys']
    shapes = np.array(root.attrs['shapes'], dtype=np.int64)

    visited_keys = root['visited_keys']
    if not lazy:
        visited_keys = visited_keys[:]

    data = {
        'visited_keys': visited_keys,
        'key_map': {i: k for i, k in enumerate(key_names)},
        'aliases': aliases,
    }

    shape_pointer = 0
    for k in array_keys:
        ls = shapes[shape_pointer]
        new_pointer = shape_pointer + 1 + ls
        shape = shapes[shape_pointer + 1:new_pointer]
        shape_pointer = new_pointer
        arr = root[f'arr_{k}']
        data[k] = (shape, arr[:] if not lazy else arr)

    jump_table = None
    if 'jump_table' in root:
        jt_group = root['jump_table']
        # Jump-table arrays are always small -- materialize regardless of `lazy`.
        jt_zdata = {name: jt_group[name][:] for name in jt_group.array_keys()}
        jump_table = _decode_jump_table(jt_zdata, data['key_map'], aliases)

    if record is not None:
        if jump_table is None:
            raise ValueError("store has no jump table; can't look up a record")
        return unflatten_tree(data,
                              max_leaf_elements=max_leaf_elements,
                              prefix_filter=prefix_filter,
                              jump_table=jump_table,
                              record=record)

    if unflatten:
        return unflatten_tree(data,
                              max_leaf_elements=max_leaf_elements,
                              prefix_filter=prefix_filter)

    return data, jump_table


# --------------------------------------------------------------------------
# Convenience wrapper
# --------------------------------------------------------------------------

class NumpyTreeArchive(ArchiveMapping):
    """
    Wraps a flattened tree (as produced by flatten_tree) plus an optional
    jump table, supporting both full eager unflattening and lazy,
    path-based sub-record access ("ep_001", "ep_001/obs", ...) without
    walking the whole visited_keys sequence.

    Usage:
        archive = NumpyTreeArchive.from_tree(data)
        archive.save("dataset.npz")

        archive = NumpyTreeArchive.load("dataset.npz")
        archive["ep_001/obs"]        # lazy sub-record access
        archive.unpack()             # full eager unflatten
        list(archive.keys())         # all indexed paths
        for path, value in archive.items(): ...
        len(archive)                 # number of indexed paths
        "ep_001" in archive
    """

    def to_readout(self, **opts):
        """
        **LLM Docstring**

        Build a `Readout` of the archive contents (`ArchiveReadout`).

        :param opts: `ReadoutInterface.to_readout` options (``include``, ``exclude``, ``units``, ...)
        :return: the readout
        :rtype: McUtils.Readouts.Readout
        """
        from .Readouts import ArchiveReadout
        return ArchiveReadout(self).to_readout(**opts)

    def __init__(self, serial_tree, jump_table=None, path_sep='/'):
        self._serial_tree = serial_tree
        self._jump_table = jump_table or {}
        self._path_sep = path_sep

    def _unpack_record(self, path, max_leaf_elements=None, prefix_filter=None):
        """
        unflatten_tree, when resuming at a jump-table span, still nests the
        result one level under that node's own key (e.g. jumping to
        "ep_001/obs" yields {"obs": array}, not the array itself) because
        that's how the traversal naturally encodes a node's span. Unwrap by
        the path's last segment so callers get the value directly.
        """
        result = unflatten_tree(dict(self._serial_tree),
                                max_leaf_elements=max_leaf_elements,
                                prefix_filter=prefix_filter,
                                jump_table=self._jump_table, record=path)
        last_key = path.rsplit(self._path_sep, 1)[-1]
        return result[last_key]

    # -- construction --------------------------------------------------

    @classmethod
    def from_tree(cls, tree, allow_pickle=False, build_jt=True, max_depth=0, path_sep='/'):
        """Build an archive directly from a nested Python dict."""
        flat = flatten_tree(tree, allow_pickle=allow_pickle)
        jt = build_jump_table(flat, max_depth=max_depth, path_sep=path_sep) if build_jt else None
        return cls(flat, jump_table=jt, path_sep=path_sep)

    @classmethod
    def load(cls, file, reader=None, allow_pickle=False, path_sep='/',
             backend='npz', lazy=True, **reader_options):
        """
        Load an archive.

        :param backend: 'npz' (default), uncompressed 'nptar'/'tar', or 'zarr'. 'zarr' additionally
                        accepts `lazy` (default True) to control whether
                        the big arrays (visited_keys, per-key values) stay
                        as lazy zarr.Array references or get fully
                        materialized up front.
        """
        if backend in ('tar', 'nptar'):
            from ..Numputils.Serialization import load_nptar
            data, jt = read_flat_tree(file, unflatten=False, reader=reader or load_nptar,
                                      allow_pickle=allow_pickle, **reader_options)
        elif backend == 'npz':
            data, jt = read_flat_tree(file, unflatten=False, reader=reader,
                                      allow_pickle=allow_pickle, **reader_options)
        elif backend == 'zarr':
            data, jt = read_flat_tree_zarr(file, unflatten=False, lazy=lazy, **reader_options)
        else:
            raise ValueError(f"unknown backend {backend!r}")
        return cls(data, jump_table=jt, path_sep=path_sep)

    # -- persistence -----------------------------------------------------

    def save(self, file, writer=None, max_depth=None, backend='npz', save_jump_table=True, **writer_options):
        """
        Write this archive.

        :param backend: 'npz' (default), uncompressed 'nptar'/'tar', or 'zarr'. zarr-specific options
                        (`chunks`, `compressors`, `overwrite`) go in
                        **writer_options when backend='zarr'.
        """
        if backend in ('tar', 'nptar'):
            from ..Numputils.Serialization import save_nptar
            return write_flat_tree(file, self._serial_tree, flatten=False,
                                   jump_table=False if not save_jump_table else (self._jump_table or True),
                                   max_depth=max_depth, writer=writer or save_nptar,
                                   **writer_options)
        elif backend == 'npz':
            return write_flat_tree(file, self._serial_tree, flatten=False,
                                   jump_table=False if not save_jump_table else (self._jump_table or True),
                                   max_depth=max_depth, writer=writer,
                                   **writer_options)
        elif backend == 'zarr':
            return write_flat_tree_zarr(file, self._serial_tree, flatten=False,
                                        jump_table=False if not save_jump_table else (self._jump_table or True),
                                        max_depth=max_depth, **writer_options)
        else:
            raise ValueError(f"unknown backend {backend!r}")

    # -- unpacking ---------------------------------------------------------

    def unpack(self, max_leaf_elements=None, prefix_filter=None):
        """Fully unflatten the archive into a nested dict."""
        return unflatten_tree(dict(self._serial_tree),
                              max_leaf_elements=max_leaf_elements,
                              prefix_filter=prefix_filter)

    def get(self, path, default=None):
        """Lazily unpack the sub-record at `path`, or return `default`."""
        if path not in self._jump_table:
            return default
        return self._unpack_record(path)

    # -- dict-like interface ------------------------------------------------

    def __getitem__(self, path):
        if path not in self._jump_table:
            raise KeyError(f"no jump-table entry for {path!r}")
        return self._unpack_record(path)

    def __contains__(self, path):
        return path in self._jump_table

    def __len__(self):
        return len(self._jump_table)

    def __iter__(self):
        return iter(self._jump_table)

    def keys(self):
        """All indexed paths (records and, if built with max_depth=None, sub-records)."""
        return self._jump_table.keys()

    def values(self):
        for path in self._jump_table:
            yield self[path]

    def items(self):
        for path in self._jump_table:
            yield path, self[path]

    def __repr__(self):
        return f"{type(self).__name__}(<{len(self)}>)"
