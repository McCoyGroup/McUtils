"""Native tree archives must retain real ragged derivative hierarchies."""
import tempfile
from pathlib import Path
import unittest
import numpy as np
from McUtils.Scaffolding import NumpyTreeArchive


class NumpyTreeArchiveTests(unittest.TestCase):
    def round_trip(self, tree, backend):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/('derivatives.'+backend)
            NumpyTreeArchive.from_tree(tree).save(path,backend=backend)
            with NumpyTreeArchive.load(path,backend=backend) as archive:
                result=archive.unpack()
                for key,expected in tree.items():
                    if isinstance(expected,list):
                        self.assertEqual(len(result[key]),len(expected))
                        for actual,value in zip(result[key],expected):
                            np.testing.assert_array_equal(actual,value)
                    else:
                        np.testing.assert_array_equal(result[key],expected)
                return result

    def test_derivative_tensors_with_equal_leading_lengths(self):
        tree={'kinetic':[np.arange(2**order).reshape((2,)*order) for order in (2,3,4)]}
        for backend in ('npz','nptar'):
            with self.subTest(backend=backend):self.round_trip(tree,backend)

    def test_numpy_scalars_and_mixed_derivative_orders(self):
        tree={'scalar_list':[np.float64(.25)],'zero_dimensional':[np.array(.5)],
              'potential':[np.array(.1),np.arange(2.),np.eye(2)],'empty':[]}
        for backend in ('npz','nptar'):
            with self.subTest(backend=backend):self.round_trip(tree,backend)

    def test_nested_ragged_sequences(self):
        tree={'records':[{'derivatives':[np.arange(2.),np.ones((2,2))]},
                         {'derivatives':[np.arange(3.),np.ones((3,3))]}]}
        for backend in ('npz','nptar'):
            with self.subTest(backend=backend),tempfile.TemporaryDirectory() as directory:
                path=Path(directory)/('nested.'+backend)
                NumpyTreeArchive.from_tree(tree).save(path,backend=backend)
                with NumpyTreeArchive.load(path,backend=backend) as archive:
                    result=archive.unpack()
                    for actual,expected in zip(result['records'],tree['records']):
                        for left,right in zip(actual['derivatives'],expected['derivatives']):
                            np.testing.assert_array_equal(left,right)
