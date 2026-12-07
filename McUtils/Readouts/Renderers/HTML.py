"""
HTML rendering for Jupyter and standalone pages.

* ``mode='static'``: plain elements with shared scripts collected once after the
  interface (`render_document`); good for files and for sharing.
* ``mode='widget'``: each scene uses `X3D.to_widget()` (dynamic runtime loading), which is what
  displays reliably in Jupyter outputs.

Theme tokens become CSS custom properties scoped to ``.mcr-root``.
"""

import base64
import html as _html
import os
import json

from ..Nodes import (ReadoutNode, ReadoutSection, ReadoutText, ReadoutFields, ReadoutTable,
                     ReadoutArray, ReadoutImage, ReadoutScene, ReadoutGallery, Readout,
                     ReadoutGrid, ReadoutFlex, ReadoutPanel)
from ..Views import ReadoutPlot, ReadoutEquation, ReadoutCode, ReadoutHTML, ReadoutPresML, ReadoutWidget
from ..Scenes import SceneView
from .Base import ReadoutRenderer, RenderContext, handles, is_visible, hidden_stub

__all__ = ["HTMLReadoutRenderer", "FragmentResult", "resolve_scene_view", "resolve_gallery_views"]


def resolve_scene_view(scene, aspect, theme, cache=None):
    if scene.view is not None:
        return scene.view
    key = ("view", id(scene), round(aspect, 4))
    if cache is not None and key in cache:
        return cache[key]
    src = scene.get_source()
    if src is None:
        # HTML-only X3D scenes retain their authored camera; there is no mesh to fit.
        return None
    view = SceneView.fit(src.vertices(), aspect=aspect, fov=theme.get("scene.fov"),
                         padding=theme.get("scene.padding"))
    if cache is not None:
        cache[key] = view
    return view


def resolve_gallery_views(gallery, aspect, theme, cache=None):
    """One view per item; a single shared fit when ``gallery.shared_view``."""
    scenes = [c for c in gallery.get_children() if isinstance(c, ReadoutScene)]
    if not gallery.shared_view:
        return {id(s): resolve_scene_view(s, aspect, theme, cache) for s in scenes}
    key = ("gallery_view", id(gallery), round(aspect, 4))
    if cache is not None and key in cache:
        return cache[key]
    import numpy as np
    explicit = {id(s): s.view for s in scenes if s.view is not None}
    rest = [s for s in scenes if s.view is None and s.get_source() is not None]
    views = dict(explicit)
    if rest:
        verts = np.concatenate([s.get_source().vertices() for s in rest])
        shared = SceneView.fit(verts, aspect=aspect, fov=theme.get("scene.fov"), padding=theme.get("scene.padding"))
        views.update({id(s): shared for s in rest})
    if cache is not None:
        cache[key] = views
    return views


