from __future__ import annotations

import abc
from dataclasses import dataclass, field
import collections
import uuid
import numpy as np
import os
import json

from .. import Devutils as dev
from ..Jupyter import JHTML, X3DHTML
from ..Jupyter.JHTML.JavaScript import JSState
from .. import Numputils as nput

__all__ = [
    "X3D",
    "X3DScript",
    "X3DComponent",
    "X3DPrimitive",
    "X3DGeometryObject",
    "X3DGeometryGroup",
    "X3DGroup",
    "X3DScene",
    "X3DBackground",
    "X3DMaterial",
    "X3DEnvironment",
    "X3DLight",
    "X3DDirectionalLight",
    "X3DPointLight",
    "X3DSpotLight",
    "X3DLine",
    "X3DSphere",
    "X3DCone",
    "X3DBox",
    "X3DCylinder",
    "X3DCappedCylinder",
    "X3DArrow",
    "X3DTorus",
    "X3DRectangle2D",
    "X3DDisk2D",
    "X3DCircle2D",
    "X3DPolyline2D",
    "X3DTriangleSet",
    "X3DIndexedTriangleSet",
    "X3DScalarFieldIsosurface",
    "X3DIndexedLineSet",
    "X3DSwitch",
    "X3DListAnimator",
    "X3DInterpolatingAnimator",
    "X3DPrimitiveRecord",
    "X3DPrimitiveDecoder",
    "x3d_to_primitives"
]

#TODO: cache these resources or put them on a path that is accessible by Jupyter
#      might be pretty simple depending on what resource paths Jupyter naturally exposes

class X3DObject(metaclass=abc.ABCMeta):
    id: str
    @abc.abstractmethod
    def to_x3d(self) -> X3DHTML.X3DElement:
        """
        **LLM Docstring**

        Abstract: render this object to its X3D DOM element.

        :return: the X3D element
        """
        ...

    def to_primitives(self, *, records=False, strict=True):
        """Reconstruct supported plotting primitives; unsupported nodes are explicit."""
        return x3d_to_primitives(self, records=records, strict=strict)

    def get_interpolated_attributes(self):
        """
        **LLM Docstring**

        Return the object's attributes used when building animation frames (its X3D element's attrs).

        :return: the attribute dict
        :rtype: dict
        """
        return self.to_x3d().attrs
    def get_children(self):
        """
        **LLM Docstring**

        Return the object's child objects (none by default).

        :return: the children
        :rtype: list
        """
        return []

    @classmethod
    def get_new_id(cls):
        """
        **LLM Docstring**

        Generate a fresh unique id for a new object.

        :return: the id
        :rtype: str
        """
        return str(uuid.uuid4())[:6]

    def resolve_prop_attr(self, prop_name):
        """
        **LLM Docstring**

        Map a property name to the X3D attribute name it animates (identity by default).

        :param prop_name: the property name
        :return: the attribute name
        """
        return prop_name
    def prep_animation_values(self, prop_name, values):
        """
        **LLM Docstring**

        Normalize a property's per-frame animation values (e.g. defaulting `transparency` gaps to 0).

        :param prop_name: the property name
        :param values: the per-frame values
        :return: the normalized values
        """
        if prop_name == 'transparency':
            values = [v if v is not None else 0 for v in values]
        return values
    def get_prop_node_id(self, prop_name):
        """
        **LLM Docstring**

        Return the id of the DOM node that carries a given animated property (this object by default).

        :param prop_name: the property name
        :return: the node id
        :rtype: str
        """
        return self.id

class X3DScript:
    """Trusted JavaScript body for a browser-side :class:`X3DComponent`.

    The body receives ``component`` and can return a controller object, exposed
    as ``component.root.controller``. Scripts execute in the exported page and
    need no live Python kernel. Application-specific scripts belong to callers.
    """

    def __init__(self, source):
        if not isinstance(source, str):
            raise TypeError("X3DScript source must be a JavaScript string")
        self.source = source


class X3DComponent:
    """HTML controls, JSON data and a script bound to one X3DOM scene.

    Scripts receive ``root``, ``scene``, ``data``, and a ``nodes`` alias mapping.
    ``query(selector)`` searches the controls. ``setField(node_or_alias, name,
    value)`` writes X3D fields, flattening numeric arrays. ``on`` attaches an
    event listener and returns its remover; ``onDispose`` registers cleanup.
    Listeners and cleanup callbacks are disposed when the component or scene is
    removed. Initialization waits for the scene's own runtime to be ready.

    Pass components to ``X3D(..., components=[...])``. They are included in
    ``to_widget()`` and HTML exports; ``to_x3d()`` remains bare scene markup.
    This lifecycle currently supports X3DOM, not X_ITE. Source is trusted code.
    """

    def __init__(self, *elements, script, data=None, nodes=None, id=None,
                 placement='before', timeout=10000, **attrs):
        if len(elements) == 1 and isinstance(elements[0], (tuple, list)):
            elements = tuple(elements[0])
        if isinstance(script, str):
            script = X3DScript(script)
        if not isinstance(script, X3DScript):
            raise TypeError("script must be an X3DScript or JavaScript string")
        if placement not in {'before', 'after'}:
            raise ValueError("component placement must be 'before' or 'after'")
        try:
            timeout_value = float(timeout)
        except (TypeError, ValueError):
            raise ValueError("component timeout must be positive milliseconds") from None
        if isinstance(timeout, (bool, str)) or not np.isfinite(timeout_value) or timeout_value <= 0:
            raise ValueError("component timeout must be positive milliseconds")
        if id is None:
            id = 'x3d-component-' + uuid.uuid4().hex
        self._check_id(id)
        self.elements, self.script = tuple(elements), script
        self.data, self.nodes = data, {} if nodes is None else dict(nodes)
        self.id, self.placement, self.timeout = id, placement, timeout_value
        self.attrs = attrs

    @staticmethod
    def _check_id(value):
        if not isinstance(value, str) or not value or any(c.isspace() for c in value):
            raise ValueError("X3D node ids must be nonempty strings without whitespace")
        return value

    @classmethod
    def _node_id(cls, value):
        if not isinstance(value, str):
            if hasattr(value, 'id'):
                value = value.id
            elif hasattr(value, 'attrs'):
                value = value.attrs.get('id')
        return cls._check_id(value)

    def _configuration(self, scene_id):
        nodes = {}
        for alias, node in self.nodes.items():
            if not isinstance(alias, str) or not alias:
                raise ValueError("component node aliases must be nonempty strings")
            nodes[alias] = self._node_id(node)
        return json.dumps(dict(sceneId=self._check_id(scene_id), data=self.data,
                               nodes=nodes, timeout=self.timeout),
                          default=lambda x: x.tolist() if hasattr(x, 'tolist') else
                              (_ for _ in ()).throw(TypeError("component data must be JSON serializable")),
                          ensure_ascii=True, allow_nan=False)

    def get_bootstrap_script(self, scene_id):
        """An event-handler body that also works for notebook HTML insertion."""
        return r"""
(function(image) {
  const root = image.parentElement;
  image.remove();
  if (!root || root.__mcutilsX3DMounted) return;
  root.__mcutilsX3DMounted = true;
  const config = %s;
  let scene = null, wrapper = null, timer = null, disposed = false;
  const removers = [], callbacks = [], started = Date.now();
  root.setAttribute('data-x3d-state', 'loading');
  function dispose() {
    if (disposed) return;
    disposed = true;
    if (timer !== null) clearTimeout(timer);
    observer.disconnect();
    for (const remove of removers.splice(0)) remove();
    for (const callback of callbacks.splice(0).reverse()) {
      try { callback(); } catch (error) { console.error(error); }
    }
    root.controller = null;
    root.setAttribute('data-x3d-state', 'disposed');
  }
  function fail(error) {
    dispose();
    root.error = error;
    root.setAttribute('data-x3d-state', 'error');
    root.dispatchEvent(new CustomEvent('mcutils-x3d-error', {detail: error}));
    console.error('X3D component initialization failed:', error);
  }
  const observer = new MutationObserver(() => {
    if (!root.isConnected || (wrapper && !wrapper.isConnected) || (scene && !scene.isConnected)) dispose();
  });
  observer.observe(document.documentElement, {childList: true, subtree: true});
  function byId(parent, id) {
    if (parent.id === id) return parent;
    for (const node of parent.querySelectorAll('[id]')) {
      if (node.id === id) return node;
    }
    return null;
  }
  function fieldString(value) {
    if (Array.isArray(value) || ArrayBuffer.isView(value)) {
      return Array.from(value, fieldString).join(' ');
    }
    if (typeof value === 'number' && !Number.isFinite(value)) {
      throw new TypeError('X3D fields require finite numbers');
    }
    if (!['string', 'number', 'boolean'].includes(typeof value)) {
      throw new TypeError('X3D fields require strings, numbers, booleans or arrays');
    }
    return String(value);
  }
  function mount() {
    const nodes = Object.create(null);
    for (const [alias, id] of Object.entries(config.nodes)) {
      const node = byId(scene, id);
      if (!node) throw new Error('Missing X3D component node: ' + alias + ' (' + id + ')');
      nodes[alias] = node;
    }
    function resolve(target) {
      if (typeof target === 'string') target = nodes[target] || root.querySelector(target);
      if (!target || typeof target.addEventListener !== 'function') {
        throw new TypeError('Unknown X3D component target');
      }
      return target;
    }
    const component = {
      root, scene, data: config.data, nodes,
      query: selector => root.querySelector(selector),
      setField(target, field, value) {
        if (disposed) throw new Error('X3D component is disposed');
        target = resolve(target);
        if (!scene.contains(target)) throw new Error('X3D field target is outside this scene');
        const serialized = fieldString(value);
        const coordinateField = target.tagName.toLowerCase() === 'coordinateinterpolator' ? field.toLowerCase() : '';
        if (coordinateField === 'key') {
          // Keep key count current for a following keyValue write in the same
          // event handler, before the DOM mutation observer has run.
          const fields = scene.ownerDocument.defaultView.x3dom.fields;
          target.setAttribute(field, serialized);
          target.setFieldValue('key', fields.MFFloat.parse(serialized));
        } else if (coordinateField === 'keyvalue') {
          // X3DOM 1.8.3 stores coordinate frames as nested arrays. Its attribute
          // parser cannot replace those arrays, so use the public field API.
          const fields = scene.ownerDocument.defaultView.x3dom.fields;
          const keyCount = target.getFieldValue('key').length;
          const numbers = serialized.trim().split(/[\s,]+/).map(Number);
          if (numbers.length %% 3 !== 0 || !numbers.every(Number.isFinite)) {
            throw new Error('CoordinateInterpolator keyValue requires complete finite xyz coordinates');
          }
          const coordinates = fields.MFVec3f.parse(serialized);
          if (!keyCount || !coordinates.length || coordinates.length %% keyCount !== 0) {
            throw new Error('CoordinateInterpolator keyValue requires complete coordinate frames for each key');
          }
          const pointCount = coordinates.length / keyCount;
          const frames = Array.from({length: keyCount}, (_, index) =>
            coordinates.slice(index * pointCount, (index + 1) * pointCount));
          target.setAttribute(field, serialized);
          target.setFieldValue('keyValue', frames);
        } else {
          target.setAttribute(field, serialized);
        }
      },
      on(target, event, listener, options) {
        if (disposed) throw new Error('X3D component is disposed');
        target = resolve(target);
        target.addEventListener(event, listener, options);
        let active = true;
        const remove = () => {
          if (active) target.removeEventListener(event, listener, options);
          active = false;
        };
        removers.push(remove);
        return remove;
      },
      onDispose(callback) {
        if (typeof callback !== 'function') throw new TypeError('Expected a cleanup function');
        if (disposed) callback(); else callbacks.push(callback);
      },
      dispose,
      get disposed() { return disposed; }
    };
    const controller = (function(component) {
%s
    })(component);
    if (disposed) return;
    root.controller = controller === undefined ? component : controller;
    root.setAttribute('data-x3d-state', 'ready');
    root.dispatchEvent(new CustomEvent('mcutils-x3d-ready', {detail: root.controller}));
  }
  function wait() {
    if (disposed) return;
    if (!root.isConnected) { dispose(); return; }
    if (!wrapper && root.parentElement) wrapper = byId(root.parentElement, config.sceneId);
    if (wrapper) scene = wrapper.querySelector('x3d');
    if (scene && scene.runtime && scene.runtime.isReady === true) {
      try { mount(); } catch (error) { fail(error); }
    } else if (Date.now() - started >= config.timeout) {
      fail(new Error('Timed out waiting for X3DOM scene ' + config.sceneId));
    } else {
      timer = setTimeout(wait, 25);
    }
  }
  wait();
})(this);
""" % (self._configuration(scene_id), self.script.source)

    def to_widget(self, scene_id):
        attrs = dict(self.attrs)
        attrs.setdefault('cls', 'mcutils-x3d-component')
        return JHTML.Div(
            *self.elements,
            JHTML.Image(src='data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7',
                        onload=self.get_bootstrap_script(scene_id),
                        style='display:none;', alt=''),
            id=self.id, can_be_dynamic=False, **attrs
        )


