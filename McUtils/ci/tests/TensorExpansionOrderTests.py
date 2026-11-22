"""Missing expansion entries must identify the derivative and requested order."""
import unittest

import numpy as np

from McUtils.Zachary import TensorDerivativeConverter, TensorExpansionTerms, TensorExpression


class TensorExpansionOrderTests(unittest.TestCase):
    def setUp(self):
        TensorExpression.Term._array_cache.clear()

    def converter(self, *, fifth=False):
        derivatives = [np.zeros((1,)), np.full((1, 1), 2.),
                       np.full((1,) * 3, 3.), np.full((1,) * 4, 4.)]
        mixed = [[None, derivatives[2]], [None, derivatives[3]]]
        if fifth:
            mixed.append([None, 0])
        return TensorDerivativeConverter([np.ones((1, 1))] + [0] * 4,
                                         derivatives, mixed_terms=mixed)

    def test_missing_fifth_mixed_derivative_reports_requested_and_missing_orders(self):
        with self.assertRaises(TensorDerivativeConverter.TensorExpansionError) as caught:
            self.converter().convert(order=5)
        message = str(caught.exception)
        for text in ("through order 5", "QV[3,2]", "total derivative order 5",
                     "3 transformed-coordinate", "2 original-coordinate", "2 mixed derivative rows",
                     "reduce the conversion order", "explicit zero"):
            self.assertIn(text, message)
        self.assertIsInstance(caught.exception.__cause__, TensorDerivativeConverter.TensorExpansionError)

    def test_missing_coordinate_derivative_is_identified(self):
        converter = TensorDerivativeConverter([np.ones((1, 1))], [np.ones((1,)), np.ones((1, 1))])
        with self.assertRaisesRegex(TensorDerivativeConverter.TensorExpansionError,
                                    r"through order 2: Missing coordinate derivative Q\[2\].*received 1"):
            converter.convert(order=2)

    def test_missing_property_derivative_is_identified(self):
        converter = TensorDerivativeConverter([np.ones((1, 1)), 0], [np.ones((1,))])
        with self.assertRaisesRegex(TensorDerivativeConverter.TensorExpansionError,
                                    r"through order 2: Missing property derivative V\[2\].*received 1"):
            converter.convert(order=2)

    def test_none_coordinate_and_property_entries_are_missing(self):
        for kind, coordinate, derivative in (("coordinate", None, np.ones((1,))),
                                              ("property", np.ones((1, 1)), None)):
            with self.subTest(kind=kind):
                terms = TensorExpansionTerms([coordinate], [derivative])
                term = terms.QX(1) if kind == "coordinate" else terms.XV(1)
                with self.assertRaisesRegex(TensorDerivativeConverter.TensorExpansionError,
                                            "Missing " + kind + " derivative"):
                    term.asarray()

    def test_missing_mixed_row_column_and_none_entries_are_identified(self):
        for mixed in (None, [], [None], [[]], [[None]], [[0]], [[0, None]]):
            with self.subTest(mixed=mixed):
                terms = TensorExpansionTerms([np.ones((1, 1))], [np.ones((1,))], qxv_terms=mixed)
                with self.assertRaisesRegex(TensorDerivativeConverter.TensorExpansionError,
                                            r"Missing mixed derivative QV\[1,2\].*total derivative order 3"):
                    terms.QXV(1, 2).asarray()

    def test_custom_symbol_names_survive_nested_error_reporting(self):
        converter = self.converter()
        converter.terms.q_name, converter.terms.v_name = "R", "U"
        with self.assertRaisesRegex(TensorDerivativeConverter.TensorExpansionError, r"RU\[3,2\]"):
            converter.convert(order=5)

    def test_supported_quartic_and_explicit_zero_fifth_are_unchanged(self):
        for order, fifth in ((4, False), (5, True)):
            with self.subTest(order=order):
                result = self.converter(fifth=fifth).convert(order=order)
                np.testing.assert_allclose([float(np.asarray(t).reshape(-1)[0]) for t in result],
                                           [0., 2., 3., 4., 0.][:order])

    def test_unused_missing_higher_entries_do_not_reject_lower_order(self):
        converter = TensorDerivativeConverter([np.ones((1, 1)), None], [np.ones((1,)), None],
                                             mixed_terms=[[None]])
        np.testing.assert_allclose(converter.convert(order=1), [[1.]])

    def test_omitted_derivatives_keep_the_existing_zero_default(self):
        self.assertEqual(TensorDerivativeConverter([np.ones((1, 1)), 0]).convert(order=2), [0, 0])

    def test_nonpositive_conversion_orders_are_rejected(self):
        for order in (0, -1):
            with self.subTest(order=order), self.assertRaisesRegex(ValueError, "order must be positive"):
                self.converter().convert(order=order)
