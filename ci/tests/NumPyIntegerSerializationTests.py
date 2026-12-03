"""Native-serializer regressions for arbitrary precision integers."""
import io
import unittest
import numpy as np
from McUtils.Scaffolding import NumPySerializer


class NumPyIntegerSerializationTests(unittest.TestCase):
    def test_pcg64_numpy_roundtrip_without_pickle(self):
        rng = np.random.default_rng(15)
        state = rng.bit_generator.state
        serializer = NumPySerializer(allow_pickle=False)
        stream = io.BytesIO()
        serializer.serialize(stream, state)
        stream.seek(0)
        saved = serializer.deserialize(stream)
        restored = np.random.default_rng(0)
        restored.bit_generator.state = saved
        np.testing.assert_array_equal(rng.normal(size=200), restored.normal(size=200))

    def test_large_signed_integer_limits_and_mixed_sequences(self):
        values = [-2**129, -2**63-1, -2**63, 0, 2**63-1, 2**64-1, 2**64, 2**129]
        serializer = NumPySerializer(allow_pickle=False)
        stream = io.BytesIO()
        serializer.serialize(stream, dict(values=values, nested={"value":2**255}, mixed=[-2**180,"label",None]))
        stream.seek(0)
        saved = serializer.deserialize(stream)
        self.assertEqual(list(saved["values"]), values)
        self.assertEqual(saved["nested"]["value"], 2**255)
        self.assertEqual(saved["mixed"], [-2**180,"label",None])

    def test_existing_markers_and_arrays_remain_distinct(self):
        serializer = NumPySerializer(allow_pickle=False)
        stream = io.BytesIO()
        serializer.serialize(stream, dict(none=None, empty={}, array=np.zeros((1,0,3)), text="18446744073709551616"))
        stream.seek(0)
        saved = serializer.deserialize(stream)
        self.assertIsNone(saved["none"])
        self.assertEqual(saved["empty"], {})
        self.assertEqual(saved["array"].shape, (1,0,3))
        self.assertEqual(saved["text"], "18446744073709551616")