class X3D(X3DObject):
    defaults = dict(
        width=500,
        height=500
    )
    xite_options = dict(
        contentScale="auto",
        antialiased = "true",
        multisampling = "8",
        primitiveQuality = "HIGH",
        update = "auto",
    )
    def to_readout(self, caption=None, **opts):
        """
        **LLM Docstring**

        Build a `Readout` of this scene (`ViewReadout`).

        :param opts: `ReadoutInterface.to_readout` options (``include``, ``exclude``, ``units``, ...)
        :return: the readout
        :rtype: McUtils.Readouts.Readout
        """
        from .Readouts import ViewReadout
        return ViewReadout(self, caption=caption).to_readout(**opts)

    @classmethod
    def get_new_id(cls):
        """
        **LLM Docstring**

        Generate a fresh `x3d-`-prefixed id.

        :return: the id
        :rtype: str
        """
        return "x3d-" + str(uuid.uuid4())[:6]
    def __init__(self, *children, id=None, dynamic_loading=True,
                 use_xite=False,
                 xite_options=None,
                 x3dom_path=None,
                 x3dom_css_path=None,
                 include_mathjax=False,
                 recording_options=None,
                 include_export_button=False,
                 include_record_button=False,
                 include_view_settings_button=False,
                 preload_scripts=None,
                 onload_scripts=None,
                 components=None,
                 playback=None,
                 bind=None,
                 state=None,
                 visibility_loading=False,
                 **opts):
        """
        **LLM Docstring**

        Set up the top-level X3D scene container: its children, size, resource paths, and
        the optional export/record/view-settings UI and MathJax/loader scripting.

        :param children: the scene's child objects
        :param id: the DOM id (auto-generated if omitted)
        :param dynamic_loading: load the X3DOM runtime dynamically
        :type dynamic_loading: bool
        :param visibility_loading: load only while visible in the viewport and unload
            on exit; X3DOM only. Reloading resets camera, controls and animation state.
        :type visibility_loading: bool
        :param x3dom_path: an override path/URL for the X3DOM JS
        :param x3dom_css_path: an override path/URL for the X3DOM CSS
        :param include_mathjax: include MathJax for text rendering
        :type include_mathjax: bool
        :param recording_options: options for the screen recorder
        :type recording_options: dict | None
        :param include_export_button: include the image-export button
        :type include_export_button: bool
        :param include_record_button: include the screen-record button
        :type include_record_button: bool
        :param include_view_settings_button: include the view-settings button
        :type include_view_settings_button: bool
        :param preload_scripts: scripts to run before the scene loads
        :param onload_scripts: scripts to run once the scene loads
        :param components: scriptable HTML controls bound to this X3DOM scene
        :type components: X3DComponent | iterable[X3DComponent] | None
        :param playback: enable playback controls, disable them, or configure them;
            None uses the native animators' playback settings
        :type playback: bool | dict | None
        :param opts: extra scene options (e.g. width/height)
        """
        if len(children) == 1 and isinstance(children[0], (tuple, list)):
            children = children[0]
        self.children = children
        self.opts = opts
        if id is None:
            id = self.get_new_id()
        self.id = id
        self.dynamic_loading = dynamic_loading
        self.visibility_loading = visibility_loading
        if recording_options is None:
            recording_options = {}
        self.recording_options = recording_options
        self.include_export_button =include_export_button
        self.include_record_button = include_record_button
        self.include_view_settings_button =include_view_settings_button
        if x3dom_path is not None:
            if dev.str_is(x3dom_path, 'local') and not os.path.isfile('local'):
                # get the relative path
                x3dom_path = 'file://' + os.path.join(
                    os.path.dirname(os.path.dirname(__file__)),
                    'Jupyter', 'resources', 'x3dom-full.js'
                )
            self.X3DOM_JS = x3dom_path
        if x3dom_css_path is not None:
            self.X3DOM_CSS = x3dom_css_path
        if xite_options is None:
            xite_options = self.xite_options
        self.xite_options = xite_options
        self.use_xite = use_xite
        self.include_mathjax = include_mathjax
        self.preload_scripts = preload_scripts
        self.onload_scripts = onload_scripts
        if isinstance(components, X3DComponent):
            components = [components]
        self.components = tuple(() if components is None else components)
        if any(not isinstance(component, X3DComponent) for component in self.components):
            raise TypeError("X3D components must be X3DComponent objects")
        if self.components and use_xite:
            raise NotImplementedError("X3DComponent lifecycle currently requires X3DOM (use_xite=False)")
        if playback is not None and not isinstance(playback, (bool, dict)):
            raise TypeError("playback must be a boolean, a configuration dict, or None")
        if use_xite and (playback is True or isinstance(playback, dict)):
            raise NotImplementedError("X3D playback controls currently require X3DOM")
        self.playback = playback
        self.js_bind, self.js_state = bind, state
        self._widg = None
        self._widget_cache = {}

    X_ITE_JS = "https://cdn.jsdelivr.net/npm/x_ite@11.5.11/dist/x_ite.min.js"
    X3DOM_JS = JSState.runtime_metadata()['dependencies']['x3dom_script']
    X3DOM_CSS = JSState.runtime_metadata()['dependencies']['x3dom_stylesheet']
    MATHJAX_CDN = JSState.runtime_metadata()['dependencies']['x3d_mathjax']

    @staticmethod
    def get_playback_controls():
        """Reusable HTML toolbar for the generic X3D playback controller."""
        role = lambda name: {'data-role': 'playback-' + name}
        return JHTML.Div(
            JHTML.Button('Pause', type='button', **role('toggle')),
            JHTML.Button('Restart', type='button', **role('restart')),
            JHTML.Button('‹', type='button', title='Step backward',
                         **dict(role('previous'), **{'aria-label': 'Step backward'})),
            JHTML.Button('›', type='button', title='Step forward',
                         **dict(role('next'), **{'aria-label': 'Step forward'})),
            JHTML.Input(type='range', min='0', max='1', step='any', value='0',
                        **dict(role('position'), **{'aria-label': 'Animation position'})),
            JHTML.Label('Speed ', JHTML.Input(type='number', min='.01', step='.25', value='1',
                        style='width:4.5em;', **role('speed'))),
            JHTML.Label(JHTML.Input(type='checkbox', checked=True, **role('loop')), ' Loop'),
            cls='mcutils-x3d-playback',
            style='display:flex;align-items:center;gap:.5em;flex-wrap:wrap;position:relative;z-index:1;pointer-events:auto;'
        )

    @staticmethod
    def get_playback_script():
        """A reusable controller factory for any routed X3D fraction animation.

        A browser clock feeds public input fields on existing interpolators and
        sequencers. Native TimeSensors are disabled while controlled, allowing
        seek and speed changes without changing engine-private clock state.
        Each step advances stepSize times the current speed, capped at 10% of
        the animation per step, for both interpolated and discrete animations.
        """
        return r"""
function X3DPlayback(component, options = {}) {
    const scene = component.scene;
    const elements = Array.from(scene.querySelectorAll('*'));
    const named = new Map();
    for (const node of elements) {
        for (const name of [node.id, node.getAttribute('DEF')]) if (name) named.set(name, node);
    }
    const clock = options.clock || component.nodes.clock || elements.find(node => node.tagName.toLowerCase() === 'timesensor');
    if (!clock) throw new Error('X3D playback requires a TimeSensor');
    let targets = options.targets;
    if (!targets) {
        const names = new Set([clock.id, clock.getAttribute('DEF')]);
        targets = elements.filter(node => node.tagName.toLowerCase() === 'route'
            && names.has(node.getAttribute('fromNode')) && node.getAttribute('fromField') === 'fraction_changed')
            .map(route => ({node: named.get(route.getAttribute('toNode')), field: route.getAttribute('toField')}));
    }
    targets = targets.map(target => target && 'node' in target ? target : {node: target, field: 'set_fraction'});
    if (!targets.length || targets.some(target => !target.node || !target.field)) {
        throw new Error('X3D playback requires routed fraction targets');
    }
    const discrete = targets.every(target => /sequencer$/i.test(target.node.tagName));
    const stepSize = Number(options.stepSize ?? .01);
    if (!Number.isFinite(stepSize) || stepSize <= 0 || stepSize > 1) throw new RangeError('Playback step size must lie between 0 and 1');
    const duration = Number(options.duration ?? clock.getAttribute('cycleInterval') ?? 1);
    const speed = Number(options.speed ?? 1);
    const fraction = Number(options.fraction ?? 0);
    if (!Number.isFinite(duration) || duration <= 0) throw new RangeError('Animation duration must be positive');
    if (!Number.isFinite(speed) || speed <= 0) throw new RangeError('Playback speed must be positive');
    if (!Number.isFinite(fraction) || fraction < 0 || fraction > 1) throw new RangeError('Animation fraction must lie between 0 and 1');
    let keys = !discrete ? [] : options.keys || targets.flatMap(target => (target.node.getAttribute('key') || '').trim().split(/[\s,]+/).filter(Boolean).map(Number));
    keys = [...new Set(keys.map(Number).filter(key => Number.isFinite(key) && key >= 0 && key <= 1))].sort((a, b) => a - b);
    if (discrete && !keys.length) {
        const count = Number(clock.getAttribute('data-frame-count'));
        keys = Number.isInteger(count) && count > 1 ? Array.from({length: count}, (_, index) => index / (count - 1)) : [0, 1];
    }
    const clockBoolean = (name, fallback) => {
        const value = clock.getAttribute(name);
        return value === null ? fallback : value.toLowerCase() === 'true';
    };
    const state = {fraction, duration, speed,
        running: options.running ?? clockBoolean('enabled', true),
        loop: options.loop ?? clockBoolean('loop', false)};
    const controls = Object.fromEntries(['toggle', 'restart', 'position', 'speed', 'loop']
        .map(name => [name, component.query('[data-role="playback-' + name + '"]')]));
    const listeners = new Set();
    let disposed = false, animationFrame = null, lastTime = state.running ? performance.now() : null;
    component.setField(clock, 'enabled', false);
    if (typeof clock.setFieldValue === 'function') clock.setFieldValue('enabled', false);

    function getState() {
        if (!discrete) return {...state};
        let frame = 0;
        keys.forEach((key, index) => { if (key <= state.fraction + 1e-12) frame = index; });
        return {...state, frame};
    }
    function check() { if (disposed) throw new Error('X3D playback is disposed'); }
    function notify() {
        for (const name of Object.keys(controls)) {
            controls[name] = component.query('[data-role="playback-' + name + '"]');
        }
        const snapshot = getState();
        if (controls.toggle) controls.toggle.textContent = state.running ? 'Pause' : 'Play';
        if (controls.position) controls.position.value = String(state.fraction);
        if (controls.speed && controls.speed.ownerDocument.activeElement !== controls.speed) controls.speed.value = String(state.speed);
        if (controls.loop) controls.loop.checked = state.loop;
        for (const listener of listeners) listener(snapshot);
        scene.dispatchEvent(new CustomEvent('x3d-playback-change', {detail: {...snapshot, clock: clock.id || clock.getAttribute('DEF')}}));
    }
    function writeFraction(target, value) {
        // Input events must reach the live engine immediately. A markup-only
        // change depends on MutationObserver delivery and can leave the UI and
        // rendered geometry out of step, especially while seeking or pausing.
        if (typeof target.node.setFieldValue === 'function') {
            target.node.setFieldValue(target.field, value);
        } else {
            component.setField(target.node, target.field, value);
        }
    }
    function apply() {
        for (const target of targets) writeFraction(target, state.fraction);
        if (scene.runtime && typeof scene.runtime.triggerRedraw === 'function') scene.runtime.triggerRedraw();
        notify();
    }
    function schedule() {
        if (state.running && !disposed && animationFrame === null) animationFrame = requestAnimationFrame(tick);
    }
    function tick(time) {
        animationFrame = null;
        if (disposed || !state.running) return;
        if (lastTime !== null) {
            state.fraction += Math.max(0, time - lastTime) / 1000 * state.speed / duration;
            if (state.fraction >= 1) {
                if (state.loop) state.fraction %= 1;
                else { state.fraction = 1; state.running = false; }
            }
        }
        lastTime = time;
        apply();
        schedule();
    }
    function setRunning(running) {
        check();
        if (Boolean(running) === state.running) return;
        if (running && !state.loop && state.fraction === 1) { state.fraction = 0; apply(); }
        state.running = Boolean(running);
        lastTime = state.running ? performance.now() : null;
        if (!state.running && animationFrame !== null) { cancelAnimationFrame(animationFrame); animationFrame = null; }
        schedule();
        notify();
    }
    function seek(value) {
        check();
        if (!Number.isFinite(value) || value < 0 || value > 1) throw new RangeError('Animation fraction must lie between 0 and 1');
        state.fraction = value;
        lastTime = state.running ? performance.now() : null;
        apply();
    }
    function setSpeed(value) {
        check();
        if (!Number.isFinite(value) || value <= 0) throw new RangeError('Playback speed must be positive');
        state.speed = value;
        lastTime = state.running ? performance.now() : null;
        notify();
    }
    function setLoop(value) { check(); state.loop = Boolean(value); notify(); }
    function step(count = 1) {
        check();
        if (!Number.isInteger(count)) throw new TypeError('Playback step must be an integer');
        if (!count) return;
        setRunning(false);
        const increment = Math.min(stepSize * state.speed, .1);
        seek(Math.max(0, Math.min(1, state.fraction + count * increment)));
    }
    function dispose() {
        if (disposed) return;
        disposed = true;
        state.running = false;
        if (animationFrame !== null) cancelAnimationFrame(animationFrame);
        animationFrame = null;
        listeners.clear();
        clock.setAttribute('enabled', 'false');
    }
    const controller = {play: () => setRunning(true), pause: () => setRunning(false), setRunning,
        restart: () => seek(0), seek, step, setSpeed, setLoop, getState, dispose,
        onChange(listener) {
            check();
            if (typeof listener !== 'function') throw new TypeError('Expected a playback listener');
            listeners.add(listener);
            return () => listeners.delete(listener);
        }};
    // Delegate to the component root so controls remain connected when their
    // displayed text changes. Use the event target's value while editing.
    component.on(component.root, 'click', event => {
        const button = event.target.closest('[data-role]');
        if (!button || !component.root.contains(button)) return;
        switch (button.getAttribute('data-role')) {
            case 'playback-toggle': setRunning(!state.running); break;
            case 'playback-restart': controller.restart(); break;
            case 'playback-previous': step(-1); break;
            case 'playback-next': step(1); break;
        }
    });
    component.on(component.root, 'input', event => {
        const role = event.target.getAttribute('data-role');
        if (role === 'playback-position') seek(Number(event.target.value));
        if (role === 'playback-speed') {
            const value = Number(event.target.value);
            if (Number.isFinite(value) && value > 0) setSpeed(value);
        }
    });
    component.on(component.root, 'change', event => {
        const role = event.target.getAttribute('data-role');
        if (role === 'playback-loop') setLoop(event.target.checked);
        if (role === 'playback-speed') {
            const value = Number(event.target.value);
            if (Number.isFinite(value) && value > 0) setSpeed(value);
            else event.target.value = String(state.speed);
        }
    });
    component.onDispose(dispose);
    apply();
    schedule();
    return controller;
}
"""

    @staticmethod
    def _walk_scene(element):
        if isinstance(element, (list, tuple)):
            for child in element:
                yield from X3D._walk_scene(child)
        elif hasattr(element, 'tag'):
            yield element
            for child in getattr(element, 'elems', ()):
                yield from X3D._walk_scene(child)

    def _playback_components(self, element):
        if self.use_xite or self.playback is False:
            return []
        controls = []
        for index, node in enumerate(self._walk_scene(element)):
            if str(node.tag).lower() != 'timesensor':
                continue
            attrs = node.attrs
            if self.playback is None and str(attrs.get('data-playback', False)).lower() != 'true':
                continue
            clock_id = attrs.get('id') or attrs.get('DEF') or self.id + '-clock-' + str(index)
            node.attrs = dict(attrs, id=clock_id)
            options = dict(self.playback) if isinstance(self.playback, dict) else {}
            controls.append(X3DComponent(
                self.get_playback_controls(), nodes={'clock': clock_id}, data=options,
                id=clock_id + '-playback', placement='after',
                script=self.get_playback_script() + '\nreturn X3DPlayback(component, {...component.data, clock: component.nodes.clock});'
            ))
        return controls

    def _mesh_components(self, element):
        components = []
        for node in self._walk_scene(element):
            field_data = getattr(node, 'scalar_field_animation_data', None)
            if field_data is not None:
                from ..Zachary import ScalarFieldIsosurface
                components.append(X3DComponent(
                    script=ScalarFieldIsosurface.javascript_source() + '\n' + SCALAR_FIELD_PLAYER,
                    data=field_data, nodes=node.scalar_field_animation_nodes,
                    id=node.attrs['id'] + '-component', placement='after', timeout=20000))
            data = getattr(node, 'mesh_animation_data', None)
            if data is not None:
                components.append(X3DComponent(script=MESH_PLAYER, data=data,
                    nodes=node.mesh_animation_nodes, id=node.attrs['id'] + '-component',
                    placement='after', timeout=20000))
        return components

    def get_mesh_comparisons(self):
        """Automatic mesh comparison summaries attached while building frames."""
        return [node.mesh_animation_data['comparisons']
                for node in self._walk_scene(self.to_x3d())
                if getattr(node, 'mesh_animation_data', None) is not None]

    def has_playback(self):
        """Whether the scene requests a generic playback toolbar."""
        return not self.use_xite and self.playback is not False and any(
            str(node.tag).lower() == 'timesensor' and (
                self.playback is not None or str(node.attrs.get('data-playback', False)).lower() == 'true'
            ) for node in self._walk_scene(self.to_x3d())
        )

    @classmethod
    def get_export_script(self, id):
        """
        **LLM Docstring**

        Build the JavaScript that exports the scene canvas to a PNG and triggers a download.

        :param id: the scene DOM id
        :type id: str
        :return: the export script
        :rtype: str
        """
        return f"""
(function(){{
  let link = document.createElement('a');
  let base_name = '{id}';
  link.download = base_name + '.png';
  link.href = document.getElementById('{id}').getElementsByTagName('canvas')[0].toDataURL()
  link.click();
}})()
       """

    @classmethod
    def get_ready_check_expression(cls, id):
        """
        **LLM Docstring**

        Build the JavaScript predicate `rasterize` polls (via Playwright's
        `wait_for_function`) to find out whether X3DOM has actually
        started rendering the scene with the given wrapper `id`, instead
        of sleeping a fixed amount of time and hoping it was enough.

        Each `<x3d>` element gets its own `Runtime` object -- attached
        directly to that DOM element as `.runtime`, *not* reachable through
        `x3dom.canvases[...]` -- whose `.isReady` flips `true` on the
        first animation-frame tick once the WebGL backend is set up (right
        before that frame actually renders). Reading it back off the
        element like this, rather than installing our own hook such as a
        custom `x3dom.runtime.ready`, is also what makes this robust to
        `to_widget()`/`to_html()` sometimes emitting the x3dom `<script>`
        tag twice on the same page (harmless for X3DOM itself, but it
        re-runs that script's top-level `var x3dom = {...}` and so would
        silently wipe out any hook installed between the two runs).

        :param id: the scene's wrapper element id (`X3D.id`)
        :type id: str
        :return: the ready-check predicate, as the body of a Playwright
            `wait_for_function` expression
        :rtype: str
        """
        return f"""
    () => {{
      let wrap = document.getElementById('{id}');
      if (!wrap) return false;
      let el = wrap.getElementsByTagName('x3d')[0];
      return !!el && !!el.runtime && el.runtime.isReady === true;
    }}
            """

    @classmethod
    def get_view_settings_script(self, id):
        """
        **LLM Docstring**

        Build the JavaScript that reads the current view matrix and writes it into the view-matrix output field.

        :param id: the scene DOM id
        :type id: str
        :return: the script
        :rtype: str
        """
        return f"""
    (function(){{
        let fig = document.getElementById('{id}');
        let x3d = fig.getElementsByTagName("x3d")[0];
        let vmObj = x3d.runtime.viewMatrix();
        let vmA = [
            [vmObj["_00"], vmObj["_01"], vmObj["_02"], vmObj["_03"]],
            [vmObj["_10"], vmObj["_11"], vmObj["_12"], vmObj["_13"]],
            [vmObj["_20"], vmObj["_21"], vmObj["_22"], vmObj["_23"]],
            [vmObj["_30"], vmObj["_31"], vmObj["_32"], vmObj["_33"]]
        ];
        let out = document.getElementById('{id}-view-matrix');
        out.value = JSON.stringify(vmA, 1);
    }})()
           """

    @classmethod
    def parse_view_matrix(cls, vs):
        """
        **LLM Docstring**

        Convert a serialized X3DOM view matrix into `{position, orientation}` viewpoint
        options (inverting the matrix and extracting the rotation angle/axis).

        :param vs: the view matrix (JSON string or array)
        :return: the viewpoint options
        :rtype: dict
        """
        import json
        if isinstance(vs, str):
            vs = json.loads(vs)
        vm = np.linalg.inv(vs)
        ang, ax = nput.extract_rotation_angle_axis(vm[:3, :3])
        v_pos = vm[:3, -1].tolist()
        v_ort = np.array(list(ax) + [ang]).tolist()
        opts = {"position": v_pos, "orientation": v_ort}
        return opts

    @classmethod
    def get_record_screen_script(self, id, polling_rate=30, recording_duration=2, video_format='video/webm'):
        """
        **LLM Docstring**

        Build the JavaScript that records the scene canvas to a video and triggers a download.

        :param id: the scene DOM id
        :type id: str
        :param polling_rate: the capture frame rate
        :type polling_rate: int
        :param recording_duration: the recording length in seconds
        :type recording_duration: float
        :param video_format: the recording MIME type
        :type video_format: str
        :return: the recording script
        :rtype: str
        """
        return f"""
    (function(){{
        let canvas = document.getElementById('{id}').getElementsByTagName('canvas')[0];
        
        let pollingRate = (typeof canvas.pollingRate === 'undefined') ? {polling_rate} : canvas.pollingRate;
        let videoFormat = (typeof canvas.videoFormat === 'undefined') ? "{video_format}" : canvas.videoFormat;
        let videoExtension = canvas.videoExtension;
        if (typeof canvas.videoExtension === 'undefined') {{
            videoExtension = ''
        }}
        let x3DRecordingStream = canvas.captureStream(pollingRate);
        let mediaRecorder = new MediaRecorder(x3DRecordingStream, {{mimeType: videoFormat}});
        
        mediaRecorder.frames = [];
        mediaRecorder.ondataavailable = function(e) {{
          mediaRecorder.frames.push(e.data);
        }};
        
        mediaRecorder.onstop = function(e) {{
          link = document.createElement('a');
          const base_name = '{id}';
          const blob = mediaRecorder.frames[0];
          link.download = base_name + videoExtension;
          console.log(blob);
          const blobURL = window.URL.createObjectURL(blob);
          link.href = blobURL;
          console.log(blobURL);
          mediaRecorder.frames = [];
          link.click();
        }};
        
        let duration = (typeof canvas.recordingDuration === 'undefined') ? {recording_duration} : canvas.recordingDuration;
        setTimeout(() => {{mediaRecorder.stop()}}, duration * 1000);
        mediaRecorder.start()
    }})()
           """
    @classmethod
    def set_animation_duration_script(self, id):
        """
        **LLM Docstring**

        Build the JavaScript that reads the duration input and stores it on the canvas.

        :param id: the scene DOM id
        :type id: str
        :return: the script
        :rtype: str
        """
        return f"""
    (function(){{
        let canvas = document.getElementById('{id}').getElementsByTagName('canvas')[0];
        let input = document.getElementById('{id}-duration-input');
        
        canvas.recordingDuration = input.value;
    }})()
           """

    @classmethod
    def _create_loader_fragment(cls, i, s):
        """
        **LLM Docstring**

        Build a JavaScript fragment that dynamically injects a preload/onload script or
        library (handling variable capture/restore around the load).

        :param i: the fragment index
        :type i: int
        :param s: the loader spec (a `{lib: callback}` dict, a raw string, or an element)
        :return: the loader fragment
        :rtype: str
        """
        if isinstance(s, dict):
            lib, callback = list(s.items())[0]
            if not isinstance(lib, str):
                var, lib = lib
                if isinstance(var, str):
                    return f'''
try {{
    window._vcontext{i} = {var};
    delete {var};
}} catch (e) {{}}
const frag{i} = document.createElement('script');
frag{i}.src='{lib}';
frag{i}.onload=function() {{window._vcontext{i}; {callback}; var {var} = window._vcontext{i};}};
document.head.append(frag{i});
'''
                else:
                    var, target = var
                    return f'''
try {{
    window._vcontext{i} = {var};
    delete {var};
}} catch (e) {{}}
const frag{i} = document.createElement('script');
frag{i}.src='{lib}';
frag{i}.onload=function() {{let {target} = {var}; {callback}; {var} = window._vcontext{i};}};
document.head.append(frag{i});
'''
            else:
                return f'''
const frag{i} = document.createElement('script');
frag{i}.src='{lib}';
frag{i}.onload=function() {{{callback}}};
document.head.append(frag{i});
'''
        elif isinstance(s, str):
            return f'''(function() {{ {s} }})()'''
        else:
            return f'''const frag{i} = document.createRange().createContextualFragment(`{s.tostring()}`); document.head.appendChild(frag{i});'''

    def get_resource_elements(self):
        """Runtime, styles and preload dependencies for a complete HTML page."""
        elems = [JHTML.Script(src=self.X_ITE_JS)] if self.use_xite else [
            JHTML.Link(rel='stylesheet', href=self.X3DOM_CSS),
            JHTML.Script(src=self.X3DOM_JS)
        ]
        if self.include_mathjax:
            elems.append(JHTML.Script(src=self.MATHJAX_CDN))
        if self.preload_scripts is not None:
            elems.extend(JHTML.Script(s) if isinstance(s, str) else s for s in self.preload_scripts)
        return elems

    def _visibility_widget(self, widget, include_resources):
        """Keep the complete widget inert until its reserved viewport is visible."""
        resources = [element.tostring() for element in self.get_resource_elements()] if include_resources else []
        script = r"""
(function(image) {
  const root = image.parentElement;
  image.remove();
  if (!root) return;
  function initialize(root) {
  if (root.__mcutilsX3DVisibility) return;
  root.__mcutilsX3DVisibility = true;
  const template = root.querySelector('template');
  const content = root.querySelector('[data-x3d-content]');
  const resources = JSON.parse(root.getAttribute('data-x3d-resources'));
  const loads = window.__mcutilsX3DVisibilityLoads ||= new Map();
  let intersecting = false, active = false, disposed = false;
  let generation = 0, timer = null, dependencies = null;
  function state(value) { root.setAttribute('data-x3d-visibility', value); }
  function loadResource(markup) {
    const node = document.createRange().createContextualFragment(markup).firstElementChild;
    const url = node.src || node.href;
    if (!url) { document.head.append(node); return Promise.resolve(); }
    const key = node.tagName + ':' + url;
    if (loads.has(key)) return loads.get(key);
    const existing = Array.from(document.querySelectorAll('script[src],link[href]'))
      .find(other => other.tagName === node.tagName && (other.src || other.href) === url);
    if (existing) return Promise.resolve();
    const promise = new Promise((resolve, reject) => {
      node.onload = resolve;
      node.onerror = () => {
        loads.delete(key); node.remove();
        reject(new Error('Could not load X3D resource: ' + url));
      };
      if (node.tagName === 'SCRIPT') node.async = false;
      document.head.append(node);
    });
    loads.set(key, promise);
    return promise;
  }
  function fail(error, version) {
    if (disposed || version !== generation) return;
    state('error');
    root.dispatchEvent(new CustomEvent('mcutils-x3d-error', {detail: error}));
    console.error('X3D visibility loading failed:', error);
  }
  function mount(version, started) {
    if (disposed || version !== generation || !active || !root.isConnected) return;
    if (!window.x3dom || typeof window.x3dom.reload !== 'function') {
      if (Date.now() - started >= 10000) {
        fail(new Error('Timed out waiting for X3DOM'), version);
      } else {
        timer = setTimeout(() => mount(version, started), 25);
      }
      return;
    }
    try {
      // X3DOM's capability probe creates an unattached WebGL context for every
      // canvas. Cache the capability and release the probe immediately instead
      // of making a gallery depend on the browser's garbage-collection timing.
      const utils = window.x3dom.Utils;
      if (utils && !utils.isWebGL2Enabled.__mcutilsContextSafe) {
        let supported;
        const probe = function() {
          if (supported === undefined) {
            const canvas = document.createElement('canvas');
            const gl = canvas.getContext('webgl2') || canvas.getContext('experimental-webgl2');
            supported = Boolean(gl);
            const lose = gl && gl.getExtension('WEBGL_lose_context');
            if (lose) lose.loseContext();
          }
          return supported;
        };
        probe.__mcutilsContextSafe = true;
        utils.isWebGL2Enabled = probe;
      }
      content.append(template.content.cloneNode(true));
      window.x3dom.reload();
      state('loaded');
    } catch (error) {
      unload();
      fail(error, generation);
    }
  }
  function load() {
    active = true;
    const version = ++generation;
    state('loading');
    if (!dependencies) {
      dependencies = resources.reduce((ready, markup) => ready.then(() => loadResource(markup)), Promise.resolve())
        .catch(error => { dependencies = null; throw error; });
    }
    dependencies.then(() => mount(version, Date.now()), error => fail(error, version));
  }
  function unload() {
    active = false;
    ++generation;
    clearTimeout(timer);
    timer = null;
    root.dispatchEvent(new CustomEvent('mcutils-x3d-unload', {bubbles: true}));
    const height = root.getBoundingClientRect().height;
    if (height > 0) root.style.minHeight = height + 'px';
    for (const scene of content.querySelectorAll('x3d')) {
      const canvas = scene.runtime && scene.runtime.canvas;
      const doc = canvas && canvas.doc;
      const gl = scene.context;
      // X3DOM's DOM-removal path shuts down this scene and its RAF loop.
      // Disconnect its document observers as well, so repeated mounts do
      // not retain old scenes, and explicitly release the WebGL context.
      if (doc) {
        // Keep captured references: shutdown can clear scene.runtime.canvas.
        // X3DOM's DOM-removal helper dereferences that value after shutdown.
        if (doc.mutationObserver) doc.mutationObserver.disconnect();
        if (doc.X3DMutationObserver) doc.X3DMutationObserver.disconnect();
        // Shutdown needs the registered background/environment bindables.
        // Removing the graph first can invalidate their namespace mid-cleanup.
        // A browser may already have reclaimed a context. X3DOM's shader-cache
        // cleanup assumes getAttachedShaders returns an array, which is false
        // for a lost context; the GPU resources are already gone in that case.
        if (!gl || !gl.isContextLost()) {
          // X3DOM can cache one program under several shader keys. Its cache
          // release visits every key and assumes each program is still valid.
          // Keep one live reference so that the native release deletes it once.
          const cache = canvas.gl && canvas.gl.cache, programs = new Set();
          if (gl && cache && cache.shaders) for (const key of Object.keys(cache.shaders)) {
            const program = cache.shaders[key].program;
            if (!gl.isProgram(program) || programs.has(program)) delete cache.shaders[key];
            else programs.add(program);
          }
          doc.shutdown(canvas.gl);
        }
        if (doc._scene && typeof doc.removeX3DOMBackendGraph === 'function') {
          doc.removeX3DOMBackendGraph(doc._scene._xmlNode);
        }
        const index = window.x3dom.canvases.indexOf(canvas);
        if (index >= 0) window.x3dom.canvases.splice(index, 1);
        doc._scene = doc._viewarea = null;
        canvas.doc = null;
        scene.runtime = null;
        scene.context = null;
      }
      if (gl) {
        const extension = gl.getExtension('WEBGL_lose_context');
        if (extension) extension.loseContext();
      }
    }
    content.replaceChildren();
    state('unloaded');
  }
  function sync() {
    if (disposed) return;
    if (!root.isConnected) { dispose(); return; }
    const style = getComputedStyle(root);
    const visible = intersecting && !document.hidden && !root.hidden && root.getClientRects().length > 0 &&
      style.visibility !== 'hidden' && style.visibility !== 'collapse';
    if (visible && !active) load();
    else if (!visible && active) unload();
  }
  function dispose() {
    if (disposed) return;
    disposed = true;
    if (intersection) intersection.disconnect();
    observer.disconnect();
    document.removeEventListener('visibilitychange', sync);
    unload();
    root.__mcutilsX3DVisibility = false;
    root.__mcutilsX3DDispose = null;
  }
  const intersection = typeof IntersectionObserver === 'function' ? new IntersectionObserver(entries => {
    intersecting = entries[entries.length - 1].isIntersecting;
    sync();
  }, {rootMargin: '0px', threshold: 0}) : null;
  const observer = new MutationObserver(records => {
    if (records.some(record => record.target.contains(root))) sync();
  });
  observer.observe(document.documentElement, {
    subtree: true, attributes: true,
    attributeFilter: ['style', 'class', 'hidden', 'open']
  });
  document.addEventListener('visibilitychange', sync);
  root.__mcutilsX3DDispose = dispose;
  if (intersection) intersection.observe(root);
  else { intersecting = true; sync(); }
  }
  const tag = 'mcutils-x3d-visibility';
  if (!customElements.get(tag)) {
    customElements.define(tag, class extends HTMLElement {
      static get observedAttributes() { return ['hidden']; }
      attributeChangedCallback() { this.style.display = this.hidden ? 'none' : 'block'; }
      connectedCallback() { this.start(); }
      start() {
        if (!this.isConnected || this.__mcutilsX3DVisibility) return;
        if (!this.querySelector('template') || !this.querySelector('[data-x3d-content]')) {
          this.__mcutilsX3DStart = setTimeout(() => this.start(), 0);
        } else initialize(this);
      }
      disconnectedCallback() {
        clearTimeout(this.__mcutilsX3DStart);
        if (this.__mcutilsX3DDispose) this.__mcutilsX3DDispose();
      }
    });
  }
  root.start();
})(this);
"""
        dimensions = dict(self.defaults, **self.opts)
        width, height = (dimensions[key] for key in ('width', 'height'))
        width = f'{width:.0f}px' if nput.is_numeric(width) else width
        height = f'{height:.0f}px' if nput.is_numeric(height) else height
        return JHTML.HTML.XMLElement(
            'mcutils-x3d-visibility',
            JHTML.Template(widget),
            JHTML.Div(**{'data-x3d-content': ''}),
            JHTML.Image(src='data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7',
                        onload=script, style='display:none;', alt=''),
            cls='mcutils-x3d-visibility', style={'display': 'block', 'width': width, 'min-height': height},
            can_be_dynamic=False,
            **{'data-x3d-visibility': 'unloaded', 'data-x3d-resources': json.dumps(resources)}
        )

    def to_widget(self,
                  dynamic_loading=None,
                  include_export_button=None,
                  include_record_button=None,
                  include_view_settings_button=None,
                  include_resources=True,
                  visibility_loading=None
                  ):
        """
        **LLM Docstring**

        Render the scene to an interactive X3DOM widget (cached), wiring up the loader
        scripts and any export/record/view-settings UI.

        :param dynamic_loading: load the runtime dynamically
        :type dynamic_loading: bool | None
        :param include_export_button: include the export button
        :type include_export_button: bool | None
        :param include_record_button: include the record button
        :type include_record_button: bool | None
        :param include_view_settings_button: include the view-settings button
        :type include_view_settings_button: bool | None
        :param include_resources: emit dependencies (false when a document supplies them)
        :type include_resources: bool
        :param visibility_loading: override visibility-based scene loading for this widget
        :type visibility_loading: bool | None
        :return: the widget
        """
        from ..Jupyter.JHTML import JSState
        if JSState.is_offline():
            dynamic_loading, include_resources = False, False
        if dynamic_loading is None:
            dynamic_loading = self.dynamic_loading
        if visibility_loading is None:
            visibility_loading = self.visibility_loading
        if visibility_loading and self.use_xite:
            raise NotImplementedError('visibility_loading currently requires X3DOM (use_xite=False)')
        if include_export_button is None:
            include_export_button = self.include_export_button
        if include_record_button is None:
            include_record_button = self.include_record_button
        if include_view_settings_button is None:
            include_view_settings_button = self.include_view_settings_button
        cache_key = (bool(dynamic_loading), bool(include_export_button), bool(include_record_button),
                     bool(include_view_settings_button), bool(include_resources), bool(visibility_loading))
        if cache_key in self._widget_cache:
            self._widg = self._widget_cache[cache_key]
            return self._widg
        id = self.id
        x3d_embed = self.to_x3d()
        components = self.components + tuple(self._mesh_components(x3d_embed)) + tuple(self._playback_components(x3d_embed))

        if not dynamic_loading or not include_resources or visibility_loading:
            elems = self.get_resource_elements() if include_resources and not visibility_loading else []
            base_fig = JHTML.Div(
                *elems,
                x3d_embed,
                id=id,
                width=x3d_embed['width'] if not self.use_xite else x3d_embed.style['width'],
                height=x3d_embed['height'] if not self.use_xite else x3d_embed.style['height'],
                can_be_dynamic=False
            )
        else:
            load_scripts = self.get_resource_elements()
            loader_frags = "\n".join([
                f'''
                const frag{i} = document.createRange().createContextualFragment({json.dumps(load_script.tostring())});
                const elem{i} = frag{i}.firstElementChild;
                const url{i} = elem{i} && (elem{i}.getAttribute('src') || elem{i}.getAttribute('href'));
                const present{i} = url{i} && Array.from(document.querySelectorAll('script[src], link[href]')).some(
                    elem => (elem.getAttribute('src') || elem.getAttribute('href')) === url{i});
                if (!present{i}) document.head.appendChild(frag{i});'''
                for i,load_script in enumerate(load_scripts)
            ])
            if not self.use_xite:
                # A notebook can insert a new scene after X3DOM is already live.
                # reload initializes only new X3D elements and preserves existing ones.
                loader_frags += "\nif (window.x3dom && typeof window.x3dom.reload === 'function') window.x3dom.reload();"
            kill_id = "tmp-"+str(uuid.uuid4())[:10]
            base_fig = JHTML.Figure(
                # JHTML.Link(rel='stylesheet', href=self.X3DOM_CSS),
                x3d_embed,
                JHTML.Image(
                    src='data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7',
                    id=kill_id,
                    onload=f"""
                    (function() {{
                        let killElem = document.getElementById('{kill_id}');
                        if (killElem !== null) {{
                            killElem.remove();
                            {loader_frags}
                        }}
                    }})()"""
                    ),
                id=id,
                width=x3d_embed['width'] if not self.use_xite else x3d_embed.style['width'],
                height=x3d_embed['height'] if not self.use_xite else x3d_embed.style['height'],
                can_be_dynamic=False
            )

        elems = [component.to_widget(id) for component in components if component.placement == 'before']
        elems.append(base_fig)
        elems.extend(component.to_widget(id) for component in components if component.placement == 'after')
        if include_export_button:
            elems.append(JHTML.Button("Save Figure", onclick=self.get_export_script(self.id)))
        if include_record_button:
            elems.extend([
                JHTML.Button("Record Animation", onclick=self.get_record_screen_script(self.id, **self.recording_options)),
                JHTML.Input(value=str(self.recording_options.get('recording_duration', 2)),
                            id=self.id+'-duration-input', width="50px", oninput=self.set_animation_duration_script(self.id))
            ])
        if include_view_settings_button:
            elems.append(
                JHTML.Div(
                    [
                        JHTML.Button("Show View Matrix", onclick=self.get_view_settings_script(self.id)),
                        JHTML.Textarea(id=self.id + '-view-matrix')
                    ],
                    display="block"
                )
            )

        if self.onload_scripts is not None and len(self.onload_scripts) > 0:
            loader_frags = "\n".join([
                self._create_loader_fragment(i, load_script)
                for i, load_script in enumerate(self.onload_scripts)
            ])
            kill_id = "tmp-loader-"+str(uuid.uuid4())[:10]
            elems.append(
                JHTML.Image(
                    src='data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7',
                    id=kill_id,
                    onload=f"""
                                (function() {{
                                    let killElem = document.getElementById('{kill_id}');
                                    if (killElem !== null) {{
                                        killElem.remove();
                                        {loader_frags}
                                    }}
                                }})()"""
                )
            )

        if len(elems) > 1:
            self._widg = JHTML.Div(
                *elems
            )
        else:
            self._widg = elems[0]

        bindings = dict(self.js_bind or {})
        visible = bindings.pop('visible', None) if visibility_loading else None
        if bindings:
            self._widg = JSState.bind_element(self._widg, bindings, adapter='x3d')
        if visibility_loading:
            self._widg = self._visibility_widget(self._widg, include_resources)
            if visible is not None:
                self._widg = JSState.bind_element(self._widg, {'visible': visible}, adapter='dom')
        if self.js_state is not None:
            self._widg = self.js_state.to_widget(self._widg)
        self._widget_cache[cache_key] = self._widg
        return self._widg

    def to_html(self, *base_elems, header_elems=None,
                dynamic_loading=False,
                include_export_button=None,
                include_record_button=None,
                visibility_loading=None,
                **header_info):
        """
        **LLM Docstring**

        Wrap the scene widget in a full HTML document (with the X3DOM CSS/JS in the head).

        :param base_elems: extra body elements
        :param header_elems: extra head elements
        :type header_elems: list | None
        :param dynamic_loading: load the runtime dynamically
        :type dynamic_loading: bool
        :param include_export_button: include the export button
        :type include_export_button: bool | None
        :param include_record_button: include the record button
        :type include_record_button: bool | None
        :param visibility_loading: override visibility-based scene loading
        :type visibility_loading: bool | None
        :param header_info: extra head attributes
        :return: the HTML document
        """
        id = self.id
        x3d_embed = self.to_widget(
            dynamic_loading=dynamic_loading,
            include_export_button=include_export_button,
            include_record_button=include_record_button,
            visibility_loading=visibility_loading,
            include_resources=False
        )  # .tostring()

        src = self.get_resource_elements()

        return JHTML.Html(
            JHTML.Head(
                *(header_elems if header_elems is not None else []),
                *src,
                **header_info
            ),
            JHTML.Body(
                *base_elems,
                x3d_embed
            ),
            id=id + '-document'
        )

    def _ipython_display_(self):
        """
        **LLM Docstring**

        Display the scene widget in IPython.
        """
        return self.to_widget()._ipython_display_()
    def get_mime_bundle(self):
        """
        **LLM Docstring**

        Return the scene widget's MIME bundle for rich display.

        :return: the MIME bundle
        :rtype: dict
        """
        return self.to_widget().get_mime_bundle()
    def to_x3d(self):
        """
        **LLM Docstring**

        Render the scene to its `<x3d>` DOM element, formatting the size and rendering each child.
        Loose scene objects are placed inside a Scene so the runtime can initialize them.

        :return: the X3D element
        """
        base_opts = dict(self.defaults, **self.opts)
        for k in ['width', 'height']:
            if k in base_opts:
                v = base_opts[k]
                if nput.is_numeric(v):
                    base_opts[k] = f'{v:.0f}px'
        children = [a.to_x3d() if hasattr(a, 'to_x3d') else a for a in self.children]
        scenes, headers, loose = [], [], []
        for child in children:
            tag = str(getattr(child, 'tag', '')).lower()
            (scenes if tag == 'scene' else headers if tag == 'head' else loose).append(child)
        if not scenes:
            scenes = [X3DScene(*loose).to_x3d()]
        elif loose:
            # Preserve an explicit scene's settings without changing a caller's
            # already rendered element when adding animation drivers or objects.
            scene = scenes[0].copy()
            scene.elems = tuple(scene.elems) + tuple(loose)
            scenes[0] = scene
        elem = X3DHTML.X3D(*headers, *scenes, **base_opts)
        if self.use_xite:
            elem = X3DHTML.X3DCanvas(elem,
                                     width=base_opts['width'],
                                     height=base_opts['height'],
                                     **self.xite_options
                                     )
        return elem
    def display(self):
        """
        **LLM Docstring**

        Display the scene widget.
        """
        return self.to_widget().display()

    def show(self):
        """
        **LLM Docstring**

        Display the scene, enabling dynamic loading when in a Jupyter environment.
        """
        from ..Jupyter.JHTML import JupyterAPIs
        dynamic_loading = JupyterAPIs().in_jupyter_environment()
        self.to_widget(dynamic_loading=dynamic_loading).display()

    def dump(self, file, write_html=True, **opts):
        """
        **LLM Docstring**

        Write the scene to a file, as full HTML or as bare X3D.

        :param file: the destination file
        :param write_html: write full HTML (vs bare X3D)
        :type write_html: bool
        :param opts: extra write options
        :return: the write result
        """
        if write_html:
            html = self.to_html()
        else:
            html = self.to_x3d()
        return html.write(file, **opts)

    def rasterize(self, file, image_format='png', width=None, height=None,
                  device_scale_factor=1,
                  background=None, transparent=None,
                  timeout=15000, executable_path=None, channel=None,
                  browser_args=None, keep_html=False,
                  ready_timeout_action='warn'):
        """
        **LLM Docstring**

        Render this scene to a raster image. This builds the page X3DOM
        needs (the margin reset, the optional background, `to_html`'s own
        CSS/JS embedding) and hands the actual headless-browser work off
        to that page's own `HTML.XMLElement.rasterize` -- the generic
        rasterizer any JHTML element now has -- passing it this scene's
        own X3DOM-specific "is it actually on screen yet" check
        (`get_ready_check_expression`) as its `ready_function`, and the
        rendered `<canvas>` (not the `<x3d>` tag itself, whose own CSS
        layout box is not what you'd expect, or the whole page/viewport)
        as what to screenshot.

        :param file: destination; a path, a writable/bytes-like buffer
            (e.g. `io.BytesIO()`), or `None` to get a new `io.BytesIO` back
        :param image_format: `"png"` or `"jpg"`/`"jpeg"`
        :type image_format: str
        :param width: viewport width; defaults to the scene's own configured width
        :param height: viewport height; defaults to the scene's own configured height
        :param background: an HTML background color to give the page
            before the scene loads (mostly invisible once the scene's own
            canvas covers it; a convenience for callers that already have
            a `facecolor`-style option lying around)
        :param transparent: if truthy, take the screenshot with
            `omit_background=True` so a transparent page background can
            come through as alpha (the WebGL canvas' own pixels are
            unaffected unless the scene itself renders with a transparent
            background)
        :param timeout: milliseconds to wait for the scene-ready signal
            before giving up and capturing whatever is currently rendered
        :type timeout: int
        :param executable_path: forwarded to `resolve_chromium_launch_kwargs`
        :param channel: forwarded to `resolve_chromium_launch_kwargs`
        :param browser_args: extra Chromium command-line flags; defaults to
            `DEFAULT_RASTERIZE_ARGS` (a software-WebGL config that works
            headless without a GPU)
        :param keep_html: if truthy, don't delete the intermediate HTML
            file/directory (useful for debugging what got rendered)
        :type keep_html: bool
        :param ready_timeout_action: `"warn"` (default, via the `warnings`
            module), `"raise"`, or `"ignore"` -- what to do if the
            scene-ready signal doesn't fire within `timeout`
        :type ready_timeout_action: str
        :return: `file` if given (the path or buffer passed in), otherwise
            a new `io.BytesIO` holding the image
        """

        def _px(v):
            if isinstance(v, str):
                v = float(v.rstrip('px').strip())
            return int(round(v))

        if width is None:
            width = self.opts.get('width', self.defaults['width'])
        if height is None:
            height = self.opts.get('height', self.defaults['height'])
        width = _px(width)
        height = _px(height)

        header_elems = [JHTML.Style("html, body { margin:0; padding:0; }")]
        if background is not None:
            header_elems.append(JHTML.Style(f"html, body {{ background:{background}; }}"))

        html = self.to_html(header_elems=header_elems, dynamic_loading=False)

        return html.rasterize(
            file,
            width=width, height=height, device_scale_factor=device_scale_factor,
            ready_function=self.get_ready_check_expression(self.id),
            screenshot_selector=f"#{self.id} canvas",
            image_format=image_format, transparent=transparent, timeout=timeout,
            executable_path=executable_path, channel=channel, browser_args=browser_args,
            keep_html=keep_html, ready_timeout_action=ready_timeout_action,
        )

    def get_children(self):
        """
        **LLM Docstring**

        Return the scene's child objects.

        :return: the children
        :rtype: list
        """
        return self.children