_CSS = """
.mcr-root{{--mcr-text:{text};--mcr-muted:{muted};--mcr-primary:{primary};--mcr-accent:{accent};
 --mcr-rule:{rule};--mcr-header-fill:{header_fill};--mcr-header-text:{header_text};--mcr-stripe:{stripe};
 --mcr-bg:{background};--mcr-label:{field_label};
 font-family:{family};font-size:{body}px;line-height:1.45;color:var(--mcr-text);background:var(--mcr-bg);
 max-width:{max_width}px;margin:0 auto;padding:18px 22px;box-sizing:border-box;border-radius:8px}}
.mcr-root *{{box-sizing:border-box}}
.mcr-header{{margin-bottom:10px}}
.mcr-title{{font-size:{title}px;font-weight:650;margin:0;color:var(--mcr-primary);line-height:1.2}}
.mcr-subtitle{{color:var(--mcr-muted);margin-top:4px;font-size:{subtitle}px}}
.mcr-meta{{color:var(--mcr-muted);font-size:{caption}px;margin-top:4px}}
.mcr-section{{border-top:1px solid var(--mcr-rule);padding:6px 0 10px}}
.mcr-section>summary{{cursor:pointer;list-style:none;display:flex;align-items:baseline;gap:.45em;padding:4px 0}}
.mcr-section>summary::-webkit-details-marker{{display:none}}
.mcr-section>summary::before{{content:'\\25B8';color:var(--mcr-muted);font-size:.9em;width:.8em}}
.mcr-section[open]>summary::before{{content:'\\25BE'}}
.mcr-h{{margin:0;font-weight:620;color:var(--mcr-primary)}}
.mcr-h1{{font-size:{section}px}} .mcr-h2{{font-size:{subsection}px}} .mcr-h3{{font-size:{body}px}}
.mcr-body{{padding-left:1.25em}}
.mcr-subsection{{margin-top:6px}}
.mcr-block-title{{font-weight:600;color:var(--mcr-muted);margin:8px 0 4px;font-size:{caption}px;
 text-transform:uppercase;letter-spacing:.04em}}
.mcr-fields{{display:grid;grid-template-columns:fit-content(55%) minmax(0,1fr);gap:3px 20px;margin:4px 0 8px}}
.mcr-fields dt{{color:var(--mcr-label);min-width:0;overflow-wrap:anywhere}}
.mcr-fields dd{{margin:0;min-width:0;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}}
.mcr-mono{{font-family:{mono};font-size:.92em}}
.mcr-table-wrap{{max-height:{table_max_height}px;overflow:auto;border:1px solid var(--mcr-rule);
 border-radius:6px;display:inline-block;max-width:100%;margin:4px 0 8px}}
table.mcr-table{{border-collapse:collapse;font-size:{table}px;font-variant-numeric:tabular-nums}}
table.mcr-table th{{position:sticky;top:0;background:var(--mcr-header-fill);color:var(--mcr-header-text);
 font-weight:600;padding:5px 12px;white-space:nowrap}}
table.mcr-table td{{padding:3px 12px;border-top:1px solid var(--mcr-rule);white-space:nowrap}}
table.mcr-table tbody tr:nth-child(even){{background:var(--mcr-stripe)}}
table.mcr-table tbody tr.mcjs-selected{{outline:2px solid var(--mcr-accent);outline-offset:-2px}}
table.mcr-table tbody tr[data-mcjs-key]{{cursor:pointer}}
.mcr-r{{text-align:right}} .mcr-l{{text-align:left}} .mcr-c{{text-align:center}}
.mcr-gallery{{display:flex;flex-wrap:wrap;gap:12px;margin:6px 0}}
figure.mcr-scene{{margin:6px 0;display:inline-block;border:1px solid var(--mcr-rule);border-radius:6px;
 overflow:hidden;background:{scene_bg};vertical-align:top}}
figure.mcr-scene x3d{{display:block;border:none}}
figure.mcr-scene figcaption{{text-align:center;padding:4px 8px 6px;font-size:{scene_caption}px;
 border-top:1px solid var(--mcr-rule);background:var(--mcr-bg)}}
.mcr-text{{margin:4px 0 8px}}
.mcr-note{{color:var(--mcr-muted);font-style:italic}}
.mcr-error{{color:#B42318}}
.mcr-image{{max-width:100%}}
figure.mcr-plot{{margin:6px 0;display:inline-block;max-width:100%;vertical-align:top}}
figure.mcr-plot svg,figure.mcr-plot img{{max-width:100%;height:auto;display:block}}
figure.mcr-plot figcaption{{text-align:center;color:var(--mcr-muted);font-size:{caption}px;padding-top:2px}}
.mcr-eq{{margin:8px 0;overflow-x:auto}} .mcr-eq svg{{max-width:100%;height:auto}}
pre.mcr-code{{background:var(--mcr-stripe);border:1px solid var(--mcr-rule);border-radius:6px;padding:8px 10px;
 font-family:{mono};font-size:{caption}px;line-height:1.35;max-height:{table_max_height}px;overflow:auto;margin:4px 0 8px;
 white-space:pre}}
.mcr-cell{{display:inline-block;vertical-align:top;max-width:100%}}
.mcr-html{{margin:4px 0 8px}}
"""


class FragmentResult:
    """
    A readout rendered as an embeddable HTML fragment (no ``<html>``/``<head>``).

    :ivar html: the fragment's markup (a single ``.mcr-root`` element)
    :ivar needs: runtime requirements the host page must satisfy, e.g. ``{'x3dom'}``
    :ivar runtime: where each requirement comes from, e.g.
        ``{'x3dom': {'script': url, 'stylesheet': url}}``
    :ivar head: de-duplicated extra ``<head>`` markup some nodes ask for (strings)
    :ivar css: the stylesheet text to publish as ``mcr.css`` when rendered with ``css='stylesheet'``;
        ``None`` when the CSS is inline in ``html``
    """

    def __init__(self, html, needs=(), runtime=None, head=(), css=None):
        self.html = html
        self.needs = frozenset(needs)
        self.runtime = dict(runtime or {})
        self.head = tuple(head)
        self.css = css

    def to_dict(self):
        """JSON-able summary (everything but ``html`` and ``css`` text)."""
        return {"needs": sorted(self.needs), "runtime": self.runtime, "head": list(self.head),
                "css": "stylesheet" if self.css is not None else "inline"}

    def __repr__(self):
        return "{}({} chars, needs={})".format(type(self).__name__, len(self.html), sorted(self.needs))


