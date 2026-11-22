"""
Tests for ``ConvergenceCheck`` and the ``convergence_check`` option of the iterative
minimizers (McUtils.Numputils).

All thresholds are atomic units (Hartree, Hartree/Bohr, Bohr); the check never converts
units, and molecular callers convert their state first (``coordinate_transform``).
geomeTRIC quotes its displacement thresholds in Angstrom, so they appear below converted
to Bohr.

With no ``convergence_check`` and no ``tol``, the general-purpose minimizers keep the
legacy max|g| < 1e-8 test. Gaussian's flat-surface rule is part of the ``gau*`` presets
and can be added to any check.

Sources for the preset values:
  - optking/Psi4 convergence table (GAU*, NWCHEM_LOOSE, TURBOMOLE, CFOUR, QCHEM, MOLPRO,
    the Gaussian flat-surface rule and the Q-Chem/Molpro rule)
  - geomeTRIC sets as documented by OpenFF QCSubmit (adds dE = 1e-6 to the GAU sets;
    displacements in Angstrom, per-atom norms)
  - ORCA 6.1 manual Table 4.1 (Loose/Normal/Tight/VeryTight)

The unit-level classes exercise ``ConvergenceCheck`` alone; ``OptimizerIntegrationTests``,
``StepFinderValueTests`` and ``CorrectorCheckTests`` exercise the optimizer wiring and the
GS2 corrector.
"""
import inspect
import unittest
import warnings

import numpy as np
from numpy.testing import assert_allclose, assert_array_equal

from McUtils.Numputils import ConvergenceCheck, iterative_step_minimize, SphericalGradientFollowingStepFinder

BOHR_IN_ANGSTROM = 0.529177210903

GAUSSIAN_SETS = {  # grad_max, grad_rms, disp_max, disp_rms
    "gau_loose": (2.5e-3, 1.7e-3, 1.0e-2, 6.7e-3),
    "gau": (4.5e-4, 3.0e-4, 1.8e-3, 1.2e-3),
    "gau_tight": (1.5e-5, 1.0e-5, 6.0e-5, 4.0e-5),
    "gau_verytight": (2.0e-6, 1.0e-6, 6.0e-6, 4.0e-6),
}
EXPECTED_PRESETS = {
    **{k: dict(grad_max=v[0], grad_rms=v[1], disp_max=v[2], disp_rms=v[3], grad_rms_flat=v[1] / 100)
       for k, v in GAUSSIAN_SETS.items()},
    **{"geometric_" + k: dict(energy_change=1e-6, grad_max=v[0], grad_rms=v[1],
                              disp_max=v[2] / BOHR_IN_ANGSTROM, disp_rms=v[3] / BOHR_IN_ANGSTROM)
       for k, v in GAUSSIAN_SETS.items()},
    "nwchem_loose": dict(grad_max=4.5e-3, grad_rms=3.0e-3, disp_max=5.4e-3, disp_rms=3.6e-3),
    "turbomole": dict(energy_change=1e-6, grad_max=1e-3, grad_rms=5e-4, disp_max=1e-3, disp_rms=5e-4),
    "cfour": dict(grad_rms=1e-4),
    "qchem": dict(energy_change=1e-6, grad_max=3e-4, disp_max=1.2e-3),
    "molpro": dict(energy_change=1e-6, grad_max=3e-4, disp_max=3e-4),
    "orca_loose": dict(energy_change=3e-5, grad_max=2e-3, grad_rms=5e-4, disp_max=1e-2, disp_rms=7e-3),
    "orca_normal": dict(energy_change=5e-6, grad_max=3e-4, grad_rms=1e-4, disp_max=4e-3, disp_rms=2e-3),
    "orca_tight": dict(energy_change=1e-6, grad_max=1e-4, grad_rms=3e-5, disp_max=1e-3, disp_rms=6e-4),
    "orca_verytight": dict(energy_change=2e-7, grad_max=3e-5, grad_rms=8e-6, disp_max=2e-4, disp_rms=1e-4),
}


def uniform_state(n=1, d=6, grad=0.0, step=0.0, energy=None, previous_energy=None, **extra):
    """Batch state whose gradient/step components all equal the given value (max = rms)."""
    st = dict(gradient=np.full((n, d), grad, dtype=float), step=np.full((n, d), step, dtype=float))
    if energy is not None:
        st["energy"] = np.full(n, energy, dtype=float)
    if previous_energy is not None:
        st["previous_energy"] = np.full(n, previous_energy, dtype=float)
    st.update(extra)
    return st


def abs_thresholds(check):
    return {k: c["abs"] for k, c in check.criteria.items()}