class X3DOptionsSet(X3DObject):
    __props__ = {}

    @classmethod
    def parse_color(cls, color):
        """
        **LLM Docstring**

        Parse a color specification into `(color, transparency)`, resolving named colors /
        hex codes into normalized `[0, 1]` components and splitting off an alpha channel.

        :param color: the color specification
        :return: `(color_components, transparency_or_None)`
        :rtype: tuple
        """
        if isinstance(color, (list, tuple, np.ndarray)) and all(isinstance(c, str) for c in color):
            color = " ".join(color)
        if isinstance(color, str):
            if color == 'transparent':
                color = '#' + 'F'*8
            try:
                _ = [float(s) for s in color.split()]
            except ValueError:
                from .Colors import ColorPalette

                bits = []
                for c in color.split():
                    if c.startswith('#'):
                        c = ColorPalette.parse_rgb_code(c)
                    else:
                        c = np.array(ColorPalette.parse_color_string(c))
                    bit_bits = np.array(c) / 255
                    bits.extend(bit_bits)

            else:
                bits = _
        else:
            bits = color
        if len(bits) > 3:
            color = bits[:-1]
            transparency = bits[-1]
        else:
            color = bits
            transparency = None

        return color, transparency

    @classmethod
    def get_new_id(cls):
        """
        **LLM Docstring**

        Generate a fresh `x3d-opts-`-prefixed id.

        :return: the id
        :rtype: str
        """
        return "x3d-opts-" + str(uuid.uuid4())[:6]
    def __init__(self, id=None, **attrs):
        """
        **LLM Docstring**

        Hold a set of X3D node attributes under an id.

        :param id: the node id (auto-generated if omitted)
        :param attrs: the node attributes
        """
        if id is None:
            id = self.get_new_id()
        self.id = id
        self.attrs = attrs

    conversion_map = {}
    @classmethod
    def prop_keys(cls):
        """
        **LLM Docstring**

        Return the set of valid property keys (declared props plus conversion-map aliases).

        :return: the valid keys
        :rtype: set
        """
        return (cls.__props__ | cls.conversion_map.keys())
    def prep_attrs(self, attrs:dict):
        """
        **LLM Docstring**

        Canonicalize the node attributes (applying the conversion-map aliases and attaching the id), validating against the declared props.

        :param attrs: the attributes
        :type attrs: dict
        :return: the canonicalized attributes
        :rtype: dict
        :raises ValueError: for invalid attribute keys
        """
        attrs = {
            self.conversion_map.get(k, k):v
            for k,v in attrs.items()
        }
        excess_keys = attrs.keys() - self.__props__
        if len(excess_keys) > 0:
            cls = type(self).__name__
            raise ValueError(f"keys {excess_keys} are invalid keys for {cls}")
        attrs['id'] = self.id
        return attrs

    @classmethod
    def resolve_prop_attr(self, prop_name):
        """
        **LLM Docstring**

        Map a property name to its X3D attribute name via the conversion map.

        :param prop_name: the property name
        :return: the attribute name
        """
        return self.conversion_map.get(prop_name, prop_name)

    def get_prop_node_id(self, prop_name):
        """
        **LLM Docstring**

        Return the node id carrying a given property (this node).

        :param prop_name: the property name
        :return: the node id
        :rtype: str
        """
        return self.id

class X3DMaterial(X3DOptionsSet):
    __props__ = {
        "diffuseColor",
        "ambientIntensity",
        "emissiveColor",
        "specularColor",
        "shininess",
        "transparency",
        "baseColorFactor",
        "metallicFactor",
        "roughnessFactor",
        "alphaMode"
        # "metadata"
    }
    conversion_map = {
        "brightness": "ambientIntensity",
        "glow": "emissiveColor",
        "color": "diffuseColor",
        "metal_color": "baseColorFactor",
        "metallic": "metallicFactor",
        "roughness": "roughnessFactor",
        "specularity": "specularColor"
    }
    def prep_attrs(self, attrs:dict):
        """
        **LLM Docstring**

        Canonicalize the material attributes (resolving the color into components/transparency) before rendering.

        :param attrs: the attributes
        :type attrs: dict
        :return: the canonicalized attributes
        :rtype: dict
        """
        if attrs.get('color') is not None:
            new_attrs = attrs.copy()
            color, transparency = self.parse_color(attrs['color'])
            new_attrs['color'] = color
            if transparency is not None:
                new_attrs['transparency'] = transparency
        else:
            new_attrs = attrs
        new_attrs = {k:v for k,v in new_attrs.items() if v is not None}
        return super().prep_attrs(new_attrs)
    def to_x3d(self):
        """
        **LLM Docstring**

        Render the material to its X3D DOM element.

        :return: the X3D element
        """
        attrs = self.prep_attrs(self.attrs)
        if (
                attrs.get('roughnessFactor') is not None
                or attrs.get('metallicFactor') is not None
                or attrs.get('baseColorFactor') is not None
                or attrs.get('emissiveFactor') is not None
        ):
            if 'baseColorFactor' not in attrs and 'diffuseColor' in attrs:
                attrs['baseColorFactor'] = attrs.pop('diffuseColor')
            if 'emissiveFactor' not in attrs and 'emissiveColor' in attrs:
                attrs['emissiveFactor'] = attrs.pop('emissiveColor')
            if 'metallicFactor' not in attrs and 'shininess' in attrs:
                attrs['metallicFactor'] = attrs.pop('shininess') / 100
            if 'transparency' in attrs:
                tp =  attrs.pop('transparency')
                bcf = attrs.get('baseColorFactor')
                if bcf is not None:
                    attrs["baseColorFactor"] = list(bcf)[:3] + [1-tp]
                if "alphaMode" not in attrs:
                    attrs["alphaMode"] = "BLEND"
                if "alphaCutoff" not in attrs:
                    attrs["alphaCutoff"] = 0.1
            mat = X3DHTML.PhysicalMaterial(**attrs)
            return mat
        else:
            return X3DHTML.Material(**attrs)

