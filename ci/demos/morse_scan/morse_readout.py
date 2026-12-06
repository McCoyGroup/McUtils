"""Readout presentation for an interpolated, synthetic bond scan."""
import numpy as np

from McUtils.Readouts import (
    Readout, ReadoutSection, ReadoutText, ReadoutFields, ReadoutTable,
    Field, FieldSet, Column, TabularData, line_chart,
)


def scan_readout(r_scan, e_scan, r, exact, interpolated, force, exact_force):
    """All distances in bohr, energies in Hartree, and forces in Hartree/bohr."""
    energy_error = np.max(np.abs(interpolated - exact))
    force_error = np.max(np.abs(force - exact_force))
    return Readout(
        ReadoutSection(
            ReadoutText("An illustrative Morse bond potential provides noiseless reference data. "
                        "A quintic McUtils Interpolator reconstructs energy and its derivative; "
                        "force is minus the energy derivative. This is an interpolation benchmark, "
                        "not an electronic-structure calculation or a fitted real molecule."),
            ReadoutFields(FieldSet([
                Field("samples", len(r_scan), label="Energy samples"),
                Field("energy_error", energy_error, label="Maximum energy error", unit="Hartrees"),
                Field("force_error", force_error, label="Maximum force error", unit="Hartrees/BohrRadius"),
            ])),
            title="What the sparse scan recovers", id="summary",
        ),
        ReadoutSection(
            line_chart(r, [exact, interpolated], names=["Morse reference", "Interpolated"],
                       x_label="Bond length", x_unit="BohrRadius", x_quantity="length",
                       y_label="Energy", y_unit="Hartrees", y_quantity="energy",
                       caption="Compare the reconstructed energy with the known reference between scan points.",
                       id="energy", image_size=(680, 300)),
            line_chart(r, [exact_force, force], names=["Analytic reference", "From interpolation"],
                       x_label="Bond length", x_unit="BohrRadius", x_quantity="length",
                       y_label="Force", y_unit="Hartrees/BohrRadius", y_quantity="force",
                       caption="Differentiation amplifies interpolation errors; the repulsive wall is most demanding.",
                       id="forces", image_size=(680, 300)),
            title="Energy and force", id="curves",
        ),
        ReadoutSection(
            ReadoutTable(TabularData([
                Column("bond_length", r_scan, label="Bond length", unit="BohrRadius", quantity="length"),
                Column("energy", e_scan, label="Energy", unit="Hartrees", quantity="energy"),
            ], name="samples")),
            ReadoutText("Query points stay inside the sampled interval; this demo makes no claim about extrapolation."),
            title="Inputs", id="inputs",
        ),
        title="Recovering forces from a sparse bond scan",
        subtitle="McUtils · PotentialData → Interpolator → Readout",
    )