# ---------------------------------------------------------------------- presets
class PresetTableTests(unittest.TestCase):

    def test_preset_values_match_published_tables(self):
        for name, expected in EXPECTED_PRESETS.items():
            with self.subTest(preset=name):
                got = abs_thresholds(ConvergenceCheck.resolve(name))
                self.assertEqual(set(got), set(expected))
                for k, v in expected.items():
                    assert_allclose(got[k], v, rtol=1e-12)

    def test_preset_lookup_is_case_insensitive(self):
        self.assertEqual(abs_thresholds(ConvergenceCheck.resolve("GAU_VERYTIGHT")),
                         abs_thresholds(ConvergenceCheck.resolve("gau_verytight")))

    def test_unknown_preset_raises(self):
        with self.assertRaises(ValueError):
            ConvergenceCheck.resolve("gau_extremely_tight")

    def test_resolve_none_is_mcutils_legacy(self):
        # general-purpose minimizers keep max|g| < 1e-8; the molecular default never applies there
        self.assertEqual(abs_thresholds(ConvergenceCheck.resolve(None)), {"grad_max": 1e-8})

    def test_molecular_default_is_geometric_gau_verytight(self):
        chk = ConvergenceCheck.molecular_default()
        self.assertEqual(abs_thresholds(chk), EXPECTED_PRESETS["geometric_gau_verytight"])
        self.assertEqual(chk.reduction, "atom")
        self.assertNotIn("grad_rms_flat", chk.criteria)  # flat-surface rule is not in the default
        # all five must hold: energy change alone failing blocks convergence
        ok = uniform_state(grad=1e-7, step=1e-7, energy=-1.0, previous_energy=-1.0 + 5e-7)
        bad = uniform_state(grad=1e-7, step=1e-7, energy=-1.0, previous_energy=-1.0 + 5e-6)
        self.assertTrue(chk(ok).converged[0])
        self.assertFalse(chk(bad).converged[0])

    def test_molecular_default_without_energy_drops_only_energy_change(self):
        chk = ConvergenceCheck.molecular_default(has_energy=False)
        expected = dict(EXPECTED_PRESETS["geometric_gau_verytight"])
        expected.pop("energy_change")
        self.assertEqual(abs_thresholds(chk), expected)
        self.assertTrue(chk.notes, "dropping energy_change from the default must be recorded")
        self.assertTrue(chk(uniform_state(grad=1e-7, step=1e-7)).converged[0])

    def test_explicit_energy_criterion_without_energy_raises(self):
        for spec in ("qchem", "geometric_gau_verytight", {"criteria": {"energy_change": 1e-6}}):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                ConvergenceCheck.resolve(spec, has_energy=False)

    def test_gaussian_flat_surface_alternative(self):
        chk = ConvergenceCheck.resolve("gau_verytight")
        # displacements far too large, but RMS force 100x below its threshold -> converged
        self.assertTrue(chk(uniform_state(grad=5e-9, step=1e-2)).converged[0])
        # RMS force below threshold but not 100x below, displacements large -> not converged
        self.assertFalse(chk(uniform_state(grad=5e-7, step=1e-2)).converged[0])
        # normal four-criteria convergence
        self.assertTrue(chk(uniform_state(grad=5e-7, step=1e-6)).converged[0])

    def test_geometric_sets_have_no_flat_surface_alternative(self):
        chk = ConvergenceCheck.resolve("geometric_gau_verytight")
        st = uniform_state(grad=5e-9, step=1e-2, energy=0.0, previous_energy=0.0)
        self.assertFalse(chk(st).converged[0])

    def test_flat_surface_rule_can_be_added_to_any_preset(self):
        chk = ConvergenceCheck.resolve({"preset": "geometric_gau_verytight",
                                        "criteria": {"grad_rms_flat": 1e-8},
                                        "rule": ("or", "all", "grad_rms_flat")})
        flat = uniform_state(grad=5e-9, step=1e-2, energy=0., previous_energy=1.)
        self.assertTrue(chk(flat).converged[0])
        self.assertFalse(chk(uniform_state(grad=5e-7, step=1e-2, energy=0., previous_energy=1.)).converged[0])

    def test_register_preset(self):
        name = "test_only_preset"
        ConvergenceCheck.register_preset(name, dict(grad_max=1e-3, disp_max=1e-2), rule="all", overwrite=True)
        self.assertIn(name, ConvergenceCheck.preset_names())
        self.assertEqual(abs_thresholds(ConvergenceCheck.resolve(name)), dict(grad_max=1e-3, disp_max=1e-2))
        with self.assertRaises(ValueError):
            ConvergenceCheck.register_preset(name, dict(grad_max=1e-4))
        ConvergenceCheck.register_preset(name, dict(grad_max=1e-4), overwrite=True)
        self.assertEqual(abs_thresholds(ConvergenceCheck.resolve(name)), dict(grad_max=1e-4))


# ---------------------------------------------------------------------- quantities
class QuantityTests(unittest.TestCase):
    g = np.array([[3., 4., 0., 0., 0., 1.]]) * 1e-6  # two atoms: |g_1| = 5e-6, |g_2| = 1e-6

    def _values(self, reduction):
        chk = ConvergenceCheck.resolve({"criteria": dict(grad_max=1., grad_rms=1., grad_norm=1.,
                                                         disp_max=1., disp_rms=1., disp_norm=1.),
                                        "reduction": reduction})
        return chk(dict(gradient=self.g, step=2 * self.g)).values

    def test_component_reduction(self):
        v = self._values("component")
        assert_allclose(v["grad_max"], 4e-6)
        assert_allclose(v["grad_rms"], np.sqrt(26 / 6) * 1e-6)
        assert_allclose(v["grad_norm"], np.sqrt(26) * 1e-6)
        assert_allclose(v["disp_max"], 8e-6)

    def test_atom_reduction(self):
        v = self._values("atom")
        assert_allclose(v["grad_max"], 5e-6)
        assert_allclose(v["grad_rms"], np.sqrt(26 / 2) * 1e-6)
        assert_allclose(v["grad_norm"], np.sqrt(26) * 1e-6)  # norms don't depend on reduction
        assert_allclose(v["disp_rms"], 2 * np.sqrt(26 / 2) * 1e-6)

    def test_atom_reduction_needs_3n(self):
        chk = ConvergenceCheck.resolve({"criteria": dict(grad_max=1.), "reduction": "atom"})
        with self.assertRaises(ValueError):
            chk(dict(gradient=np.zeros((1, 4))))

    def test_energy_change_without_previous_energy_fails(self):
        chk = ConvergenceCheck.resolve({"criteria": dict(energy_change=1e-6)})
        rep = chk(dict(energy=np.array([-1.0])))
        self.assertFalse(rep.converged[0])
        self.assertTrue(np.isinf(rep.values["energy_change"][0]))
        rep = chk(dict(energy=np.array([-1.0]), previous_energy=np.array([np.nan])))
        self.assertFalse(rep.converged[0])

    def test_energy_change_is_absolute(self):
        chk = ConvergenceCheck.resolve({"criteria": dict(energy_change=1e-6)})
        for de in (5e-7, -5e-7):
            self.assertTrue(chk(dict(energy=np.array([de]), previous_energy=np.array([0.]))).converged[0])

    def test_missing_state_data_raises(self):
        cases = [(dict(grad_max=1e-3), dict(step=np.zeros((1, 3)))),
                 (dict(disp_max=1e-3), dict(gradient=np.zeros((1, 3)))),
                 (dict(energy_change=1e-6), dict(gradient=np.zeros((1, 3)))),
                 (dict(residual=1e-6), dict(gradient=np.zeros((1, 3))))]
        for crit, st in cases:
            with self.subTest(crit=crit), self.assertRaises(ValueError):
                ConvergenceCheck.resolve({"criteria": crit})(st)

    def test_requires_reports_needed_state(self):
        self.assertEqual(ConvergenceCheck.resolve("qchem").requires, {"energy", "gradient", "step"})
        self.assertEqual(ConvergenceCheck.resolve("cfour").requires, {"gradient"})
        self.assertEqual(ConvergenceCheck.resolve({"criteria": dict(residual=1e-6)}).requires, {"residual"})

    def test_residual_is_a_norm(self):
        chk = ConvergenceCheck.resolve({"criteria": dict(residual=1e-5)})
        rep = chk(dict(residual=np.array([[3e-6, 4e-6], [3e-5, 4e-5]])))
        assert_allclose(rep.values["residual"], [5e-6, 5e-5])
        self.assertEqual(list(rep.converged), [True, False])

    def test_custom_quantity_criterion(self):
        chk = ConvergenceCheck.resolve({"criteria": {
            "bond_change": {"quantity": lambda s: np.abs(s["step"][:, 0]), "abs": 1e-3}}})
        rep = chk(dict(step=np.array([[5e-4, 1.], [5e-3, 0.]])))
        self.assertEqual(list(rep.converged), [True, False])