class X3DTexture(X3DOptionsSet):
    __props__ = {
        "url",
        "image",
        "crossOrigin",
        "hideChildren",
        "metadata",
        "repeatS",
        "repeatT",
        "scale",
        "textureProperties",
        "texture_type"
    }
    conversion_map = {
    }
    # def prep_attrs(self, attrs: dict):
    #     if 'color' in attrs:
    #         new_attrs = attrs.copy()
    #         color, transparency = self.parse_color(attrs['color'])
    #         new_attrs['color'] = color
    #         if transparency is not None:
    #             new_attrs['transparency'] = transparency
    #     else:
    #         new_attrs = attrs
    #     return super().prep_attrs(new_attrs)
    texture_type_mapping = {
        "pixel":X3DHTML.PixelTexture,
        "image":X3DHTML.ImageTexture,
        "movie":X3DHTML.MovieTexture
    }
    movie_types = ['.mp4', '.webm']
    @classmethod
    def infer_texture_type(self, ats):
        """
        **LLM Docstring**

        Infer the texture type (pixel/image/movie) from the supplied attributes.

        :param ats: the texture attributes
        :type ats: dict
        :return: the texture type name
        :rtype: str
        """
        if "image" in ats:
            return "pixel"
        elif "loop" in ats or any(ats['url'].endswith(mt) for mt in self.movie_types):
            return "movie"
        else:
            return "image"
    def to_x3d(self):
        """
        **LLM Docstring**

        Render the texture to its X3D DOM element, dispatching on the (inferred) texture type.

        :return: the X3D element
        """
        ats = self.prep_attrs(self.attrs)
        texture_type = ats.pop('texture_type', None)
        if texture_type is None:
            texture_type = self.infer_texture_type(ats)
        if isinstance(texture_type, str):
            texture_type = self.texture_type_mapping[texture_type]
        texture_type:X3DHTML.Texture|X3DHTML.MovieTexture|X3DHTML.PixelTexture|X3DHTML.ImageTexture
        return texture_type(**ats)

class X3DAppearance(X3DOptionsSet):
    __props__ = {
        "alphaClipThreshold",
        "blendMode",
        "colorMaskMode"
        "depthMode"
        "lineProperties"
        "material"
        "metadata"
        "pointProperties"
        "shaders",
        "sortKey",
        "sortType",
        "texture",
        "textureTransform"
    }
    @classmethod
    def get_new_id(cls):
        """
        **LLM Docstring**

        Generate a fresh appearance id.

        :return: the id
        :rtype: str
        """
        return "x3d-appearance-" + str(uuid.uuid4())[:6]
    def prep_attrs(self, attrs:dict):
        """
        **LLM Docstring**

        Canonicalize the appearance attributes, splitting the material/texture/line/point sub-properties out into their own nodes.

        :param attrs: the attributes
        :type attrs: dict
        :return: the canonicalized attributes
        :rtype: dict
        """
        material_keys = attrs.keys() & X3DMaterial.prop_keys()
        line_keys = attrs.keys() & X3DLineProperties.prop_keys()
        point_keys = attrs.keys() & X3DPointProperties.prop_keys()

        rem_keys = attrs.keys() - (
            X3DMaterial.prop_keys()
            | X3DLineProperties.prop_keys()
            | X3DPointProperties.prop_keys()
        )
        base_attrs = {k:attrs[k] for k in rem_keys}

        if len(material_keys) > 0:
            base_attrs['material'] = {k:attrs[k] for k in material_keys}

        if len(line_keys) > 0:
            base_attrs['lineProperties'] = {k:attrs[k] for k in line_keys}

        if len(point_keys) > 0:
            base_attrs['pointProperties'] = {k:attrs[k] for k in point_keys}

        if 'id' in base_attrs:
            base_attrs['DEF'] = base_attrs['id']
        return base_attrs
    def to_x3d(self):
        """
        **LLM Docstring**

        Render the appearance to its X3D DOM element (with its material/texture/line/point child nodes).

        :return: the X3D element
        """
        base_attrs = self.prep_attrs(self.attrs)
        if 'id' in base_attrs:
            base_attrs['DEF'] = base_attrs['id']

        comps = []
        line_props = base_attrs.pop('lineProperties', None)
        if line_props is not None:
            if isinstance(line_props, dict):
                line_props = X3DLineProperties(id=self.id+'-lineprops', **line_props)
            if isinstance(line_props, X3DLineProperties):
                line_props = line_props.to_x3d()
            comps.append(line_props)

        point_props = base_attrs.pop('pointProperties', None)
        if point_props is not None:
            if isinstance(point_props, dict):
                point_props = X3DPointProperties(id=self.id+'-pointprops', **point_props)
            if isinstance(point_props, X3DPointProperties):
                point_props = point_props.to_x3d()
            comps.append(point_props)

        texture_props = base_attrs.pop('texture', None)
        if texture_props is not None:
            if isinstance(texture_props, str):
                texture_props = {'url':texture_props}
            if isinstance(texture_props, dict):
                texture_props = X3DTexture(id=self.id+'-texture', **texture_props)
            if isinstance(texture_props, X3DTexture):
                texture_props = texture_props.to_x3d()
            comps.append(texture_props)

        material_props = base_attrs.pop('material', None)
        if material_props is not None:
            if isinstance(material_props, dict):
                material_props = X3DMaterial(id=self.id+'-material', **material_props)
            if isinstance(material_props, X3DMaterial):
                material_props = material_props.to_x3d()
            comps.append(material_props)

        return X3DHTML.Appearance(*comps, **base_attrs)

    @classmethod
    def resolve_prop_attr(self, prop_name):
        """
        **LLM Docstring**

        Map a property name to the appearance sub-node attribute it animates.

        :param prop_name: the property name
        :return: the attribute name
        """
        if prop_name in X3DAppearance.prop_keys():
            return self.conversion_map.get(prop_name, prop_name)
        elif prop_name in X3DLineProperties.prop_keys():
            return X3DLineProperties.conversion_map.get(prop_name, prop_name)
        elif prop_name in X3DLineProperties.prop_keys():
            return X3DLineProperties.conversion_map.get(prop_name, prop_name)
        elif prop_name in X3DMaterial.prop_keys():
            return X3DMaterial.conversion_map.get(prop_name, prop_name)
        else:
            raise ValueError(f"property {prop_name} not known")

    def get_prop_node_id(self, prop_name):
        """
        **LLM Docstring**

        Return the id of the appearance sub-node (material/texture/...) carrying a property.

        :param prop_name: the property name
        :return: the node id
        :rtype: str
        """
        if prop_name in X3DAppearance.prop_keys():
            return self.id
        elif prop_name in X3DLineProperties.prop_keys():
            return self.id+'-lineprops'
        elif prop_name in X3DLineProperties.prop_keys():
            return self.id+'-pointprops'
        elif prop_name in X3DMaterial.prop_keys():
            return self.id+'-material'
        else:
            raise ValueError(f"property {prop_name} not known")

class X3DLineProperties(X3DOptionsSet):
    __props__ = {
        "applied",
        "linetype",
        "linewidth",
        "linewidthScaleFactor"
    }
    conversion_map = {
        "line_style":"linetype",
        "line_thickness":"linewidth"
    }
    def prep_attrs(self, attrs:dict):
        """
        **LLM Docstring**

        Canonicalize the line-properties attributes (resolving the color into components/transparency) before rendering.

        :param attrs: the attributes
        :type attrs: dict
        :return: the canonicalized attributes
        :rtype: dict
        """
        attrs = super().prep_attrs(attrs)
        attrs['linewidthScaleFactor'] = attrs.get('linewidthScaleFactor', '1')
        attrs['containerField'] = attrs.get('containerField', 'lineProperties')
        if 'id' in attrs:
            attrs['DEF'] = attrs['id']
        return attrs
    def to_x3d(self):
        """
        **LLM Docstring**

        Render the line properties to its X3D DOM element.

        :return: the X3D element
        """
        return X3DHTML.LineProperties(**self.prep_attrs(self.attrs))

class X3DPointProperties(X3DOptionsSet):
    __props__ = {
        "attenuation",
        "pointSizeMaxValue",
        "pointSizeMinValue",
        "pointSizeScaleFactor"
    }
    conversion_map = {
        "point_size":"pointSizeScaleFactor"
    }
    def prep_attrs(self, attrs:dict):
        """
        **LLM Docstring**

        Canonicalize the point-properties attributes (resolving the color into components/transparency) before rendering.

        :param attrs: the attributes
        :type attrs: dict
        :return: the canonicalized attributes
        :rtype: dict
        """
        attrs = super().prep_attrs(attrs)
        attrs['containerField'] = attrs.get('containerField', 'pointProperties')
        attrs['pointSizeMaxValue'] = str(
            max([
                float(attrs.get('pointSizeMaxValue', '0')),
                float(attrs.get('pointSizeMinValue', '0')),
                float(attrs.get('pointSizeScaleFactor', '0')),
            ])
        )
        if 'id' in attrs:
            attrs['DEF'] = attrs['id']
        return attrs
    def to_x3d(self):
        """
        **LLM Docstring**

        Render the point properties to its X3D DOM element.

        :return: the X3D element
        """
        return X3DHTML.PointProperties(**self.prep_attrs(self.attrs))

class X3DPrimitive(X3DObject):
    wrapper_class = None
    tag_class = None
    @classmethod
    def get_new_id(cls):
        """
        **LLM Docstring**

        Generate a fresh `x3d-obj-`-prefixed id.

        :return: the id
        :rtype: str
        """
        return "x3d-obj-" + str(uuid.uuid4())[:6]
    def __init__(self, *children, id=None, **opts):
        """
        **LLM Docstring**

        Set up a primitive holding its child objects and options (under an id).

        :param children: the child objects
        :param id: the primitive id (auto-generated if omitted)
        :param opts: the primitive options
        """
        if len(children) == 1 and isinstance(children[0], (tuple, list)):
            children = children[0]
        self.children = children
        if id is None:
            id = self.get_new_id()
        opts['id'] = id
        self.opts = opts
    @property
    def id(self):
        """
        **LLM Docstring**

        The primitive's id.

        :return: the id
        :rtype: str
        """
        return self.opts['id']
    @id.setter
    def id(self, new_id):
        """
        **LLM Docstring**

        The primitive's id.

        :return: the id
        :rtype: str
        """
        self.opts['id'] = new_id
    def split_opts(self, opts:dict):
        """
        **LLM Docstring**

        Split options into the non-appearance options and the material/appearance/line/point options.

        :param opts: the options
        :type opts: dict
        :return: `(object_opts, appearance_opts)`
        :rtype: tuple
        """
        material_keys = opts.keys() & (
            X3DMaterial.prop_keys()
            | X3DAppearance.prop_keys()
            | X3DLineProperties.prop_keys()
            | X3DPointProperties.prop_keys()
        )
        rem_keys = opts.keys() - material_keys
        return {k:opts[k] for k in rem_keys}, {k:opts[k] for k in material_keys}
    def get_appearance(self, appearance_options):
        """
        **LLM Docstring**

        Build the appearance node from the appearance options (or `None` if there are none).

        :param appearance_options: the appearance options
        :type appearance_options: dict
        :return: the appearance element (or `None`)
        """
        if len(appearance_options) > 0:
            return X3DAppearance(id=self.id+"-appearance", **appearance_options).to_x3d()
        else:
            return None
    def to_x3d(self):
        """
        **LLM Docstring**

        Render the primitive to its X3D DOM element, wrapping its children and appearance under the tag/wrapper classes.

        :return: the X3D element
        """
        obj_opts, appearance_opts = self.split_opts(self.opts)
        if 'id' in obj_opts:
            obj_opts['DEF'] = obj_opts['id']
        kids = [k.to_x3d() if hasattr(k, 'to_x3d') else k for k in self.children]
        appearance = self.get_appearance(appearance_opts)
        if self.tag_class is None:
            if appearance is not None:
                kids = [appearance] + kids
            return self.wrapper_class(
                kids,
                **obj_opts
            )
        else:
            core = self.tag_class(kids, **obj_opts)
            appearance = self.get_appearance(appearance_opts)
            if appearance is not None:
                return self.wrapper_class(appearance, core)
            else:
                return core

    @classmethod
    def resolve_prop_attr(self, prop_name):
        """
        **LLM Docstring**

        Map a property name to its attribute, routing appearance properties through the appearance node.

        :param prop_name: the property name
        :return: the attribute name
        """
        if prop_name in (
                X3DMaterial.prop_keys()
                | X3DAppearance.prop_keys()
                | X3DLineProperties.prop_keys()
                | X3DPointProperties.prop_keys()
        ):
            return X3DAppearance.resolve_prop_attr(prop_name)
        #TODO: handle mapping of transform props
        else:
            return prop_name

    def get_prop_node_id(self, prop_name):
        """
        **LLM Docstring**

        Return the node id carrying a property, routing appearance properties to the appearance node.

        :param prop_name: the property name
        :return: the node id
        :rtype: str
        """
        if prop_name in (
            X3DMaterial.prop_keys()
            | X3DAppearance.prop_keys()
            | X3DLineProperties.prop_keys()
            | X3DPointProperties.prop_keys()
        ):
            return X3DAppearance(id=self.id + "-appearance").get_prop_node_id(prop_name)
        else:
            return self.id

    def get_children(self):
        """
        **LLM Docstring**

        Return the primitive's child objects.

        :return: the children
        :rtype: list
        """
        return self.children

class X3DBackground(X3DOptionsSet):
    wrapper_class = X3DHTML.Background
    __props__ = {
        'skyColor', 'skyAngle', 'groundColor', 'groundAngle',
        'backUrl', 'bottomUrl', 'frontUrl', 'leftUrl', 'rightUrl', 'topUrl'
    }
    conversion_map = {"color": "skyColor", "ground_color": "groundColor"}
    def prep_attrs(self, attrs: dict):
        attrs = super().prep_attrs(attrs)
        for key in ('skyColor', 'groundColor'):
            color = attrs.get(key)
            if color is None: continue
            if isinstance(color, (list, tuple)) and color and not isinstance(color[0], (int, float, str)):
                # multiple stops -> parse each and flatten to the MFColor string
                attrs[key] = " ".join(" ".join(str(x) for x in self.parse_color(c)[0]) for c in color)
            else:
                color, transparency = self.parse_color(color)
                attrs[key] = color
                if key == 'skyColor' and transparency is not None:
                    attrs['transparency'] = transparency
        if 'id' in attrs:
            attrs['DEF'] = attrs['id']
        return attrs
    def to_x3d(self):
        return X3DHTML.Background(**self.prep_attrs(self.attrs))

class X3DEnvironment(X3DOptionsSet):
    wrapper_class = X3DHTML.Environment
    __props__ = {
        'ambientOcclusionRadius',
        'ambientOcclusionType',
        'frameBufferScale',
        'gammaCorrectionDefault',
        'reflectionIntensity',
        'smallFeatureCulling',
        'smallFeatureThreshold',
        'sortObjects',
        'sortTrans',
        'tessellationDetail'
    }
    def to_x3d(self):
        """
        Render the environment to its X3D DOM element.

        :return: the X3D element
        """
        return X3DHTML.Environment(**self.prep_attrs(self.attrs))

class X3DLight(X3DOptionsSet):
    """
    Base for the `X3DLightNode` family (`DirectionalLight`/`PointLight`/`SpotLight`),
    holding the fields they all share.
    """
    __props__ = {
        'ambientIntensity',
        'color',
        'global',
        'intensity',
        'on'
    }
    conversion_map = {
        'brightness': 'ambientIntensity',
        'enabled': 'on',
        'global_': 'global'
    }
    def prep_attrs(self, attrs: dict):
        """
        Canonicalize the light attributes (resolving `color`; lights have no transparency channel).

        :param attrs: the attributes
        :type attrs: dict
        :return: the canonicalized attributes
        :rtype: dict
        """
        attrs = super().prep_attrs(attrs)
        color = attrs.get('color', None)
        if color is not None:
            attrs['color'] = self.parse_color(color)[0]
        if 'id' in attrs:
            attrs['DEF'] = attrs['id']
        return attrs

class X3DDirectionalLight(X3DLight):
    wrapper_class = X3DHTML.DirectionalLight
    __props__ = X3DLight.__props__ | {'direction'}
    def to_x3d(self):
        """
        Render the light to its X3D DOM element.

        :return: the X3D element
        """
        return X3DHTML.DirectionalLight(**self.prep_attrs(self.attrs))

class X3DPointLight(X3DLight):
    wrapper_class = X3DHTML.PointLight
    __props__ = X3DLight.__props__ | {'attenuation', 'location', 'radius'}
    def to_x3d(self):
        """
        Render the light to its X3D DOM element.

        :return: the X3D element
        """
        return X3DHTML.PointLight(**self.prep_attrs(self.attrs))

class X3DSpotLight(X3DPointLight):
    wrapper_class = X3DHTML.SpotLight
    __props__ = X3DPointLight.__props__ | {'beamWidth', 'cutOffAngle', 'direction'}
    def to_x3d(self):
        """
        Render the light to its X3D DOM element.

        :return: the X3D element
        """
        return X3DHTML.SpotLight(**self.prep_attrs(self.attrs))

class X3DNavigationInfo(X3DOptionsSet):
    wrapper_class = X3DHTML.NavigationInfo
    __props__ = {
        'avatarSize',
        'headlight',
        'speed',
        'transitionTime',
        'transitionType',
        'type',
        'visibilityLimit'
    }
    def to_x3d(self):
        """
        Render the navigation info to its X3D DOM element.

        :return: the X3D element
        """
        return X3DHTML.NavigationInfo(**self.prep_attrs(self.attrs))

class X3DScene(X3DPrimitive):
    wrapper_class = X3DHTML.Scene
    default_light_type = 'directional'
    light_types = {
        'directional': X3DDirectionalLight,
        'point': X3DPointLight,
        'spot': X3DSpotLight
    }
    default_viewpoint = {'viewAll':True}
    camera_sensor_def = "CameraSensor"      # new
    camera_rig_def = "CameraLightRig"       # new
    children: list
    def __init__(self, *children:X3DPrimitive,
                 background=None,
                 environment=True,
                 lighting=None,
                 navigation=None,
                 viewpoint=None, **opts):
        """
        **LLM Docstring**

        Set up a scene primitive with an optional background and viewpoint.

        :param children: the scene's child primitives
        :param background: the background specification
        :param viewpoint: the viewpoint specification
        :param environment: `True`/`False`/`None`, a dict of `Environment` options, or an `X3DEnvironment`
        :param lighting: a list of light specs (dicts with a `type` key resolving via `light_types`, or `X3DLight` instances)
        :param opts: extra scene options
        """
        if viewpoint is None:
            viewpoint = self.default_viewpoint
        elif viewpoint is False:
            viewpoint = {}
        super().__init__(*children, **opts)
        if isinstance(background, dict):
            background = X3DBackground(**background)
        elif background is not None and not isinstance(background, (X3DObject, X3DHTML.X3DElement)):
            background = X3DBackground(color=background)
        if background is not None:
            self.children = [background] + list(self.children)
        if environment is True:
            environment = X3DEnvironment(reflectionIntensity=1.0)
        elif isinstance(environment, dict):
            environment = X3DEnvironment(**environment)
        if environment is not None:
            self.children = [environment] + list(self.children)
        if lighting is not None:
            static_specs, follow_specs = self._split_lighting(lighting)
            new_children = [self.resolve_light(l) for l in static_specs]
            if len(follow_specs) > 0:
                rig_children = [self.resolve_light(l).to_x3d() for l in follow_specs]
                sensor = X3DHTML.ProximitySensor(
                    DEF=self.camera_sensor_def,
                    center=(0, 0, 0),
                    size=(100000, 100000, 100000),
                )
                rig = X3DHTML.Transform(*rig_children, DEF=self.camera_rig_def)
                route = X3DHTML.Route(
                    fromNode=self.camera_sensor_def, fromField="orientation_changed",
                    toNode=self.camera_rig_def, toField="set_rotation",
                )
                new_children = [sensor, rig, route] + new_children
            self.children = new_children + list(self.children)
        if navigation is not None:
            if isinstance(navigation, dict):
                navigation = X3DNavigationInfo(**navigation)
            self.children = [navigation] + list(self.children)
        if len(viewpoint) > 0:
            viewpoint = self.get_view_settings(**viewpoint)
            self.children = [X3DHTML.Viewpoint(**viewpoint)] + list(self.children)

    @classmethod
    def _split_lighting(cls, lighting):
        """
        Split a `lighting` list into (static_specs, follow_specs) by popping each
        dict spec's `follow_view` flag. Already-built X3DObject light instances have
        no flag to inspect and are always treated as static.
        """
        static_specs = []
        follow_specs = []
        for l in lighting:
            if isinstance(l, X3DObject):
                static_specs.append(l)
                continue
            l = dict(l)
            follow_view = l.pop('follow_view', False)
            (follow_specs if follow_view else static_specs).append(l)
        return static_specs, follow_specs
    @classmethod
    def resolve_light(cls, light_spec) -> X3DLight:
        """
        Resolve a lighting spec (a dict keyed by light `type`, defaulting to `default_light_type`,
        or an already-built light object) into an `X3DLight` instance.
        :param light_spec: the lighting spec
        :return: the light
        :rtype: X3DLight
        """
        if isinstance(light_spec, X3DObject):
            return light_spec
        light_spec = dict(light_spec)
        light_type = light_spec.pop('type', cls.default_light_type)
        light_cls = cls.light_types[light_type]
        return light_cls(**light_spec)

    default_up_vector = (0, 1, 0)
    default_right_vector = (1, 0, 0)
    default_view_vector = (0, 0, 1)
    default_view_distance = 10
    @classmethod
    def get_view_settings(cls,
                          up_vector=None, view_vector=None, right_vector=None,
                          view_distance=None,
                          view_center=None,
                          view_matrix=None,
                          view_position=None,
                          return_settings=False,
                          **etc):
        """
        **LLM Docstring**

        Build viewpoint settings (position/orientation/etc.) from a flexible view
        specification.

        :param args: positional view arguments
        :param kwargs: view options
        :return: the viewpoint settings
        :rtype: dict
        """
        # CO = coords0[1] - coords0[0]
        # OH = coords0[5] - coords0[1]
        if view_matrix is None:
            if view_vector is None:
                if (
                    up_vector is not None and right_vector is not None
                ):
                    view_vector = nput.vec_crosses(up_vector, right_vector, normalize=True)
                elif right_vector is not None:
                    view_vector = nput.vec_crosses(cls.default_up_vector, right_vector, normalize=True)
                elif up_vector is not None:
                    view_vector = nput.vec_crosses(up_vector, cls.default_right_vector, normalize=True)

            if view_vector is not None:
                m = nput.rotation_matrix(
                    view_vector,
                    cls.default_view_vector
                )
            else:
                m = np.eye(3)

            if up_vector is None and right_vector is not None:
                if view_vector is None:
                    view_vector = cls.default_view_vector
                up_vector = nput.vec_normalize(
                    nput.vec_crosses(right_vector, view_vector)
                )
            elif up_vector is not None and view_vector is not None:
                up_vector = nput.vec_crosses(
                    view_vector,
                    nput.vec_crosses(view_vector, up_vector),
                    normalize=True
                )
            if up_vector is not None:
                m = m @ nput.rotation_matrix(
                    m.T @ up_vector,
                    cls.default_up_vector
                )
            view_matrix = m

        ang, cross = nput.extract_rotation_angle_axis(view_matrix)
        if view_vector is None:
            view_vector = view_matrix[:, -1]
        if view_position is None:
            if view_distance is None:
                view_distance = cls.default_view_distance
            view_position = view_distance * nput.vec_normalize(np.asanyarray(view_vector))
            if view_center is not None:
                if isinstance(view_center, dict):
                    view_center = view_center['untransformed']
                else:
                    view_center = view_matrix @ np.asanyarray(view_center)
                view_position = view_distance * nput.vec_normalize(
                    view_position + view_center
                )
        else:
            if isinstance(view_position, dict):
                view_position = view_position['untransformed']
            else:
                view_position = view_matrix @ np.asanyarray(view_position)
        if return_settings:
            return dict(
                {
                    'view_angle': ang,
                    'rotation_axis': cross,
                    'view': view_vector,
                    'dist': view_distance,
                    'center': view_center
                },
                **etc
            )
        else:
            return dict(
                {
                    'orientation': list(cross) + [ang],
                    'position': view_position
                },
                **etc
            )

