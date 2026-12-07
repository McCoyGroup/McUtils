"""Layout composition and export regressions; no notebook dependency required."""
import inspect
import unittest
from McUtils.Jupyter import JHTML, Grid, Flex
from McUtils.Readouts import (Readout, ReadoutGrid, ReadoutFlex, ReadoutPanel, ReadoutFields, ReadoutText)

class ReadoutLayoutIntegrationTests(unittest.TestCase):
    def test_nested_layout_preserves_container_and_data(self):
        for node in (ReadoutGrid([[ReadoutFields({'v':42})]]), ReadoutFlex(ReadoutFields({'v':42})),
                     ReadoutPanel(ReadoutFields({'v':42}),header='Header')):
            nested=Readout(Readout(node))
            self.assertIs(nested.children[0].children[0],node)
            self.assertIn('42',nested.to_json())
            self.assertIn({'grid':'display:grid','flex':'display:flex','panel':'mcui-panel'}[node.kind],nested.to_html())

    def test_flex_items_preserve_semantics_and_valid_order(self):
        node=Readout(Flex([Flex.Item(ReadoutFields({'v':42}),grow=2,order=-1,basis='20rem')]))
        self.assertIn('42',node.to_json())
        html=node.to_html()
        self.assertIn('order:-1',html)
        self.assertNotIn('flex-order:',html)
        self.assertIn('flex-grow:2',html)
        self.assertEqual(len(ReadoutFlex([ReadoutText('a'),ReadoutText('b')]).children),2)

    def test_grid_preserves_explicit_tracks_and_item_attributes(self):
        grid=Grid([[Grid.Item('a',row_span=2)]],rows=4,cols=3,item_attrs={'cls':'cell'})
        node=Readout(grid).children[0]
        self.assertEqual((node.grid_options['rows'],node.grid_options['cols']),(4,3))
        self.assertIn('repeat(3, 1fr)',Readout(node).to_html())

    def test_modern_css_keywords_and_custom_properties(self):
        html=JHTML.HTML.Div('a',display='flex',flex_direction='column',gap='1rem').tostring()
        self.assertIn('flex-direction:column',html)
        self.assertNotIn('flex-direction="',html)
        self.assertEqual(JHTML.CSS(**{'--my_var':'1'}).props,{'--my_var':'1'})

    def test_css_parser_preserves_nested_rules_strings_comments_and_urls(self):
        text='background:url(data:image/svg+xml;base64,AAAA); content:"a:b;c"; --x:calc(1px + 2px);'
        css=JHTML.CSS.parse(text)
        self.assertEqual(css.props['content'],'"a:b;c"')
        self.assertIn(';base64,AAAA',css.props['background'])
        sheet='/* comment */ @media(max-width:700px){.a{gap:1rem} @supports(display:grid){.b{display:grid}}}.c{color:red}'
        parsed=JHTML.CSS.parse(sheet)
        self.assertEqual(len(parsed),2)
        self.assertEqual(len(parsed[0].rules),2)
        self.assertEqual(JHTML.CSS.parse(parsed[0].tostring())[0].tostring(),parsed[0].tostring())
        self.assertEqual(JHTML.CSS.parse('@import url("a:b;c");')[0].tostring(),'@import url("a:b;c");')
        with self.assertRaises(ValueError):JHTML.CSS.parse('.a{color:red')

    def test_named_areas_auto_placement_and_container_breakpoints(self):
        grid=Grid([[Grid.Item('A',area='left'),Grid.Item('B',area='right')]],areas=[['left','right']],
                  responsive={900:{'grid_template_columns':'1fr 1fr'},600:{'grid_template_areas':'"left" "right"','grid_template_columns':'1fr'}},container=True)
        html=Readout(grid).to_html()
        self.assertIn('grid-area:left',html)
        self.assertIn('container-type:inline-size',html)
        self.assertIn('@container (max-width:600px)',html)
        self.assertLess(html.index('@container (max-width:900px)'),html.index('@container (max-width:600px)'))
        node=Readout(Grid([['a','b']],auto_flow='row')).children[0]
        self.assertTrue(all(cell[1]['row'] is None for cell in node.cells))
        with self.assertRaises(ValueError):Grid([['a']],responsive={0:{'gap':'1rem'}}).to_static_html()

    def test_css_track_specs_and_layout_npz_export(self):
        import tempfile
        import numpy as np
        from pathlib import Path
        grid=Grid([[ReadoutFields({'value':42})]],cols='repeat(3, 1fr)')
        node=Readout(grid)
        self.assertEqual(node.children[0].grid_options['cols'],'repeat(3, 1fr)')
        self.assertIn('grid-template-columns:repeat(3, 1fr)',node.to_html())
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp)/'values.npz';node.to_npz(target)
            with np.load(target,allow_pickle=False) as data:
                self.assertTrue(any(np.asarray(value).shape==() and value==42 for key,value in data.items() if not key.startswith('__')))
        self.assertIn('flex-wrap:wrap',Flex(['a'],wrap=True).to_static_html().tostring())

    def test_node_styles_and_legacy_breakpoint(self):
        readout=Readout(ReadoutText('a',style={'color':'red'}),style={'width':'100%'})
        html=readout.to_html()
        self.assertIn('color:red',html)
        self.assertIn('width:100%',html)
        html=Readout(ReadoutGrid([['a','b']],collapse_below=700)).to_html()
        self.assertIn('@media(max-width:700px)',html)
        self.assertIn('grid-row:auto!important',html)

    def test_narrow_fields_preserve_labels_and_values_without_page_overflow(self):
        try:
            from playwright.sync_api import sync_playwright, Error
        except ImportError:
            self.skipTest('Optional Playwright browser is not installed')
        values={
            'The maximum compact full energy difference in Hartree':'1.011035611',
            'Archived calculation identifier':'abcdefghijklmnopqrstuv0123456789'
        }
        html=Readout(ReadoutFields(values)).to_html(offline=True)
        with sync_playwright() as playwright:
            try:
                browser=playwright.chromium.launch(headless=True,args=['--no-sandbox'])
            except Error as error:
                self.skipTest('Optional Chromium browser is unavailable: '+str(error))
            try:
                page=browser.new_page()
                page.set_content(html)
                for width in [320,390,900]:
                    page.set_viewport_size({'width':width,'height':700})
                    self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),width+1)
                    self.assertEqual(page.locator('.mcr-fields dd').all_text_contents(),list(values.values()))
                    self.assertEqual([label.casefold() for label in page.locator('.mcr-fields dt').all_text_contents()],
                                     [label.casefold() for label in values])
            finally:
                browser.close()