# ---------------------------------------------------------------------- thresholds
class ThresholdTests(unittest.TestCase):

    def test_absolute_threshold_is_strict(self):
        chk = ConvergenceCheck.resolve({"criteria": dict(grad_max=1e-4)})
        rep = chk(dict(gradient=np.array([[9.9e-5], [1.01e-4]])))
        self.assertEqual(list(rep.converged), [True, False])

    def test_relative_to_initial_value_per_member(self):
        chk = ConvergenceCheck.resolve({"criteria": dict(grad_max={"abs": 1e-9, "rel": 1e-2})})
        bound = chk.bind(2)
        r0 = bound(dict(gradient=np.array([[1e-2], [1e-4]])))
        assert_allclose(r0.thresholds["grad_max"], [1e-4, 1e-6])
        self.assertFalse(r0.converged.any())
        # later iteration: member 0 reached 1e-2 x initial, member 1 did not
        r1 = bound(dict(gradient=np.array([[5e-5], [5e-6]])))
        assert_allclose(r1.thresholds["grad_max"], [1e-4, 1e-6])
        self.assertEqual(list(r1.converged), [True, False])

    def test_relative_reference_follows_mask(self):
        chk = ConvergenceCheck.resolve({"criteria": dict(grad_max={"abs": 1e-12, "rel": .1})})
        bound = chk.bind(3)
        bound(dict(gradient=np.array([[1.], [10.], [100.]])))
        rep = bound(dict(gradient=np.array([[0.5]]), mask=np.array([2])))
        assert_allclose(rep.thresholds["grad_max"], [10.])
        self.assertTrue(rep.converged[0])

    def test_absolute_floor_dominates_small_relative(self):
        chk = ConvergenceCheck.resolve({"criteria": dict(grad_max={"abs": 1e-5, "rel": 1e-3})})
        rep = chk(dict(gradient=np.array([[1e-4]])))
        assert_allclose(rep.thresholds["grad_max"], [1e-5])

    def test_relative_only(self):
        chk = ConvergenceCheck.resolve({"criteria": dict(grad_max={"rel": .5, "reference": 2.0})})
        assert_allclose(chk(dict(gradient=np.array([[.9]]))).thresholds["grad_max"], [1.0])

    def test_numeric_and_callable_references(self):
        chk = ConvergenceCheck.resolve({"criteria": dict(
            grad_max={"abs": 0., "rel": 1e-2, "reference": 1.0},
            disp_max={"abs": 0., "rel": 1e-1, "reference": lambda s: np.linalg.norm(s["gradient"], axis=-1)})})
        rep = chk(dict(gradient=np.array([[3e-3, 4e-3]]), step=np.array([[4e-4, 0.]])))
        assert_allclose(rep.thresholds["grad_max"], [1e-2])
        assert_allclose(rep.thresholds["disp_max"], [5e-4])
        self.assertTrue(rep.converged[0])

    def test_criterion_needs_a_tolerance(self):
        with self.assertRaises(ValueError):
            ConvergenceCheck.resolve({"criteria": dict(grad_max={})})
        with self.assertRaises(ValueError):
            ConvergenceCheck.resolve({"criteria": dict(grad_max={"abs": 1e-3, "tolerance": 1})})

    def test_noise_floor_is_opt_in_and_reported(self):
        st = uniform_state(grad=1e-5, step=1e-7, energy=0., previous_energy=0.)  # per-atom |g| = 1.7e-5
        plain = ConvergenceCheck.resolve("geometric_gau_verytight")
        self.assertFalse(plain(st).converged[0])
        floored = ConvergenceCheck.resolve({"preset": "geometric_gau_verytight",
                                            "noise_floor": {"gradient": 1e-5, "factor": 3}})
        rep = floored(st)
        assert_allclose(rep.thresholds["grad_max"], [3e-5])
        assert_allclose(rep.thresholds["grad_rms"], [3e-5])
        assert_allclose(rep.thresholds["disp_max"], [6e-6 / BOHR_IN_ANGSTROM])  # displacement untouched
        self.assertTrue(rep.floored["grad_max"][0])
        self.assertFalse(rep.floored["disp_max"][0])
        self.assertTrue(rep.converged[0])

    def test_validate_warns_below_noise(self):
        chk = ConvergenceCheck.resolve("gau_verytight")
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            low = chk.validate(gradient_noise=1e-5)
        self.assertTrue(any(issubclass(x.category, UserWarning) for x in w))
        self.assertIn("grad_max", low)
        self.assertNotIn("disp_max", low)
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            self.assertEqual(ConvergenceCheck.resolve("gau_loose").validate(gradient_noise=1e-5), [])
        self.assertEqual(len(w), 0)


