"""HTML document parsing, raw script text, and X3D case preservation."""
import io
import json
import unittest
from xml.etree import ElementTree

from McUtils.Jupyter import JHTML


def walk(element):
    yield element
    for child in getattr(element, 'elems', ()):
        yield from walk(child)


def find(element, tag):
    return next(e for e in walk(element) if getattr(e, 'tag', None) == tag)


class JHTMLParseDocumentTests(unittest.TestCase):
    def test_doctypes_and_raw_javascript_preserve_literal_markup_and_entities(self):
        script = 'if (a < b && ready) { const x = "<input>"; const y = "&lt;"; }'
        for doctype in ('<!doctype html>', '<!DOCTYPE html>', '<!DoCtYpE HTML>'):
            source = doctype + '<html><head><script>' + script + '</script></head><body><input></body></html>'
            with self.subTest(doctype=doctype):
                parsed = JHTML.parse(source)
                self.assertEqual(parsed.tag, 'html')
                self.assertEqual(list(find(parsed, 'script').elems), [script])
                self.assertEqual(len([e for e in walk(parsed) if getattr(e, 'tag', None) == 'input']), 1)

    def test_html_doctype_selects_raw_text_even_when_xml_would_parse_embedded_tags(self):
        script = 'const template = "<input/>";'
        parsed = JHTML.parse('<!DOCTYPE html><html><script>' + script + '</script></html>')
        self.assertEqual(list(find(parsed, 'script').elems), [script])

    def test_raw_script_fragment_without_doctype_uses_the_html_fallback(self):
        source = '<div><script>if (a < b && c > d) x = "<meta>";</script><input type="range"></div>'
        parsed = JHTML.parse(source)
        self.assertEqual(list(find(parsed, 'script').elems), ['if (a < b && c > d) x = "<meta>";'])
        self.assertEqual(find(parsed, 'input').attrs['type'], 'range')

    def test_styles_are_raw_text_but_normal_text_decodes_html_entities(self):
        style = '.a::before { content: "<meta> &nbsp;"; }'
        source = '<!doctype html><html><style>' + style + '</style><body><p>A&nbsp;B &amp; C &#945;</p></body></html>'
        parsed = JHTML.parse(source)
        self.assertEqual(list(find(parsed, 'style').elems), [style])
        self.assertEqual(list(find(parsed, 'p').elems), ['A\xa0B & C α'])

    def test_void_tags_boolean_unquoted_and_quoted_attributes(self):
        source = '<!doctype html><html><head><meta charset=utf-8></head><body><input checked type=range title="a > b &amp; c"><br><img src="data:x"></body></html>'
        parsed = JHTML.parse(source)
        control = find(parsed, 'input')
        self.assertEqual(control.attrs['checked'], 'checked')
        self.assertEqual(control.attrs['title'], 'a > b & c')
        self.assertEqual(control.attrs['type'], 'range')
        self.assertEqual([e.tag for e in find(parsed, 'body').elems], ['input', 'br', 'img'])

    def test_x3d_tag_and_attribute_case_survive_html_tokenization(self):
        source = '<!doctype html><html><body><X3D><Scene><Viewpoint fieldOfView="0.7" position="0 0 10"></Viewpoint><Switch whichChoice="1"><Group></Group></Switch><Shape><Cylinder height="2" top="false"></Cylinder></Shape></Scene></X3D></body></html>'
        parsed = JHTML.parse(source)
        viewpoint = find(parsed, 'Viewpoint')
        self.assertEqual(viewpoint.attrs['fieldOfView'], '0.7')
        self.assertEqual(viewpoint.attrs['position'], '0 0 10')
        self.assertNotIn('style', viewpoint.attrs)
        self.assertEqual(find(parsed, 'Switch').attrs['whichChoice'], '1')
        self.assertEqual(find(parsed, 'Cylinder').attrs['height'], '2')

    def test_utf8_bytes_and_file_objects_accept_full_html(self):
        source = '<!doctype html><html><body><p>α</p><input></body></html>'
        for value in (source.encode(), io.StringIO(source), io.BytesIO(source.encode())):
            with self.subTest(kind=type(value).__name__):
                self.assertEqual(list(find(JHTML.parse(value), 'p').elems), ['α'])

    def test_jsvar_state_and_inline_runtime_round_trip_through_the_actual_parser(self):
        selected = JHTML.JSVar('selected', initial='C06', kind='string')
        scope = JHTML.JSState(selected).to_widget(JHTML.HTML.Input())
        source = '<!doctype html>' + JHTML.JSState.render_html(scope, javascript_path='inline')
        parsed = JHTML.parse(source)
        state = next(e for e in walk(parsed) if 'data-mcjs-state' in getattr(e, 'attrs', {}))
        self.assertEqual(json.loads(state.attrs['data-mcjs-state'])['variables'][0]['initial'], 'C06')
        runtime = find(parsed, 'script')
        self.assertIn('McUtilsJS', ''.join(runtime.elems))
        self.assertFalse(any(not isinstance(e, str) for e in runtime.elems))

    def test_xml_entities_and_namespace_preserving_mode_keep_xml_semantics(self):
        parsed = JHTML.parse('<div><script>a &lt; b &amp;&amp; c</script></div>')
        self.assertEqual(list(find(parsed, 'script').elems), ['a < b && c'])
        node = JHTML.XML.parse('<x:root xmlns:x="urn:x" x:Value="A"/>')
        self.assertEqual(ElementTree.fromstring(node.to_bytes()).tag, '{urn:x}root')
        node = JHTML.HTML.parse('<x:root xmlns:x="urn:x" x:Value="A"/>', preserve_namespaces=True)
        self.assertEqual(node.tag, 'x:root')
        self.assertEqual(node.attrs['x:Value'], 'A')

    def test_mismatched_and_unclosed_elements_still_fail_in_strict_mode(self):
        for source in ('<div><input><b></div>', '<!doctype html><html><b></html>',
                       '<!doctype html><html><script>if (x < 1) {', '<div><p>x',
                       '<!doctype html><html><input value="x" value="y"></html>'):
            with self.subTest(source=source), self.assertRaises(ElementTree.ParseError):
                JHTML.parse(source)
        self.assertEqual(JHTML.parse('<div><input><b></div>', strict=False).tag, 'span')

    def test_non_strict_multiple_roots_keep_existing_wrapper_behavior(self):
        parsed = JHTML.parse('<input/><p>x &amp; y</p>', strict=False)
        self.assertEqual(parsed.tag, 'div')
        self.assertEqual([e.tag for e in parsed.elems if hasattr(e, 'tag')], ['input', 'p'])


if __name__ == '__main__':
    unittest.main()
