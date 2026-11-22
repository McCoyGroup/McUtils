"""Unit handling of the pysisyphus calculator wrapper (needs pysisyphus)."""
import importlib.util
import unittest

import numpy as np
from numpy.testing import assert_allclose

from McUtils.ExternalPrograms import PysisCalculator

HAS_PYSIS = importlib.util.find_spec("pysisyphus") is not None
BOHR_IN_ANGSTROM = 0.529177210903
HARTREE_IN_EV = 27.211386245988
X0 = np.array([0., 0., 0., 1.4, 0.1, -.2])  # Angstrom
K = 3.0  # eV / Angstrom^2


def harmonic(coords, order=0, **kw):
    """E = K/2 |x - X0|^2 in eV, x in Angstrom, returning [E, g, H] up to `order`."""
    d = np.asarray(coords).reshape(-1) - X0
    terms = [K / 2 * d @ d, K * d, K * np.eye(len(d))]
    return terms[:order + 1]


@unittest.skipUnless(HAS_PYSIS, "pysisyphus is not installed")
class PysisyphusCalculatorTests(unittest.TestCase):
    def test_energy_forces_and_hessian_are_atomic_units(self):
        calc = PysisCalculator(harmonic, batched_orders=True, distance_units="Angstroms", energy_units="ElectronVolts")
        x_bohr = (X0 + np.array([.1, -.05, 0., .02, 0., .03])) / BOHR_IN_ANGSTROM
        d_ang = x_bohr * BOHR_IN_ANGSTROM - X0
        energy = K / 2 * d_ang @ d_ang / HARTREE_IN_EV
        gradient = K * d_ang / HARTREE_IN_EV * BOHR_IN_ANGSTROM  # Hartree / Bohr
        hessian = K * np.eye(6) / HARTREE_IN_EV * BOHR_IN_ANGSTROM ** 2
        assert_allclose(calc.get_energy(None, x_bohr)["energy"], energy, rtol=1e-12)
        res = calc.get_forces(None, x_bohr)
        assert_allclose(res["energy"], energy, rtol=1e-12)
        assert_allclose(res["forces"], -gradient, rtol=1e-12)
        res = calc.get_hessian(None, x_bohr)
        assert_allclose(res["forces"], -gradient, rtol=1e-12)
        assert_allclose(res["hessian"], hessian, rtol=1e-12)

    def test_forces_match_finite_differences_of_the_energy(self):
        calc = PysisCalculator(harmonic, batched_orders=True, distance_units="Angstroms", energy_units="ElectronVolts")
        x = (X0 + .07) / BOHR_IN_ANGSTROM
        h = 1e-5
        fd = np.array([(calc.get_energy(None, x + h * e)["energy"] - calc.get_energy(None, x - h * e)["energy"]) / (2 * h)
                       for e in np.eye(6)])
        assert_allclose(-calc.get_forces(None, x)["forces"], fd, rtol=1e-6)

    def test_calculator_settings_are_not_passed_to_the_evaluator(self):
        def strict(coords, order=0):  # takes no extra keywords
            return harmonic(coords, order)
        calc = PysisCalculator(strict, batched_orders=True, distance_units="Angstroms",
                               energy_units="ElectronVolts", charge=0, mult=1)
        x = X0 / BOHR_IN_ANGSTROM
        assert_allclose(calc.get_energy(None, x)["energy"], 0., atol=1e-14)
        assert_allclose(calc.get_forces(None, x)["forces"], 0., atol=1e-14)


if __name__ == "__main__":
    unittest.main()
