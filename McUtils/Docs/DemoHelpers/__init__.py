"""Shared demo presentation and export helpers using native scientific interfaces.

Import this package as ``from McUtils.Docs import DemoHelpers``. Plotting,
Readout, IPython, and Psience dependencies are loaded only by the functions that
use them; importing Docs does not load optional demo dependencies.
"""
from pathlib import Path
import json

__all__ = [
    "table", "fields", "export_readout", "publish", "molecular_scene",
    "geometry_gallery", "mode_gallery", "contour_chart", "spectrum_overlay",
    "trajectory_surface_animation", "load_molecule", "conformer_selector"
]


def table(title, columns, units=None):
    """Build a native table section from named columns and optional units."""
    from ...Readouts import ReadoutSection, ReadoutTable, Column, TabularData
    units = {} if units is None else units
    return ReadoutSection(ReadoutTable(TabularData([
        Column(name, values, label=name.replace('_', ' '), unit=units.get(name))
        for name, values in columns.items()
    ])), title=title)


def fields(title, values):
    """Build a native fields section from named scalar or array values."""
    from ...Readouts import ReadoutSection, ReadoutFields, Field, FieldSet
    return ReadoutSection(ReadoutFields(FieldSet([
        Field(name, value, label=name.replace('_', ' ')) for name, value in values.items()
    ])), title=title)


def export_readout(readout, name, *, directory=None, include_json=False, display=True, html_options=None):
    """Save offline HTML and NPZ outside the bundle; optionally save JSON and display.

    The default directory is ``../readouts`` relative to the running demo. Set
    ``display=False`` for batch export without the optional IPython dependency.
    Returns the HTML path.
    ``html_options`` overrides the standalone export defaults, for example
    ``{'mathjax': True, 'offline': False}`` for browser MathJax via CDN.
    """
    directory = Path.cwd().parent / "readouts" if directory is None else Path(directory)
    output = directory / (str(name) + ".html")
    output.parent.mkdir(parents=True, exist_ok=True)
    options = dict(javascript_path="inline", offline=True)
    options.update(html_options or {})
    html = readout.to_html(**options)
    output.write_text(html, encoding="utf-8")
    readout.to_npz(output.with_suffix(".npz"))
    if include_json:
        readout.to_json(output.with_suffix(".json"))
    if display:
        from IPython.display import HTML, display as show
        show(HTML(html))
    return output


def publish(slug, title, explanation, *nodes, model=None, directory=None, display=True, html_options=None):
    """Compose, export, and return a native demo Readout.

    ``model`` defaults to the model text in a local ``demo_context.json`` when
    present. An empty string omits the model section. Numeric data are exported
    as NPZ and JSON alongside the HTML.
    """
    from ...Readouts import Readout, ReadoutSection, ReadoutText
    if model is None:
        context_file = Path('demo_context.json')
        context = json.loads(context_file.read_text(encoding='utf-8')) if context_file.exists() else {}
        model = context.get('model')
    introduction = []
    if model:
        introduction = [ReadoutSection(ReadoutText(model), title='Inputs and model')]
    report = Readout(*introduction, ReadoutText(explanation), *nodes, title=title)
    export_readout(report, slug, directory=directory, include_json=True, display=display,html_options=html_options)
    return report


def molecular_scene(molecule, caption, **plot_options):
    """Compose the molecule's public renderers into a semantic Readout scene."""
    from ...Readouts import ReadoutScene
    def html(view=None):
        options = dict(plot_options)
        if view is not None:
            options.setdefault('view_settings', view.x3d_viewpoint())
        return molecule.plot(backend='x3d', **options).figure.to_x3d()
    return ReadoutScene(model=lambda: molecule.plot(backend='mesh3D', **plot_options).figure,
                        html=html, caption=caption)


def geometry_gallery(molecule, geometries, labels, columns=3):
    """Compare geometries with the native molecule styling and a shared view."""
    import numpy as np
    from ...Readouts import ReadoutGallery
    return ReadoutGallery(*(molecular_scene(molecule.modify(coords=np.asarray(coords)), label)
                           for coords, label in zip(geometries, labels)), shared_view=True, columns=columns)


