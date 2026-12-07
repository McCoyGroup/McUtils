import unittest
import numpy as np
import McUtils.Numputils as nput

class SetDtypePromotionTests(unittest.TestCase):
    def test_mixed_signed_unsigned_rows_preserve_row_width(self):
        a=np.array([[0],[3],[255]],dtype=np.uint64)
        b=np.array([[-1],[0],[3]],dtype=np.int8)
        difference=nput.difference(a,b)[0]
        np.testing.assert_array_equal(difference,[[255]])
        np.testing.assert_array_equal(nput.contained(a,b)[0],[True,True,False])
        np.testing.assert_array_equal(nput.intersection(a,b)[0],[[0],[3]])
        np.testing.assert_array_equal(nput.difference(b,a)[0],[[-1]])
