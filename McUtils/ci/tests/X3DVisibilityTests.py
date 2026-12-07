"""Opt-in X3DOM viewport loading, including real renderer disposal and remounting."""

import inspect
import json
import os
from pathlib import Path
import unittest

from McUtils.Jupyter import JHTML, X3DHTML
from McUtils.Jupyter.JHTML import JSState, JSVar
from McUtils.Plots import Graphics3D, X3D, X3DComponent, X3DSphere
from McUtils.Readouts import ReadoutScene
from McUtils.Readouts.Renderers.HTML import HTMLReadoutRenderer


class X3DVisibilityTests(unittest.TestCase):
    def test_default_and_per_export_override_have_separate_caches(self):
        scene = X3D(X3DSphere([0, 0, 0], 1))
        eager = scene.to_widget()
        lazy = scene.to_widget(visibility_loading=True)
        self.assertEqual(lazy.tag, 'mcutils-x3d-visibility')
        self.assertNotEqual(eager.tag, lazy.tag)
        self.assertIs(scene.to_widget(), eager)
        self.assertIs(scene.to_widget(visibility_loading=True), lazy)
        self.assertNotIn('iframe', lazy.tostring())

    def test_constructor_and_document_export_keep_scene_in_template(self):
        scene = X3D(X3DSphere([0, 0, 0], 1), visibility_loading=True, width=420, height=280)
        widget = scene.to_widget()
        self.assertEqual(widget.elems[0].tag, 'template')
        self.assertEqual(widget.elems[1].elems, ())
        self.assertIn('420px', widget.tostring())
        self.assertEqual(scene.to_widget(visibility_loading=False).tag, 'figure')
        document = scene.to_html()
        self.assertIn('mcutils-x3d-visibility', document.tostring())
        self.assertNotIn('mcutils-x3d-visibility', scene.to_html(visibility_loading=False).tostring())

    def test_graphics_backend_forwards_the_flag(self):
        graphic = Graphics3D(backend='x3d', subplot_kw={'visibility_loading': True})
        self.assertTrue(graphic.figure.visibility_loading)
        self.assertTrue(graphic.figure.to_x3d().visibility_loading)
        self.assertEqual(graphic.figure.to_widget().tag, 'mcutils-x3d-visibility')

    def test_offline_export_finds_x3dom_inside_template(self):
        scene = X3D(X3DSphere([0, 0, 0], 1), visibility_loading=True)
        with JSState.rendering(offline=True):
            widget = scene.to_widget()
            resources = JSState.resource_elements([widget])
        self.assertTrue(any(resource.attrs.get('id') == 'mcutils-x3dom-js' for resource in resources))
        self.assertEqual(widget.attrs['data-x3d-resources'], '[]')

    def test_static_readouts_preserve_the_visibility_lifecycle(self):
        scene = X3D(X3DSphere([0, 0, 0], 1), visibility_loading=True)
        fragment = HTMLReadoutRenderer().render_fragment_result(ReadoutScene(html=scene))
        self.assertIn('mcutils-x3d-visibility', fragment.html)
        self.assertIn('<template>', fragment.html)
        self.assertEqual(fragment.needs, frozenset({'x3dom'}))

    def test_visible_binding_and_state_live_outside_the_inert_template(self):
        visible = JSVar('visible', initial=False, kind='boolean')
        scene = X3D(X3DSphere([0, 0, 0], 1), visibility_loading=True,
                    bind={'visible': visible}, state=JSState(visible))
        scope = scene.to_widget()
        slot = scope.elems[0]
        self.assertEqual(scope.tag, 'mcui-state')
        self.assertEqual(slot.tag, 'mcutils-x3d-visibility')
        self.assertEqual(json.loads(slot.attrs['data-mcjs-bind'])['adapter'], 'dom')
        self.assertNotIn('data-mcjs-state', slot.elems[0].attrs)

    def test_xite_reports_unsupported_lifecycle_explicitly(self):
        scene = X3D(use_xite=True, visibility_loading=True)
        with self.assertRaisesRegex(NotImplementedError, 'X3DOM'):
            scene.to_widget()
        self.assertIsNotNone(scene.to_widget(visibility_loading=False))