def conformer_selector(molecule, geometries, energies, *, energy_units="Hartrees",
                       title="Conformer ensemble", align=True):
    """Link an energy-ranked table to native molecular views.

    Geometries follow the molecule's coordinate convention (Cartesian Bohr for
    Psience Molecules); energies use ``energy_units``. The lowest-energy entry
    is selected initially. Proper Eckart rotations preserve stereochemistry.
    The existing native X3D visibility loader releases unselected viewers.
    """
    import numpy as np
    from ...Data import UnitsData
    from ...Jupyter import JHTML
    from ...Readouts import ReadoutSection, ReadoutTable, TabularData, Column
    geometries = np.asarray(geometries, dtype=float)
    energies = np.asarray(energies, dtype=float)
    if (geometries.ndim != 3 or geometries.shape[1:] != np.shape(molecule.coords)
            or energies.shape != (len(geometries),) or not len(energies)):
        raise ValueError("one finite energy and molecular geometry are required per conformer")
    if not (np.all(np.isfinite(geometries)) and np.all(np.isfinite(energies))):
        raise ValueError("conformer geometries and energies must be finite")
    order = np.argsort(energies, kind="stable")
    relative = (energies - energies.min()) * UnitsData.convert(energy_units, "Kilocalories/Mole")
    selected = JHTML.JSVar("conformer", 1, kind="integer", min=1, max=len(order), nullable=False)
    visible = [JHTML.JSVar("show_" + str(i + 1), i == 0, kind="boolean", nullable=False)
               for i in range(len(order))]
    assignments = ",".join("show_" + str(i + 1) + ":rank===" + str(i + 1) for i in range(len(order)))
    state = JHTML.JSState(selected, *visible, script=(
        'return state.subscribe(()=>{const rank=state.get("conformer");state.patch({' + assignments + '});});'))
    table = ReadoutTable(TabularData([
        Column("rank", np.arange(1, len(order) + 1), label="Rank"),
        Column("conformer", order, label="Generated conformer"),
        Column("relative_energy", relative[order], label="Relative energy", unit="Kilocalories/Mole")
    ]), row_key="rank", bind={"selection": selected})
    reference = molecule.modify(coords=geometries[order[0]])
    views = []
    for rank, index in enumerate(order):
        conformer = molecule.modify(coords=geometries[index])
        if align:
            conformer = conformer.get_embedded_molecule(ref=reference, proper_rotation=True, embed_properties=False)
        scene = molecular_scene(conformer, "Conformer " + str(index),
                                subplot_kw={"visibility_loading": True})
        views.append(ReadoutSection(scene, title=f"Rank {rank + 1}: ΔE = {relative[index]:.4f} kcal/mol",
                                    bind={"visible": visible[rank]}))
    return ReadoutSection(table, *views, state=state, title=title)


def mode_gallery(molecule, indices, labels, extent=.5):
    """Animate selected normal modes and label their harmonic frequencies."""
    from ...Data import UnitsData
    from ...Readouts import ReadoutScene, ReadoutGallery
    modes = molecule.get_normal_modes(use_internals=False, project_transrot=True)
    scenes = []
    for index, label in zip(indices, labels):
        def model(index=int(index)):
            return molecule.animate_mode(index, modes=modes, backend='mesh3D', steps=16, extent=extent)
        def html(view=None, index=int(index)):
            options = {} if view is None else {'view_settings': view.x3d_viewpoint()}
            return molecule.animate_mode(index, modes=modes, backend='x3d', steps=16, extent=extent, **options)
        frequency = float(modes.freqs[index] * UnitsData.convert('Hartrees', 'Wavenumbers'))
        scenes.append(ReadoutScene(model=model, html=html, animated=True,
                                   caption=f'{label} ({frequency:.1f} cm⁻¹)', id='mode_' + str(index + 1)))
    return ReadoutGallery(*scenes, shared_view=True, columns=2)


def contour_chart(x, y, values, *, title, x_label, y_label, id, **options):
    """Create a native McUtils contour plot with its numerical data attached."""
    import numpy as np
    from ...Plots import ContourPlot
    from ...Readouts import ReadoutPlot, ArrayData
    def graphics():
        settings = dict(options)
        colorbar = settings.pop('colorbar', True)
        graphic = ContourPlot(x, y, values, axes_labels=[x_label, y_label], plot_label=title, **settings)
        if colorbar:
            graphic.add_colorbar(**(colorbar if isinstance(colorbar, dict) else {}))
        return graphic
    return ReadoutPlot(graphics, caption=title, id=id,
                       data=ArrayData(id, np.asarray(values), axes=(y_label, x_label)))


