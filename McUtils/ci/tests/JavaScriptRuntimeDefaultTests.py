"""CDN is the default; explicit inline/offline output remains independent of it."""

import inspect
from html.parser import HTMLParser
import unittest
from unittest import mock

from McUtils.Jupyter import JHTML
from McUtils.Jupyter.JHTML import JSState, JSVar
from McUtils.Jupyter.Apps import Card, Slider
from McUtils.Readouts import Readout, ReadoutText
from McUtils.Readouts.Renderers.HTML import HTMLReadoutRenderer


class JavaScriptRuntimeDefaultTests(unittest.TestCase):
    def setUp(self):
        self.module = inspect.getmodule(JSState)
        self.module._verify_runtime_assets.cache_clear()
        self.addCleanup(self.module._verify_runtime_assets.cache_clear)
        self.identity = JSState.runtime_info()

    @staticmethod
    def panel():
        value = JSVar('value', initial=1, kind='integer')
        return Card(Slider(value, range=(0, 2, 1)), state=JSState(value))

    @staticmethod
    def runtime_scripts(html):
        class Parser(HTMLParser):
            def __init__(self):
                super().__init__()
                self.scripts = []

            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag == 'script' and attrs.get('id') == 'mcutils-apps-native-js':
                    self.scripts.append(attrs)
        parser = Parser()
        parser.feed(html)
        return parser.scripts

    def test_default_selector_and_context_restoration(self):
        self.assertEqual(JSState.current_javascript_path(), 'cdn')
        with JSState.rendering(javascript_path='inline'):
            self.assertEqual(JSState.current_javascript_path(), 'inline')
        self.assertEqual(JSState.current_javascript_path(), 'cdn')

    def test_apps_jhtml_and_readouts_default_to_one_external_helper(self):
        exports = [lambda: self.panel().to_html(),
                   lambda: JHTML.to_html(self.panel()),
                   lambda: Readout(self.panel(), self.panel()).to_html()]
        with mock.patch.object(JSState, 'cdn_url', return_value=self.identity['script']) as resolve:
            for export in exports:
                html = export()
                scripts = self.runtime_scripts(html)
                self.assertEqual(len(scripts), 1)
                self.assertEqual(scripts[0]['src'], self.identity['script'])
                self.assertEqual(scripts[0]['data-mcui-runtime'], self.identity['tag'])
                self.assertNotIn('class McuiState', html)
            self.assertTrue(resolve.called)

    def test_live_widget_loader_uses_the_same_cdn_default(self):
        with mock.patch.object(JSState, 'cdn_url', return_value=self.identity['script']) as resolve:
            loader = JSState.runtime_loader()
        resolve.assert_called()
        self.assertIn(self.identity['script'], loader)
        self.assertNotIn('class McuiState', loader)

    def test_inline_export_does_not_verify_or_reference_the_cdn(self):
        with mock.patch.object(JSState, 'cdn_url', side_effect=AssertionError('unexpected CDN access')):
            html = JHTML.to_html(self.panel(), javascript_path='inline')
        scripts = self.runtime_scripts(html)
        self.assertEqual(len(scripts), 1)
        self.assertNotIn('src', scripts[0])
        self.assertIn('class McuiState', html)

    def test_offline_export_forces_inline_even_with_an_explicit_cdn_request(self):
        with mock.patch.object(JSState, 'cdn_url', side_effect=AssertionError('offline CDN access')):
            html = Readout(self.panel()).to_html(offline=True, javascript_path='cdn')
        self.assertNotIn('src', self.runtime_scripts(html)[0])
        self.assertIn('class McuiState', html)

    def test_no_helper_is_resolved_for_plain_reports_or_plain_resource_collection(self):
        with mock.patch.object(JSState, 'cdn_url', side_effect=AssertionError('unneeded CDN access')):
            report = Readout(ReadoutText('Plain report'))
            self.assertIn('Plain report', report.to_html())
            fragment = report.to_html_fragment()
            self.assertNotIn('mcutils-ui', fragment.needs)
            self.assertEqual(JSState.resource_elements([JHTML.HTML.P('plain')]), [])

    def test_fragment_reports_the_actual_default_external_script(self):
        with mock.patch.object(JSState, 'cdn_url', return_value=self.identity['script']):
            fragment = HTMLReadoutRenderer().render_fragment_result(self.panel().to_readout())
        self.assertEqual(fragment.runtime['mcutils-ui'], {'script': self.identity['script'], 'inline': False})
        self.assertEqual(sum('id="mcutils-apps-native-js"' in element for element in fragment.head), 1)
        self.assertNotIn('<script', fragment.html)

    def test_explicit_url_bypasses_cdn_selection(self):
        url = 'https://example.test/mcutils/javascript.js'
        with mock.patch.object(JSState, 'cdn_url', side_effect=AssertionError('unexpected CDN selection')):
            html = JHTML.to_html(self.panel(), javascript_path=url)
        self.assertEqual(self.runtime_scripts(html)[0]['src'], url)

    def test_default_export_still_verifies_the_exact_installed_assets(self):
        def fetch(url):
            self.assertTrue(url.startswith(self.identity['base']))
            return self.module._runtime_read(url.removeprefix(self.identity['base'])).decode()
        with mock.patch.object(self.module, '_fetch_asset', side_effect=fetch) as download:
            first = JHTML.to_html(self.panel())
            second = Readout(self.panel()).to_html()
        self.assertEqual(download.call_count, len(self.identity['assets']))
        self.assertEqual(self.runtime_scripts(first)[0]['src'], self.identity['script'])
        self.assertEqual(self.runtime_scripts(second)[0]['src'], self.identity['script'])

    def test_unavailable_cdn_keeps_the_existing_explicit_inline_error(self):
        with mock.patch.object(self.module, '_fetch_asset', side_effect=OSError('fixture unavailable')):
            with self.assertRaisesRegex(RuntimeError, "javascript_path='inline'"):
                JHTML.to_html(self.panel())


if __name__ == '__main__':
    unittest.main()