class ReportLayoutIntegrationTests(unittest.TestCase):
    def document(self):
        from McUtils.Readouts.Reports import ReportDocument
        doc=ReportDocument('Layout report')
        a=doc.add_text('First paragraph',basis='background').block_id
        b=doc.add_text('Second paragraph',basis='background').block_id
        return doc,a,b

    def test_report_layout_roundtrip_and_block_identity(self):
        from McUtils.Readouts.Reports import ReportDocument
        doc,a,b=self.document()
        before=[vars(block).copy() for block in doc.blocks]
        gid=doc.group_layout([a,b],options={'column_width':['1fr','2fr'],'responsive':{600:{'grid_template_columns':'1fr'}}}).block_id
        self.assertEqual([vars(block) for block in doc.blocks],before)
        markdown=doc.to_markdown()
        loaded=ReportDocument.from_markdown(markdown)
        self.assertEqual(loaded.to_markdown(),markdown)
        self.assertIsInstance(loaded.to_readout().children[0],ReadoutGrid)
        self.assertIn('grid-template-columns:1fr 2fr',loaded.to_readout().to_html())
        self.assertIn('report_layout(',loaded.to_markdown(render_layouts=True))
        self.assertIn('First paragraph',loaded.layout_readout(gid).children[0].fallback.text)
        loaded.remove_layout(gid)
        self.assertTrue(all(isinstance(n,ReadoutText) for n in loaded.to_readout().children))

    def test_grouped_html_render_and_cache_invalidation(self):
        import tempfile
        from pathlib import Path
        from McUtils.Readouts.Reports import SourceCatalog,ReportRenderer
        doc,a,b=self.document();doc.catalog=SourceCatalog()
        doc.edit_text(a,'First **paragraph**')
        doc.group_layout([a,b])
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp)/'report.html'
            renderer=ReportRenderer(doc.catalog)
            first=renderer.render_html(doc,str(target))
            self.assertTrue(first.ok)
            fragments=list((Path(tmp)/'readouts').rglob('*.html'))
            source=''.join(p.read_text() for p in fragments)
            self.assertIn('display:grid',source)
            self.assertIn('<strong>paragraph</strong>',source)
            doc.edit_text(a,'Changed **content**')
            second=renderer.render_html(doc,str(target))
            self.assertTrue(second.ok)
            self.assertTrue(second.executed)
            self.assertIn('Changed',doc.to_readout().to_html())

    def test_opt_in_grouping_tools(self):
        from McUtils.Readouts.Reports import SourceCatalog,report_toolset
        doc,a,b=self.document();doc.catalog=SourceCatalog()
        tools=report_toolset(doc,doc.catalog,include_tools=['group_layout','remove_layout'])
        result=tools.call('group_layout',{'block_ids':[a,b]})
        self.assertTrue(doc.meta.get('layout_groups'))
        self.assertTrue(result.ok)

    def test_layout_history_and_rollback(self):
        doc,a,b=self.document()
        before=doc.snapshot()
        with self.assertRaises(RuntimeError):
            with doc.transaction():
                doc.group_layout([a,b])
                raise RuntimeError('abort')
        self.assertFalse(doc.meta.get('layout_groups'))
        doc.group_layout([a,b])
        self.assertTrue(any(change['op']=='layout' for change in doc.diff(before)))
        doc.remove(a)
        self.assertEqual(doc.meta['layout_groups'][0]['blocks'],[b])
        self.assertFalse(doc.validate())

    def test_group_preserves_source_ids_citations_and_values(self):
        from McUtils.Readouts.Reports import SourceCatalog,ReportDocument,ReportOperationError
        catalog=SourceCatalog();catalog.add('numbers',{'energy':42})
        doc=ReportDocument('Sources',catalog)
        rid=doc.add_readout('numbers').block_id
        pid=doc.add_text('Energy from the source.',cites=[rid]).block_id
        original=[vars(block).copy() for block in doc.blocks]
        doc.group_layout([rid,pid])
        self.assertEqual([vars(block) for block in doc.blocks],original)
        grid=doc.to_readout().children[0]
        self.assertEqual([cell.id for cell in grid.children],[rid,pid])
        self.assertIn('42',doc.to_readout().to_json())
        before=doc.to_markdown()
        with self.assertRaises(ReportOperationError):doc.add_text('Split',after=rid)
        self.assertEqual(doc.to_markdown(),before)
        with self.assertRaises(ReportOperationError):doc.move(pid,after='start')
        self.assertEqual(doc.to_markdown(),before)

    def test_report_layout_rejects_overlap_and_invalid_options_atomically(self):
        from McUtils.Readouts.Reports import ReportOperationError
        doc,a,b=self.document()
        doc.group_layout([a,b])
        before=doc.to_markdown()
        with self.assertRaises(ReportOperationError):doc.group_layout([b])
        self.assertEqual(doc.to_markdown(),before)
        with self.assertRaises(ReportOperationError):doc.group_layout([a,b],group_id='g1',options={'oops':True})
        self.assertEqual(doc.to_markdown(),before)
        with self.assertRaises(ReportOperationError):doc.layout_readout('g1',digest='stale')
        doc.blocks.reverse()
        self.assertTrue(doc.validate())