@unittest.skipUnless(os.environ.get('MCUTILS_TEST_EXTRAS') == '1',
                     'optional browser dependencies; set MCUTILS_TEST_EXTRAS=1')
class X3DVisibilityBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise unittest.SkipTest('Playwright is an optional browser test dependency')
        cls.x3dom_js = Path(inspect.getfile(X3DHTML)).parent / 'resources/x3dom-full.js'
        cls.playwright = sync_playwright().start()
        options = {'headless': True}
        if os.environ.get('MCUTILS_BROWSER_CHANNEL'):
            options['channel'] = os.environ['MCUTILS_BROWSER_CHANNEL']
        cls.browser = cls.playwright.chromium.launch(**options)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self):
        self.page = self.browser.new_page(viewport={'width': 900, 'height': 650})
        self.errors = []
        self.page.on('pageerror', lambda error: self.errors.append(str(error.stack)))
        self.page.route('https://www.x3dom.org/download/**', self.x3dom_route)

    def x3dom_route(self, route):
        if route.request.url.endswith('.js'):
            route.fulfill(path=str(self.x3dom_js), content_type='application/javascript')
        else:
            route.fulfill(body='', content_type='text/css')

    def tearDown(self):
        self.page.close()
        self.assertEqual(self.errors, [])

    @staticmethod
    def scene(name, **options):
        component = X3DComponent(JHTML.Button('Count', **{'data-count': ''}), script="""
window.mounts = (window.mounts || 0) + 1;
component.on(component.query('[data-count]'), 'click', () => { window.clicks = (window.clicks || 0) + 1; });
component.onDispose(() => { window.disposals = (window.disposals || 0) + 1; });
return component;
""", id=name + '-controls')
        return X3D(X3DSphere([0, 0, 0], 1), id=name, width=400, height=280,
                   visibility_loading=True, components=[component], **options)

    def load(self, *scenes):
        elements = []
        for scene in scenes:
            elements.extend([scene.to_widget(), JHTML.Div(style={'height': '900px'})])
        html = JHTML.HTML.Html(JHTML.HTML.Body(*elements)).tostring()
        self.page.set_content(html, wait_until='domcontentloaded')

    def ready(self, name):
        self.page.wait_for_function("name => document.getElementById(name)?.querySelector('x3d')?.runtime?.isReady === true", arg=name)
        self.page.wait_for_function("name => !!document.getElementById(name + '-controls')?.controller", arg=name)

    def test_only_visible_scenes_render_and_repeated_scrolls_release_contexts(self):
        self.load(self.scene('first'), self.scene('second'))
        self.ready('first')
        self.assertEqual(self.page.locator('x3d').count(), 1)
        self.assertEqual(self.page.locator('iframe').count(), 0)
        for name in ['second', 'first', 'second', 'first']:
            self.page.locator('[data-count]').click()
            self.page.evaluate("""() => {
const scene=document.querySelector('x3d');
window.oldGL=scene.context; window.oldCanvas=scene.runtime.canvas;
window.oldController=document.querySelector('.mcutils-x3d-component').controller;
}""")
            target = self.page.locator('mcutils-x3d-visibility').nth(0 if name == 'first' else 1)
            target.scroll_into_view_if_needed()
            self.ready(name)
            self.page.wait_for_function('oldGL.isContextLost() && oldCanvas.doc === null && oldController.disposed')
            self.assertEqual(self.page.locator('x3d').count(), 1)
            self.assertEqual(self.page.evaluate('x3dom.canvases.length'), 1)
        self.assertEqual(self.page.evaluate('window.clicks'), 4)
        self.assertEqual(self.page.evaluate('window.disposals'), 4)
        self.assertEqual(self.page.evaluate('window.mounts'), 5)

    def test_background_bindables_survive_until_renderer_shutdown(self):
        from McUtils.Plots import X3DScene
        scene = self.scene('only')
        scene.children = (X3DScene(*scene.children, background='white'),)
        self.load(scene)
        self.ready('only')
        self.page.evaluate("window.oldGL=document.querySelector('x3d').context; document.querySelector('mcutils-x3d-visibility').hidden=true")
        self.page.wait_for_function('x3dom.canvases.length === 0 && oldGL.isContextLost()')
        self.assertEqual(self.page.locator('x3d').count(), 0)

    def test_gallery_replacement_unloads_before_opening_new_contexts(self):
        from McUtils.Readouts import Readout, ReadoutGallery
        self.page.set_viewport_size({'width': 1440, 'height': 1100})
        warnings = []
        self.page.on('console', lambda message: warnings.append(message.text)
                     if 'Too many active WebGL contexts' in message.text else None)
        # Keep references so garbage collection cannot hide capability-probe leaks.
        self.page.evaluate("""() => {
window.galleryContexts=[];
const getContext=HTMLCanvasElement.prototype.getContext;
HTMLCanvasElement.prototype.getContext=function(kind,...options) {
 const gl=getContext.call(this,kind,...options);
 if(gl && /webgl/.test(kind) && !galleryContexts.includes(gl)) galleryContexts.push(gl);
 return gl;
};
}""")
        scenes = [ReadoutScene(html=self.scene('gallery-' + str(i))) for i in range(15)]
        report = Readout(ReadoutGallery(*scenes, columns=3, shared_view=False))
        self.page.set_content(report.to_html(offline=True, x3dom_path='inline', scene_size=(350, 280)))
        viewers = self.page.locator('mcutils-x3d-visibility')
        for index in [0, 7, 14, 0, 14, 0, 7, 14]:
            viewers.nth(index).scroll_into_view_if_needed()
            self.ready('gallery-' + str(index))
            self.page.wait_for_timeout(450)
            self.assertLessEqual(self.page.locator('x3d').count(), 12)
        viewers.evaluate_all('elements => elements.forEach(element => element.hidden = true)')
        self.page.wait_for_function('x3dom.canvases.length === 0')
        self.assertEqual(self.page.locator('x3d').count(), 0)
        self.assertTrue(self.page.evaluate('galleryContexts.every(gl=>gl.isContextLost())'))
        self.assertEqual(warnings, [])

    def test_shutdown_may_clear_the_runtime_canvas(self):
        self.load(self.scene('only'))
        self.ready('only')
        self.page.evaluate("""() => {
const scene=document.querySelector('x3d'), canvas=scene.runtime.canvas, doc=canvas.doc;
window.oldGL=scene.context;
const shutdown=doc.shutdown;
doc.shutdown=function(gl) { shutdown.call(this,gl); scene.runtime.canvas=null; };
document.querySelector('mcutils-x3d-visibility').hidden=true;
}""")
        self.page.wait_for_function('x3dom.canvases.length === 0 && oldGL.isContextLost()')
        self.assertEqual(self.page.locator('x3d').count(), 0)

    def test_already_lost_context_can_be_unloaded_and_remounted(self):
        self.load(self.scene('only'))
        self.ready('only')
        self.page.evaluate("""() => {
const gl=document.querySelector('x3d').context;
gl.getExtension('WEBGL_lose_context').loseContext();
document.querySelector('mcutils-x3d-visibility').hidden=true;
}""")
        self.page.wait_for_function('x3dom.canvases.length === 0')
        self.assertEqual(self.page.locator('x3d').count(), 0)
        self.page.evaluate("document.querySelector('mcutils-x3d-visibility').hidden=false")
        self.ready('only')

    def test_shader_program_aliases_are_released_once(self):
        self.load(self.scene('only'))
        self.ready('only')
        self.page.evaluate("""() => {
const scene=document.querySelector('x3d'), cache=scene.runtime.canvas.gl.cache;
const shader=Object.values(cache.shaders).find(shader=>shader.program);
if (!shader) throw new Error('No rendered shader available for alias test');
cache.shaders.mcutilsAlias=shader;
document.querySelector('mcutils-x3d-visibility').hidden=true;
}""")
        self.page.wait_for_function('x3dom.canvases.length === 0')
        self.assertEqual(self.page.locator('x3d').count(), 0)

    def test_css_hiding_and_document_visibility_unload_and_reload(self):
        self.load(self.scene('only'))
        self.ready('only')
        self.page.evaluate("document.querySelector('mcutils-x3d-visibility').style.visibility = 'hidden'")
        self.page.wait_for_function('x3dom.canvases.length === 0')
        self.assertEqual(self.page.locator('x3d').count(), 0)
        self.page.evaluate("document.querySelector('mcutils-x3d-visibility').style.visibility = 'visible'")
        self.ready('only')
        self.page.evaluate("""() => {
Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});
document.dispatchEvent(new Event('visibilitychange'));
}""")
        self.page.wait_for_function('x3dom.canvases.length === 0')
        self.page.evaluate("delete document.hidden; document.dispatchEvent(new Event('visibilitychange'))")
        self.ready('only')

    def test_detach_and_reinsert_same_placeholder_releases_and_restarts(self):
        self.load(self.scene('only'))
        self.ready('only')
        self.page.evaluate("""() => {
window.slot = document.querySelector('mcutils-x3d-visibility');
window.oldGL = document.querySelector('x3d').context;
window.oldController = document.querySelector('.mcutils-x3d-component').controller;
slot.remove();
}""")
        self.page.wait_for_function('x3dom.canvases.length === 0 && oldGL.isContextLost() && oldController.disposed')
        self.page.evaluate('document.body.prepend(slot)')
        self.ready('only')
        self.page.locator('[data-count]').click()
        self.assertEqual(self.page.evaluate('window.clicks'), 1)
        self.assertEqual(self.page.evaluate('window.mounts'), 2)

    def test_pending_resource_load_cannot_mount_a_hidden_scene(self):
        pending = []
        self.page.unroute('https://www.x3dom.org/download/**')
        def route_resource(route):
            if route.request.url.endswith('.js'):
                pending.append(route)
            else:
                route.fulfill(body='', content_type='text/css')
        self.page.route('https://www.x3dom.org/download/**', route_resource)
        with self.page.expect_request(lambda request: request.url.endswith('.js')):
            self.load(self.scene('only'))
        self.page.wait_for_function("document.querySelector('mcutils-x3d-visibility').getAttribute('data-x3d-visibility') === 'loading'")
        self.assertEqual(len(pending), 1)
        self.page.evaluate('window.scrollTo(0,document.body.scrollHeight)')
        self.page.wait_for_function("document.querySelector('mcutils-x3d-visibility').getAttribute('data-x3d-visibility') === 'unloaded'")
        pending[0].fulfill(path=str(self.x3dom_js), content_type='application/javascript')
        self.page.wait_for_function('!!window.x3dom')
        self.assertEqual(self.page.locator('x3d').count(), 0)
        self.page.locator('mcutils-x3d-visibility').scroll_into_view_if_needed()
        self.ready('only')

    def test_bound_visibility_keeps_state_alive_and_reapplies_controller_inputs(self):
        visible = JSVar('visible', initial=False, kind='boolean')
        fraction = JSVar('fraction', initial=.25, kind='number')
        controls = X3DComponent(script="""
let fraction = 0;
component.seek = value => { fraction = value; };
component.getState = () => ({fraction});
return component;
""", id='bound-controls')
        scene = X3D(X3DSphere([0, 0, 0], 1), id='bound', components=[controls],
                    visibility_loading=True, bind={'visible': visible, 'fraction': fraction},
                    state=JSState(visible, fraction))
        self.page.set_content(JSState.render_html(scene.to_widget(), javascript_path='inline'))
        self.page.wait_for_function("!!document.querySelector('[data-mcjs-state]')?.controller")
        self.assertEqual(self.page.locator('x3d').count(), 0)
        self.page.evaluate("document.querySelector('[data-mcjs-state]').controller.set('visible', true)")
        self.ready('bound')
        self.page.wait_for_function("document.getElementById('bound-controls').controller.getState().fraction === .25")
        self.page.evaluate("document.querySelector('[data-mcjs-state]').controller.set('visible', false)")
        self.page.wait_for_function('x3dom.canvases.length === 0')
        self.page.evaluate("document.querySelector('[data-mcjs-state]').controller.patch({fraction: .7, visible: true})")
        self.ready('bound')
        self.page.wait_for_function("document.getElementById('bound-controls').controller.getState().fraction === .7")


if __name__ == '__main__':
    unittest.main()
