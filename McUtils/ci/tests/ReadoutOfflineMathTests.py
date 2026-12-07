"""Offline equations must render extension macros without secondary assets."""
from pathlib import Path
import importlib.util,tempfile,unittest

class ReadoutOfflineMathTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec('playwright') is not None,'optional Playwright integration test')
    def test_tex_extension_renders_with_all_secondary_requests_blocked(self):
        from McUtils.Readouts import Readout,ReadoutEquation
        from playwright.sync_api import sync_playwright
        report=Readout(ReadoutEquation(r'\boldsymbol\kappa=\begin{pmatrix}1&2\\3&4\end{pmatrix}'))
        with tempfile.TemporaryDirectory(prefix='mcutils-offline-math-') as tmp:
            page_path=Path(tmp)/'index.html'
            page_path.write_text(report.to_html(offline=True,mathjax=True))
            with sync_playwright() as p:
                try:browser=p.chromium.launch(headless=True,args=['--no-sandbox'])
                except Exception as error:
                    if 'Executable doesn\'t exist' in str(error):self.skipTest('Playwright Chromium is not installed')
                    raise
                try:
                    page=browser.new_page();secondary=[]
                    def requests(route):
                        if route.request.url==page_path.as_uri():route.continue_()
                        else:secondary.append(route.request.url);route.abort()
                    page.route('**/*',requests)
                    page.goto(page_path.as_uri())
                    page.wait_for_function("() => [...document.querySelectorAll('.mcr-eq')].every(e=>e.dataset.mcjsStatus==='ready' && e.querySelector('mjx-container'))",timeout=30000)
                    self.assertEqual(page.locator('merror,[data-mml-node="merror"]').count(),0)
                    self.assertEqual(secondary,[])
                finally:browser.close()

if __name__=='__main__':unittest.main()