class HTMLReadoutRenderer(ReadoutRenderer):
    hook_name = "readout_html"

    def render(self, node, ctx):
        from ...Jupyter.JHTML.JavaScript import JSState
        path = getattr(node,'javascript_path',None)
        with JSState.rendering(javascript_path=path):
            result = super().render(node, ctx)
        bindings = getattr(node, 'bind', None)
        native_binding = isinstance(node,(ReadoutTable,ReadoutPlot,ReadoutScene)) or (isinstance(node,ReadoutEquation) and self.mathjax)
        if result is not None and bindings and not native_binding:
            items = result if isinstance(result, list) else [result]
            result = JSState.bind_element(self.H.Div(*items), bindings)
        state = getattr(node, 'state', None)
        if state is not None:
            if not isinstance(state, JSState):
                raise TypeError('Readout state must be a JSState')
            items = result if isinstance(result, list) else ([] if result is None else [result])
            result = state.to_widget(*items, mode='widget' if self.mode == 'widget' else 'html',javascript_path=path)
        elif path is not None and result is not None:
            items = result if isinstance(result,list) else [result]
            result = self.H.Div(*items,data_mcjs_runtime=path)
        return result

    def __init__(self, style=None, mode="static", x3dom_path=None, collapsible=None, scene_size=None,
                 gallery_scene_size=None, css="inline", header=True, javascript_path=None,
                 offline=False, asset_paths=None, mathjax=False):
        """
        :param css: ``'inline'`` puts the theme ``<style>`` in the markup (the default);
            ``'stylesheet'`` leaves it out so the host page can load one shared ``mcr.css``
            (the text is `HTMLReadoutRenderer.css()`)
        :param header: show the title block of a `Readout`: ``True``, ``False``, or ``'auto'`` (only if
            the readout has a title/subtitle)
        :param mathjax: ``False`` keeps native SVG equations. ``True`` or ``'cdn'``
            uses the installed runtime's pinned MathJax dependency; a string
            supplies a different script URL/path. Offline export embeds that
            dependency, with ``asset_paths['mathjax']`` available for local assets.
        """
        super().__init__(style)
        if mode not in ("static", "widget"):
            raise ValueError("mode must be 'static' or 'widget'")
        if css not in ("inline", "stylesheet"):
            raise ValueError("css must be 'inline' or 'stylesheet'")
        if header not in (True, False, "auto"):
            raise ValueError("header must be True, False or 'auto'")
        self.mode = mode
        self.css_mode = css
        self.header = header
        self.x3dom_path = x3dom_path
        from ...Jupyter.JHTML.JavaScript import JSState
        self.javascript_path = JSState.check_javascript_path(javascript_path)
        self.offline = bool(offline)
        self.asset_paths = asset_paths
        if mathjax is None or mathjax is False:
            self.mathjax = None
        elif mathjax is True or mathjax == 'cdn':
            self.mathjax = JSState.runtime_metadata()['dependencies']['plotly_mathjax']
        elif isinstance(mathjax,str) and mathjax.strip():
            self.mathjax = JSState.check_javascript_path(mathjax)
            if self.mathjax in ('inline','cdn'):
                raise ValueError('mathjax requires a script URL/path, True, or False')
        else:
            raise ValueError('mathjax requires a script URL/path, True, or False')
        if self.offline and mode!='static':
            raise ValueError('offline is an HTML export option; live widgets need a transport')
        self.collapsible = self.theme.get("html.collapsible") if collapsible is None else collapsible
        self.scene_size = scene_size or self.theme.get("html.scene_size")
        self.gallery_scene_size = gallery_scene_size or self.theme.get("html.gallery_scene_size")
        from ...Jupyter import JHTML
        class WidgetElements:
            def __getattr__(self, name):
                return getattr(JHTML, name) if hasattr(JHTML, name) else getattr(JHTML.HTML, name)
        self.H = WidgetElements() if mode == "widget" else JHTML.HTML

    # ---- documents ------------------------------------------------------------------- #
    def css(self):
        t = self.theme
        scale = t.get("html.font_scale")
        px = {k: round(v * scale * 1.0) for k, v in t.get("sizes").items()}
        return _CSS.format(
            **{k: t.css_color(k) for k in t.get("colors")},
            family=t.get("font.family"), mono=t.get("font.mono"),
            max_width=t.get("html.max_width"), table_max_height=t.get("html.table_max_height"),
            scene_bg=t.get("scene.background"),
            **px,
        )

    def render_readout(self, readout):
        from ...Jupyter.JHTML.JavaScript import JSState
        with JSState.rendering(self.javascript_path,offline=self.offline,asset_paths=self.asset_paths):
            self._has_scenes = False
            self._has_mathjax = False
            self._head = []
            body = self.render(readout, RenderContext())
            return self._widget_runtime(body)

    def render_fragment(self, node):
        from ...Jupyter.JHTML.JavaScript import JSState
        with JSState.rendering(self.javascript_path,offline=self.offline,asset_paths=self.asset_paths):
            self._has_scenes = False
            self._has_mathjax = False
            self._head = []
            body = self.render(node, RenderContext())
            items = body if isinstance(body,list) else [body]
            style = [] if self.css_mode == "stylesheet" else [self.H.Style(self.css())]
            return self._widget_runtime(self.H.Div(*style,*items,cls='mcr-root'))

    def _widget_runtime(self, element):
        if self._has_mathjax:
            from ...Jupyter.JHTML.JavaScript import JSState
            element = JSState().to_widget(element,mode='widget' if self.mode=='widget' else 'html',
                                          javascript_path=self.javascript_path)
        if self.mode=='widget':
            from ...Jupyter.JHTML.JavaScript import JSState
            if any('data-mcjs-state' in getattr(child,'attrs',{}) for child in JSState._walk_elements(element)):
                from ...Jupyter.Apps import AppTheme
                return AppTheme.current().decorate(element)
        return element

    def runtime_info(self):
        """
        Where the X3DOM runtime comes from, for pages that load it themselves:
        ``{'script': url, 'stylesheet': url or None}``. ``x3dom_path`` must be ``None`` (the default CDN)
        or a URL; ``'local'``/``'inline'`` only make sense in standalone documents.
        """
        from ...Plots.X3DInterface import X3D
        path = self.x3dom_path
        if path is None:
            return {"script": X3D.X3DOM_JS, "stylesheet": X3D.X3DOM_CSS}
        if path in ("local", "inline"):
            raise ValueError("x3dom_path={!r} can't be used for an embedded fragment; "
                             "pass None (CDN) or the URL of a published x3dom script".format(path))
        return {"script": path, "stylesheet": None}

    def render_fragment_result(self, node):
        """
        Renders ``node`` (a `Readout` or any node) as a `FragmentResult`.
        Always uses static elements; ``mode='widget'`` renderers are rejected.
        """
        if self.mode != "static":
            raise ValueError("fragments are static HTML; use mode='static'")
        element = self.render_readout(node) if isinstance(node, Readout) else self.render_fragment(node)
        needs = set()
        runtime = {}
        if self._has_mathjax:
            needs.add('mathjax')
            runtime['mathjax'] = {'script':None if self.offline else self.mathjax,'inline':self.offline}
        if self._has_scenes:
            needs.add("x3dom")
            runtime["x3dom"] = {'script':None,'stylesheet':None,'inline':True} if self.offline else self.runtime_info()
        from ...Jupyter.JHTML.JavaScript import JSState
        with JSState.rendering(self.javascript_path,offline=self.offline,asset_paths=self.asset_paths):
            shared = JSState.resource_elements(element,javascript_path=self.javascript_path)
            replace = {getattr(el,'attrs',{}).get('id') for el in shared} - {None}
            resources = JSState.unique_resources([el for el in self._head if getattr(el,'attrs',{}).get('id') not in replace]+shared)
        for resource in resources:
            attrs = getattr(resource, 'attrs', {})
            if attrs.get('id') == 'mcutils-apps-native-js':
                needs.add('mcutils-ui')
                script = attrs.get('src')
                runtime['mcutils-ui'] = {'script': script, 'inline': script is None}
        head = [el if isinstance(el,str) else el.tostring() for el in resources]
        css = self.css() if self.css_mode == "stylesheet" else None
        return FragmentResult(element.tostring(), needs, runtime, head, css)

    def runtime_elements(self):
        H = self.H
        from ...Plots.X3DInterface import X3D
        path = self.x3dom_path
        local = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                             "Jupyter", "resources", "x3dom-full.js")
        if path is None:
            return [H.Link(rel="stylesheet", href=X3D.X3DOM_CSS), H.Script(src=X3D.X3DOM_JS)]
        if path == "local":
            return [H.Script(src="file://" + local)]
        if path == "inline":
            with open(local, encoding="utf-8") as f:
                return [H.Script(f.read().replace("</script", "<\\/script"))]
        return [H.Script(src=path)]

    def render_document(self, readout):
        from ...Jupyter.JHTML.JavaScript import JSState
        with JSState.rendering(self.javascript_path,offline=self.offline,asset_paths=self.asset_paths):
            return self._render_document(readout)

    def _render_document(self, readout):
        from ...Jupyter.JHTML.JavaScript import JSState
        H = self.H
        body = self.render_readout(readout)
        viewport=H.Meta(name='viewport')
        # `content` is also a CSS property in JHTML; set the actual Meta attribute.
        viewport.attrs=dict(viewport.attrs,content='width=device-width, initial-scale=1')
        head = [H.Meta(charset="utf-8"), viewport,
                H.Title(readout.title or "Readout"),
                H.Style("html,body{margin:0;background:#F6F8FA} body{padding:16px 0}")]
        shared = JSState.resource_elements(body,javascript_path=self.javascript_path)
        replace = {getattr(el,'attrs',{}).get('id') for el in shared} - {None}
        resources = [el for el in self._head if getattr(el,'attrs',{}).get('id') not in replace]+shared
        if self._has_scenes and self.mode=='static' and not self.offline:
            resources += self.runtime_elements()
        footer = []
        for el in JSState.unique_resources(resources):
            if getattr(el,'tag',None)=='script' or (isinstance(el,str) and el.lstrip().startswith('<script')):
                footer.append(H.RawHTML(el) if isinstance(el,str) else el)
            else:
                head.append(H.RawHTML(el) if isinstance(el,str) else el)
        return "<!DOCTYPE html>\n" + H.Html(H.Head(*head),H.Body(body,*footer),lang='en').tostring()

    # ---- nodes ------------------------------------------------------------------------- #
    def _children(self, node, ctx):
        out = []
        for c in node.get_children():
            res = self.render(c, ctx.child(c))
            if res is None:
                continue
            out.extend(res if isinstance(res, list) else [res])
        return out

    @handles(Readout)
    def render_root(self, node, ctx):
        H = self.H
        header = []
        if self.header is not False:
            if self.header is True or node.title:
                header.append(H.Div(node.title or "Readout", cls="mcr-title"))
            if node.subtitle:
                header.append(H.Div(node.subtitle, cls="mcr-subtitle"))
            if node.units is not None:
                labels = [f"{q}: {self.theme.get_unit_label(u)}" for q, u in node.units.units.items() if u is not None]
                if labels:
                    header.append(H.Div("Units — " + ", ".join(labels), cls="mcr-meta"))
        style = [] if self.css_mode == "stylesheet" else [H.Style(self.css())]
        head_div = [H.Div(*header, cls="mcr-header")] if header else []
        return H.Div(*style, *head_div, *self._children(node, ctx), cls="mcr-root", id="mcr-" + node.id, style=node.style)

    @handles(ReadoutSection)
    def render_section(self, node, ctx):
        H = self.H
        stub = hidden_stub(node, self.theme)
        if not is_visible(node) and stub is None:
            return None
        level = min(max(ctx.depth, 1), 3)
        heading = H.Span(node.title or node.id, cls=f"mcr-h mcr-h{level}")
        kids = [H.P(stub, cls="mcr-text mcr-note mcr-stub")] if stub else self._children(node, ctx)
        body = H.Div(*kids, cls="mcr-body")
        cls = "mcr-section" if level == 1 else "mcr-section mcr-subsection"
        if self.collapsible:
            return H.Details(H.Summary(heading), body, cls=cls, open=True, id=f"mcr-{ctx.path_string.replace('/', '-')}", style=node.style)
        return H.Div(H.Div(heading), body, cls=cls, style=node.style)

    @handles(ReadoutText)
    def render_text(self, node, ctx):
        cls = "mcr-text" + {"note": " mcr-note", "error": " mcr-error"}.get(node.role, "")
        return self.H.P(str(node.text), cls=cls, style=node.style)

    def _block_title(self, node):
        return [self.H.Div(node.title, cls="mcr-block-title")] if node.title else []

    @handles(ReadoutFields)
    def render_fields(self, node, ctx):
        H = self.H
        items = []
        for f in node.data:
            mono = f.quantity in ("identifier", "path")
            items.append(H.Dt(f.label, title=f.description) if f.description else H.Dt(f.label))
            items.append(H.Dd(f.format(self.theme), cls="mcr-mono" if mono else None))
        return self._block_title(node) + [H.Dl(*items, cls="mcr-fields")]

    @handles(ReadoutTable)
    def render_table(self, node, ctx):
        H = self.H
        data = node.data
        aligns = ["mcr-r" if c.align == "right" else "mcr-l" for c in data.columns]
        head = H.Thead(H.Tr(*[H.Th(h, cls=a) for h, a in zip(data.headers(self.theme), aligns)]))
        rows = [H.Tr(*[H.Td(v, cls=a) for v, a in zip(r, aligns)]) for r in data.format_rows(self.theme)]
        table = H.Table(head, H.Tbody(*rows), cls="mcr-table")
        if node.bind:
            from ...Jupyter.JHTML.JavaScript import JSState, _json_value
            if not node.row_key:
                raise ValueError('A bound ReadoutTable requires row_key for stable row identity')
            keys = [_json_value(value) for value in data[node.row_key].values]
            if any(key is None or isinstance(key, (dict, list, bool)) for key in keys):
                raise ValueError('Table row keys must be non-null strings or numbers')
            if len(set(keys)) != len(keys):
                raise ValueError('Table row keys must be unique')
            for row, key in zip(rows, keys):
                row.attrs = dict(row.attrs, **{'data-mcjs-key': json.dumps(key), 'tabindex': '0'})
            table = JSState.bind_element(table, node.bind, adapter='table')
        return self._block_title(node) + [H.Div(table, cls="mcr-table-wrap")]

    @handles(ReadoutArray)
    def render_array(self, node, ctx):
        if not node.display:
            return None
        from .Base import array_preview
        table, summary = array_preview(node.data, self.theme)
        out = self._block_title(node) + [self.H.P(summary, cls="mcr-text mcr-note")]
        if table is not None:
            out.append(self.render_table(ReadoutTable(table), ctx)[-1])
        return out

    @handles(ReadoutImage)
    def render_image(self, node, ctx):
        H = self.H
        data, ctype = node.get_image()
        if isinstance(data, str):
            data = data.encode()
        src = f"data:{ctype};base64," + base64.b64encode(data).decode()
        kids = [H.Img(src=src, cls="mcr-image")]
        if node.caption:
            kids.append(H.Figcaption(node.caption))
        return H.Figure(*kids, cls="mcr-scene")

    def _scene_element(self, node, ctx, size, view=None):
        H = self.H
        w, h = size
        src = node.get_source()
        if view is None and src is not None:
            view = resolve_scene_view(node, w / h, self.theme, ctx.cache)
        x3d = node.get_html(view)
        if x3d is None:
            x3d = src.to_x3d(view=view, width=w, height=h, background=self.theme.get("scene.background"))
        else:
            x3d.opts["width"] = w
            x3d.opts["height"] = h
        # A report can contain many static and animated molecular scenes. The
        # native viewer owns mounting, teardown and context release for each.
        x3d.visibility_loading = bool(self.theme.get("scene.visibility_loading", True))
        self._has_scenes = True
        if self.mode == "widget":
            elem = x3d.to_widget()
        elif (getattr(x3d, 'components', ()) or x3d.has_playback()
              or getattr(x3d, 'visibility_loading', False)):
            # Keep controls and optional visibility loading in standalone reports.
            # render_document supplies the shared X3DOM runtime in the head.
            elem = x3d.to_widget(dynamic_loading=False, include_resources=False)
        else:
            elem = x3d.to_x3d()
        kids = [elem]
        cap = node.format_caption(self.theme)
        if cap:
            kids.append(H.Figcaption(cap))
        result = H.Figure(*kids, cls="mcr-scene", style=f"width:{w + 2}px;max-width:100%;",data_mcr_scene_size=json.dumps([w,h]))
        if node.bind:
            from ...Jupyter.JHTML.JavaScript import JSState
            result = JSState.bind_element(result, node.bind, adapter='x3d')
        return self._layout_root(result,ctx.extra['app_theme']) if 'app_theme' in ctx.extra else result

    @handles(ReadoutScene)
    def render_scene(self, node, ctx):
        return self._scene_element(node, ctx, self.scene_size)

    @handles(ReadoutPlot)
    def render_plot(self, node, ctx):
        H = self.H
        graphics = node.get_graphics()
        figure = getattr(graphics, 'figure', graphics)
        if node.interactive is not False and getattr(figure, '_js_adapter', None) == 'plotly':
            body = figure.to_jhtml(bind=node.bind)
            kids = [body]
            if node.caption:
                kids.append(H.Figcaption(node.caption))
            return self._block_title(node) + [H.Figure(*kids, cls='mcr-plot')]
        if node.bind:
            raise ValueError('Bound ReadoutPlot requires an interactive Plotly figure')
        try:
            body = H.RawHTML(node.to_svg())
        except Exception:
            body = H.Img(src="data:image/png;base64," + base64.b64encode(node.to_png()).decode())
        kids = [body]
        if node.caption:
            kids.append(H.Figcaption(node.caption))
        return self._block_title(node) + [H.Figure(*kids, cls="mcr-plot")]

    @handles(ReadoutEquation)
    def render_equation(self, node, ctx):
        H = self.H
        if self.mathjax:
            from ...Jupyter.JHTML.JavaScript import JSState
            self._has_mathjax = True
            element = H.Div(r'\['+node.latex()+r'\]',cls='mcr-eq',data_latex=node.latex(),
                            style={'font-size':str(node.fontsize)+'px'})
            return JSState.bind_element(element,node.bind,adapter='mathjax',options={'script':self.mathjax})
        color = "#" + self.theme.color("text").lstrip("#")
        return H.Div(H.RawHTML(node.to_svg(color=color)), cls="mcr-eq", title=node.latex(),
                     data_latex=node.latex())

    @handles(ReadoutCode)
    def render_code(self, node, ctx):
        return self._block_title(node) + [self.H.Pre(node.display_text(), cls="mcr-code")]

    @handles(ReadoutHTML)
    def render_html(self, node, ctx):
        self._head.extend(node.head)
        from ...Jupyter.Apps.Interfaces import Component
        if isinstance(node,ReadoutWidget) and isinstance(node.element,Component):
            from ...Jupyter.Apps import AppTheme
            app_theme = AppTheme(node.element.ui_theme or AppTheme.current().name)
            key = ('app-theme',app_theme.name)
            if self.mode == 'static' and key not in ctx.cache:
                ctx.cache[key]=True
                self._head.extend(app_theme.resources())
        el = node.get_element(mode=self.mode)
        if isinstance(node, ReadoutWidget) and self.mode == 'static':
            from ...Jupyter.JHTML import JHTML, ActiveHTMLWrapper
            if not isinstance(el,(str,JHTML.HTML.XMLElement)) and not hasattr(el,'tostring'):
                if node.fallback is not None:
                    return self.render(node.fallback,ctx)
                return self.H.P((node.title or 'Interactive widget')+' requires a live Python kernel.',
                                cls='mcr-note',data_requires_kernel='true')
        if isinstance(el,str):
            el = self.H.RawHTML(el)
        return self._block_title(node)+[self.H.Div(el,cls='mcr-html')]

    def _app_theme(self, node, ctx):
        from ...Jupyter.Apps import AppTheme
        theme = AppTheme(node.ui_theme) if getattr(node,'ui_theme',None) is not None else ctx.extra.get('app_theme',AppTheme.current())
        key = ('app-theme',theme.name)
        if key not in ctx.cache:
            ctx.cache[key] = True
            if self.mode == 'static':
                self._head.extend(theme.resources())
        return theme

    def _layout_child(self, child, ctx, theme):
        from ...Jupyter.Apps import AppTheme
        with AppTheme.rendering(theme):
            result = self.render(child,ctx.child(child,app_theme=theme))
        return result if isinstance(result,list) else [result] if result is not None else []

    def _layout_root(self, body, theme):
        if self.mode == 'widget':
            return theme.decorate(body)
        return theme.component('root',body,mode=self.mode,cls=['mcui-root','mcui-'+theme.name])

    @handles(ReadoutGrid)
    def render_grid(self, node, ctx):
        from ...Jupyter.Apps import Grid
        theme = self._app_theme(node,ctx)
        cells = []
        for child, placement, attrs in node.cells:
            attrs = theme.attrs(attrs)
            style = dict(attrs.pop('style',{}),**Grid.Item.get_grid_styles(**placement))
            style.setdefault('min-width',0)
            cells.append(self.H.Div(*self._layout_child(child,ctx,theme),style=style,**attrs))
        style = dict(node.style,**Grid.get_grid_styles(**node.grid_options))
        attrs=theme.attrs(node.html_attrs)
        attrs.setdefault('id','mcr-grid-'+node.id)
        body = theme.component('grid',*cells,mode=self.mode,style=style,**attrs)
        if node.collapse_below is not None or node.responsive:
            body = self.H.Div(self.H.Style(Grid.responsive_css(attrs['id'],node.collapse_below,node.responsive,node.container)),body,
                              style={'container-type':'inline-size'} if node.container else {})
        return self._layout_root(body,theme)

    @handles(ReadoutFlex)
    def render_flex(self, node, ctx):
        from ...Jupyter.Apps import Flex
        theme = self._app_theme(node,ctx)
        style = dict(node.style,**Flex.get_flex_styles(**node.flex_options))
        style.setdefault('min-width',0)
        if node.gap is not None:style['gap']=node.gap
        cells=[]
        for child,placement,attrs in node.cells:
            attrs=theme.attrs(attrs)
            item_style=dict(attrs.pop('style',{}),**Flex.Item.get_flex_styles(**placement))
            item_style.setdefault('min-width',0)
            cells.append(self.H.Div(*self._layout_child(child,ctx,theme),style=item_style,**attrs))
        return self._layout_root(theme.component('flex',*cells,mode=self.mode,style=style,**theme.attrs(node.html_attrs)),theme)

    @handles(ReadoutPanel)
    def render_panel(self, node, ctx):
        theme = self._app_theme(node,ctx)
        prefix = 'mcui-' if theme.name == 'native' else ''
        def content(child):
            if type(child) is ReadoutSection and child.title is None:
                return [item for nested in child.children for item in self._layout_child(nested,ctx.child(child),theme)]
            return self._layout_child(child,ctx,theme)
        parts=[]
        if node.header is not None:parts.append(theme.component('panel-header',*content(node.header),mode=self.mode,cls=prefix+'card-header'))
        if node.title:parts.append(theme.component('panel-header',node.title,mode=self.mode,cls=prefix+'card-header'))
        parts.append(theme.component('panel-body',*[item for child in node.body for item in content(child)],mode=self.mode,cls=prefix+'card-body'))
        if node.footer is not None:parts.append(theme.component('panel-footer',*content(node.footer),mode=self.mode,cls=prefix+'card-footer'))
        attrs = theme.attrs(node.html_attrs)
        from ...Jupyter.JHTML import JHTML
        attrs['cls'] = JHTML.manage_class(attrs.get('cls')) + [prefix+'card']
        return self._layout_root(theme.component('panel',*parts,mode=self.mode,style=node.style,**attrs),theme)

    @handles(ReadoutPresML)
    def render_presml(self, node, ctx):
        fb = node.get_fallback()
        return self.render(fb, ctx)

    @handles(ReadoutGallery)
    def render_gallery(self, node, ctx):
        H = self.H
        w, h = self.gallery_scene_size
        views = resolve_gallery_views(node, w / h, self.theme, ctx.cache)
        items = []
        for c in node.get_children():
            if isinstance(c, ReadoutScene):
                items.append(self._scene_element(c, ctx.child(c), (w, h), views.get(id(c))))
            else:
                res = self.render(c, ctx.child(c))
                if res is not None:
                    res = res if isinstance(res, list) else [res]
                    items.append(H.Div(*res, cls="mcr-cell", style=f"width:{w + 2}px"))
        style = None
        if node.columns is not None:
            import operator
            columns = operator.index(node.columns)
            if columns < 1:
                raise ValueError("ReadoutGallery.columns must be a positive integer")
            # Treat the requested count as the maximum number of columns.
            # Fixed max-content tracks otherwise force molecular galleries
            # beyond narrow report columns and mobile viewports.
            cell_width = w + 2
            style = {"display": "grid", "width": "100%",
                     "max-width": f"{columns*cell_width + (columns-1)*12}px",
                     "grid-template-columns": f"repeat(auto-fit, minmax(min(100%, {cell_width}px), 1fr))"}
        return self._block_title(node) + [H.Div(*items, cls="mcr-gallery", style=style)]