# ---------------------------------------------------------------------- rules
class RuleTests(unittest.TestCase):

    def _qchem_like(self, preset):
        chk = ConvergenceCheck.resolve(preset)
        thr = abs_thresholds(chk)
        out = {}
        for g in (True, False):
            for d in (True, False):
                for e in (True, False):
                    st = uniform_state(grad=thr["grad_max"] * (.5 if g else 2),
                                       step=thr["disp_max"] * (.5 if d else 2),
                                       energy=0., previous_energy=thr["energy_change"] * (.5 if e else 2))
                    out[(g, d, e)] = bool(chk(st).converged[0])
        return out

    def test_qchem_rule_truth_table(self):
        for preset in ("qchem", "molpro"):
            with self.subTest(preset=preset):
                table = self._qchem_like(preset)
                for (g, d, e), conv in table.items():
                    self.assertEqual(conv, g and (d or e), msg=(g, d, e))

    def test_all_and_any(self):
        st = dict(gradient=np.array([[1e-3]]), step=np.array([[1e-5]]))
        crit = dict(grad_max=1e-4, disp_max=1e-4)
        self.assertFalse(ConvergenceCheck.resolve({"criteria": crit, "rule": "all"})(st).converged[0])
        self.assertTrue(ConvergenceCheck.resolve({"criteria": crit, "rule": "any"})(st).converged[0])
        self.assertFalse(ConvergenceCheck.resolve({"criteria": crit})(st).converged[0])  # default 'all'

    def test_nested_rule_and_aliases(self):
        crit = dict(grad_max=1e-4, grad_rms=1e-4, disp_max=1e-4)
        rule = ("all", ("any", "grad_max", "grad_rms"), "disp_max")
        chk = ConvergenceCheck.resolve({"criteria": crit, "rule": rule})
        g = np.array([[5e-5, 1e-3]])  # max fails, rms = 7.1e-4 fails
        self.assertFalse(chk(dict(gradient=g, step=np.zeros((1, 2)))).converged[0])
        g = np.array([[5e-5, 5e-5]])
        self.assertTrue(chk(dict(gradient=g, step=np.zeros((1, 2)))).converged[0])

    def test_bad_rules_raise(self):
        crit = dict(grad_max=1e-4)
        for rule in ("disp_max", ("xor", "grad_max"), ("and",), 3, "callback"):
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                ConvergenceCheck.resolve({"criteria": crit, "rule": rule})

    def test_unknown_criterion_and_spec_keys_raise(self):
        with self.assertRaises(ValueError):
            ConvergenceCheck.resolve({"criteria": dict(grad_maximum=1e-4)})
        with self.assertRaises(ValueError):
            ConvergenceCheck.resolve({"preset": "gau", "tol": 1e-4})
        with self.assertRaises(TypeError):
            ConvergenceCheck.resolve(1e-4)


# ---------------------------------------------------------------------- callbacks
class CallbackTests(unittest.TestCase):

    def test_callback_alone(self):
        chk = ConvergenceCheck.resolve(lambda s: s["iteration"] >= 3)
        self.assertFalse(chk(dict(gradient=np.ones((2, 3)), iteration=2)).converged.any())
        self.assertTrue(chk(dict(gradient=np.ones((2, 3)), iteration=3)).converged.all())  # scalar broadcasts

    def test_callback_is_anded_with_preset_by_default(self):
        cb = lambda s: np.array([True, False])
        chk = ConvergenceCheck.resolve({"preset": "gau", "callback": cb})
        rep = chk(uniform_state(n=2, grad=1e-5, step=1e-5))
        self.assertEqual(list(rep.converged), [True, False])
        rep = chk(uniform_state(n=2, grad=1e-2, step=1e-5))
        self.assertEqual(list(rep.converged), [False, False])

    def test_callback_in_explicit_rule(self):
        cb = lambda s: np.array([True, False])
        chk = ConvergenceCheck.resolve({"criteria": dict(grad_max=1e-4), "callback": cb,
                                        "rule": ("or", "grad_max", "callback")})
        rep = chk(dict(gradient=np.array([[1e-2], [1e-5]])))
        self.assertEqual(list(rep.converged), [True, True])

    def test_callback_info_is_reported(self):
        chk = ConvergenceCheck.resolve(lambda s: (np.array([False]), {"why": "bond still forming"}))
        rep = chk(dict(gradient=np.zeros((1, 3))))
        self.assertFalse(rep.converged[0])
        self.assertEqual(rep.callback_info, {"why": "bond still forming"})


# ---------------------------------------------------------------------- spec merging
class SpecTests(unittest.TestCase):

    def test_preset_override_is_flexible(self):
        chk = ConvergenceCheck.resolve({"preset": "gau_tight", "criteria": {"grad_rms": 3e-5}})
        expected = dict(EXPECTED_PRESETS["gau_tight"], grad_rms=3e-5)
        self.assertEqual(abs_thresholds(chk), expected)

    def test_criteria_without_preset_replace_everything(self):
        chk = ConvergenceCheck.resolve({"criteria": {"grad_rms": 3e-5}})
        self.assertEqual(abs_thresholds(chk), {"grad_rms": 3e-5})

    def test_removing_a_rule_criterion_requires_a_rule(self):
        with self.assertRaises(ValueError):
            ConvergenceCheck.resolve({"preset": "qchem", "criteria": {"disp_max": None}})
        chk = ConvergenceCheck.resolve({"preset": "qchem", "criteria": {"disp_max": None},
                                        "rule": ("and", "grad_max", "energy_change")})
        self.assertNotIn("disp_max", chk.criteria)

    def test_legacy_tol_mapping(self):
        self.assertEqual(abs_thresholds(ConvergenceCheck.from_legacy(1e-8, True)), {"grad_max": 1e-8})
        self.assertEqual(abs_thresholds(ConvergenceCheck.from_legacy(1e-8, False)), {"grad_norm": 1e-8})

    def test_check_instances_pass_through(self):
        chk = ConvergenceCheck.resolve("gau")
        self.assertIs(ConvergenceCheck.resolve(chk), chk)