class PowerPointLayoutIntegrationTests(unittest.TestCase):
    def renderer(self):
        # Locate implementation via a public symbol, keeping tests independent
        # of the repository-root shims and implementation package spelling.
        import importlib
        module=importlib.import_module(inspect.getmodule(Readout).__package__+'.Renderers.PowerPoint')
        return module.PowerPointReadoutRenderer(title_slide=False)

    def slides(self, presentation):
        import io,zipfile,xml.etree.ElementTree as ET
        data=presentation.to_bytes()
        archive=zipfile.ZipFile(io.BytesIO(data))
        return [ET.fromstring(archive.read(name)) for name in archive.namelist()
                if __import__('re').fullmatch(r'ppt/slides/slide[0-9]+.xml',name)]

    def test_native_grid_geometry_spans_and_panels(self):
        from McUtils.Jupyter import Grid
        node=ReadoutGrid([[Grid.Item(ReadoutPanel(ReadoutText('Left body'),header='Header',footer='Footer'),row_span=2),ReadoutText('Upper')],
                          [None,ReadoutText('Lower')]],column_width=['1fr','2fr'],col_spacing='12pt')
        renderer=self.renderer();slides=self.slides(renderer.render_readout(Readout(node,title='Geometry')))
        self.assertEqual(len(slides),1)
        self.assertEqual(renderer.layout_warnings,[])
        ns={'a':'http://schemas.openxmlformats.org/drawingml/2006/main'}
        texts={text.text for text in slides[0].findall('.//a:t',ns)}
        self.assertTrue({'Header','Footer','Left body','Upper','Lower'}<=texts)
        boxes=[]
        for transform in slides[0].findall('.//a:xfrm',ns):
            off,ext=transform.find('a:off',ns),transform.find('a:ext',ns)
            if off is None or ext is None:continue
            x,y,cx,cy=[float(v)/12700 for v in (off.get('x'),off.get('y'),ext.get('cx'),ext.get('cy'))]
            self.assertGreaterEqual(x,0);self.assertGreaterEqual(y,0)
            self.assertLessEqual(x+cx,960.01);self.assertLessEqual(y+cy,540.01)
            boxes.append((x,y,cx,cy))
        self.assertTrue(any(x>300 for x,y,w,h in boxes))

    def test_flex_order_and_basis_generate_separate_boxes(self):
        from McUtils.Jupyter import Flex
        node=ReadoutFlex(Flex.Item(ReadoutText('Second'),order=2,basis='100pt',grow=1),
                         Flex.Item(ReadoutText('First'),order=1,basis='100pt',grow=2),gap='10pt')
        renderer=self.renderer();slides=self.slides(renderer.render_readout(Readout(node)))
        self.assertEqual(renderer.layout_warnings,[])
        ns={'a':'http://schemas.openxmlformats.org/drawingml/2006/main','p':'http://schemas.openxmlformats.org/presentationml/2006/main'}
        positions={}
        for shape in slides[0].findall('.//p:sp',ns):
            text=''.join(t.text or '' for t in shape.findall('.//a:t',ns))
            off=shape.find('.//a:off',ns)
            if text in ('First','Second'):positions[text]=int(off.get('x'))
        self.assertLess(positions['First'],positions['Second'])

    def test_overflow_falls_back_without_dropping_table_rows(self):
        import warnings
        from McUtils.Readouts import ReadoutTable,TabularData
        table=ReadoutTable(TabularData({'label':['row-'+str(i) for i in range(80)]}))
        renderer=self.renderer()
        with warnings.catch_warnings(record=True) as caught:
            slides=self.slides(renderer.render_readout(Readout(ReadoutGrid([[table]]))))
        self.assertTrue(caught);self.assertTrue(renderer.layout_warnings)
        ns={'a':'http://schemas.openxmlformats.org/drawingml/2006/main'}
        texts={text.text for slide in slides for text in slide.findall('.//a:t',ns)}
        self.assertTrue({'row-'+str(i) for i in range(80)}<=texts)
        self.assertGreater(len(slides),1)

    def test_custom_hooks_use_content_preserving_fallback(self):
        import warnings
        class CustomText(ReadoutText):
            def readout_presml(self,renderer,ctx):
                return renderer.render_text(ReadoutText('Native custom content'),ctx)
        renderer=self.renderer()
        with warnings.catch_warnings(record=True):
            slides=self.slides(renderer.render_readout(Readout(ReadoutGrid([[CustomText('Source')]]))))
        self.assertTrue(renderer.layout_warnings)
        text=''.join(t.text or '' for slide in slides for t in slide.iter() if t.tag.endswith('}t'))
        self.assertIn('Native custom content',text)

    def test_unsupported_tracks_and_wrapping_report_fallback(self):
        import warnings
        for node in (ReadoutGrid([['A','B']],column_width='minmax(0, 1fr)'),ReadoutFlex('A','B',wrap='wrap'),ReadoutGrid([['A','B']],style={'width':'10pt'})):
            renderer=self.renderer()
            with warnings.catch_warnings(record=True):
                slides=self.slides(renderer.render_readout(Readout(node)))
            self.assertTrue(renderer.layout_warnings)
            text=''.join(t.text or '' for slide in slides for t in slide.iter() if t.tag.endswith('}t'))
            self.assertIn('A',text);self.assertIn('B',text)

if __name__=='__main__':unittest.main()