def spectrum_overlay(spectra, labels, *, weights=None, breadth=10, freq_range=None, title, id):
    """Compare native broadened spectra on a common, unrenormalized scale."""
    import numpy as np
    from Psience.Spectra import DiscreteSpectrum
    from ...Readouts import ReadoutPlot, FieldSet, Field
    weights = np.ones(len(spectra)) if weights is None else np.asarray(weights)
    def graphics():
        figure = None
        for i, (spectrum, label, weight) in enumerate(zip(spectra, labels, weights)):
            curve = DiscreteSpectrum(np.asarray(spectrum.frequencies), np.asarray(spectrum.intensities) * weight).broaden(breadth=breadth)
            bounds = {} if freq_range is None else dict(freq_min=freq_range[0], freq_max=freq_range[1])
            figure = curve.plot(figure=figure, label=label, adjust_width=False, renormalize=False,
                                axes_labels=['Frequency (cm⁻¹)', 'Population-weighted strength density' if np.any(weights != 1) else 'Transition-strength density'],
                                **({'plot_legend': True} if i == len(spectra) - 1 else {}), **bounds)
        return figure
    data = FieldSet([Field(label + '_frequencies', spectrum.frequencies) for spectrum, label in zip(spectra, labels)] +
                    [Field(label + '_intensities', np.asarray(spectrum.intensities) * weight) for spectrum, label, weight in zip(spectra, labels, weights)])
    return ReadoutPlot(graphics, data=data, id=id,
                       caption=title + f'. Unit-area Gaussian broadening with a common σ = {breadth:g} cm⁻¹ preserves the transition-strength areas.', title=title)


def trajectory_surface_animation(x, y, surface, frames, energies, times):
    """Animate trajectories with native McUtils Plotly plots and frame controls."""
    from ...Plots import Plot3D, ScatterPlot3D, ColorPalette
    from ...Readouts import ReadoutPlot, FieldSet, Field
    palette = ColorPalette('default', cycle=True)
    colors = [palette[i] for i in range(frames.shape[1])]
    graphic = Plot3D(x, y, surface, backend='plotly3D', image_size=(850, 620),
                     axes_labels=['Bend coordinate Q₁', 'Stretch coordinate Q₂', 'Potential (cm⁻¹)'],
                     plot_style={'opacity': .72, 'showscale': True})
    for i, color in enumerate(colors):
        ScatterPlot3D(frames[:, i, 0], frames[:, i, 1], energies[:, i], figure=graphic,
                       plot_style={'mode': 'lines', 'line': {'color': color, 'width': 3}, 'name': 'Trajectory ' + str(i + 1)})
    ScatterPlot3D(frames[0, :, 0], frames[0, :, 1], energies[0], figure=graphic,
                   plot_style={'marker': {'color': colors, 'size': 7}, 'name': 'Current positions'})
    marker_index = frames.shape[1] + 1
    native_frames = [ScatterPlot3D(frame[:, 0], frame[:, 1], energy, backend='plotly3D',
                                    plot_style={'marker': {'color': colors, 'size': 7}, 'name': 'Current positions'})
                     for frame, energy in zip(frames, energies)]
    graphic.animate_frames(native_frames, traces=[marker_index], frame_duration=65,
                           frame_labels=[f'{time:.2f}' for time in times], frame_label='Time (fs): ')
    return ReadoutPlot(graphic, id='surface_animation',
                       caption='Native McUtils animation: the time slider moves the trajectories over the fixed quartic surface.',
                       data=FieldSet([Field('time_fs', times), Field('normal_coordinates', frames), Field('potential_cm-1', energies)]))


def load_molecule(name, directory="data"):
    """Load a compact molecular state previously saved with Molecule.to_state()."""
    from Psience.Molecools import Molecule
    from ...Scaffolding import JSONSerializer
    with open(Path(directory) / (name + ".json")) as source:
        state = JSONSerializer().deserialize(source)
    return Molecule.from_state(state)