class X3DCoordinate(X3DPrimitive):
    wrapper_class = X3DHTML.Coordinate
    def __init__(self, points, id=None, **etc):
        """
        **LLM Docstring**

        Hold a set of coordinate points as an X3D coordinate node.

        :param points: the coordinate points
        :param id: the node id
        :param etc: extra options
        """
        super().__init__(point=self.prep_points(points), id=id, **etc)
    @classmethod
    def prep_points(cls, points):
        """
        **LLM Docstring**

        Normalize coordinate points into the X3D point format.

        :param points: the points
        :return: the prepared points
        """
        return " ".join(np.asanyarray(np.round(points, 4)).flatten().astype(str))

class X3DColor(X3DPrimitive):
    wrapper_class = X3DHTML.Color
    def __init__(self, colors, id=None, **etc):
        """
        **LLM Docstring**

        Hold a set of per-vertex colors as an X3D color node.

        :param colors: the colors
        :param id: the node id
        :param etc: extra options
        """
        super().__init__(color_list=colors, id=id, **etc)
    def split_opts(self, opts:dict):
        """
        **LLM Docstring**

        Split options for the color node (colors aren't material properties).

        :param opts: the options
        :type opts: dict
        :return: `(object_opts, appearance_opts)`
        :rtype: tuple
        """
        base_opts, appearance_opts = super().split_opts(opts)
        base_opts['color'] = self.prep_color(base_opts.pop('color_list'))
        return base_opts, appearance_opts
    @classmethod
    def prep_color(cls, points):
        """
        **LLM Docstring**

        Normalize color values into the X3D color format.

        :param points: the colors
        :return: the prepared colors
        """
        if isinstance(points, str):
            points = X3DOptionsSet.parse_color(points)[0]
        elif isinstance(points[0], str):
            points = [X3DOptionsSet.parse_color(p)[0] for p in points]
        return " ".join(np.asanyarray(np.round(points, 4)).flatten().astype(str))

class X3DGroup(X3DPrimitive):
    wrapper_class = X3DHTML.Group

class X3DSwitch(X3DPrimitive):
    wrapper_class = X3DHTML.Switch

class X3DGeometryObject(X3DPrimitive):
    wrapper_class = X3DHTML.Shape
    def __init__(self, *args, id=None, **opts):
        """
        **LLM Docstring**

        Set up a geometry object, splitting the material options out and preparing the geometry options.

        :param args: the geometry-defining arguments
        :param id: the object id
        :param opts: the geometry and material options
        """
        geom_opts, self.material_opts = self.split_opts(opts)
        self.geometry_opts = self.prep_geometry_opts(*args, **geom_opts)
        super().__init__(id=id)
    def get_interpolated_attributes(self):
        """
        **LLM Docstring**

        Return the geometry plus material attributes used for animation.

        :return: the attributes
        :rtype: dict
        """
        return dict(self.geometry_opts, **self.material_opts)
    @abc.abstractmethod
    def prep_geometry_opts(self, *args, **opts) -> dict:
        """
        **LLM Docstring**

        Abstract: build the geometry options for this shape from its defining arguments.

        :param args: the shape arguments
        :param opts: extra options
        :return: the geometry options
        :rtype: dict
        """
        ...
    def create_tag_object(self, **core_opts):
        """
        **LLM Docstring**

        Build the core geometry tag element from the core options.

        :param core_opts: the core geometry options
        :return: the geometry element
        """
        if 'id' in core_opts:
            core_opts['DEF'] = core_opts['id']
        return self.tag_class(**core_opts)
    def create_object(self,
                      translation=None,
                      rotation=None,
                      scale=None,
                      normal=None,
                      up_vector=None,
                      bbox_center=None,
                      **core_opts):
        """
        **LLM Docstring**

        Build the geometry element together with its transform (translation/rotation/
        scale), computing the rotation needed to align the shape's up-vector with a
        supplied normal.

        :param translation: the translation
        :param rotation: the base rotation (axis-angle)
        :param scale: the scale
        :param normal: a normal to orient the shape toward
        :param up_vector: the shape's reference up-vector
        :param bbox_center: the bounding-box center
        :param core_opts: the core geometry options
        :return: `(geometry_element, transform_dict_or_None)`
        :rtype: tuple
        """
        core_opts['id'] = core_opts.get('id', self.id)
        core_opts['DEF'] = core_opts["id"]
        base_obj = self.create_tag_object(**core_opts)
        tf = {}
        if normal is not None:
            if up_vector is None:
                up_vector = [0, 0, 1]
            alignment, _ = self.get_rotation(normal, up_vector=up_vector)
            crosses, angs = alignment[:3], alignment[3]
            if rotation is not None:
                if isinstance(rotation, str):
                    rotation = np.array(rotation.split()).astype(float)
                full_rot = (
                    nput.rotation_matrix(crosses, angs)
                        @ nput.rotation_matrix(rotation[:3], rotation[3])
                )
                angs, crosses = nput.extract_rotation_angle_axis(full_rot)
            rotation = np.concatenate([crosses, [angs]])
        for k,v in [["translation",translation], ["rotation",rotation], ["scale", scale], ['bboxcenter', bbox_center]]:
            if v is not None:
                tf[k] = np.round(v, 4) if not isinstance(v, str) else v
        if len(tf) == 0:
            tf = None
        # base_obj = X3DHTML.Transform(base_obj, translation=translation, rotation=rotation, scale=scale)
        return base_obj, tf
    def get_rotation(self, axis, up_vector=None):
        """
        **LLM Docstring**

        Compute the axis-angle rotation that aligns an up-vector with a target axis (and the axis norm).

        :param axis: the target axis
        :param up_vector: the reference up-vector
        :return: `(axis_angle_rotation, axis_norm)`
        :rtype: tuple
        """
        if up_vector is None:
            up_vector = [0, 1, 0]
        angs, crosses, norms = nput.vec_angles(up_vector, axis, return_crosses=True, return_norms=True)
        # Antiparallel vectors have a zero cross product, but a pi rotation
        # still needs a valid axis. This occurs for the reverse arrowhead.
        antiparallel = (np.linalg.norm(crosses, axis=-1) < 1.e-12) & np.isclose(angs, np.pi)
        if np.any(antiparallel):
            up = np.broadcast_to(np.asarray(up_vector, dtype=float), np.shape(crosses))
            reference = np.eye(3)[np.argmin(np.abs(up), axis=-1)]
            fallback = nput.vec_crosses(up, reference, normalize=True)
            crosses = np.where(np.asarray(antiparallel)[..., np.newaxis], fallback, crosses)
        # X3D axes are directions: normalize before four-decimal export.
        # Otherwise short arrows round a valid axis to zero at nonzero angle.
        cross_norms = np.linalg.norm(crosses, axis=-1, keepdims=True)
        crosses = np.divide(crosses, cross_norms, out=np.zeros_like(crosses, dtype=float),
                            where=cross_norms != 0)
        crosses = np.where(cross_norms == 0, np.array([0., 0., 1.]), crosses)
        if nput.is_numeric(angs):
            return np.concatenate([crosses, [angs]]), norms[1]
        else:
            return np.concatenate([crosses, angs[..., np.newaxis]], axis=-1), norms[1]

    transform_props = ("translation", "rotation", "scale", "bboxcenter")
    def get_prop_node_id(self, prop_name):
        """
        **LLM Docstring**

        Return the node id carrying a property, routing transform properties to the transform node.

        :param prop_name: the property name
        :return: the node id
        :rtype: str
        """
        if prop_name in self.transform_props:
            return self.id + "-transform"
        else:
            return super().get_prop_node_id(prop_name)
    def to_x3d(self):
        """
        **LLM Docstring**

        Render the geometry to its X3D DOM element, wrapping it in its appearance and transform.

        :return: the X3D element
        """
        # obj_opts, material_opts = self.split_opts(self.opts)
        # kids = [k.to_x3d() for k in self.children]
        core, tf = self.create_object(**self.geometry_opts)
        appearance = self.get_appearance(self.material_opts)
        if appearance is not None:
            core = self.wrapper_class(appearance, core)
        if tf is not None:
            core = X3DHTML.Transform(core, id=core.id+"-transform", DEF=core.id+"-transform", **tf)
        return core

class X3DGeometryGroup(X3DGeometryObject):
    @abc.abstractmethod
    def prep_geometry_opts(self, *args, **opts) -> list[dict]:
        """
        **LLM Docstring**

        Abstract: build a list of per-instance geometry option dicts for this (possibly batched) shape.

        :param args: the shape arguments
        :param opts: extra options
        :return: the per-instance geometry options
        :rtype: list
        """
        ...
    def get_interpolated_attributes(self):
        """
        **LLM Docstring**

        Return the first instance's geometry plus material attributes used for animation.

        :return: the attributes
        :rtype: dict
        """
        return dict(self.geometry_opts[0], **self.material_opts)
    def prep_vecs(self, vecs, nstruct=None):
        """
        **LLM Docstring**

        Broadcast a vector (or `None`) across `nstruct` instances.

        :param vecs: the vector(s) (or `None`)
        :param nstruct: the number of instances
        :type nstruct: int | None
        :return: the per-instance vectors
        :rtype: np.ndarray | list
        """
        if vecs is None:
            return [None] * nstruct
        else:
            vecs = np.asanyarray(vecs)
            if vecs.ndim == 1:
                vecs = vecs[np.newaxis]
            if nstruct is not None:
                vecs = np.broadcast_to(vecs, (nstruct, vecs.shape[-1]))
        return vecs
    def prep_mats(self, mats, nstruct=None):
        """
        **LLM Docstring**

        Broadcast a matrix (or `None`) across `nstruct` instances.

        :param mats: the matrix/matrices (or `None`)
        :param nstruct: the number of instances
        :type nstruct: int | None
        :return: the per-instance matrices
        :rtype: np.ndarray | list
        """
        if mats is None:
            return [None] * nstruct
        else:
            mats = np.asanyarray(mats)
            if mats.ndim == 2:
                mats = mats[np.newaxis]
            if nstruct is not None:
                mats = np.broadcast_to(mats, (nstruct,) + mats.shape[-2:])
            return mats
    def prep_const(self, const, nstruct):
        """
        **LLM Docstring**

        Broadcast a scalar constant (or `None`) across `nstruct` instances.

        :param const: the constant (or `None`)
        :param nstruct: the number of instances
        :type nstruct: int
        :return: the per-instance constants
        :rtype: np.ndarray | list
        """
        if const is None:
            return [None] * nstruct
        else:
            const = np.asanyarray(const)
            if const.ndim == 0:
                const = const[np.newaxis]
            const = np.broadcast_to(const, (nstruct,))
            return const
    def to_x3d(self):
        """
        **LLM Docstring**

        Render every instance to its X3D element (wrapped in appearance/transform), grouping them under a single group node.

        :return: the X3D element
        """
        kids = [self.create_object(**g) for g in self.geometry_opts]
        appearance = self.get_appearance(self.material_opts)
        objs = []
        for i,(o,tf) in enumerate(kids):
            if hasattr(o, 'id'):
                id = o.id
            else:
                try:
                    id = o['id']
                except KeyError:
                    id = None
            if appearance is not None:
                o = self.wrapper_class(appearance, o)
            if tf is not None:
                o = X3DHTML.Transform(o, id=id+"-transform", DEF=id+"-transform", **tf)
            objs.append(o)
        if len(objs) == 1:
            return objs[0]
        else:
            return X3DHTML.Group(objs)

class X3DSphere(X3DGeometryGroup):
    tag_class = X3DHTML.Sphere

    def prep_geometry_opts(self, centers, radius=1, **opts):
        """
        **LLM Docstring**

        Build the per-instance geometry options for spheres at the given centers.

        :param centers: the sphere centers
        :param radius: the sphere radius/radii
        :param opts: extra options
        :return: the per-instance geometry options
        :rtype: list
        """
        centers = self.prep_vecs(centers)
        rads = self.prep_const(radius, centers.shape[0])
        return [{"translation":c, "radius":r, **opts} for c,r in zip(centers, rads)]

class X3DBox(X3DGeometryGroup):
    tag_class = X3DHTML.Box

    def prep_geometry_opts(self, starts, ends, normal=None, rotation=None, **opts):
        """
        **LLM Docstring**

        Build the per-instance geometry options for boxes spanning the given corner pairs.

        :param starts: the min corners
        :param ends: the max corners
        :param normal: a normal to orient the boxes toward
        :param rotation: a base rotation
        :param opts: extra options
        :return: the per-instance geometry options
        :rtype: list
        """
        starts = self.prep_vecs(starts)
        ends = self.prep_vecs(ends)
        if normal is None:
            normal = [0, 1, 0]
        normal = self.prep_vecs(normal, len(starts))
        axes = self.prep_vecs([0, 1, 0], len(starts))
        rots, norms = self.get_rotation(axes, normal)

        rmats = nput.rotation_matrix(rots[:, :3], rots[:, 3])
        sizes = ((ends - starts) @ rmats).reshape(starts.shape)

        if rotation is not None:
            rots = self.prep_vecs(rotation, len(starts))

        return [
            {"translation": s, "rotation": a,
             "size": " ".join(np.round(size, 4).astype(str)) if not isinstance(size, str) else size,
             **opts}
            for s,a,size in zip((starts + ends) / 2, rots, sizes)
        ]

class X3DCylinder(X3DGeometryGroup):
    tag_class = X3DHTML.Cylinder

    @staticmethod
    def _geometry_scale(radius, height, scale=None):
        dimensions = np.array([radius, height, radius], dtype=float)
        if scale is not None:
            if isinstance(scale, str):
                scale = scale.split()
            dimensions = dimensions * np.asarray(scale, dtype=float)
        return dimensions

    def create_object(self, *, radius=1, height=2, scale=None, **opts):
        # Animate a unit cylinder's transform. X3DOM 1.8.3 does not invalidate
        # cylinder GPU positions when its radius reaches zero, leaving the last
        # nonzero mesh visible. Transform.scale handles zero dimensions without
        # changing cached geometry or requiring geometry-field update events.
        return super().create_object(radius=1, height=1,
                scale=self._geometry_scale(radius, height, scale), **opts)

    def get_interpolated_attributes(self):
        attrs = super().get_interpolated_attributes()
        radius = attrs.pop('radius', 1)
        height = attrs.pop('height', 2)
        attrs['scale'] = self._geometry_scale(radius, height, attrs.get('scale'))
        return attrs

    def prep_geometry_opts(self, starts, ends, radius=1, closed=True, top=None, bottom=None, **opts):
        """
        **LLM Docstring**

        Build the per-instance geometry options for cylinders between the given endpoints.

        :param starts: the start points
        :param ends: the end points
        :param radius: the cylinder radius/radii
        :param opts: extra options
        :return: the per-instance geometry options
        :rtype: list
        """
        starts = self.prep_vecs(starts)
        ends = self.prep_vecs(ends)
        radius = self.prep_const(radius, starts.shape[0])
        if closed is True:
            closed = [True, True]
        elif closed is False:
            closed = [False, False]

        closed = self.prep_vecs(closed, starts.shape[0])
        if bottom is None:
            bottom = [c[0] for c in closed]
        bottom = self.prep_const(bottom, starts.shape[0])
        if top is None:
            top = [c[1] for c in closed]
        top = self.prep_const(top, starts.shape[0])


        axes = ends - starts
        rots, norms = self.get_rotation(axes)

        return [
            {"translation":s, "rotation":a, "height":n, "radius":r, 'bottom':b, 'top':t, **opts}
            for s,a,n,r,b,t in zip((starts + ends) / 2, rots, norms, radius, bottom, top)
        ]

class X3DCone(X3DGeometryGroup):
    tag_class = X3DHTML.Cone

    def prep_geometry_opts(self, starts, ends, radius=1, top_radius=None, **opts):
        """
        **LLM Docstring**

        Build the per-instance geometry options for cones (or truncated cones) between the given endpoints.

        :param starts: the base points
        :param ends: the apex points
        :param radius: the base radius/radii
        :param top_radius: the top radius (for truncated cones)
        :param opts: extra options
        :return: the per-instance geometry options
        :rtype: list
        """
        starts = self.prep_vecs(starts)
        ends = self.prep_vecs(ends)
        radius = self.prep_const(radius, starts.shape[0])
        top_radius = self.prep_const(top_radius, starts.shape[0])

        axes = ends - starts
        rots, norms = self.get_rotation(axes)

        return [
            {"translation":s, "rotation":a, "height":n, "bottomRadius":r, "topRadius":t, **opts}
            for s,a,n,r,t in zip((starts + ends) / 2, rots, norms, radius, top_radius)
        ]

class X3DArrow(X3DGroup):

    arrowhead_class = X3DCone
    cylinder_class = X3DCylinder

    def __init__(self,
                 starts, ends,
                 radius=1,
                 top_radius=None,
                 arrowhead_radius=2,
                 arrowhead_radius_mode='scaled',
                 arrowhead_offset=.3,
                 arrowhead_offset_mode='scaled',
                 cylinder_class=None,
                 arrowhead_class=None,
                 double_sided=False,
                 **opts):
        """
        **LLM Docstring**

        Build an arrow between two endpoints, optionally with a head at each end.

        ``double_sided=True`` points both heads outward and trims the shaft at
        both bases. Each head uses the existing radius and offset settings;
        its length is capped at half the span so the heads do not cross.

        :param args: the arrow-defining arguments (endpoints, etc.)
        :param double_sided: place outward-pointing heads at both endpoints
        :type double_sided: bool
        :param opts: styling and geometry options
        """
        if arrowhead_class is None:
            arrowhead_class = self.arrowhead_class
        if cylinder_class is None:
            cylinder_class = self.cylinder_class

        starts, ends = np.broadcast_arrays(np.asarray(starts, dtype=float),
                                           np.asarray(ends, dtype=float))
        arrow_vectors = ends - starts
        norms = nput.vec_norms(arrow_vectors)
        unit_vectors = np.divide(arrow_vectors, np.asarray(norms)[..., np.newaxis],
                                 out=np.zeros_like(arrow_vectors),
                                 where=np.asarray(norms)[..., np.newaxis] != 0)
        arrowhead_offset = np.asarray(arrowhead_offset)
        if arrowhead_offset_mode == 'scaled':
            arrowhead_offset = arrowhead_offset * norms
        if double_sided:
            arrowhead_offset = np.minimum(arrowhead_offset, norms / 2)
        disp_vectors = arrowhead_offset[..., np.newaxis] * unit_vectors
        arrow_starts = ends - disp_vectors
        if arrowhead_radius_mode == 'scaled':
            arrowhead_radius = np.asarray(arrowhead_radius) * np.asarray(radius)
        arrowheads = arrowhead_class(arrow_starts, ends,
                                     radius=arrowhead_radius,
                                     top_radius=top_radius,
                                     **opts)
        if double_sided:
            tail_starts = starts + disp_vectors
            tail_heads = arrowhead_class(tail_starts, starts,
                                         radius=arrowhead_radius,
                                         top_radius=top_radius,
                                         **opts)
            cylinders = cylinder_class(tail_starts, arrow_starts, radius=radius, **opts)
            super().__init__(arrowheads, tail_heads, cylinders)
        else:
            cylinders = cylinder_class(starts, arrow_starts, radius=radius, **opts)
            super().__init__(arrowheads, cylinders)

class X3DCappedCylinder(X3DGroup):

    cap_class = X3DSphere
    cylinder_class = X3DCylinder

    def __init__(self,
                 starts, ends,
                 radius=1,
                 cylinder_class=None,
                 cap_class=None,
                 cap_offset=0,
                 use_caps=(True, True),
                 **opts):
        """
        **LLM Docstring**

        Build a capped cylinder (a cylinder plus end-cap spheres/disks) between two
        endpoints.

        :param args: the cylinder-defining arguments
        :param opts: styling and geometry options
        """
        if cap_class is None:
            cap_class = self.cap_class
        if cylinder_class is None:
            cylinder_class = self.cylinder_class

        if cap_offset != 0:
            raise NotImplementedError("cap offseting not supported yet")

        if use_caps is True: use_caps = [True, True]
        elif use_caps is False: use_caps = [False, False]

        cap_list = []
        if use_caps[0]:
            cap_list.append(cap_class(starts, radius=radius, **opts))
        if use_caps[1]:
            cap_list.append(cap_class(ends, radius=radius, **opts))
        cylinders = cylinder_class(starts, ends, radius=radius, **opts)

        super().__init__(
            *cap_list, cylinders
        )

class X3DText(X3DGeometryGroup):
    tag_class = X3DHTML.Text

    def __init__(self, *args, billboard=True, solid=None, billboard_opts=None, **opts):
        """
        **LLM Docstring**

        Build a text geometry, optionally billboarded to face the camera.

        :param args: the text-defining arguments
        :param billboard: face the camera
        :type billboard: bool
        :param solid: render single-sided
        :param billboard_opts: options for the billboard
        :type billboard_opts: dict | None
        :param opts: extra options
        """
        if solid is None:
            solid = bool(billboard)
        if billboard:
            if billboard_opts is None:
                billboard_opts = {'axisOfRotation':'0 0 0'}
            self.wrapper_class = lambda *x,**y:X3DHTML.Billboard(X3DHTML.Shape(*x, **y), **billboard_opts)
        super().__init__(*args, solid=solid, **opts)
    def create_tag_object(self, font_style=None, **core_opts):
        """
        **LLM Docstring**

        Build the text geometry tag with its font style.

        :param font_style: the font styling
        :type font_style: dict | None
        :param core_opts: the core geometry options
        :return: the text element
        """
        body = []
        if font_style is not None:
            body.append(font_style)
        if 'id' in core_opts:
            core_opts['DEF'] = core_opts['id']
        return self.tag_class(body, **core_opts)
    def prep_geometry_opts(self, centers, text, font_style=None, rotation=None, normal=None, **opts):
        """
        **LLM Docstring**

        Build the per-instance geometry options for text labels at the given centers.

        :param centers: the label positions
        :param text: the label text
        :param font_style: the font styling
        :param rotation: a base rotation
        :param normal: a normal to orient the text toward
        :param opts: extra options
        :return: the per-instance geometry options
        :rtype: list
        """
        centers = self.prep_vecs(centers)
        rotation = self.prep_vecs(rotation, len(centers))
        normal = self.prep_vecs(normal, len(centers))
        text = self.prep_const(text, len(centers))
        if font_style is None:
            font_style = {}
        subfonts =  {o.partition("_")[-1]: v for o, v in opts.items() if o.startswith('font_')}
        for f in subfonts:
            del opts['font_' + f]
        font_style = subfonts | font_style
        if len(font_style) == 0:
            font_style = None
        font_style = [
            X3DHTML.FontStyle(**fs)
                if fs is not None else
            None
            for fs in self.prep_const(font_style, len(centers))
        ]
        return [
            {"translation": c, 'string': t, 'length': len(t), 'font_style':fs, 'rotation':r, 'normal':n, **opts}
            for c, t, fs, r, n in zip(centers, text, font_style, rotation, normal)
        ]

