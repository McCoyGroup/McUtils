"""Public helper-package exports, native Readouts, and bundled resource lookup."""
import inspect
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

import numpy as np
from McUtils import Docs
from McUtils.Docs import Demo, DemoHelpers, DemoPortfolio, DocBuilder
from McUtils.Readouts import Readout, ReadoutText, FieldSet


class DemoHelpersTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='demo helpers ')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def test_docs_exports_the_package_without_flattening_functions(self):
        self.assertIsInstance(DemoHelpers, types.ModuleType)
        self.assertTrue(hasattr(DemoHelpers, '__path__'))
        self.assertIn('DemoHelpers', Docs.__all__)
        for name in DemoHelpers.__all__:
            self.assertNotIn(name, Docs.__all__)
            self.assertIsNot(getattr(Docs, name, None), getattr(DemoHelpers, name))
        self.assertNotIn('line_chart', DemoHelpers.__all__)
        self.assertNotIn('matrix_chart', DemoHelpers.__all__)

    def test_helper_module_loads_without_scientific_or_notebook_dependencies(self):
        path = inspect.getmodule(DemoHelpers.publish).__file__
        code = "import runpy,sys; runpy.run_path(sys.argv[1],run_name='helper_probe'); assert not any(n.split('.')[0] in {'McUtils','Psience','IPython','numpy','matplotlib','plotly'} for n in sys.modules)"
        result = subprocess.run([sys.executable, '-I', '-S', '-c', code, path], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_table_and_fields_preserve_named_scientific_data(self):
        report = Readout(DemoHelpers.table('Energies', {'state': [0, 1], 'energy': [1., 2.]}, {'energy': 'Hartrees'}),
                         DemoHelpers.fields('Parameters', {'mass': 2., 'grid_points': 101}))
        data, metadata = report.to_flat_data()
        np.testing.assert_array_equal(data['readout/energies/state'], [0, 1])
        np.testing.assert_array_equal(data['readout/energies/energy'], [1., 2.])
        self.assertEqual(metadata['readout/energies/energy']['unit'], 'Hartrees')
        self.assertEqual(data['readout/parameters/mass'], 2.)
        self.assertEqual(data['readout/parameters/grid_points'], 101)
        html = report.to_html(offline=True, javascript_path='inline')
        self.assertIn('Energies', html)
        self.assertIn('Parameters', html)

    def test_conformer_selector_preserves_geometry_and_energy_identity(self):
        class Geometry:
            def __init__(self, coords):self.coords=np.asarray(coords)
            def modify(self, *, coords):return Geometry(coords)
        molecule=Geometry(np.zeros((2,3)))
        geometries=np.arange(18,dtype=float).reshape(3,2,3)
        section=DemoHelpers.conformer_selector(molecule,geometries,[1.,3.,0.],
            energy_units='Kilocalories/Mole',align=False)
        table=section.children[0]
        np.testing.assert_array_equal(table.data['conformer'].values,[2,0,1])
        np.testing.assert_allclose(table.data['relative_energy'].values,[0.,1.,3.])
        np.testing.assert_array_equal(molecule.coords,np.zeros((2,3)))
        self.assertEqual(len(section.children),4)
        self.assertIsNotNone(section.state)

    def test_conformer_selector_rejects_missing_or_nonfinite_records(self):
        molecule=types.SimpleNamespace(coords=np.zeros((2,3)))
        for coords,energies in [(np.zeros((0,2,3)),[]), (np.zeros((2,2,3)),[0.]),
                               (np.zeros((1,2,3)),[np.nan])]:
            with self.subTest(shape=coords.shape):
                with self.assertRaises(ValueError):
                    DemoHelpers.conformer_selector(molecule,coords,energies)

    def test_publish_uses_model_context_and_exports_all_formats(self):
        bundle = self.root / 'bundle';bundle.mkdir()
        (bundle / 'demo_context.json').write_text(json.dumps({'question': 'OLD_QUESTION', 'model': 'Fixed potential and mass.', 'interpretation': 'OLD_EXERCISE'}))
        original = Path.cwd()
        try:
            os.chdir(bundle)
            report = DemoHelpers.publish('result', 'Energies', 'Calculated levels.',
                                          DemoHelpers.fields('Values', {'energy': 1.25}), display=False)
        finally:
            os.chdir(original)
        output = self.root / 'readouts/result'
        self.assertTrue(output.with_suffix('.html').is_file())
        self.assertTrue(output.with_suffix('.npz').is_file())
        self.assertTrue(output.with_suffix('.json').is_file())
        text = output.with_suffix('.html').read_text()
        self.assertIn('Fixed potential and mass.', text)
        self.assertNotIn('OLD_QUESTION', text)
        self.assertNotIn('OLD_EXERCISE', text)
        self.assertEqual(report.to_flat_data()[0]['readout/values'], 1.25)

    def test_seed_export_preserves_default_formats_and_notebook_display(self):
        report = Readout(ReadoutText('A numerical result.'))
        with mock.patch('IPython.display.display') as display:
            path = DemoHelpers.export_readout(report, 'seed', directory=self.root)
        self.assertEqual(path, self.root / 'seed.html')
        self.assertTrue(path.is_file())
        self.assertTrue(path.with_suffix('.npz').is_file())
        self.assertFalse(path.with_suffix('.json').exists())
        display.assert_called_once()

    def test_spectral_overlay_attaches_population_weighted_intensities(self):
        fake_spectra = types.ModuleType('Psience.Spectra')
        fake_spectra.DiscreteSpectrum = mock.Mock()
        psience = types.ModuleType('Psience');psience.__path__ = []
        spectra = [types.SimpleNamespace(frequencies=np.array([100., 200.]), intensities=np.array([2., 3.])),
                   types.SimpleNamespace(frequencies=np.array([110., 210.]), intensities=np.array([4., 8.]))]
        with mock.patch.dict(sys.modules, {'Psience': psience, 'Psience.Spectra': fake_spectra}):
            plot = DemoHelpers.spectrum_overlay(spectra, ['ground', 'excited'], weights=[.8, .2], title='Bands', id='bands')
        data = Readout(plot).to_flat_data()[0]
        np.testing.assert_allclose(data['readout/bands/ground_intensities'], [1.6, 2.4])
        np.testing.assert_allclose(data['readout/bands/excited_intensities'], [.8, 1.6])
        fake_spectra.DiscreteSpectrum.assert_not_called()

    def test_resources_supply_launchers_portfolios_and_docs(self):
        module = inspect.getmodule(Demo)
        resources = Path(module.__file__).with_name('resources')
        self.assertFalse(Path(module.__file__).with_name('DemoLaunch.sh').exists())
        self.assertFalse(Path(module.__file__).with_name('templates').exists())
        for name in ['DemoLaunch.sh', 'DemoLaunch.ps1', 'DemoLaunch.cmd', 'DEMO_INSTRUCTIONS.md',
                     'templates/demo_index.html', 'templates/demo_card.html', 'repo_templates/_config.yml']:
            self.assertTrue((resources / name).is_file(), name)
        folder = self.root / 'demos'
        Demo('Example', description='A model.', packages=(), python='3.11').write(folder / 'example')
        index = DemoPortfolio(folder).build()
        self.assertIn('A model.', index.read_text())
        builder = DocBuilder(root=str(self.root), target=str(self.root / 'docs'),
                             config={'title': 'Test', 'url': 'https://example.org/Test/', 'gh_repo': 'Test'})
        self.assertEqual(Path(builder.template_dir.locate('_config.yml')), resources / 'repo_templates/_config.yml')
        builder.create_layout()
        self.assertTrue((self.root / 'docs/Gemfile').is_file())


if __name__ == '__main__':
    unittest.main()