# ---------------------------------------------------------------------- units / coordinates
class AtomicUnitTests(unittest.TestCase):
    """Thresholds are atomic units; unit handling belongs to the Evaluator, which hands
    the check an atomic-unit state (modelled here with `coordinate_transform`)."""

    def test_units_key_is_rejected(self):
        with self.assertRaises(ValueError):
            ConvergenceCheck.resolve({"preset": "gau", "units": {"length": "Angstroms"}})
        with self.assertRaises(TypeError):
            ConvergenceCheck.resolve("gau", units={"length": "Angstroms"})

    def test_geometric_displacements_stored_in_bohr(self):
        t = abs_thresholds(ConvergenceCheck.resolve("geometric_gau"))
        assert_allclose(t["disp_max"] * BOHR_IN_ANGSTROM, 1.8e-3, rtol=1e-12)
        assert_allclose(t["disp_rms"] * BOHR_IN_ANGSTROM, 1.2e-3, rtol=1e-12)
        assert_allclose(t["grad_max"], 4.5e-4, rtol=1e-12)

    def test_evaluator_style_conversion_matches_atomic_state(self):
        rng = np.random.default_rng(11)
        g_au = rng.normal(scale=1e-6, size=(2, 6))  # Hartree/Bohr
        dx_au = rng.normal(scale=1e-6, size=(2, 6))  # Bohr
        # what an Evaluator working in Angstrom would hold
        ang_state = dict(gradient=g_au / BOHR_IN_ANGSTROM, step=dx_au * BOHR_IN_ANGSTROM,
                         energy=np.zeros(2), previous_energy=np.full(2, 1e-7))

        def to_atomic_units(s):
            s["gradient"] = s["gradient"] * BOHR_IN_ANGSTROM
            s["step"] = s["step"] / BOHR_IN_ANGSTROM
            return s

        au = ConvergenceCheck.resolve("geometric_gau_verytight")(
            dict(gradient=g_au, step=dx_au, energy=np.zeros(2), previous_energy=np.full(2, 1e-7)))
        conv = ConvergenceCheck.resolve("geometric_gau_verytight").with_transform(to_atomic_units)(ang_state)
        for k in au.values:
            assert_allclose(conv.values[k], au.values[k], rtol=1e-12)
            assert_allclose(conv.thresholds[k], au.thresholds[k], rtol=1e-12)
        self.assertEqual(list(conv.converged), list(au.converged))

    def test_mass_weighted_coordinates_via_transform(self):
        m = np.repeat([1.0, 16.0], 3)
        rng = np.random.default_rng(7)
        g_cart = rng.normal(scale=1e-6, size=(1, 6))
        dx_cart = rng.normal(scale=1e-6, size=(1, 6))
        mw_state = dict(gradient=g_cart / np.sqrt(m), step=dx_cart * np.sqrt(m))

        def to_cartesian(s):
            s["gradient"] = s["gradient"] * np.sqrt(m)
            s["step"] = s["step"] / np.sqrt(m)
            return s

        cart = ConvergenceCheck.resolve("gau_verytight")(dict(gradient=g_cart, step=dx_cart))
        mw = ConvergenceCheck.resolve({"preset": "gau_verytight", "coordinate_transform": to_cartesian})(mw_state)
        for k in cart.values:
            assert_allclose(mw.values[k], cart.values[k], rtol=1e-12)
        self.assertEqual(mw.converged[0], cart.converged[0])


# ---------------------------------------------------------------------- batches / reporting
class ReportTests(unittest.TestCase):

    def test_batched_members_are_independent(self):
        chk = ConvergenceCheck.resolve("gau")
        st = dict(gradient=np.array([[1e-5] * 3, [1e-2] * 3, [1e-5] * 3]),
                  step=np.array([[1e-5] * 3, [1e-5] * 3, [1e-1] * 3]))
        rep = chk(st)
        self.assertEqual(list(rep.converged), [True, False, False])
        self.assertEqual(rep.failed(0), [])
        self.assertEqual(set(rep.failed(1)), {"grad_max", "grad_rms", "grad_rms_flat"})
        self.assertEqual(set(rep.failed(2)), {"disp_max", "disp_rms", "grad_rms_flat"})

    def test_summary_table(self):
        rep = ConvergenceCheck.resolve("gau")(uniform_state(grad=1e-2, step=1e-5))
        text = rep.summary(0)
        for k in ("grad_max", "grad_rms", "disp_max", "disp_rms"):
            self.assertIn(k, text)
        self.assertIn("YES", text)
        self.assertIn("NO", text)
        self.assertIn("Converged: NO", text)


# ---------------------------------------------------------------------- optimizer wiring


def quad_value(points, mask=None):
    return np.sum(points ** 2 * np.array([1., 4., 2.]), axis=-1) / 2


def quad_gradient(points, mask=None):
    return points * np.array([1., 4., 2.])


class OptimizerIntegrationTests(unittest.TestCase):
    start = np.array([[.5, .25, -.3], [.05, .02, .01]])

    def run_opt(self, **kw):
        kw.setdefault("method", "gradient-descent")
        kw.setdefault("max_iterations", 2000)
        return iterative_step_minimize(self.start.copy(), quad_value, jacobian=quad_gradient, logger=False, **kw)

    def test_tol_default_is_none(self):
        self.assertIsNone(inspect.signature(iterative_step_minimize).parameters["tol"].default)

    def test_legacy_tol_is_unchanged(self):
        for use_max, name in ((True, "grad_max"), (False, "grad_norm")):
            with self.subTest(use_max_for_error=use_max):
                a, ca, (ea, ia) = self.run_opt(tol=1e-8, use_max_for_error=use_max)
                b, cb, (eb, ib) = self.run_opt(convergence_check={"criteria": {name: 1e-8}})
                assert_allclose(a, b)
                self.assertEqual(ca, cb)
                assert_allclose(ia, ib)

    def test_tol_and_convergence_check_conflict(self):
        with self.assertRaises(ValueError):
            self.run_opt(tol=1e-6, convergence_check="gau")

    def test_preset_result_satisfies_thresholds(self):
        res, conv, (errs, its), report = self.run_opt(convergence_check="gau_tight", return_convergence_report=True)
        self.assertTrue(conv)
        g = quad_gradient(res)
        self.assertLess(np.max(np.abs(g)), 1.5e-5)
        self.assertTrue(np.all(report.converged))

    def test_mcutils_default_is_legacy(self):
        # no convergence_check, no tol: identical to the old tol=1e-8 max-gradient test
        a, ca, (ea, ia) = self.run_opt()
        b, cb, (eb, ib) = self.run_opt(tol=1e-8)
        assert_allclose(a, b)
        assert_allclose(ia, ib)

    def test_callback_receives_state_and_stops(self):
        seen = []

        def cb(state):
            seen.append(set(state))
            return state["iteration"] >= 3

        _, conv, (_, its) = self.run_opt(convergence_check=cb)
        self.assertTrue(conv)
        self.assertTrue(np.all(its == 3))
        self.assertTrue({"iteration", "gradient", "step", "mask"} <= seen[0])

    def test_batched_members_stop_independently(self):
        # with the legacy tol=1e-8 the two members take 35 and 8 gradient-descent iterations
        _, conv, (_, its) = self.run_opt(convergence_check={"criteria": {"grad_max": 1e-8}})
        self.assertTrue(conv)
        self.assertNotEqual(its[0], its[1])

    def test_spherical_corrector_accepts_a_relative_residual_check(self):
        rng = np.random.default_rng(3)

        def x(p):
            return p[..., 0]

        def val(points, mask=None):
            px, py = np.moveaxis(points, -1, 0)
            return (px ** 2 - 1) ** 2 + 2 * (py - .6 * px ** 2) ** 2

        def noisy_grad(points, mask=None):
            px, py = np.moveaxis(points, -1, 0)
            g = np.stack([4 * px * (px ** 2 - 1) - 4.8 * px * (py - .6 * px ** 2), 4 * (py - .6 * px ** 2)], axis=-1)
            return g + rng.normal(scale=1e-6, size=g.shape)

        start = np.array([[.05, .0]])
        with self.assertRaises(RuntimeError):  # absolute 1e-8 residual is below the noise
            SphericalGradientFollowingStepFinder(val, noisy_grad, step_size=.05)(start, np.arange(1))
        finder = SphericalGradientFollowingStepFinder(
            val, noisy_grad, step_size=.05,
            correction_check={"criteria": {"residual": {"abs": 1e-5, "rel": 1e-2}}})
        step, grad = finder(start, np.arange(1))
        self.assertTrue(np.all(np.isfinite(step)))
        # the corrected point lies on the GS2 sphere of radius step_size / 2 about the pivot
        tangent = -grad / np.linalg.norm(grad, axis=-1, keepdims=True)
        pivot = start + .025 * tangent
        assert_allclose(np.linalg.norm(start + step - pivot, axis=-1), .025, rtol=1e-8)


