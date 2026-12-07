import itertools,unittest,warnings
import numpy as np
from McUtils.Combinatorics import IntegerPartitioner

class PartitionCounterTests(unittest.TestCase):
    def test_small_parts_with_more_than_127_partitions(self):
        expected={tuple(reversed(v)) for v in itertools.combinations_with_replacement(range(25),4) if sum(v)==24}
        for pad in [False,True]:
            with warnings.catch_warnings():
                warnings.simplefilter('error',RuntimeWarning)
                result=IntegerPartitioner.partitions(24,max_len=4,pad=pad,dtype=np.int8)
            if not pad:result=np.concatenate([np.pad(v,[(0,0),(0,4-v.shape[1])]) for v in result])
            self.assertEqual(set(map(tuple,result.tolist())),expected)
            self.assertEqual(len(result),len(expected))