class X3DTorus(X3DGeometryGroup):
    tag_class = X3DHTML.Torus

    def prep_geometry_opts(self, centers, radius=1, inner_radius=None,
                           normal=None, rotation=None, scale=None,
                           angle=None,
                           **opts):
        """
        **LLM Docstring**

        Build the per-instance geometry options for tori at the given centers.

        :param centers: the torus centers
        :param radius: the outer radius/radii
        :param inner_radius: the inner (tube) radius
        :param opts: extra options
        :return: the per-instance geometry options
        :rtype: list
        """
        if angle is not None and angle < 0:
            if rotation is None:
                rotation = [0, 0, 1, 0]
            if isinstance(rotation, str):
                rotation = np.array(rotation.split()).astype(float)
            rotation = list(rotation[:3]) + [rotation[3] + angle]
            angle = abs(angle)
        centers = self.prep_vecs(centers)
        normal = self.prep_vecs(normal, centers.shape[0])
        rotation = self.prep_vecs(rotation, centers.shape[0])
        scale = self.prep_vecs(scale, centers.shape[0])
        radius = self.prep_const(radius, centers.shape[0])
        inner_radius = self.prep_const(inner_radius, centers.shape[0])
        angle = self.prep_const(angle, centers.shape[0])

        return [
            {
                "translation": s, "normal": n, "outerRadius": r,
                "innerRadius": i, 'rotation': rot, 'scale': sc,
                'angle': ang,
                **opts}
            for s, n, rot, sc, r, i, ang in zip(
                centers, normal,
                rotation, scale,
                radius, inner_radius, angle
            )
        ]

class X3DCoordinatesWrapper(X3DGeometryGroup):
    tag_class: X3DHTML.X3DElement
    def create_tag_object(self, *, point, color=None, **etc):
        """
        **LLM Docstring**

        Build the geometry tag wrapping a coordinate (and optional color) node.

        :param point: the coordinate points
        :param color: the per-vertex colors
        :param etc: extra options
        :return: the geometry element
        """
        body = [X3DCoordinate(point, id=self.id+"-coord", DEF=self.id+"-coord").to_x3d()]
        if color is not None:
            body.append(X3DColor(color, id=self.id+'-color', DEF=self.id+"-coord").to_x3d())
        return self.tag_class(body, **etc)
    def prep_geometry_opts(self, point, **etc):
        """
        **LLM Docstring**

        Build the per-instance geometry options for a coordinate-backed geometry.

        :param point: the coordinate points
        :param etc: extra options
        :return: the per-instance geometry options
        :rtype: list
        """
        return [
            dict({"translation":"0,0,0", "point":point}, **etc)
        ]

class X3DVertexCoordinatesWrapper(X3DCoordinatesWrapper):
    tag_class: X3DHTML.X3DElement
    def prep_geometry_opts(self, point, vertex_colors=None, **etc):
        """
        **LLM Docstring**

        Build the per-instance geometry options for a vertex-coordinate geometry with optional per-vertex colors.

        :param point: the vertex points
        :param vertex_colors: the per-vertex colors
        :param etc: extra options
        :return: the per-instance geometry options
        :rtype: list
        """
        base_dict = super().prep_geometry_opts(point, **etc)
        if vertex_colors is not None:
            if isinstance(vertex_colors[0], str) or nput.is_numeric(vertex_colors[0][0]):
                for bd in base_dict:
                    bd['colorPerVertex'] = bd.get('colorPerVertex', True)
                    bd['color'] = vertex_colors
            else:
                for bd, cc in zip(base_dict, vertex_colors):
                    bd['colorPerVertex'] = bd.get('colorPerVertex', True)
                    bd['color'] = cc
        return base_dict

class X3DIndexedCoordinatesWrapper(X3DCoordinatesWrapper):
    def prep_geometry_opts(self, point, indices, vertex_colors=None, **etc):
        """
        **LLM Docstring**

        Build the per-instance geometry options for an indexed-coordinate geometry.

        :param point: the coordinate points
        :param indices: the connectivity indices
        :param vertex_colors: the per-vertex colors
        :param etc: extra options
        :return: the per-instance geometry options
        :rtype: list
        """
        base_dict = dict(
                {
                    'index': " ".join(np.asanyarray(indices).flatten().astype(int).astype(str))
                },
                **super().prep_geometry_opts(point, **etc)[0]
            )
        if vertex_colors is not None:
            base_dict['colorPerVertex'] = True
            base_dict['color'] = vertex_colors
        return [base_dict]

class X3DGeometry2DGroup(X3DGeometryGroup):
    def __init__(self, *args, billboard=False, billboard_opts=None, **opts):
        """
        **LLM Docstring**

        Set up a 2D geometry group, optionally billboarded to face the camera.

        :param args: the geometry-defining arguments
        :param billboard: face the camera
        :type billboard: bool
        :param billboard_opts: billboard options
        :type billboard_opts: dict | None
        :param opts: extra options
        """
        if billboard:
            if billboard_opts is None:
                billboard_opts = {'axisOfRotation':'0 0 0'}
            self.wrapper_class = lambda *x,**y:X3DHTML.Billboard(X3DHTML.Shape(*x, **y), **billboard_opts)
        super().__init__(*args, **opts)
    @classmethod
    def prep_2d_coords(cls, coords):
        """
        **LLM Docstring**

        Normalize coordinates into the 2D geometry point format.

        :param coords: the coordinates
        :return: the prepared 2D coordinates
        """
        coords = np.asanyarray(coords)
        coords = coords.reshape(-1, coords.shape[-1])
        if coords.shape[-1] == 2:
            coords = np.pad(coords, [[0, 0], [0, 1]])
        return coords
    def prep_geometry_opts(self, center, **etc):
        """
        **LLM Docstring**

        Build the per-instance geometry options for a 2D geometry at the given center.

        :param center: the geometry center
        :param etc: extra options
        :return: the per-instance geometry options
        :rtype: list
        """
        center = self.prep_2d_coords(center)
        return [
            {
                "translation":c,
                 **etc
            }
            for c in center
        ]

class X3DRectangle2D(X3DGeometry2DGroup):
    tag_class = X3DHTML.Rectangle2D
    def prep_geometry_opts(self, left_endpoints, right_endpoints, normal=None, rotation=None, **etc):
        """
        **LLM Docstring**

        Build the per-instance geometry options for 2D rectangles spanning the given endpoint pairs.

        :param left_endpoints: the min corners
        :param right_endpoints: the max corners
        :param normal: a normal to orient toward
        :param rotation: a base rotation
        :param etc: extra options
        :return: the per-instance geometry options
        :rtype: list
        """
        left_endpoints = self.prep_2d_coords(left_endpoints)
        right_endpoints = self.prep_2d_coords(right_endpoints)
        center = (left_endpoints + right_endpoints ) / 2
        base_opts = super().prep_geometry_opts(center, **etc)

        if normal is None and rotation is not None:
            normal = np.array([0, 0, 1])
            rotation = np.asanyarray(rotation)
            if np.asanyarray(rotation).ndim > 1:
                normal = np.repeat(normal[np.newaxis], len(rotation), axis=0)
        if normal is not None:
            embedding_axes = nput.rotation_matrix(normal, [0, 0, 1])
            if rotation is not None:
                rotation = np.asanyarray(rotation)
                embedding_axes = embedding_axes @ nput.rotation_matrix(rotation[..., :3], rotation[..., 3])
            right_endpoints = (right_endpoints - center) @ embedding_axes
            left_endpoints = (left_endpoints - center) @ embedding_axes
        normal = self.prep_vecs(normal, right_endpoints.shape[0])
        rotation = self.prep_vecs(rotation, right_endpoints.shape[0])
        size_x = np.abs(right_endpoints[..., 0] - left_endpoints[..., 0])
        size_y = np.abs(right_endpoints[..., 1] - left_endpoints[..., 1])
        return [
            dict(b, size=[x, y], normal=n, rotation=r)
            for b,x,y,n,r in zip(base_opts, size_x, size_y, normal, rotation)
        ]
class X3DCircle2D(X3DGeometry2DGroup):
    tag_class = X3DHTML.Circle2D
    def prep_geometry_opts(self, centers, radius=1,
                           normal=None, rotation=None, scale=None,
                           angle=None,
                           **opts):
        """
        **LLM Docstring**

        Build the per-instance geometry options for 2D circles at the given centers.

        :param centers: the circle centers
        :param radius: the radius/radii
        :param etc: extra options
        :return: the per-instance geometry options
        :rtype: list
        """
        centers = self.prep_vecs(centers)
        normal = self.prep_vecs(normal, centers.shape[0])
        if angle is not None and angle < 0:
            if rotation is None:
                rotation = [0, 0, 1, 0]
            if isinstance(rotation, str):
                rotation = np.array(rotation.split()).astype(float)
            rotation = list(rotation[:3]) + [rotation[3] + angle]
            angle = abs(angle)
        rotation = self.prep_vecs(rotation, centers.shape[0])
        scale = self.prep_vecs(scale, centers.shape[0])
        radius = self.prep_const(radius, centers.shape[0])
        angle = self.prep_const(angle, centers.shape[0])

        return [
            {
                "translation": s, "normal": n, "radius": r,
                'rotation': rot, 'scale': sc,
                'angle': ang,
                **opts}
            for s, n, rot, sc, r, ang in zip(
                centers, normal,
                rotation, scale,
                radius, angle
            )
        ]

class X3DDisk2D(X3DGeometry2DGroup):
    tag_class = X3DHTML.Disk2D

    def prep_geometry_opts(self, centers, radius=1, inner_radius=None,
                           normal=None, rotation=None, scale=None,
                           angle=None,
                           **opts):
        """
        **LLM Docstring**

        Build the per-instance geometry options for 2D disks (or annuli) at the given centers.

        :param centers: the disk centers
        :param radius: the outer radius/radii
        :param inner_radius: the inner radius (for annuli)
        :param etc: extra options
        :return: the per-instance geometry options
        :rtype: list
        """
        centers = self.prep_vecs(centers)
        normal = self.prep_vecs(normal, centers.shape[0])
        if angle is not None and angle < 0:
            if rotation is None:
                rotation = [0, 0, 1, 0]
            if isinstance(rotation, str):
                rotation = np.array(rotation.split()).astype(float)
            rotation = list(rotation[:3]) + [rotation[3] + angle]
            angle = abs(angle)
        rotation = self.prep_vecs(rotation, centers.shape[0])
        scale = self.prep_vecs(scale, centers.shape[0])
        radius = self.prep_const(radius, centers.shape[0])
        inner_radius = self.prep_const(inner_radius, centers.shape[0])
        angle = self.prep_const(angle, centers.shape[0])

        return [
            {
                "translation": s, "normal": n, "outerRadius": r,
                "innerRadius": i, 'rotation': rot, 'scale': sc,
                'angle': ang,
                **opts}
            for s, n, rot, sc, r, i, ang in zip(
                centers, normal,
                rotation, scale,
                radius, inner_radius, angle
            )
        ]
class X3DPolyline2D(X3DGeometry2DGroup):
    tag_class = X3DHTML.Polyline2D

class X3DPointSet(X3DVertexCoordinatesWrapper):
    tag_class = X3DHTML.PointSet
class X3DLine(X3DCoordinatesWrapper):
    tag_class = X3DHTML.LineSet
class X3DTriangleSet(X3DCoordinatesWrapper):
    tag_class = X3DHTML.TriangleSet
class X3DIndexedTriangleSet(X3DIndexedCoordinatesWrapper):
    tag_class = X3DHTML.IndexedTriangleSet

    def create_tag_object(self, *, point, **options):
        node = super().create_tag_object(point=point, **options)
        # Keep geometric conversion independent of display serialization precision.
        node.mesh_source_vertices = np.asarray(point, dtype=float)
        return node


class X3DScalarFieldIsosurface(X3DIndexedTriangleSet):
    """An ordinary mesh for display, retaining its field for animation detection."""

    def __init__(self, isosurface, *, coordinate_scale=1., **styles):
        self.isosurface = isosurface
        self.coordinate_scale = float(coordinate_scale)
        mesh = isosurface.get_mesh()
        super().__init__(mesh.verts * self.coordinate_scale, mesh.inds, **styles)

    def create_tag_object(self, **options):
        node = super().create_tag_object(**options)
        node.scalar_field_isosurface = self.isosurface
        node.scalar_field_coordinate_scale = self.coordinate_scale
        return node

class X3DIndexedLineSet(X3DIndexedCoordinatesWrapper):
    tag_class = X3DHTML.IndexedLineSet
    def prep_geometry_opts(self, point, indices, **etc):
        """
        **LLM Docstring**

        Build the per-instance geometry options for an indexed line set.

        :param point: the coordinate points
        :param indices: the line connectivity indices
        :param etc: extra options
        :return: the per-instance geometry options
        :rtype: list
        """
        opts = super().prep_geometry_opts(point, indices, **etc)
        opts[0]['coordIndex'] = opts[0].pop('index')
        return opts
class X3DIndexedQuadSet(X3DIndexedCoordinatesWrapper):
    tag_class = X3DHTML.IndexedQuadSet
class X3DIndexedFaceSet(X3DIndexedCoordinatesWrapper):
    tag_class = X3DHTML.IndexedFaceSet

class X3DGenericAnimator(X3DGroup):
    def __init__(self, *animation_data, id=None, animation_duration=2, running=True, slider=False, playback=True,
                 playback_controls=True, **opts):
        """
        **LLM Docstring**

        Build an animator group: the animated objects, a time clock/sequencer, the
        per-property interpolators/sequencers, and playback controls outside the scene.

        :param animation_data: the animation data (interpreted by the subclass)
        :param id: the animator id (auto-generated if omitted)
        :param animation_duration: the loop duration in seconds
        :type animation_duration: float
        :param running: start the animation running
        :type running: bool
        :param slider: legacy alias enabling the playback toolbar and timeline
        :type slider: bool
        :param playback: include general playback controls when embedded in X3D
        :type playback: bool
        :param playback_controls: show the playback toolbar (defaults to True);
            False hides it even when playback or the legacy slider is enabled
        :type playback_controls: bool
        :param opts: extra options
        """
        self.uuid = str(uuid.uuid4())
        if id is None:
            id = f"animation-{self.uuid}"

        animated_objects, attributes, nframes = self.get_animation_objects(animation_data, id)
        elements = list(animated_objects)
        driver = self.build_animator_group(attributes,
                                      nframes=nframes,
                                      animation_duration=animation_duration,
                                      running=running,
                                      uuid=self.uuid
                                      )
        driver[0].attrs.update({'data-playback': bool(playback_controls and (playback or slider)), 'data-frame-count': nframes})
        elements.extend(driver)

        super().__init__(elements, id=id, DEF=id, **opts)

    @classmethod
    @abc.abstractmethod
    def get_animation_objects(cls, animation_data, id) -> tuple[list[X3DObject], dict, int]:
        """
        **LLM Docstring**

        Abstract: build the `(objects, per-property attribute sets, frame count)` for the animation.

        :param animation_data: the animation data
        :param id: the animator id
        :return: `(objects, attribute_sets, nframes)`
        :rtype: tuple
        """
        ...

    @classmethod
    def build_animator_group(cls, attribute_sets, nframes, *, uuid, running=True, animation_duration=2):
        """
        **LLM Docstring**

        Build the animation driver nodes: a time sensor, an integer sequencer keyed to the
        frames, the routing between them, and the per-property animation controls.

        :param attribute_sets: the per-object property attribute sets
        :param nframes: the number of frames
        :type nframes: int
        :param uuid: the animation uuid
        :param running: start running
        :type running: bool
        :param animation_duration: the loop duration in seconds
        :type animation_duration: float
        :return: the driver nodes
        :rtype: list
        """
        key_frames = np.linspace(0, 1, nframes+1)[:-1]
        base = [
            X3DHTML.TimeSensor(id=f'animation-clock-{uuid}', DEF=f'animation-clock-{uuid}',
                               cycleInterval=animation_duration, loop=True,
                               enabled=running),
            X3DHTML.IntegerSequencer(id=f'animation-indexer-{uuid}', DEF=f'animation-indexer-{uuid}',
                                     key=key_frames,
                                     keyValue=np.arange(nframes)),
            X3DHTML.Route(
                fromField='fraction_changed', fromNode=f'animation-clock-{uuid}',
                toField='set_fraction', toNode=f'animation-indexer-{uuid}'
            )
        ]
        controls = sum((
            cls.create_animation_control(name, uuid=uuid, **opts)
            for attributes in attribute_sets
            for name,opts in attributes.items()),
            []
        )
        controls = [c for c in controls if c is not None]
        if not any(str(c.tag).lower() == 'route'
                   and c.attrs.get('fromNode') == f'animation-indexer-{uuid}' for c in controls):
            # Interpolating-only animations have no discrete index consumer.
            base = base[:1]
        return base + controls

    @classmethod
    def resolve_control_type(cls, name, values):
        """
        **LLM Docstring**

        Decide whether a property animates by discrete indexing or by interpolation (from its value sequence).

        :param name: the property name
        :param values: the per-frame values
        :return: `'indexed'` or `'interpolated'`
        :rtype: str
        """
        if np.all(values == np.arange(1, len(values)+1)):
            return 'indexed'
        else:
            return 'interpolated'

    interpolator_map = {
        ('color', 'glow'): X3DHTML.ColorInterpolator,
        ('position', 'translation'): X3DHTML.PositionInterpolator,
        ('point', 'coordinate'): X3DHTML.CoordinateInterpolator,
        ('rotation',): X3DHTML.OrientationInterpolator
    }
    @classmethod
    def resolve_interpolator_type(cls, name, values):
        """
        **LLM Docstring**

        Determine the X3D interpolator class (and frame count) for a property from its
        name and the shape/type of its values.

        :param name: the property name
        :type name: str
        :param values: the per-frame values
        :return: `(interpolator_class, nframes)`
        :rtype: tuple
        :raises ValueError: if the interpolator can't be determined
        """
        nl = name.lower()
        for k,t in cls.interpolator_map.items():
            if any(kl in nl for kl in k):
                interp_type = t
                if issubclass(interp_type, X3DHTML.PositionInterpolator):
                    values = np.asanyarray(values)
                    if values.ndim == 1:
                        nframes = len(values) // 3
                    else:
                        nframes = len(values)
                elif issubclass(interp_type, X3DHTML.OrientationInterpolator):
                    values = np.asanyarray(values)
                    if values.ndim == 1:
                        nframes = len(values) // 4
                    else:
                        nframes = len(values)
                # elif issubclass(interp_type, X3DHTML.CoordinateInterpolator):
                #    ## Ill-defined if flattened
                else:
                    nframes = len(values)
                break
        else:
            values = np.asanyarray(values)
            nframes = len(values)
            if np.issubdtype(values.dtype, np.dtype(str)):
                interp_type = X3DHTML.ColorInterpolator
            elif values.ndim == 1:
                interp_type = X3DHTML.ScalarInterpolator
            elif values.ndim == 2 and values.shape[-1] == 3:
                interp_type = X3DHTML.PositionInterpolator
            elif values.ndim == 3 and values.shape[-1] == 3:
                interp_type = X3DHTML.CoordinateInterpolator
            elif values.ndim == 2 and values.shape[-1] == 4:
                interp_type = X3DHTML.OrientationInterpolator
            else:
                raise ValueError(f"interpolator can't be determined for property {name} with shape {values.shape}")

        return interp_type, nframes

    @classmethod
    def _raf_get_color_array_interpolator(cls,
                                          *,
                                          key,
                                          keyValue,
                                          id,
                                          clockId,
                                          targetId):
        """
        **LLM Docstring**

        Build a `requestAnimationFrame`-driven JavaScript interpolator for animating a
        per-vertex color array (which X3DOM can't interpolate natively).

        :param args: the interpolator-defining arguments
        :param kwargs: interpolator options
        :return: the interpolator nodes/scripts
        """
        key = np.asanyarray(key).tolist()
        keyValue = np.asanyarray(keyValue).tolist()

        key_js = json.dumps(key)
        keyValue_js = json.dumps(keyValue)

        return X3DHTML.Script(f'''
  let keys = {key_js};
  let keyValues = {keyValue_js};
  let numPoints = keyValues[0].length;

  function interpolateColors(f) {{
    let i = 0;
    while (i < keys.length - 2 && f >= keys[i + 1]) {{
      i++;
    }}
    let k0 = keys[i], k1 = keys[i + 1];
    let t = (k1 > k0) ? (f - k0) / (k1 - k0) : 0.0;
    t = Math.max(0.0, Math.min(1.0, t));

    let parts = [];
    for (let p = 0; p < numPoints; p++) {{
      let c0 = keyValues[i][p];
      let c1 = keyValues[i + 1][p];
      parts.push(
        (c0[0] + t * (c1[0] - c0[0])).toFixed(4) + " " +
        (c0[1] + t * (c1[1] - c0[1])).toFixed(4) + " " +
        (c0[2] + t * (c1[2] - c0[2])).toFixed(4)
      );
    }}
    return parts.join(" ");
  }}

  document.addEventListener("DOMContentLoaded", function () {{
    const ts = document.getElementById("{clockId}");
    const colorNode = document.getElementById("{targetId}");
    // cycleInterval read directly off the clock (attribute is a string)
    function getCycleInterval() {{
      const raw = ts.getAttribute("cycleInterval");
      const v = parseFloat(raw);
      return v > 0 ? v : 1.0; // guard against 0/NaN -> avoids divide-by-zero
    }}

    let lastColorString = null;
    let lastElapsed = null;

    function getElapsed() {{
        const node = ts._x3domNode;
        // _vf holds the field values; elapsedTime is maintained there while running
        if (node && node._vf && typeof node._vf.elapsedTime === "number") {{
            return node._vf.elapsedTime;
        }}
        return null;
    }}

    function tick() {{
      // ts.elapsedTime is exposed on the X3DOM node once the runtime is live.
      // Before that it's undefined, so fall back to 0.
      const elapsed = getElapsed()??0;
      if (lastElapsed == elapsed) {{ requestAnimationFrame(tick); return }};
      const cycle = getCycleInterval();

      // fraction in [0,1), looping — matches loop="True"
      const f = (elapsed % cycle) / cycle;

      const colorString = interpolateColors(f);

      // skip the setAttribute when nothing changed (cheap dedupe)
      if (colorString !== lastColorString) {{
        colorNode.setAttribute("color", colorString);
        lastColorString = colorString;
      }}

      requestAnimationFrame(tick);
    }}
    requestAnimationFrame(tick);
  }});
    ''', id=id)

    @classmethod
    def get_color_array_interpolator(cls,
                                     *,
                                     key,
                                     keyValue,
                                     id,
                                     DEF,
                                     clockId,
                                     targetId):
        """
        **LLM Docstring**

        Build the color-array interpolator for animating per-vertex colors across frames.

        :param args: the interpolator-defining arguments
        :param kwargs: interpolator options
        :return: the interpolator nodes
        """
        color_driver_id = id
        driver = X3DHTML.CoordinateInterpolator(key=key, keyValue=keyValue,
                                                id=color_driver_id,
                                                DEF=color_driver_id,
                                                clockId=clockId,
                                                targetId=id+'-update')
        script = JHTML.Script(f"""(function() {{
const driver = document.getElementById("{id}");
const colorNode = document.getElementById("{targetId}");

function getInterpValue() {{
  const node = driver._x3domNode;
  if (node && node._vf && node._vf.value_changed) return node._vf.value_changed;
  return null;
}}

let lastStr = null;
function tick() {{
  requestAnimationFrame(tick);          // always re-arm
  const v = getInterpValue();
  if (!v || v.length === 0) return;

  // v is an array of x3dom SFVec3f objects (have .x/.y/.z) or arrays
  let str;
  if (typeof v[0] === "object" && "x" in v[0]) {{
    str = v.map(c => `${{c.x}} ${{c.y}} ${{c.z}}`).join(" ");
  }} else if (Array.isArray(v[0])) {{
    str = v.map(c => `${{c[0]}} ${{c[1]}} ${{c[2]}}`).join(" ");
  }} else {{
    str = v.join(" ");
  }}
  if (str === lastStr) return;
  colorNode.setAttribute("color", str);
  lastStr = str;
}}

requestAnimationFrame(tick)
// document.addEventListener("DOMContentLoaded", () => requestAnimationFrame(tick));
        }})()""", id=id+"-update")
        return [
            driver,
            script
        ]


    @classmethod
    def prep_interpolator(cls, interpolator_type, name, values, nframes, id, clock_id):
        """
        **LLM Docstring**

        Build the interpolator node (and its routing) for one animated property, keyed to
        the frames and wired to the target node.

        :param interpolator_type: the interpolator class
        :param name: the property name
        :param values: the per-frame values
        :param nframes: the number of frames
        :type nframes: int
        :param id: the target node id
        :param clock_id: the animation clock id
        :return: the interpolator nodes
        :rtype: list
        """
        target_id = id
        convert_values = True
        if interpolator_type == X3DHTML.ColorInterpolator:
            if isinstance(values[0], str) or values[0] is None:
                target_id = id + "-appearance-material"
                values = [
                    X3DOptionsSet.parse_color('black' if c is None else c)[0]
                    for c in values
                ]
            else:
                target_id = id + "-color"
                name = None
                interpolator_type = cls.get_color_array_interpolator
                values = [
                    [X3DOptionsSet.parse_color('black' if c is None else c)[0] for c in vl]
                    for vl in values
                ]
                convert_values = True
        elif interpolator_type == X3DHTML.CoordinateInterpolator:
            target_id = id + "-coord"
        if convert_values and nput.is_numeric_array_like(values):
            values = " ".join(np.round(values, 4).flatten().astype(str))
        key_frames = np.linspace(0, 1, nframes)

        iid = id + "-interpolator-" + cls.get_new_id()
        interp_obj = (
            interpolator_type(key=key_frames, keyValue=values,
                              id=iid,
                              DEF=iid,
                              clockId=f'animation-clock-{clock_id}',
                              targetId=target_id)
                if not hasattr(interpolator_type, 'id') else
            interpolator_type
        )
        return interp_obj, name, target_id

    @classmethod
    def create_animation_control(cls, name, *, id, uuid, type=None, values=None, interpolator_type=None):
        """
        **LLM Docstring**

        Build the animation control (a sequencer or interpolator, plus routing) for one
        property, choosing indexed vs interpolated animation.

        :param name: the property name
        :param id: the target node id
        :param uuid: the animation uuid
        :param type: the control type (inferred if omitted)
        :param values: the per-frame values
        :param interpolator_type: an explicit interpolator class
        :return: the control nodes
        :rtype: list
        """
        if values is None:
            if type is None:
                raise ValueError("`values` or `type` must be passed")
            return [
                X3DHTML.Route(
                    fromField='value_changed' if type == 'indexed' else 'fraction_changed',
                    fromNode=f'animation-indexer-{uuid}' if type == 'indexed' else f'animation-clock-{uuid}',
                    toField="set_"+name, toNode=id
                )
            ]
        else:
            if all(v is None for v in values): return [None]
            # if type is None:
            #     type = self.resolve_control_type(name, values)
            interpolator_type, nframes = cls.resolve_interpolator_type(name, values)
            interp_obj, name, target_id = cls.prep_interpolator(interpolator_type, name, values, nframes, id, uuid)
            if not isinstance(interp_obj, list):
                interp_obj = [interp_obj]
            if hasattr(interp_obj[0], 'id'):
                interp_id = interp_obj[0].id
            else:
                interp_id = interp_obj[0]['id']
            if not isinstance(interp_obj, list):
                interp_obj = [interp_obj]
            objs = interp_obj + [
                    X3DHTML.Route(
                        fromField='fraction_changed',
                        fromNode=f'animation-clock-{uuid}',
                        toField='set_fraction', toNode=interp_id
                    )]
            if name is not None:
                objs.append(X3DHTML.Route(
                    fromField='value_changed',
                    fromNode=interp_id,
                    toField='set_'+name, toNode=target_id
                ))
            return objs