class ResidualCheckTests(unittest.TestCase):
    """Inner-solver checks derived from an outer check (`ConvergenceCheck.residual_check`)."""

    def test_floor_is_the_outer_max_gradient_by_default(self):
        outer = ConvergenceCheck.resolve("gau_tight")
        inner = outer.residual_check()
        self.assertEqual(inner.criteria["residual"]["abs"], 1.5e-5)
        self.assertEqual(inner.criteria["residual"]["rel"], 1e-2)
        self.assertEqual(inner.criteria["residual"]["reference"], "initial_gradient")
        self.assertEqual(inner.requires, {"residual"})

    def test_rms_floor_is_configurable(self):
        inner = ConvergenceCheck.resolve("gau_tight").residual_check(quantity="grad_rms")
        self.assertEqual(inner.criteria["residual"]["abs"], 1.0e-5)

    def test_explicit_floor_and_absolute_only(self):
        inner = ConvergenceCheck.resolve("cfour").residual_check(abs=3e-6, rel=None)
        self.assertEqual(inner.criteria["residual"], {"abs": 3e-6, "reduction": "max"})

    def test_missing_outer_gradient_threshold_raises(self):
        with self.assertRaises(ValueError):
            ConvergenceCheck.resolve("cfour").residual_check()  # no grad_max in CFOUR's set

    def test_relative_reference_is_the_reduced_initial_gradient(self):
        inner = ConvergenceCheck.resolve({"criteria": {"grad_max": 1e-6}}).residual_check(rel=1e-2)
        g0 = np.array([[3e-3, 4e-3], [0., 1e-5]])  # max components 4e-3 and 1e-5
        res = np.array([[3.9e-5, 0.], [0., 4e-6]])
        rep = inner(dict(residual=res, initial_gradient=g0))
        assert_allclose(rep.thresholds["residual"], [4e-5, 1e-6])
        assert_array_equal(rep.converged, [True, False])

    def test_noise_floor_and_transform_carry_over(self):
        def double(state):
            return dict(state, residual=2 * np.asarray(state["residual"]))
        outer = ConvergenceCheck.resolve({"preset": "geometric_gau_verytight",
                                          "noise_floor": {"gradient": 1e-5, "factor": 3},
                                          "coordinate_transform": double})
        assert_allclose(outer.gradient_threshold(), 3e-5)
        assert_allclose(outer.gradient_threshold("grad_rms"), 3e-5)
        inner = outer.residual_check(rel=None)
        rep = inner(dict(residual=np.array([[1e-5, 0., 0.]])))  # per-atom reduction: one atom
        assert_allclose(rep.values["residual"], [2e-5])
        assert_allclose(rep.thresholds["residual"], [3e-5])
        self.assertTrue(rep.floored["residual"][0])
        self.assertTrue(rep.converged[0])


class ResidualReductionTests(unittest.TestCase):
    """The residual is reduced like its floor quantity, so the test is size-intensive."""

    def test_reduction_follows_the_floor_quantity(self):
        outer = ConvergenceCheck.resolve({"criteria": {"grad_max": 1e-6, "grad_rms": 5e-7, "grad_norm": 1e-5}})
        self.assertEqual(outer.residual_check().criteria["residual"]["reduction"], "max")
        self.assertEqual(outer.residual_check(quantity="grad_rms").criteria["residual"]["reduction"], "rms")
        self.assertEqual(outer.residual_check(quantity="grad_norm").criteria["residual"]["reduction"], "norm")
        self.assertEqual(outer.residual_check(reduction="norm").criteria["residual"]["reduction"], "norm")

    def test_max_reduction_is_size_intensive(self):
        inner = ConvergenceCheck.resolve({"criteria": {"grad_max": 1e-6}}).residual_check(rel=None)
        legacy = ConvergenceCheck.resolve({"criteria": {"residual": 1e-6}})  # norm
        for n in (2, 30, 300):
            with self.subTest(n=n):
                res = np.full((1, n), 9e-7)  # every component just below the floor
                self.assertTrue(inner(dict(residual=res)).converged[0])
                self.assertEqual(bool(legacy(dict(residual=res)).converged[0]), n == 1)

    def test_atom_reduction_is_inherited(self):
        inner = ConvergenceCheck.resolve("geometric_gau_verytight").residual_check(rel=None)
        self.assertEqual(inner.reduction, "atom")
        res = np.array([[1.2e-6, 1.2e-6, 1.2e-6, 0., 0., 0.]])  # per-atom norm 2.1e-6 > 2e-6
        self.assertFalse(inner(dict(residual=res)).converged[0])

    def test_reduction_validation(self):
        with self.assertRaises(ValueError):
            ConvergenceCheck.resolve({"criteria": {"residual": {"abs": 1e-6, "reduction": "mean"}}})
        with self.assertRaises(ValueError):
            ConvergenceCheck.resolve({"criteria": {"grad_max": {"abs": 1e-6, "reduction": "max"}}})


