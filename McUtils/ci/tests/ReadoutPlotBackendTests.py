"""Native plotting, styling and animation contracts used by scientific Readouts."""
import ast
import inspect
import io
import json
import os
from html.parser import HTMLParser
from pathlib import Path
import unittest
from unittest import mock

import numpy as np

from McUtils.Plots import GraphicsGrid, GraphicsBase, Graphics3D, Plot, Plot3D, ScatterPlot3D, Polygon, ArrayPlot
from McUtils.Readouts import (Readout, ReadoutPlot, ReadoutEquation, line_chart, stick_chart,
    bar_chart, level_chart, matrix_chart, SoftwareRasterizer, SceneView, PosterRequest, MeshSceneSource)
from McUtils.ExternalPrograms import CubePropEvaluator
from McUtils.Numputils.Readouts import OptimizationRun


@unittest.skipUnless(os.environ.get("MCUTILS_TEST_EXTRAS") == "1", "optional plotting dependencies; set MCUTILS_TEST_EXTRAS=1")
class ReadoutPlotBackendTests(unittest.TestCase):
    def test_standalone_scenes_load_only_while_visible_by_default(self):
        from McUtils.Readouts import ReadoutScene
        report=Readout(ReadoutScene(html=lambda view=None:Graphics3D(backend='x3d').figure.to_x3d()))
        html=report.to_html(offline=True,javascript_path='inline')
        self.assertIn('<mcutils-x3d-visibility',html)
        eager=report.to_html(offline=True,javascript_path='inline',style={'scene':{'visibility_loading':False}})
        self.assertNotIn('<mcutils-x3d-visibility',eager)

    def test_grid_spacing_stays_in_panel_pixels_across_exports(self):
        grid = GraphicsGrid(nrows=1, ncols=2, subimage_size=(420, 320))
        self.addCleanup(grid.close)
        Plot([0, 1], [0, 1], figure=grid[0, 0])
        Plot([0, 1], [1, 0], figure=grid[0, 1])
        expected = None
        for _ in range(4):
            grid.prep_show()
            positions = np.array([axis.get_position().bounds for axis in grid.figure.obj.axes])
            if expected is None:
                expected = positions.copy()
            else:
                np.testing.assert_allclose(positions, expected, atol=1e-12, rtol=0)
            width, height = grid.image_size
            self.assertAlmostEqual((positions[1, 0] - positions[0, 0] - positions[0, 2]) * width, 50.)
            np.testing.assert_allclose(positions[:, 2:] * [width, height], [[420, 320], [420, 320]])
        chart = ReadoutPlot(grid)
        self.assertTrue(chart.to_png().startswith(b'\x89PNG'))
        self.assertIn('<svg', chart.to_svg())
        np.testing.assert_allclose([axis.get_position().bounds for axis in grid.figure.obj.axes], expected)

    def test_grid_fractional_spacing_uses_declared_panel_size(self):
        grid = GraphicsGrid(nrows=2, ncols=2, subimage_size=(300, 240), spacings=(.15, .2))
        self.addCleanup(grid.close)
        grid.prep_show()
        self.assertEqual(grid.spacings, (45, 48))
        positions = np.array([axis.get_position().bounds for axis in grid.figure.obj.axes])
        width, height = grid.image_size
        self.assertAlmostEqual((positions[1, 0] - positions[0, 0] - positions[0, 2]) * width, 45.)
        self.assertAlmostEqual((positions[0, 1] - positions[2, 1] - positions[2, 3]) * height, 48.)

    def test_grid_uneven_panel_sizes_keep_pixel_gutters(self):
        grid = GraphicsGrid(nrows=2, ncols=2, subimage_size=(300, 260), spacings=(50, 40))
        self.addCleanup(grid.close)
        grid[0, 0].image_size = (400, 350)
        grid[0, 1].image_size = (300, 200)
        for _ in range(2):
            grid.prep_show()
            positions = np.array([axis.get_position().bounds for axis in grid.figure.obj.axes])
            width, height = grid.image_size
            self.assertAlmostEqual((positions[1, 0]-positions[0, 0]-positions[0, 2])*width, 50.)
            self.assertAlmostEqual((positions[0, 1]-positions[2, 1]-positions[2, 3])*height, 40.)

    def test_point_group_default_disks_render_as_mesh_geometry(self):
        from McUtils.Symmetry import PointGroup
        group = PointGroup.from_name('Cv', 2)
        graphics = Graphics3D(backend='mesh3D')
        self.addCleanup(graphics.close)
        group.plot(figure=graphics, radius=1.2)
        source = MeshSceneSource(graphics.figure)
        geometry = source.vertices()
        self.assertGreater(len(geometry), 30)
        self.assertTrue(np.all(np.isfinite(geometry)))

    def test_all_chart_builders_return_native_graphics(self):
        charts = [line_chart([0, 1], [2, 3]), stick_chart([1, 2], [3, 4]),
            bar_chart(['first', 'second'], [2, 1]), bar_chart(['first', 'second'], [2, 1], horizontal=False),
            level_chart([1, 3], labels=['ground', 'excited']), matrix_chart([[1, -.2], [-.2, 2]])]
        for chart in charts:
            with self.subTest(chart=type(chart).__name__):
                graphics = chart.get_graphics()
                self.assertIsInstance(graphics, GraphicsBase)
                self.assertTrue(chart.to_png().startswith(b'\x89PNG'))
                self.assertIn('<svg', chart.to_svg())
                graphics.close()

    def test_line_lists_are_one_series_and_native_palette_is_preserved(self):
        chart = line_chart([0, 1], [2, 3])
        np.testing.assert_array_equal(chart.data.columns[1].values, [2, 3])
        themed = line_chart([0, 1], [[1, 2], [2, 3]], names=['a', 'b'], palette=['#123456', '#abcdef'])
        graphics = themed.get_graphics()
        self.assertEqual([line.get_color().lower() for line in graphics.figure.obj.axes[0].lines], ['#123456', '#abcdef'])
        reference = Plot([0, 1], [1, 2], label='a', palette=['#123456', '#abcdef'])
        reference = Plot([0, 1], [2, 3], figure=reference, label='b', plot_legend=True)
        self.assertEqual(graphics.image_size, reference.image_size)
        with self.assertRaises(ValueError):line_chart([0, 1], [[1, 2], [2, 3]], names=['one'])

    def test_default_palette_matches_native_plot_and_explicit_options_win(self):
        reference = Plot([0, 1], [2, 3])
        chart = line_chart([0, 1], [2, 3]).get_graphics()
        self.assertEqual(chart.graphics[0].get_color(), reference.graphics[0].get_color())
        explicit = stick_chart([1, 2], [3, 4], image_size=(500, 250), color='orange').get_graphics()
        self.assertEqual(explicit.image_size, (500, 250))

    def test_native_colorbar_labels_and_array_backgrounds(self):
        graphic = ArrayPlot(np.eye(3), colorbar={'label':'Density'}, background=np.array([.9, .95, 1.]))
        graphic.prep_show()
        np.testing.assert_array_equal(graphic.background, [.9, .95, 1.])
        self.assertEqual(graphic.figure.obj.axes[-1].get_ylabel(), 'Density')

    def test_equations_and_software_posters_use_native_graphics(self):
        equation = ReadoutEquation(r'E=\frac{1}{2}x^2')
        self.assertTrue(equation.to_png().startswith(b'\x89PNG'))
        self.assertIn('<svg', equation.to_svg())
        graphic = Graphics3D(backend='mesh3D')
        Polygon([[0, -1, -1], [0, 1, -1], [0, 0, 1]], color='red').plot(graphic)
        source = MeshSceneSource(graphic.figure)
        request = PosterRequest(source, SceneView.fit(source.vertices(), aspect=2), 200, 100)
        png = SoftwareRasterizer(validate=True).rasterize(request)
        self.assertEqual((int.from_bytes(png[16:20], 'big'), int.from_bytes(png[20:24], 'big')), (200, 100))

    def test_mathjax_equations_bypass_svg_and_preserve_tex(self):
        equation=ReadoutEquation(r'\begin{aligned} \chi&=\sqrt I\,\psi\\ \Phi&=\chi/R \end{aligned}')
        report=Readout(equation,ReadoutEquation(r'x<y'))
        with mock.patch.object(equation,'to_svg',side_effect=AssertionError('SVG must not render')):
            html=report.to_html(mathjax=True,javascript_path='inline')
        self.assertIn('&quot;adapter&quot;:&quot;mathjax&quot;',html)
        self.assertIn('data-latex=',html)
        self.assertIn('\\begin{aligned}',html)
        self.assertIn('x&lt;y',html)
        self.assertEqual(html.count('id="mcutils-apps-native-js"'),1)

    def test_mathjax_fragment_declares_the_runtime_and_svg_remains_default(self):
        report=Readout(ReadoutEquation('x=1'))
        svg=report.to_html(javascript_path='inline')
        self.assertNotIn('&quot;adapter&quot;:&quot;mathjax&quot;',svg)
        fragment=report.to_html_fragment(mathjax='https://example.org/tex-svg.js',javascript_path='inline')
        self.assertIn('mathjax',fragment.needs)
        self.assertEqual(fragment.runtime['mathjax'],{'script':'https://example.org/tex-svg.js','inline':False})
        self.assertIn('mcutils-ui',fragment.needs)
        for invalid in (1,[],{},''):
            with self.assertRaises(ValueError):report.to_html(mathjax=invalid,javascript_path='inline')

    def test_offline_mathjax_uses_one_supplied_bundle_without_fetching(self):
        import tempfile
        from McUtils.Jupyter import JHTML
        defining=inspect.getmodule(JHTML.JSState)
        with tempfile.TemporaryDirectory() as tmp:
            bundle=Path(tmp)/'mathjax.js';bundle.write_text('window.TEST_MATHJAX_LOCAL_BUNDLE=true;')
            report=Readout(ReadoutEquation('x=1'),ReadoutEquation('y=2'))
            with mock.patch.object(defining,'_fetch_asset',side_effect=AssertionError('network disabled')):
                html=report.to_html(mathjax=True,offline=True,javascript_path='inline',asset_paths={'mathjax':bundle})
        self.assertEqual(html.count('id="mcutils-mathjax-js"'),1)
        self.assertEqual(html.count('window.TEST_MATHJAX_LOCAL_BUNDLE=true;'),1)

    def test_mathjax_equation_visibility_keeps_the_math_adapter(self):
        from McUtils.Jupyter import JHTML
        shown=JHTML.JSVar('shown',True,kind='boolean',nullable=False)
        report=Readout(ReadoutEquation('x=1',bind={'visible':shown}),state=JHTML.JSState(shown))
        html=report.to_html(mathjax=True,javascript_path='inline')
        self.assertIn('&quot;adapter&quot;:&quot;mathjax&quot;',html)
        self.assertIn('&quot;visible&quot;:{&quot;variable&quot;:&quot;shown&quot;',html)
        self.assertNotIn('&quot;adapter&quot;:&quot;dom&quot;',html)

    def test_demo_export_options_reach_the_readout_renderer(self):
        import tempfile
        from McUtils.Docs import DemoHelpers
        report=Readout(ReadoutEquation('x=1'))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(report,'to_html',return_value='<html></html>') as export:
            DemoHelpers.export_readout(report,'math',directory=tmp,display=False,
                html_options={'mathjax':True,'offline':False})
            export.assert_called_once_with(javascript_path='inline',offline=False,mathjax=True)
            self.assertEqual((Path(tmp)/'math.html').read_text(),'<html></html>')

    def test_cube_slice_selection_uses_array_plots_and_retains_selected_values(self):
        values = np.arange(4 * 5 * 6, dtype=float).reshape(4, 5, 6)
        field = CubePropEvaluator(np.zeros(3), np.eye(3), values.shape, values)
        readout = field.to_readout(include=['slices'], slices={'indices':[1, 2, 3]})
        plots = [node for _, node in readout.walk() if isinstance(node, ReadoutPlot)]
        self.assertEqual(len(plots), 3)
        for axis, (plot, index) in enumerate(zip(plots, [1, 2, 3])):
            self.assertIsInstance(plot.get_graphics(), ArrayPlot)
            np.testing.assert_array_equal(plot.data.array, np.take(values, index, axis=axis))
        with self.assertRaises(ValueError):field.to_readout(include=['slices'], slices={'indices':[9, 0, 0]}, strict=True)

    def test_optimization_paths_and_fitted_points_use_native_plots(self):
        from McUtils.Numputils import iterative_step_minimize, NewtonStepFinder, polyfit_minima
        f = lambda x, mask=None: np.sum((np.asarray(x) - 1) ** 2, axis=-1)
        g = lambda x, mask=None: 2 * (np.asarray(x) - 1)
        h = lambda x, mask=None: np.broadcast_to(2 * np.eye(2), np.asarray(x).shape[:-1] + (2, 2))
        guess = np.array([[0., 0.], [2., 3.]])
        result = iterative_step_minimize(guess, NewtonStepFinder(f, g, h, line_search=False),
            return_trajectory=True, max_iterations=20, tol=1e-8, logger=False)
        run = OptimizationRun.from_step_result(result, guess=guess, function=f)
        readout = run.to_readout(include=['paths'], strict=True)
        plot, = [node for _, node in readout.walk() if isinstance(node, ReadoutPlot)]
        self.assertIsInstance(plot.get_graphics(), GraphicsBase)
        self.assertTrue(plot.to_png().startswith(b'\x89PNG'))
        np.testing.assert_allclose(plot.data.array, np.concatenate(run.paths))
        x = np.linspace(-1, 1, 9)
        fitted = OptimizationRun.from_critical_points(polyfit_minima(x, (x - .3) ** 2), x, (x - .3) ** 2)
        readout = fitted.to_readout(include=['fit'], strict=True)
        plot, = [node for _, node in readout.walk() if isinstance(node, ReadoutPlot)]
        self.assertIsInstance(plot.get_graphics(), GraphicsBase)
        self.assertTrue(plot.to_png().startswith(b'\x89PNG'))
        np.testing.assert_allclose(fitted.points, [[.3]], atol=1e-6)

    def test_builtin_readout_drawing_modules_do_not_import_matplotlib(self):
        modules = [inspect.getmodule(line_chart), inspect.getmodule(ReadoutPlot), inspect.getmodule(SoftwareRasterizer), inspect.getmodule(OptimizationRun)]
        sources = [Path(module.__file__) for module in modules]
        sources.append(Path(inspect.getmodule(CubePropEvaluator).__file__).parent/'Readouts/Volumes.py')
        # The direct drawing implementations, not compatibility with caller-supplied figures.
        for source in sources:
            tree = ast.parse(source.read_text())
            imports = [node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
            imports += [alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names]
            self.assertFalse(any(name and name.startswith('matplotlib') for name in imports), str(source))


@unittest.skipUnless(os.environ.get("MCUTILS_TEST_EXTRAS") == "1", "optional Plotly dependencies; set MCUTILS_TEST_EXTRAS=1")
class PlotlyReadoutAnimationTests(unittest.TestCase):
    def test_native_animation_survives_python_and_readout_export(self):
        plot = Plot([0, 1], [0, 0], backend='plotly')
        frames = [Plot([0, 1], [0, n], backend='plotly') for n in range(3)]
        result = plot.animate_frames(frames, traces=[0], frame_labels=['0 fs', '1 fs', '2 fs'], animation_duration=1)
        self.assertIs(result, plot.figure)
        native = plot.figure.to_plotly()
        self.assertEqual(len(native.frames), 3)
        self.assertEqual(list(native.frames[2].data[0].y), [0, 2])
        self.assertEqual(list(native.frames[2].traces), [0])
        self.assertNotIn('annotations', plot.figure.prep_dict())
        self.assertEqual([b.label for b in native.layout.updatemenus[0].buttons], ['Play', 'Pause'])
        html = Readout(ReadoutPlot(plot)).to_html(offline=True, javascript_path='inline')
        class Manifest(HTMLParser):
            figures = []
            def handle_starttag(self, tag, attrs):
                value = dict(attrs).get('data-mcjs-bind')
                if value:
                    data = json.loads(value)
                    if data['adapter'] == 'plotly':self.figures.append(data['options']['figure'])
        parser = Manifest();parser.feed(html)
        self.assertEqual(len(parser.figures), 1)
        self.assertEqual(parser.figures[0]['frames'][2]['data'][0]['y'], [0, 2])
        self.assertEqual(parser.figures[0]['layout']['sliders'][0]['steps'][2]['label'], '2 fs')
        self.assertFalse(parser.figures[0]['layout']['updatemenus'][0]['buttons'][0]['execute'])
        self.assertFalse(parser.figures[0]['layout']['sliders'][0]['steps'][0]['execute'])
        from McUtils.Jupyter import JSState
        with JSState.rendering(javascript_path='inline', offline=True):
            self.assertIn('data-mcjs-bind', plot.figure.to_html())

    def test_3d_readout_manifest_normalizes_unset_styles_and_axis_aliases(self):
        plot = Plot3D([0, 1], [0, 1], [[0, 1], [1, 2]], backend='plotly3D', axes_labels=['Q1', 'Q2', 'V'])
        ScatterPlot3D([0], [0], [0], figure=plot)
        plot.animate_frames([ScatterPlot3D([1], [1], [2], backend='plotly3D')], traces=[1])
        html = Readout(ReadoutPlot(plot)).to_html(offline=True, javascript_path='inline')
        class Manifest(HTMLParser):
            figures = []
            def handle_starttag(self, tag, attrs):
                value = dict(attrs).get('data-mcjs-bind')
                if value:
                    data = json.loads(value)
                    if data['adapter'] == 'plotly':self.figures.append(data['options']['figure'])
        parser = Manifest();parser.feed(html)
        spec, = parser.figures
        for trace in spec['data'] + spec['frames'][0]['data']:
            for key in ('marker', 'line'):
                if key in trace:self.assertIsInstance(trace[key], dict)
        self.assertEqual(spec['layout']['scene']['xaxis']['title']['text'], 'Q1')
        self.assertNotIn('title_text', spec['layout']['scene']['xaxis'])

    def test_axes_frames_export_only_the_selected_axes(self):
        plot = Plot([0, 1], [0, 0], backend='plotly')
        frame = Plot([0, 1], [0, 2], backend='plotly')
        # A second axes belongs to the same figure but is not part of this frame.
        frame.figure.create_axes().plot([0, 1], [99, 99])
        plot.animate_frames([frame.axes], traces=[0])
        native = plot.figure.to_plotly()
        self.assertEqual(len(native.frames[0].data), 1)
        self.assertEqual(list(native.frames[0].data[0].y), [0, 2])

    def test_animation_rejects_ambiguous_frames(self):
        plot = Plot([0, 1], [0, 0], backend='plotly')
        with self.assertRaises(ValueError):plot.animate_frames([])
        with self.assertRaises(ValueError):plot.animate_frames([{'data':[]}], frame_labels=[])
        with self.assertRaises(ValueError):plot.animate_frames([{'name':'same','data':[]}, {'name':'same','data':[]}])
        with self.assertRaises(ValueError):plot.animate_frames([{'data':[]}], traces=[0])

    def test_replacing_frames_reuses_controls_and_preserves_custom_menus(self):
        plot = Plot([0, 1], [0, 0], backend='plotly')
        custom = {'type':'buttons', 'buttons':[{'label':'Custom', 'method':'relayout', 'args':[{}]}]}
        plot.figure.layout['updatemenus'] = [custom]
        plot.animate_frames([{'name':1, 'data':[{'y':[0, 1]}]}])
        plot.animate_frames([{'name':2, 'data':[{'y':[0, 2]}]}])
        native = plot.figure.to_plotly()
        self.assertEqual(len(native.layout.updatemenus), 2)
        self.assertEqual(len(native.layout.sliders), 1)
        self.assertEqual(native.frames[0].name, '2')
        plot.animate_frames([{'data':[{'y':[0, 3]}]}], controls=False)
        native = plot.figure.to_plotly()
        self.assertEqual(len(native.layout.updatemenus), 1)
        self.assertEqual(native.layout.updatemenus[0].buttons[0].label, 'Custom')
        self.assertEqual(len(native.layout.sliders), 0)

    def test_static_export_delegates_to_plotly_image_api(self):
        import plotly.graph_objects as go
        plot = Plot([0, 1], [1, 2], backend='plotly')
        sink = io.BytesIO()
        with mock.patch.object(go.Figure, 'write_image') as write:
            plot.savefig(sink, format='png', bbox_inches='tight', dpi=144)
        write.assert_called_once()
        self.assertIs(write.call_args.args[0], sink)
        self.assertEqual(write.call_args.kwargs['format'], 'png')
        self.assertEqual(write.call_args.kwargs['scale'], 2)
        self.assertNotIn('bbox_inches', write.call_args.kwargs)


if __name__ == '__main__':unittest.main()