class X3DListAnimator(X3DGenericAnimator):
    @classmethod
    def get_animation_objects(self, frames, id):
        """
        **LLM Docstring**

        Build a frame-switching animation: wrap the frames in an X3D `Switch` and animate
        its `whichChoice` by discrete index.

        :param frames: the per-frame objects
        :param id: the animator id
        :return: `(objects, attribute_sets, nframes)`
        :rtype: tuple
        """
        anim_frames = X3DSwitch(
                *frames,
                id=id+"-switch",
                DEF=id+"-switch",
                whichChoice="0"
            )
        nframes = len(anim_frames.children)
        attributes = [
            {
                'whichChoice':{'type':'indexed', 'id':id+"-switch"}
            }
        ]
        return [anim_frames], attributes, nframes

class X3DInterpolatingAnimator(X3DGenericAnimator):
    @classmethod
    def get_animation_objects(cls, object_attr_sets:dict[X3DObject, dict], id):
        """
        **LLM Docstring**

        Build an interpolating animation from a mapping of objects to their per-property
        frame values, validating a consistent frame count and resolving each property's
        target node.

        :param object_attr_sets: the `{object: {property: per_frame_values}}` mapping
        :type object_attr_sets: dict
        :param id: the animator id
        :return: `(objects, attribute_sets, nframes)`
        :rtype: tuple
        :raises ValueError: if the properties have mismatched frame counts
        """
        if isinstance(object_attr_sets, tuple) and len(object_attr_sets) == 1:
            object_attr_sets = object_attr_sets[0]
        objects = []
        att_set = []
        nframes = None
        for i,(obj,attrs) in enumerate(object_attr_sets.items()):
            objects.append(obj)
            at_list = {}
            for a,v in attrs.items():
                if nframes is None:
                    nframes = len(v)
                else:
                    nf = len(v)
                    if nframes != nf:
                        raise ValueError(f"attribute {a} has different number of frames {nf} than other attributes {nframes}")
                prop = obj.resolve_prop_attr(a)
                node = obj.get_prop_node_id(a)
                at_list[prop] = {
                    'id':node,
                    'values':obj.prep_animation_values(a, v)
                }
            att_set.append(at_list)

        return objects, att_set, nframes

    @classmethod
    def frame_diffs(cls, ref:X3DObject|X3DHTML.X3DElement, test:X3DObject|X3DHTML.X3DElement, *rest:X3DObject|X3DHTML.X3DElement):
        """
        **LLM Docstring**

        Walk several X3D object trees in parallel and find which nodes/attributes differ
        across frames, separating the static nodes from the per-node attribute changes.

        :param ref: the reference (first-frame) tree
        :param test: the second-frame tree
        :param rest: the remaining frames' trees
        :return: `(static_nodes, {node: per_frame_attribute_values})`
        :rtype: tuple
        :raises ValueError: if the trees have mismatched structure
        """
        statics = []
        changes = {}
        queue = collections.deque([(ref, test) + rest])
        # avoid bugs
        del ref
        del test
        while queue:
            trees = queue.pop()
            left = trees[0]
            rights = trees[1:]
            if isinstance(left, X3DObject):
                left_kids = left.get_children()
                right_kids = [right.get_children() for right in rights]
            else:
                left_kids = left.elems
                right_kids = [right.elems for right in rights]

            l = len(left_kids)
            for right,rk in zip(rights, right_kids):
                if l != len(rk):
                    raise ValueError(f"tree nodes have different numbers of children {l} vs {len(rk)} for  {left} and {right}")

            if l > 0:
                all_kids = [left_kids] + right_kids
                queue.extend(zip(*all_kids))

            if isinstance(left, X3DObject):
                left_attrs = left.get_interpolated_attributes()
                right_attrs = [right.get_interpolated_attributes() for right in rights]
            else:
                left_attrs = left.attrs
                right_attrs = [right.attrs for right in rights]

            attr_diffs = {}
            all_keys = {
                k
                for a in [left_attrs] + right_attrs
                for k in a.keys()
            } - {'id', 'def', 'DEF'}
            for k in all_keys:
                v = left_attrs.get(k)
                vals = [v]
                diffed = False
                for a in right_attrs:
                    v2 = a.get(k)
                    vals.append(v2)
                    if not diffed:
                        diffed = (
                                v is None and v2 is not None
                                or v2 is None and v is not None
                        )
                        if not diffed:
                            if nput.is_numeric_array_like(v):
                                if not nput.is_numeric_array_like(v2):
                                    diffed = True
                                else:
                                    diffed = np.shape(v) != np.shape(v2) or not np.allclose(v, v2)
                            elif nput.is_numeric_array_like(v2):
                                diffed = True
                            else:
                                diffed = v2 != v
                if diffed:
                    attr_diffs[k] = vals
            if len(attr_diffs) > 0:
                changes[left] = attr_diffs
            elif l == 0:
                statics.append(left)
        return statics, changes

    @classmethod
    def from_frames(cls, frames:list[X3DObject|X3DHTML.X3DElement], *, detect_meshes=True, mesh_options=None, **opts):
        """
        **LLM Docstring**

        Build an interpolating animation from a list of frame trees by diffing them:
        static content is kept as-is and only the changing attributes are animated.

        :param frames: the per-frame object trees
        :type frames: list
        :param opts: options for the animator
        :return: the animation (or the single frame if nothing changes)
        """
        frames = list(frames)
        if opts.get('mesh_mode') == 'signed_distance' and not detect_meshes:
            raise ValueError('signed_distance animation requires mesh detection')
        if not frames:
            raise ValueError('no animation frames were supplied')
        if len(frames) == 1:
            return frames[0]
        if detect_meshes:
            prepared = _prepare_x3d_mesh_animation(frames, mesh_options=mesh_options, **opts)
            if prepared is not None:
                return prepared
        static_objects, interpolated_objects = cls.frame_diffs(*frames)
        if len(interpolated_objects) == 0:
            return frames[0]
        else:
            anim = X3DInterpolatingAnimator(interpolated_objects, **opts)
            if len(static_objects) > 0:
                anim = X3DGroup(static_objects + [anim])
            return anim


# X3D primitive reconstruction and automatic mesh animation.
def _attrs(node):
    return {str(k).lower().replace('_',''):v for k,v in getattr(node,'attrs',{}).items()}


def _numbers(value, dtype=float):
    if isinstance(value,str):
        # Reject malformed numbers rather than accepting np.fromstring's prefix.
        return np.array([dtype(x) for x in value.replace(',',' ').split()],dtype=dtype)
    if dtype is int and np.any(np.asarray(value)!=np.asarray(value,dtype=int)):
        raise ValueError('X3D indices must be integers')
    return np.asarray(value,dtype=dtype).ravel()


def _rotation(value):
    value=_numbers(value)
    if value.shape!=(4,):raise ValueError('axis-angle rotations require four numbers')
    axis=value[:3];length=np.linalg.norm(axis)
    if not length:
        if value[3]:raise ValueError('nonzero rotation requires a nonzero axis')
        return np.eye(3)
    x,y,z=axis/length;c,s=np.cos(value[3]),np.sin(value[3])
    cross=np.array([[0,-z,y],[z,0,-x],[-y,x,0]])
    return np.eye(3)*c+(1-c)*np.outer(axis/length,axis/length)+s*cross


def _transform(attrs):
    def translation(value):
        result=np.eye(4);result[:3,3]=_numbers(value);return result
    center=_numbers(attrs.get('center',[0,0,0]))
    r=np.eye(4);r[:3,:3]=_rotation(attrs.get('rotation',[0,0,1,0]))
    sr=np.eye(4);sr[:3,:3]=_rotation(attrs.get('scaleorientation',[0,0,1,0]))
    scale=np.eye(4);scale[:3,:3]=np.diag(_numbers(attrs.get('scale',[1,1,1])))
    return translation(attrs.get('translation',[0,0,0]))@translation(center)@r@sr@scale@sr.T@translation(-center)


@dataclass
class X3DPrimitiveRecord:
    primitive: object
    node: object
    path: tuple
    shape_path: object
    transform: np.ndarray
    source_id: object = None
    vertices: object = None
    faces: object = None
    vertex_ids: object = None
    material: dict = field(default_factory=dict)
    metadata: dict = field(default_factory=dict)
    reason: object = None

    @property
    def supported(self):return self.primitive is not None and self.reason is None


class X3DPrimitiveDecoder:
    """Registry-based conversion skeleton, initially supporting mesh detection.

    Register a handler as ``handler(decoder, node, matrix, path, shape_path,
    material) -> X3DPrimitiveRecord``. Geometry never disappears on an unknown
    tag; strict conversion raises instead of returning an incomplete result.
    """
    handlers={}
    geometry_tags={'indexedtriangleset','triangleset','indexedfaceset','indexedquadset',
        'sphere','cylinder','cone','box','pointset','indexedlineset','lineset','text',
        'elevationgrid','extrusion','binarygeometry','buffergeometry','rectangle2d',
        'circle2d','disk2d','polyline2d','arc2d','arcclose2d','trianglefan','trianglestripset'}
    ignored={'appearance','material','color','colorrgba','normal','coordinate','texturecoordinate',
        'viewpoint','navigationinfo','environment','background','directionallight','pointlight','spotlight',
        'route','timesensor','scalarinterpolator','coordinateinterpolator','positioninterpolator',
        'orientationinterpolator','colorinterpolator','integersequencer','proximitysensor','script'}

    @classmethod
    def register(cls, tag, handler):cls.handlers[tag.lower()]=handler

    def decode(self, value, strict=False):
        roots=list(value) if isinstance(value,(list,tuple)) else [value]
        self.roots=[v.to_x3d() if hasattr(v,'to_x3d') else v for v in roots]
        self.definitions={}
        def collect(node):
            attrs=_attrs(node)
            if attrs.get('def'):self.definitions.setdefault(attrs['def'],[]).append(node)
            for child in getattr(node,'elems',()):collect(child)
        for root in self.roots:collect(root)
        self.records=[]
        for i,root in enumerate(self.roots):self._walk(root,np.eye(4),(i,),None,{},set())
        if strict and any(not r.supported for r in self.records):
            raise NotImplementedError('; '.join(str(r.reason) for r in self.records if not r.supported))
        return self.records

    def _walk(self,node,matrix,path,shape_path,material,seen):
        tag=str(getattr(node,'tag','')).lower();attrs=_attrs(node)
        if attrs.get('use'):
            refs=self.definitions.get(attrs['use'],[])
            if len(refs)!=1 or attrs['use'] in seen:
                self.records.append(self._record(node,matrix,path,shape_path,material,
                    reason='unresolved, ambiguous or cyclic USE: '+str(attrs['use'])))
                return
            return self._walk(refs[0],matrix,path,shape_path,material,seen|{attrs['use']})
        if tag in self.ignored:return
        if tag=='transform':matrix=matrix@_transform(attrs)
        if tag=='matrixtransform':
            self.records.append(self._record(node,matrix,path,shape_path,material,
                reason='MatrixTransform conversion is reserved for a future handler'));return
        if tag=='switch':
            self.records.append(self._record(node,matrix,path,shape_path,material,
                reason='Switch selection requires an explicit scene-state detector'));return
        if tag=='shape':
            shape_path=path
            material={}
            def find_material(n):
                if str(getattr(n,'tag','')).lower()=='material':material.update(_attrs(n))
                if str(getattr(n,'tag','')).lower() in ('imagetexture','movietexture','multitexture','pixeltexture'):
                    material['__textured__']=True
                for c in getattr(n,'elems',()):find_material(c)
            find_material(node)
        if tag in self.handlers:
            self.records.append(self.handlers[tag](self,node,matrix,path,shape_path,material));return
        if tag in self.geometry_tags:
            self.records.append(self._record(node,matrix,path,shape_path,material,
                reason='conversion is not yet implemented for '+tag));return
        children=getattr(node,'elems',())
        if not children and tag not in {'group','scene','x3d','staticgroup'}:
            self.records.append(self._record(node,matrix,path,shape_path,material,
                reason='unknown X3D node '+tag));return
        for i,child in enumerate(children):self._walk(child,matrix,path+(i,),shape_path,material,seen)

    def _record(self,node,matrix,path,shape_path,material,**kwargs):
        attrs=_attrs(node)
        return X3DPrimitiveRecord(None,node,path,shape_path,matrix.copy(),
            source_id=attrs.get('id',attrs.get('def')),material=dict(material),**kwargs)

    def resolve_child(self,node,tag):
        for child in getattr(node,'elems',()):
            attrs=_attrs(child)
            if attrs.get('use'):
                refs=self.definitions.get(attrs['use'],[])
                if len(refs)!=1:raise ValueError('ambiguous or missing geometric USE')
                child=refs[0]
            if str(getattr(child,'tag','')).lower()==tag:return child
        return None

    def mesh(self,node,matrix,path,shape_path,material):
        from .Primitives import Triangle
        coordinate=self.resolve_child(node,'coordinate')
        if coordinate is None:raise ValueError('mesh geometry requires Coordinate')
        vertices=_numbers(_attrs(coordinate).get('point',[])).reshape(-1,3)
        attrs=_attrs(node);tag=str(node.tag).lower()
        if tag=='triangleset':
            if len(vertices)%3:raise ValueError('TriangleSet requires complete triangles')
            faces=np.arange(len(vertices)).reshape(-1,3)
        elif tag=='indexedtriangleset':
            faces=_numbers(attrs.get('index',[]),int).reshape(-1,3)
        elif tag=='indexedquadset':
            quads=_numbers(attrs.get('index',[]),int).reshape(-1,4)
            faces=np.concatenate([quads[:,[0,1,2]],quads[:,[0,2,3]]])
        else:
            values=_numbers(attrs.get('coordindex',[]),int);polygons=[];begin=0
            for end in list(np.flatnonzero(values==-1))+[len(values)]:
                polygon=values[begin:end];begin=end+1
                if not len(polygon):continue
                if len(polygon)<3:raise ValueError('IndexedFaceSet face has fewer than three vertices')
                if np.any(polygon<0) or np.any(polygon>=len(vertices)):raise ValueError('face index out of range')
                if len(polygon)==3:polygons.append(polygon[None,:])
                else:
                    local=np.asarray(nput.triangulate_polygon(vertices[polygon])).reshape(-1,3)
                    polygons.append(polygon[local])
            faces=np.concatenate(polygons) if polygons else np.empty((0,3),int)
        vertices,faces=nput.mesh_arrays(vertices,faces)
        world=vertices@matrix[:3,:3].T+matrix[:3,3]
        ccw=attrs.get('ccw',True)
        ccw=ccw.lower()!='false' if isinstance(ccw,str) else bool(ccw)
        if (not ccw) != (np.linalg.det(matrix[:3,:3])<0):faces=faces[:,[0,2,1]]
        ids=attrs.get('data-vertex-ids',_attrs(coordinate).get('data-vertex-ids'))
        if isinstance(ids,str):ids=json.loads(ids)
        options={}
        if 'diffusecolor' in material:options['color']=_numbers(material['diffusecolor'])
        if 'transparency' in material:options['transparency']=float(material['transparency'])
        primitive=Triangle(world,indices=faces,**options)
        colors=self.resolve_child(node,'color')
        channels=3
        if colors is None:
            colors=self.resolve_child(node,'colorrgba');channels=4
        metadata={'geometry_attributes':attrs}
        raw_vertices = getattr(node, 'mesh_source_vertices', None)
        if raw_vertices is not None:
            metadata['mesh_source_vertices'] = np.asarray(raw_vertices, dtype=float)
        source = getattr(node, 'scalar_field_isosurface', None)
        if source is not None:
            metadata['scalar_field_isosurface'] = source
            metadata['scalar_field_coordinate_scale'] = node.scalar_field_coordinate_scale
        if material.get('__textured__'):
            metadata['unsupported_animation']='textured meshes need an appearance/UV correspondence handler'
        if colors is not None:
            color_values=_numbers(_attrs(colors).get('color',[])).reshape(-1,channels)
            per_vertex=attrs.get('colorpervertex',True)
            per_vertex=per_vertex.lower()!='false' if isinstance(per_vertex,str) else bool(per_vertex)
            if not per_vertex:
                metadata['unsupported_animation']='per-face colors need a face-attribute correspondence handler'
            elif len(color_values)!=len(vertices):raise ValueError('vertex colors must match coordinate count')
            metadata['vertex_colors']=color_values.tolist()
            primitive.opts['vertex_colors']=color_values
        record=self._record(node,matrix,path,shape_path,material,vertices=world,faces=faces,
                            vertex_ids=ids,metadata=metadata)
        record.primitive=primitive
        record.reason=metadata.get('unsupported_animation')
        return record

    def sphere(self,node,matrix,path,shape_path,material):
        from .Primitives import Sphere
        lengths=np.linalg.norm(matrix[:3,:3],axis=0)
        record=self._record(node,matrix,path,shape_path,material)
        if not np.allclose(matrix[:3,:3].T@matrix[:3,:3],np.eye(3)*lengths[0]**2):
            record.reason='nonuniformly transformed Sphere needs an ellipsoid/mesh handler';return record
        record.primitive=Sphere(matrix[:3,3],radius=float(_attrs(node).get('radius',1))*lengths[0])
        return record