class GradientCheckTests(unittest.TestCase):
    """`ConvergenceCheck.gradient_check`: the gradient criteria alone, with the rule pruned."""

    def test_rules_are_pruned_to_gradient_terms(self):
        self.assertEqual(ConvergenceCheck.resolve("geometric_gau_verytight").gradient_check().rule,
                         ("and", "grad_max", "grad_rms"))
        self.assertEqual(ConvergenceCheck.resolve("gau").gradient_check().rule,
                         ("or", ("and", "grad_max", "grad_rms"), "grad_rms_flat"))
        self.assertEqual(ConvergenceCheck.resolve("qchem").gradient_check().rule, "grad_max")

    def test_settings_carry_over(self):
        def double(state):
            return dict(state, gradient=2 * np.asarray(state["gradient"]))
        outer = ConvergenceCheck.resolve({"preset": "geometric_gau_verytight", "coordinate_transform": double,
                                          "noise_floor": {"gradient": 1e-5}})
        check = outer.gradient_check()
        self.assertEqual(check.reduction, "atom")
        self.assertEqual(check.requires, {"gradient"})
        rep = check(dict(gradient=np.full((1, 3), 4e-6)))  # doubled per-atom norm 1.4e-5 < floored 1e-5? no
        self.assertFalse(rep.converged[0])
        rep = check(dict(gradient=np.full((1, 3), 2e-6)))  # doubled per-atom norm 6.9e-6 < 1e-5
        self.assertTrue(rep.converged[0])
        self.assertTrue(rep.floored["grad_max"][0])

    def test_no_gradient_criteria_raises(self):
        with self.assertRaises(ValueError):
            ConvergenceCheck.resolve({"criteria": {"disp_max": 1e-3}}).gradient_check()


class InitialScalingTests(unittest.TestCase):
    """Shanno-Phua scaling of the quasi-Newton starting inverse Hessian."""

    @staticmethod
    def run_qn(scale, **opts):
        curvature = scale * np.array([1., 3., 10.])
        calls = [0]

        def value(points, mask=None):
            calls[0] += 1
            return np.sum(curvature * points ** 2, axis=-1) / 2

        def gradient(points, mask=None):
            return curvature * points

        res, conv, (_, its) = iterative_step_minimize(
            np.array([[1., -.5, .25]]), dict(method="quasi-newton", func=value, jacobian=gradient, **opts),
            convergence_check={"criteria": {"grad_max": 1e-10 * scale}}, max_iterations=500, logger=False)
        return conv, int(its[0])

    def test_scaling_makes_iterations_independent_of_units(self):
        counts = []
        for scale in (1e-4, 1e-2, 1., 1e2, 1e4):
            with self.subTest(scale=scale):
                conv, its = self.run_qn(scale, initial_scaling="shanno-phua", line_search=False)
                self.assertTrue(conv)
                counts.append(its)
        # the same number of iterations to within a few, whatever the units
        self.assertLessEqual(max(counts) - min(counts), 4)

    def test_default_is_unchanged(self):
        a = self.run_qn(1.)
        b = self.run_qn(1., initial_scaling=None)
        self.assertEqual(a, b)

    def test_unknown_scaling_raises(self):
        with self.assertRaises(ValueError):
            self.run_qn(1., initial_scaling="identity")


class InitialHessianTests(unittest.TestCase):
    """A supplied starting Hessian for the quasi-Newton approximators."""

    curvature = np.array([1., 3., 10.])

    def run_qn(self, start, **opts):
        curvature = self.curvature

        def value(points, mask=None):
            return np.sum(curvature * points ** 2, axis=-1) / 2

        def gradient(points, mask=None):
            return curvature * points

        res, conv, (_, its) = iterative_step_minimize(
            np.asarray(start, dtype=float), dict(method="quasi-newton", func=value, jacobian=gradient, **opts),
            convergence_check={"criteria": {"grad_max": 1e-10}}, max_iterations=500, logger=False)
        return res, conv, its

    def test_exact_hessian_gives_a_newton_step(self):
        start = [[1., -.5, .25], [-2., 1., .5]]
        _, _, plain = self.run_qn(start, line_search=False)
        for approximation in ("bfgs", "bofill"):
            for hess in (np.diag(self.curvature), np.array([np.diag(self.curvature)] * 2),
                         lambda x, mask: np.array([np.diag(self.curvature)] * len(x))):
                with self.subTest(approximation=approximation, hess=type(hess)):
                    res, conv, its = self.run_qn(start, line_search=False, approximation_type=approximation,
                                                 initial_hessian=hess)
                    self.assertTrue(conv)
                    assert_allclose(res, 0., atol=1e-10)
                    self.assertTrue(np.all(its <= 1))
        self.assertTrue(np.all(plain > 1))

    def test_invalid_initial_hessian_raises(self):
        for hess in (np.ones(3), np.ones((3, 2)), np.full((3, 3), np.inf)):
            with self.subTest(hess=hess), self.assertRaises(ValueError):
                self.run_qn([[1., 1., 1.]], initial_hessian=hess)


def counting(func, counter, key):
    def wrapped(points, mask=None):
        counter[key] = counter.get(key, 0) + 1
        return func(points, mask)
    return wrapped


