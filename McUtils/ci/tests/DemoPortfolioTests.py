"""README-backed demo metadata, portable archives, and file-backed Docs portfolios."""
import inspect
import json
import hashlib
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock
from html.parser import HTMLParser
from urllib.parse import unquote

from McUtils.Docs import Demo, DemoPortfolio, DocBuilder


class _Links(HTMLParser):
    def __init__(self, text):
        super().__init__();self.links=[];self.images=[];self.tags=[];self.feed(text)
    def handle_starttag(self, tag, attributes):
        attributes=dict(attributes);self.tags.append(tag)
        if tag=='a':self.links.append(attributes)
        if tag=='img':self.images.append(attributes)


class DemoPortfolioTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='demo portfolio ')
        self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name)
        self.demos=self.root/'demos';self.demos.mkdir()

    def demo(self, slug='alpha', description=None, readme='A scientific description.\n\nMore detail.\n', **options):
        source=self.root/(slug.replace('/','_')+'.md');source.write_text('# A heading\n\n'+readme)
        demo=Demo('Example '+slug, description=description, cells=[('markdown','# Example'),('code','answer = 42')],
                  packages=(),python='3.11',files={'README.md':source},**options)
        demo.write(self.demos/slug)
        return demo

    def test_public_api_lives_in_docs(self):
        import McUtils.Scaffolding as scaffolding
        self.assertEqual(inspect.getmodule(Demo).__name__,'McUtils.Docs.Demos')
        self.assertIs(inspect.getmodule(Demo),inspect.getmodule(DemoPortfolio))
        self.assertFalse(hasattr(scaffolding,'Demo'))

    def test_readme_first_prose_paragraph_and_reload(self):
        demo=self.demo(readme='A wrapped first\nparagraph with useful science.\n\nA second paragraph.')
        expected='A wrapped first paragraph with useful science.'
        self.assertEqual(demo.description,expected)
        self.assertNotIn('description',json.loads((demo.directory/'demo.json').read_text()))
        loaded=Demo.from_directory(demo.directory)
        self.assertEqual(loaded.description,expected)
        (demo.directory/'README.md').write_text('# Changed\n\nCurrent description.\n\nLater text.')
        self.assertEqual(loaded.description,'Current description.')

    def test_explicit_description_wins_and_empty_is_explicit(self):
        demo=self.demo(description='Explicit description.')
        self.assertEqual(Demo.from_directory(demo.directory).description,'Explicit description.')
        demo.description=''
        self.assertEqual(demo.description,'')
        demo.description=None
        self.assertEqual(demo.description,'A scientific description.')
        with self.assertRaises(TypeError):demo.description=3

    def test_readme_priority_frontmatter_and_rst_headings(self):
        demo=self.demo()
        (demo.directory/'README.md').unlink()
        (demo.directory/'README.rst').write_text('=======\nHeading\n=======\n\nRST description.\n\nNext.')
        (demo.directory/'README.txt').write_text('Other description.')
        loaded=Demo.from_directory(demo.directory)
        self.assertEqual(loaded.description,'RST description.')
        (demo.directory/'README.MD').write_text('---\ntitle: Metadata\n---\n\n<!-- comment -->\n\n# Heading\n\nMarkdown description.\n')
        self.assertEqual(loaded.description,'Markdown description.')

    def test_missing_readme_is_allowed(self):
        demo=Demo('REPL',packages=(),python='3.11')
        demo.write(self.demos/'repl')
        self.assertEqual(Demo.from_directory(demo.directory).description,'')

    def test_discovery_stops_at_demos_and_skips_generated_environments(self):
        a=self.demo('alpha');self.demo('beta')
        nested=Demo('Nested',packages=(),python='3.11')
        nested.write(a.directory/'data'/'another demo')
        Demo('Cached',packages=(),python='3.11').write(self.demos/'.demo'/'cached')
        Demo('Deep',packages=(),python='3.11').write(self.demos/'group'/'deep')
        (self.demos/'ordinary folder').mkdir()
        self.assertEqual([d.directory.name for d in DemoPortfolio(self.demos).demos],['alpha','beta'])
        self.assertEqual([d.directory.name for d in DemoPortfolio(self.demos,recursive=True).demos],['alpha','beta','deep'])

    def test_index_has_relative_readout_and_complete_zip_links(self):
        demo=self.demo('alpha #1')
        readouts=self.demos/'readouts';readouts.mkdir()
        readout=readouts/(demo.directory.name+'.html');readout.write_text('<!doctype html><p>Result</p>')
        target=self.root/'site'/'index.html'
        portfolio=DemoPortfolio(self.demos,title='Science portfolio',description='Run these models.')
        portfolio.build(target)
        text=target.read_text();links=_Links(text)
        self.assertIn('content="width=device-width, initial-scale=1"',text)
        self.assertIn('Run a demo',text)
        self.assertIn('sh launch.sh',text)
        self.assertIn('launch.cmd',text)
        downloads=[a for a in links.links if a.get('download')=='demo.zip']
        self.assertEqual(len(downloads),1)
        for anchor in links.links:
            url=anchor.get('href','')
            if url.startswith('#'):continue
            self.assertFalse(url.startswith(('/','file:','http:','https:')),url)
            self.assertTrue((target.parent/unquote(url)).is_file(),url)
        archive=target.parent/unquote(downloads[0]['href'])
        with zipfile.ZipFile(archive) as z:
            expected={demo.directory.name+'/'+p.relative_to(demo.directory).as_posix() for p in demo.directory.rglob('*') if p.is_file()}
            self.assertEqual(set(z.namelist()),expected)
            self.assertIn(demo.directory.name+'/.demo.py',z.namelist())
            self.assertEqual(z.read(demo.directory.name+'/demo.ipynb'),(demo.directory/'demo.ipynb').read_bytes())

    def test_archive_excludes_environment_caches_and_itself(self):
        demo=self.demo()
        for name in ['.demo/environment/private.txt','__pycache__/module.pyc','.ipynb_checkpoints/old.ipynb']:
            path=demo.directory/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('not distributed')
        archive=demo.archive()
        with self.assertRaises(FileExistsError):demo.archive()
        demo.archive(overwrite=True)
        with zipfile.ZipFile(archive) as z:
            names=z.namelist()
            self.assertFalse(any('/.demo/' in n or '__pycache__' in n or 'checkpoints' in n or n.endswith('/demo.zip') for n in names))
            self.assertIn('alpha/.demo.py',names)
            self.assertTrue(z.getinfo('alpha/launch.sh').external_attr>>16 & 0o111)

    def test_templates_directory_overrides_index_and_card(self):
        self.demo()
        templates=self.root/'templates';templates.mkdir()
        (templates/'demo_index.html').write_text('<h1>{title}</h1><p>{demo_count}</p><ul>{cards}</ul>')
        (templates/'demo_card.html').write_text('<li>{name} — {description} — {download_url}</li>')
        target=DemoPortfolio(self.demos,title='Custom',templates_directory=templates).build()
        self.assertIn('<ul><li>Example alpha',target.read_text())
        self.assertNotIn('Run a demo',target.read_text())

    def test_explicit_index_path_uses_structured_demo_data(self):
        self.demo()
        template=self.root/'custom.html';template.write_text('<h1>{title}</h1><p>{demos[0][description]}</p>')
        target=DemoPortfolio(self.demos,index_template=template).build('different.html')
        self.assertEqual(target,self.demos/'different.html')
        self.assertIn('A scientific description.',target.read_text())

    def test_resource_locator_and_partial_template_override(self):
        from McUtils.Formatters import ResourceLocator
        self.demo()
        templates=self.root/'templates';templates.mkdir()
        (templates/'demo_card.html').write_text('<article>Replacement: {name_link}</article>')
        # Directory overrides retain the bundled index.
        text=DemoPortfolio(self.demos,templates_directory=[templates]).build().read_text()
        self.assertIn('Run a demo',text)
        self.assertIn('<article>Replacement:',text)
        (templates/'custom.html').write_text('<h1>{title}</h1>{cards}<p>{extra}</p>')
        locator=ResourceLocator([[str(templates)]])
        text=DemoPortfolio(self.demos,templates_directory=locator,index_template='custom.html',extra='Custom footer').build().read_text()
        self.assertIn('Custom footer',text)
        self.assertIn('<article>Replacement:',text)

    def test_card_metadata_is_html_escaped(self):
        self.demo(description='<img src=x onerror=alert(1)> & text')
        target=DemoPortfolio(self.demos,title='A & B').build()
        text=target.read_text()
        self.assertIn('A &amp; B',text)
        self.assertNotIn('img',_Links(text).tags)
        self.assertIn('&lt;img',text)

    def test_missing_template_does_not_create_downloads(self):
        self.demo()
        with self.assertRaises(FileNotFoundError):
            DemoPortfolio(self.demos,index_template=self.root/'missing.html').build()
        self.assertFalse((self.demos/'downloads').exists())

    def test_overwrite_opt_out_and_archives_opt_out(self):
        self.demo()
        portfolio=DemoPortfolio(self.demos)
        target=portfolio.build(create_archives=False)
        self.assertFalse((self.demos/'downloads').exists())
        self.assertNotIn('Download demo.zip',target.read_text())
        target.write_text('Human index')
        with self.assertRaises(FileExistsError):portfolio.build(overwrite=False)
        self.assertEqual(target.read_text(),'Human index')

    def test_empty_portfolio_has_a_readable_index(self):
        target=DemoPortfolio(self.demos).build()
        self.assertIn('No demos found',target.read_text())

    def test_loader_rejects_external_targets_and_archive_rejects_links(self):
        demo=self.demo()
        path=demo.directory/'demo.json';config=json.loads(path.read_text());config['target']='../outside.py';path.write_text(json.dumps(config))
        with self.assertRaises(ValueError):Demo.from_directory(demo.directory)
        outside=self.root/'outside';outside.write_text('outside')
        (demo.directory/'linked input').symlink_to(outside)
        with self.assertRaises(ValueError):demo.archive()

    def test_bundled_bootstrap_still_loads_without_site_packages(self):
        demo=self.demo()
        code="import runpy,sys; runpy.run_path(sys.argv[1],run_name='bootstrap_test'); assert not any(n=='McUtils' or n.startswith('McUtils.') for n in sys.modules)"
        completed=subprocess.run([sys.executable,'-I','-S','-c',code,str(demo.directory/'.demo.py')],capture_output=True,text=True)
        self.assertEqual(completed.returncode,0,completed.stdout+completed.stderr)


    def test_thumbnail_roundtrip_nested_index_and_archive(self):
        image=self.root/'input.svg';image.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
        demo=Demo('A & B "modes"',cells=[('code','answer = 42')],packages=(),python='3.11',
                  thumbnail=Path('figures/two modes.svg'),files={'figures/two modes.svg':image})
        demo.write(self.demos/'modes')
        loaded=Demo.from_directory(demo.directory)
        self.assertEqual(loaded.thumbnail,(demo.directory/'figures/two modes.svg').resolve())
        self.assertEqual(json.loads((demo.directory/'demo.json').read_text())['thumbnail'],'figures/two modes.svg')
        target=DemoPortfolio(self.demos).build('pages/index.html')
        parsed=_Links(target.read_text());self.assertEqual(len(parsed.images),1)
        text=target.read_text()
        self.assertLess(text.index('class="description"'),text.index('<img'))
        self.assertLess(text.index('<img'),text.index('View readout') if 'View readout' in text else text.index('Notebook file'))
        attrs=parsed.images[0]
        self.assertEqual(attrs['alt'],demo.name)
        self.assertEqual(attrs['loading'],'lazy');self.assertEqual(attrs['decoding'],'async')
        self.assertEqual(attrs['src'],'../modes/figures/two%20modes.svg')
        self.assertEqual((target.parent/unquote(attrs['src'])).read_bytes(),image.read_bytes())
        with zipfile.ZipFile(self.demos/'downloads/modes/demo.zip') as archive:
            self.assertEqual(archive.read('modes/figures/two modes.svg'),image.read_bytes())

    def test_thumbnail_discovery_and_optional_cards(self):
        demo=self.demo()
        self.assertIsNone(demo.thumbnail)
        self.assertEqual(_Links(DemoPortfolio(self.demos).build().read_text()).images,[])
        (demo.directory/'thumbnail.svg').write_text('<svg/>')
        self.assertEqual(Demo.from_directory(demo.directory).thumbnail,(demo.directory/'thumbnail.svg').resolve())
        (demo.directory/'thumbnail.png').write_bytes(b'fixture')
        self.assertEqual(Demo.from_directory(demo.directory).thumbnail,(demo.directory/'thumbnail.png').resolve())
        self.assertEqual(len(_Links(DemoPortfolio(self.demos).build().read_text()).images),1)

    def test_remote_thumbnail_and_custom_template_parameters(self):
        url='https://example.org/modes.svg?a=1&b="two"'
        demo=self.demo(thumbnail=url)
        self.assertEqual(Demo.from_directory(demo.directory).thumbnail,url)
        text=DemoPortfolio(self.demos).build().read_text()
        self.assertEqual(_Links(text).images[0]['src'],url)
        template=self.root/'card.html'
        template.write_text('<img src="{thumbnail_url}" alt="{thumbnail_alt}">{thumbnail_html}')
        text=DemoPortfolio(self.demos,card_template=template).build().read_text()
        self.assertEqual([i['src'] for i in _Links(text).images],[url,url])

    def test_missing_or_external_local_thumbnail_is_rejected(self):
        demo=self.demo(thumbnail='missing.png')
        with self.assertRaises(FileNotFoundError):DemoPortfolio(self.demos).build()
        self.assertFalse((self.demos/'downloads').exists())
        for bad in ['','../outside.png','/tmp/absolute.png','C:\\outside.png',
                    'file:///tmp/absolute.png','javascript:alert(1)','//example.org/image.png']:
            with self.subTest(thumbnail=bad),self.assertRaises(ValueError):demo.thumbnail=bad


class DocBuilderDemoTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='docs demos ')
        self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name)
        self.source=self.root/'ci/demos'
        self.target=self.root/'ci/docs'

    def demo(self, source=None):
        source=self.source if source is None else source
        readme=self.root/'README.md';readme.write_text('# Water\n\nCompare molecular isotope shifts.\n')
        Demo('Water',cells=[('code',"raise RuntimeError('Documentation must not execute notebooks')")],
             files={'README.md':readme},packages=(),python='3.11').write(source/'water')
        readouts=source/'readouts';readouts.mkdir(exist_ok=True)
        (readouts/'water.html').write_text('<!doctype html><style>body{color:blue}</style><p>Scientific result</p>')
        (readouts/'data.json').write_text('{"frequency": 3650}')

    def builder(self, **options):
        return DocBuilder(root=self.root,target=self.target,config={'path':'Fixture'},**options)

    def test_build_discovers_ci_demos_and_preserves_api_result(self):
        self.demo()
        for relative in ['.demo/environment/secret','water/.demo/env/private','water/__pycache__/cached.pyc','water/.ipynb_checkpoints/old.ipynb']:
            path=self.source/relative;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('excluded')
        before={p.relative_to(self.source):hashlib.sha256(p.read_bytes()).hexdigest() for p in self.source.rglob('*') if p.is_file()}
        builder=self.builder()
        walker=mock.Mock();walker.write.return_value='API result'
        with mock.patch.object(builder,'create_layout'),mock.patch.object(builder,'load_walker',return_value=walker):
            self.assertEqual(builder.build(),'API result')
        walker.write.assert_called_once_with(None)
        output=self.target/'demos'
        self.assertIn('Compare molecular isotope shifts.',(output/'index.html').read_text())
        self.assertIn('Fixture demos',(output/'index.html').read_text())
        self.assertEqual((output/'readouts/water.html').read_bytes(),(self.source/'readouts/water.html').read_bytes())
        self.assertTrue((output/'readouts/data.json').is_file())
        self.assertTrue((output/'water/.demo.py').is_file())
        self.assertFalse((output/'.demo').exists())
        self.assertFalse((output/'water/.demo').exists())
        self.assertFalse((output/'water/__pycache__').exists())
        self.assertFalse((output/'water/.ipynb_checkpoints').exists())
        with zipfile.ZipFile(output/'downloads/water/demo.zip') as z:
            self.assertIn('water/.demo.py',z.namelist())
            self.assertIn('water/demo.ipynb',z.namelist())
        after={p.relative_to(self.source):hashlib.sha256(p.read_bytes()).hexdigest() for p in self.source.rglob('*') if p.is_file()}
        self.assertEqual(before,after)

    def test_absent_demos_and_explicit_opt_out(self):
        self.assertIsNone(self.builder().finish_demos())
        self.assertFalse(self.target.exists())
        self.demo()
        self.assertIsNone(self.builder(demos=False).finish_demos())
        self.assertFalse(self.target.exists())

    def test_docs_build_copies_thumbnail_and_keeps_relative_links(self):
        self.demo()
        demo_dir=self.source/'water'
        (demo_dir/'thumbnail.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
        self.builder().finish_demos()
        target=self.target/'demos/index.html'
        images=_Links(target.read_text()).images
        self.assertEqual(len(images),1)
        self.assertTrue((target.parent/unquote(images[0]['src'])).is_file())

    def test_navigation_appears_only_when_demos_are_enabled_and_present(self):
        from McUtils.Scaffolding import YAMLSerializer
        config={'path':'Fixture','title':'Fixture docs','url':'https://example.org/project/',
                'gh_repo':'Fixture','gh_branch':'master'}
        builder=DocBuilder(root=self.root,target=self.target,config=config)
        def links():
            parsed=YAMLSerializer().api.safe_load(builder.load_config())
            return parsed.get('links') or []
        self.assertFalse(any(link.get('title')=='Demos' for link in links()))
        self.demo()
        self.assertIn({'url':'https://example.org/project/demos/','title':'Demos'},links())
        self.assertEqual(sum(link.get('title')=='Demos' for link in links()),1)
        builder.demos=False
        self.assertFalse(any(link.get('title')=='Demos' for link in links()))

    def test_explicit_folder_and_portfolio_options(self):
        source=self.root/'other demos';self.demo(source)
        output=self.builder(demos=source).finish_demos()
        self.assertTrue((output/'index.html').is_file())
        output=self.builder(demos={'directory':source,'title':'Isotope models','description':'Scientific comparison.'}).finish_demos()
        self.assertIn('Isotope models',(output/'index.html').read_text())
        self.assertIn('Scientific comparison.',(output/'index.html').read_text())

    def test_docs_template_overrides_are_shared_with_portfolio(self):
        self.demo()
        templates=self.root/'templates';templates.mkdir()
        (templates/'demo_index.html').write_text('<h1>Custom docs: {title}</h1>{cards}')
        (templates/'demo_card.html').write_text('<article>{name}: {description}</article>')
        output=self.builder(templates_directory=str(templates)).finish_demos()
        self.assertIn('Custom docs:',(output/'index.html').read_text())
        self.assertIn('<article>Water: Compare molecular isotope shifts.</article>',(output/'index.html').read_text())

    def test_explicit_missing_folder_fails(self):
        with self.assertRaises(NotADirectoryError):
            self.builder(demos=self.root/'missing').finish_demos()

    def test_overlapping_source_and_output_are_rejected(self):
        self.demo()
        for source in [self.target/'demos',self.target/'demos/nested',self.root]:
            source.mkdir(parents=True,exist_ok=True)
            with self.assertRaises(ValueError):self.builder(demos=source).finish_demos()

    def test_published_tree_remains_usable_after_relocation(self):
        self.demo()
        output=self.builder().finish_demos()
        published=self.root/'_site/demos'
        shutil.copytree(output,published)
        text=(published/'index.html').read_text()
        for anchor in _Links(text).links:
            href=anchor.get('href','')
            if href.startswith('#'):continue
            self.assertFalse(href.startswith(('/','http:','https:','file:')),href)
            self.assertTrue((published/unquote(href)).is_file(),href)


if __name__=='__main__':unittest.main()
