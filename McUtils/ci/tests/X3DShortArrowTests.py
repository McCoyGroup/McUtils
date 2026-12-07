import unittest
import numpy as np
from McUtils.Plots import X3DArrow,X3DCylinder

class X3DShortArrowTests(unittest.TestCase):
    def test_short_arrow_retains_valid_rotation_during_primitive_roundtrip(self):
        arrow=X3DArrow([1.,2.,3.],[1.000003,1.999996,3.000005],radius=1.e-6)
        records=arrow.to_primitives(records=True,strict=False)
        self.assertGreater(len(records),0)
        self.assertTrue(all(np.all(np.isfinite(record.transform)) for record in records))

    def test_antiparallel_normal_uses_valid_axis_for_nondefault_up_vector(self):
        cylinder=X3DCylinder([0.,0.,0.],[1.,0.,0.],radius=.1)
        rotation,length=cylinder.get_rotation([-1.,0.,0.],up_vector=[1.,0.,0.])
        self.assertAlmostEqual(np.linalg.norm(rotation[:3]),1.)
        self.assertAlmostEqual(rotation[3],np.pi)
        self.assertAlmostEqual(length,1.)