class StepFinderValueTests(unittest.TestCase):
    """`return_vals=True` and the value handed to the Armijo line search."""
    start = np.array([[.5, .25, -.3], [.05, .02, .01]])

    def finder(self, method, counter, **opts):
        get_step_finder = inspect.getmodule(iterative_step_minimize).get_step_finder
        return get_step_finder(dict(method=method, func=counting(quad_value, counter, "f"),
                                    jacobian=counting(quad_gradient, counter, "g"), **opts))

    def test_values_at_the_guess(self):
        for method in ("gradient-descent", "quasi-newton", "conjugate-gradient", "gradient-following", "gs2"):
            with self.subTest(method=method):
                counter = {}
                step, grad, vals = self.finder(method, counter)(self.start, np.arange(2), return_vals=True)
                assert_allclose(vals, quad_value(self.start))
                assert_allclose(grad, quad_gradient(self.start))

    def test_line_search_reuses_the_value_at_the_guess(self):
        for method in ("gradient-descent", "quasi-newton", "conjugate-gradient"):
            with self.subTest(method=method):
                plain, with_vals = {}, {}
                s1, _ = self.finder(method, plain)(self.start, np.arange(2))
                s2, _, _ = self.finder(method, with_vals)(self.start, np.arange(2), return_vals=True)
                assert_array_equal(s1, s2)
                # returning the values costs no extra objective call
                self.assertEqual(plain, with_vals)

    def test_energy_criteria_use_finder_values(self):
        counter = {}
        res, conv, _, report = iterative_step_minimize(
            self.start, dict(method="quasi-newton", func=counting(quad_value, counter, "f"),
                             jacobian=counting(quad_gradient, counter, "g")),
            convergence_check="qchem", return_convergence_report=True, logger=False)
        self.assertTrue(conv)
        self.assertTrue(np.all(report.passed["grad_max"]))
        self.assertTrue(np.all(np.isfinite(report.values["energy_change"])))

    def test_energy_change_fails_on_the_first_iteration(self):
        # with energy_change alone the first check has no previous energy, so at least one step is taken
        _, conv, (_, its) = iterative_step_minimize(
            np.zeros((1, 3)), dict(method="gradient-descent", func=quad_value, jacobian=quad_gradient),
            convergence_check={"criteria": {"energy_change": 1e-12}}, logger=False)
        self.assertTrue(conv)
        self.assertEqual(int(its[0]), 1)

    def test_energy_criteria_without_values_raise(self):
        hessian = lambda points, mask=None: np.broadcast_to(np.diag([1., 4., 2.]), points.shape + (3,))
        with self.assertRaises(ValueError):
            iterative_step_minimize(self.start, dict(method="newton", func=quad_value, jacobian=quad_gradient,
                                                     hessian=hessian),
                                    convergence_check="qchem", logger=False)
        # a separate objective function is used when the finder can't supply values
        _, conv, _ = iterative_step_minimize(self.start, dict(method="newton", func=quad_value, jacobian=quad_gradient,
                                                              hessian=hessian),
                                             function=quad_value, convergence_check="qchem", logger=False)
        self.assertTrue(conv)

    def test_chain_minimizers_reject_energy_criteria(self):
        from McUtils.Numputils import iterative_chain_minimize
        with self.assertRaises(ValueError):
            iterative_chain_minimize(np.zeros((3, 2)), dict(method="neb", func=quad_value, jacobian=quad_gradient),
                                     convergence_check="qchem")
        with self.assertRaises(ValueError):
            iterative_chain_minimize(np.zeros((3, 2)), dict(method="neb", func=quad_value, jacobian=quad_gradient),
                                     convergence_check="gau", tol=1e-6)


def curved_well(points, mask=None):
    px, py = np.moveaxis(points, -1, 0)
    return (px ** 2 - 1) ** 2 + 2 * (py - .6 * px ** 2) ** 2


def curved_well_gradient(points, mask=None):
    px, py = np.moveaxis(points, -1, 0)
    return np.stack([4 * px * (px ** 2 - 1) - 4.8 * px * (py - .6 * px ** 2), 4 * (py - .6 * px ** 2)], axis=-1)


class CorrectorCheckTests(unittest.TestCase):
    """The GS2 corrector's `correction_check`, noise-limited detection and failure report."""
    start = np.array([[.05, .0]])

    def noisy(self, seed=3, scale=1e-6):
        rng = np.random.default_rng(seed)

        def grad(points, mask=None):
            g = curved_well_gradient(points)
            return g + rng.normal(scale=scale, size=g.shape)
        return grad

    def test_tolerance_and_check_are_exclusive(self):
        with self.assertRaises(ValueError):
            SphericalGradientFollowingStepFinder(curved_well, curved_well_gradient,
                                                 correction_tolerance=1e-6, correction_check={"criteria": {"residual": 1e-6}})

    def test_legacy_tolerance_matches_the_equivalent_check(self):
        a = SphericalGradientFollowingStepFinder(curved_well, curved_well_gradient, correction_tolerance=1e-7)
        b = SphericalGradientFollowingStepFinder(curved_well, curved_well_gradient,
                                                 correction_check={"criteria": {"residual": 1e-7}})
        assert_array_equal(a(self.start, np.arange(1))[0], b(self.start, np.arange(1))[0])

    def test_noise_limited_residual_fails_early_with_a_report(self):
        counter = {}
        finder = SphericalGradientFollowingStepFinder(curved_well, counting(self.noisy(), counter, "g"),
                                                      step_size=.05, correction_tolerance=1e-8,
                                                      max_correction_iterations=20)
        with self.assertRaisesRegex(RuntimeError, "noise-limited") as ctx:
            finder(self.start, np.arange(1))
        details = ctx.exception.details[0]
        self.assertLess(details["backtracks"], 10)  # not all 40 backtracks
        self.assertEqual(details["failed"], ["residual"])
        self.assertGreater(details["best_residual"], 1e-8)
        self.assertEqual(details["threshold"], 1e-8)
        self.assertIn("best residual", str(ctx.exception))

    def test_accepting_a_noise_limited_step_is_opt_in(self):
        finder = SphericalGradientFollowingStepFinder(curved_well, self.noisy(), step_size=.05,
                                                      correction_tolerance=1e-8, max_correction_iterations=20,
                                                      accept_noise_limited=True)
        step, grad = finder(self.start, np.arange(1))
        self.assertTrue(np.all(np.isfinite(step)))
        assert_array_equal(finder.noise_limited, [0])

    def test_check_derived_from_an_outer_check(self):
        outer = ConvergenceCheck.resolve({"criteria": {"grad_max": 1e-5}})
        finder = SphericalGradientFollowingStepFinder(curved_well, self.noisy(), step_size=.05,
                                                      correction_check=outer.residual_check(rel=1e-2))
        step, grad = finder(self.start, np.arange(1))
        self.assertTrue(np.all(np.isfinite(step)))
        self.assertIsNone(finder.noise_limited)



if __name__ == "__main__":
    unittest.main()