for _tag in ('triangleset','indexedtriangleset','indexedfaceset','indexedquadset'):
    X3DPrimitiveDecoder.register(_tag,X3DPrimitiveDecoder.mesh)
X3DPrimitiveDecoder.register('sphere',X3DPrimitiveDecoder.sphere)


def x3d_to_primitives(value, *, records=False, strict=True):
    result=X3DPrimitiveDecoder().decode(value,strict=strict)
    return result if records else [r.primitive for r in result if r.supported]

# --- mesh animation ---


MESH_PLAYER = r"""
function mountComparedMesh(component) {
    const {frames, intervals, times} = component.data;
    const fields = component.scene.ownerDocument.defaultView.x3dom.fields;
    const {geometry, coordinate, normal, driver, material, color} = component.nodes;
    let lastFrame = -1, lastFaces = null, updates = 0, indexUpdates = 0;
    function vectors(values) {
        const result = new fields.MFVec3f();
        for (const v of values) result.push(new fields.SFVec3f(v[0],v[1],v[2]));
        return result;
    }
    function apply(fraction) {
        let k = 0;
        while (k+1 < times.length && times[k+1] <= fraction) k++;
        const current = frames[k], following = frames[Math.min(k+1,frames.length-1)];
        const interval = intervals[k];
        const alpha = interval && interval.interpolate ?
            Math.max(0,Math.min(1,(fraction-times[k])/(times[k+1]-times[k]))) : 0;
        const points = current.vertices.map((v,i) => {
            const w = alpha ? following.vertices[interval.next_vertices[i]] : v;
            return v.map((x,j) => x + alpha*(w[j]-x));
        });
        const normals = points.map(() => [0,0,0]);
        for (const [a,b,c] of current.faces) {
            const u=points[b].map((x,j)=>x-points[a][j]),v=points[c].map((x,j)=>x-points[a][j]);
            const n=[u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]];
            for (const i of [a,b,c]) for(let j=0;j<3;j++) normals[i][j]+=n[j];
        }
        for (const n of normals) {
            const length=Math.hypot(...n);
            if(length) for(let j=0;j<3;j++)n[j]/=length; else n[2]=1;
        }
        coordinate.setFieldValue('point',vectors(points));
        normal.setFieldValue('vector',vectors(normals));
        if(color) {
            const values=current.colors.map((v,i)=>v.map((x,j)=>x+alpha*((alpha?following.colors[interval.next_vertices[i]][j]:x)-x)));
            const parser=values[0]?.length===4?fields.MFColorRGBA:fields.MFColor;
            color.setFieldValue('color',parser.parse(values.flat().join(' ')));
        }
        const indicesChanged = lastFaces === null || current.faces.length !== lastFaces.length ||
            current.faces.some((face,i)=>face.some((v,j)=>v!==lastFaces[i][j]));
        if (lastFrame !== k && indicesChanged) {
            const index=new fields.MFInt32();
            for(const f of current.faces)index.push(f[0],f[1],f[2],-1);
            geometry.setFieldValue('coordIndex',index);
            indexUpdates++;
        }
        lastFaces=current.faces;lastFrame=k;
        const names={diffusecolor:'diffuseColor',emissivecolor:'emissiveColor',specularcolor:'specularColor',
                     transparency:'transparency',shininess:'shininess',ambientintensity:'ambientIntensity'};
        for(const [key,name] of Object.entries(names)) {
            let value=current.material[key];
            if(value===undefined)continue;
            const next=following.material[key];
            if(alpha && next!==undefined) value=Array.isArray(value)?value.map((x,j)=>x+alpha*(next[j]-x)):value+alpha*(next-value);
            if(Array.isArray(value))value=new fields.SFColor(value[0],value[1],value[2]);
            material.setFieldValue(name,value);
        }
        updates++;
        if(component.scene.runtime?.triggerRedraw)component.scene.runtime.triggerRedraw();
        return {frame:k,fraction,interpolated:alpha>0,updates,indexUpdates};
    }
    component.on(driver,'outputchange',event=>{if(event.fieldName==='value_changed')apply(Number(event.value));});
    apply(0);
    return {apply,getState:()=>({frame:lastFrame,updates,indexUpdates}),comparisons:component.data.comparisons};
}
return mountComparedMesh(component);
"""


SCALAR_FIELD_PLAYER = r"""
const evaluator = createScalarFieldIsosurfaceEvaluator(component.data);
const fields = component.scene.ownerDocument.defaultView.x3dom.fields;
let state = {fraction: null, updates: 0};
function vectors(values) {
    const result = new fields.MFVec3f();
    for (const v of values) result.push(new fields.SFVec3f(v[0], v[1], v[2]));
    return result;
}
function apply(fraction) {
    if (state.fraction === fraction) return state;
    const result = evaluator.evaluate(fraction);
    for (const [trackIndex, mesh] of result.meshes.entries()) {
        const track = component.data.tracks[trackIndex], prefix = trackIndex + '_';
        const {vertices, faces} = mesh;
        if (vertices.length > 65535) throw new RangeError('Scalar-field animation currently supports at most 65535 vertices per mesh');
        const normals = vertices.map(() => [0, 0, 0]);
        for (const [a, b, c] of faces) {
            const u = vertices[b].map((v, j) => v - vertices[a][j]);
            const v = vertices[c].map((v, j) => v - vertices[a][j]);
            const n = [u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0]];
            for (const i of [a, b, c]) for (let j = 0; j < 3; j++) normals[i][j] += n[j];
        }
        for (const n of normals) {
            const length = Math.hypot(...n);
            if (length) for (let j = 0; j < 3; j++) n[j] /= length;
            else n[2] = 1;
        }
        const geometry = component.nodes[prefix + 'geometry'];
        // Clear stale faces before shrinking a vertex pool. All updates occur
        // in the same fraction event, before the renderer's next draw.
        geometry.setFieldValue('coordIndex', new fields.MFInt32());
        component.nodes[prefix + 'coordinate'].setFieldValue('point', vectors(vertices));
        component.nodes[prefix + 'normal'].setFieldValue('vector', vectors(normals));
        const indices = new fields.MFInt32();
        for (const f of faces) indices.push(f[0], f[1], f[2], -1);
        geometry.setFieldValue('coordIndex', indices);
        const a = track.materials[result.segment], b = track.materials[result.segment + 1];
        const names = {diffusecolor:'diffuseColor', emissivecolor:'emissiveColor', specularcolor:'specularColor',
                       transparency:'transparency', shininess:'shininess', ambientintensity:'ambientIntensity'};
        for (const [key, name] of Object.entries(names)) {
            if (a[key] === undefined || b[key] === undefined) continue;
            let value = Array.isArray(a[key]) ? a[key].map((v,j) => (1-result.alpha)*v + result.alpha*b[key][j])
                                             : (1-result.alpha)*a[key] + result.alpha*b[key];
            if (Array.isArray(value)) value = new fields.SFColor(...value);
            component.nodes[prefix + 'material'].setFieldValue(name, value);
        }
    }
    state = {fraction, segment: result.segment, fieldFraction: result.alpha, updates: state.updates + 1,
             meshes: result.meshes.map(mesh => ({vertices: mesh.vertices.length, faces: mesh.faces.length}))};
    component.scene.runtime?.triggerRedraw();
    return state;
}
component.on(component.nodes.driver, 'outputchange', event => {
    if (event.fieldName === 'value_changed') apply(Number(event.value));
});
apply(0);
return {apply, getState: () => state};
"""


def _material(record):
    defaults={'diffusecolor':[.8,.8,.8],'emissivecolor':[0.,0.,0.],
              'specularcolor':[0.,0.,0.],'transparency':0.,'shininess':.2,'ambientintensity':.2}
    for key,value in record.material.items():
        if key not in defaults:continue
        if isinstance(value,str):value=[float(x) for x in value.replace(',',' ').split()]
        defaults[key]=np.asarray(value,float).tolist() if 'color' in key else float(np.asarray(value).ravel()[0])
    return defaults


def _animate_nonmesh(roots, clock_id):
    """Attach numeric field drivers to one retained raw scene tree.

    Keeping the tree intact avoids rendering children twice when a parent
    Transform and one of its descendants both need animation.
    """
    controls=[];times=np.linspace(0,1,len(roots))
    queue=[tuple(roots)]
    while queue:
        nodes=queue.pop();first=nodes[0]
        if not hasattr(first,'tag'):
            if any(node!=first for node in nodes):raise ValueError('changing non-numeric scene text is unsupported')
            continue
        if any(str(node.tag).lower()!=str(first.tag).lower() for node in nodes):
            raise ValueError('non-mesh scene structure changed')
        children=[list(getattr(node,'elems',())) for node in nodes]
        if len({len(c) for c in children})!=1:raise ValueError('non-mesh scene structure changed')
        queue.extend(zip(*children))
        names=set().union(*(node.attrs.keys() for node in nodes))-{'id','def','DEF'}
        for name in names:
            values=[node.attrs.get(name) for node in nodes]
            def same(a,b):
                if a is None or b is None:return a is b
                try:return np.shape(a)==np.shape(b) and bool(np.all(np.asarray(a)==np.asarray(b)))
                except (ValueError,TypeError):return False
            if all(same(values[0],v) for v in values[1:]):continue
            parsed=[]
            try:
                for value in values:
                    if isinstance(value,str):value=[float(x) for x in value.replace(',',' ').split()]
                    parsed.append(np.asarray(value,dtype=float).ravel())
            except (ValueError,TypeError):raise ValueError('unsupported changing X3D field '+str(name)) from None
            if len({len(v) for v in parsed})!=1:raise ValueError('non-mesh field sizes changed')
            size=len(parsed[0]);field=str(name).lower()
            if size==1:kind=X3DHTML.ScalarInterpolator
            elif size==4 and field in ('rotation','orientation','scaleorientation'):kind=X3DHTML.OrientationInterpolator
            elif size==3 and 'color' in field:kind=X3DHTML.ColorInterpolator
            elif size==3:kind=X3DHTML.PositionInterpolator
            elif field=='point' and size%3==0:kind=X3DHTML.CoordinateInterpolator
            else:raise ValueError('unsupported changing X3D field '+str(name))
            identifier=first.attrs.get('id') or first.attrs.get('DEF') or 'mesh-companion-'+uuid.uuid4().hex
            first.attrs=dict(first.attrs,id=identifier,DEF=identifier)
            driver_id='mesh-companion-driver-'+uuid.uuid4().hex
            driver=kind(id=driver_id,DEF=driver_id,
                key=' '.join(format(t,'.17g') for t in times),
                keyValue=' '.join(format(x,'.17g') for x in np.concatenate(parsed)))
            controls.extend([driver,X3DHTML.Route(fromNode=clock_id,fromField='fraction_changed',toNode=driver_id,toField='set_fraction'),
                X3DHTML.Route(fromNode=driver_id,fromField='value_changed',toNode=identifier,toField='set_'+name)])
    return X3DHTML.Group(roots[0],*controls)


def _prepare_x3d_mesh_animation(frames, *, mesh_options=None, mesh_mode=None, signed_distance_options=None, **options):
    """Return automatic field/mesh tracks, or None when no mesh is present.

    Detection currently matches mesh shapes by scene path. This is intentionally
    a replaceable policy, not a claim to recognize arbitrary scene edits.
    Source-retaining isosurfaces interpolate their fields and regenerate meshes;
    detached meshes retain the correspondence-based interpolation policy.
    Unresolved vertex correspondence holds the old geometry until the next key;
    it still updates the same mesh node, never a whole-animation Switch.
    """
    if mesh_mode not in (None, 'signed_distance'):
        raise ValueError('unknown mesh interpolation mode: ' + str(mesh_mode))
    if signed_distance_options is not None and mesh_mode != 'signed_distance':
        raise ValueError('signed_distance_options requires signed_distance animation mode')
    mesh_options={} if mesh_options is None else dict(mesh_options)
    correspondence=mesh_options.pop('correspondence','auto')
    decoder_factory=mesh_options.pop('decoder',X3DPrimitiveDecoder)
    track_key=mesh_options.pop('track_key',None)
    check_deformation=mesh_options.pop('check_deformation',True)
    atol=mesh_options.pop('atol',1e-8);rtol=mesh_options.pop('rtol',1e-7)
    if mesh_options:raise ValueError('unknown mesh options: '+', '.join(mesh_options))
    roots=[];decoded=[]
    for frame in frames:
        if isinstance(frame,(list,tuple)):frame=X3DGroup(frame)
        decoder=decoder_factory();records=decoder.decode(frame,strict=False)
        roots.append(decoder.roots[0])
        decoded.append([r for r in records if r.vertices is not None])
    if not any(decoded):
        if mesh_mode == 'signed_distance':
            raise ValueError('signed_distance animation requires closed triangle meshes')
        return None
    counts=[collections.Counter(r.source_id for r in records if r.source_id is not None) for records in decoded]
    stable_ids=set.intersection(*[{key for key,count in counter.items() if count==1} for counter in counts])
    meshes=[]
    for records in decoded:
        matched={}
        for record in records:
            key=track_key(record) if track_key is not None else (
                ('id',record.source_id) if record.source_id in stable_ids else ('path',record.path))
            if key in matched:raise ValueError('ambiguous mesh track identity; provide mesh_options[track_key]')
            matched[key]=record
        meshes.append(matched)
    paths=set(meshes[0])
    if any(set(m)!=paths for m in meshes):
        raise ValueError('mesh shape paths changed; a scene correspondence detector is required')
    def strip(node,path,removed):
        if path in removed:return None
        if not hasattr(node,'tag'):return node
        children=[strip(c,path+(i,),removed) for i,c in enumerate(getattr(node,'elems',()))]
        children=[c for c in children if c is not None]
        return type(node)(*children,**dict(node.attrs))
    stripped=[]
    for root,records in zip(roots,meshes):
        removed={r.shape_path or r.path for r in records.values()}
        stripped.append(strip(root,(0,),removed) or X3DHTML.Group())
    prefix='mesh-animation-'+uuid.uuid4().hex
    clock=X3DHTML.TimeSensor(id=prefix+'-clock',DEF=prefix+'-clock',
        cycleInterval=options.get('animation_duration',2),enabled=options.get('running',True),loop=True,
        **{'data-playback':bool(options.get('playback_controls',True) and options.get('playback',True)),'data-frame-count':len(frames)})
    body=[_animate_nonmesh(stripped,clock.attrs['id']),clock]
    times=np.linspace(0,1,len(frames))
    reports=[]
    field_data = {'fields': [], 'tracks': [], 'times': times.tolist(), 'interpolation': 'linear'}
    if mesh_mode == 'signed_distance':
        field_data['representation'] = 'signed_distance'
    field_ids = {}
    field_nodes = {}
    for track,path in enumerate(sorted(paths,key=repr)):
        records=[m[path] for m in meshes]
        for record in records:
            if record.metadata.get('unsupported_animation'):
                raise NotImplementedError(record.metadata['unsupported_animation'])
        if mesh_mode == 'signed_distance':
            from ..Zachary import MeshSignedDistanceField
            # Decoder coordinates are already in display/world units. The
            # conversion never consults any retained cube/field samples.
            for record in records:
                raw_vertices = record.metadata.get('mesh_source_vertices')
                if raw_vertices is not None:
                    record.vertices = raw_vertices @ record.transform[:3,:3].T + record.transform[:3,3]
            fields = MeshSignedDistanceField.from_meshes(
                [(record.vertices, record.faces) for record in records],
                **({} if signed_distance_options is None else signed_distance_options))
            for record, scalar_field in zip(records, fields):
                record.metadata['scalar_field_isosurface'] = scalar_field.isosurface(0.)
                record.metadata['scalar_field_coordinate_scale'] = 1.
                record.transform = np.eye(4)
        sources = [record.metadata.get('scalar_field_isosurface') for record in records]
        is_field = any(source is not None for source in sources)
        if is_field and not all(source is not None for source in sources):
            raise ValueError('an animated isosurface must retain its scalar field at every key')
        if is_field:
            for source, record in zip(sources, records):
                if 'vertex_colors' in record.metadata:
                    raise ValueError('scalar-field animation currently supports uniform materials, not per-vertex colors')
                sources[0].field.require_compatible(source.field)
                if source.interpolation != sources[0].interpolation:
                    raise ValueError('isosurface interpolation policies differ between keys')
                if source.normal_direction != sources[0].normal_direction:
                    raise ValueError('isosurface normal directions differ between keys')
                if (record.metadata['scalar_field_coordinate_scale'] != records[0].metadata['scalar_field_coordinate_scale']
                        or not np.allclose(record.transform, records[0].transform)):
                    raise ValueError('scalar-field animation requires a fixed display transform and coordinate units')
        intervals=[];comparisons=[]
        for first,second in ([] if is_field else zip(records[:-1],records[1:])):
            ids=(first.vertex_ids,second.vertex_ids) if first.vertex_ids is not None and second.vertex_ids is not None else None
            comparison=nput.compare_meshes((first.vertices,first.faces),(second.vertices,second.faces),
                vertex_ids=ids,correspondence=correspondence,atol=atol,rtol=rtol)
            comparisons.append(comparison)
            mapping={int(global_id):i for i,global_id in enumerate(comparison.vertex_maps.second)}
            full=all(int(v) in mapping for v in comparison.vertex_maps.first) and len(first.vertices)==len(second.vertices)
            indices=[mapping[int(v)] for v in comparison.vertex_maps.first] if full else []
            interpolate=comparison.correspondence!='unresolved' and full and not len(comparison.winding_changes)
            validation=None
            if interpolate and comparison.same_connectivity and check_deformation:
                validation=nput.check_mesh_deformation(first.vertices,second.vertices[indices],first.faces,
                    samples=5,check_intersections=True)
                interpolate=validation['valid']
            intervals.append({'interpolate':bool(interpolate),'next_vertices':indices,
                'correspondence':comparison.correspondence,
                'connectivity_changed':not comparison.same_connectivity,
                'topology_change_detected':comparison.topology_change_detected,
                'validation':None if validation is None else {'valid':validation['valid'],
                    'continuous_collision_certified':False}})
        key=prefix+'-'+str(track)
        first=records[0]
        if any(len(r.vertices)>65535 for r in records):
            raise ValueError('automatic mesh animation currently supports <=65535 vertices per mesh')
        material=X3DHTML.Material(id=key+'-material',DEF=key+'-material',
                                 diffuseColor=_material(first)['diffusecolor'],transparency=_material(first)['transparency'])
        coordinate=X3DHTML.Coordinate(id=key+'-coordinate',DEF=key+'-coordinate',point=first.vertices.ravel())
        normal=X3DHTML.Normal(id=key+'-normal',DEF=key+'-normal',vector=nput.mesh_vertex_normals(first.vertices,first.faces).ravel())
        faces=np.column_stack([first.faces,np.full(len(first.faces),-1)]).ravel()
        geometry=X3DHTML.IndexedFaceSet(coordinate,normal,id=key+'-geometry',DEF=key+'-geometry',
                                      coordIndex=faces,normalPerVertex=True,creaseAngle=np.pi,
                                      normalUpdateMode='none',solid=False)
        colors=[r.metadata.get('vertex_colors') for r in records]
        channels=4 if any(c and len(c[0])==4 for c in colors) else 3
        colors=[(c if c is not None else [[1.]*channels for _ in r.vertices]) for c,r in zip(colors,records)]
        if channels==4:colors=[[v+[1.] if len(v)==3 else v for v in c] for c in colors]
        has_colors=any('vertex_colors' in r.metadata for r in records)
        if has_colors:
            color_class=X3DHTML.ColorRGBA if channels==4 else X3DHTML.Color
            color=color_class(id=key+'-color',DEF=key+'-color',color=np.asarray(colors[0]).ravel())
            geometry=X3DHTML.IndexedFaceSet(coordinate,normal,color,**dict(geometry.attrs))
        shape=X3DHTML.Shape(X3DHTML.Appearance(material),geometry)
        if is_field:
            track_index = len(field_data['tracks'])
            field_indices = []
            for source in sources:
                identity = id(source.field)
                if identity not in field_ids:
                    field_ids[identity] = len(field_data['fields'])
                    field_data['fields'].append(source.field.to_animation_data())
                field_indices.append(field_ids[identity])
            field_data['tracks'].append(dict(
                fields=field_indices, isovalues=[source.isovalue for source in sources],
                normal_direction=sources[0].normal_direction,
                representation=getattr(sources[0].field, 'representation', 'scalar_field'),
                coordinate_scale=records[0].metadata['scalar_field_coordinate_scale'],
                transform=first.transform.tolist(), reverse_winding=bool(np.linalg.det(first.transform[:3,:3]) < 0),
                materials=[_material(record) for record in records]))
            field_nodes.update({str(track_index) + '_' + name: key + '-' + name
                                for name in ('geometry', 'coordinate', 'normal', 'material')})
            body.append(shape)
            continue
        driver=X3DHTML.ScalarInterpolator(id=key+'-driver',DEF=key+'-driver',key='0 1',keyValue='0 1')
        driver.mesh_animation_data={'frames':[{'vertices':r.vertices.tolist(),'faces':r.faces.tolist(),
            'material':_material(r),'colors':c} for r,c in zip(records,colors)], 'times':times.tolist(),'intervals':intervals,
            'comparisons':[{'correspondence':c.correspondence,'same_connectivity':c.same_connectivity,
                'faces_added':len(c.added_faces),'faces_removed':len(c.removed_faces),
                'winding_changes':len(c.winding_changes),'topology_change_detected':c.topology_change_detected}
                for c in comparisons]}
        driver.mesh_animation_nodes={name:key+'-'+suffix for name,suffix in
            [('geometry','geometry'),('coordinate','coordinate'),('normal','normal'),('material','material'),('driver','driver')]}
        if has_colors:driver.mesh_animation_nodes['color']=key+'-color'
        body.extend([shape,driver,X3DHTML.Route(fromNode=clock.attrs['id'],fromField='fraction_changed',
                                              toNode=key+'-driver',toField='set_fraction')])
        reports.append(comparisons)
    if field_data['tracks']:
        from ..Zachary import ScalarFieldIsosurface
        field_data['tables'] = ScalarFieldIsosurface.marching_cubes_tables()
        key = prefix + '-scalar-fields'
        driver = X3DHTML.ScalarInterpolator(id=key, DEF=key, key='0 1', keyValue='0 1')
        driver.scalar_field_animation_data = field_data
        driver.scalar_field_animation_nodes = dict(field_nodes, driver=key)
        body.extend([driver, X3DHTML.Route(fromNode=clock.attrs['id'], fromField='fraction_changed',
                                         toNode=key, toField='set_fraction')])
    result=X3DGroup(body)
    result.mesh_comparisons=reports
    return result
