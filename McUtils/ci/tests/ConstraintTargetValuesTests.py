"""Finite chart lifts can satisfy targets away from their initial reference."""
import unittest
import numpy as np
from McUtils.Numputils import ConstrainedCoordinateChart

class ConstraintTargetValuesTests(unittest.TestCase):
    @staticmethod
    def sphere(q,order=0):
        q=np.asarray(q)
        values=[np.sum(q*q,axis=-1)[...,None]]
        if order:values.append(2*q[...,None])
        if order>1:values.append(np.broadcast_to(2*np.eye(2)[...,None],q.shape[:-1]+(2,2,1)))
        return values
    def test_explicit_target_lifts_off_surface_reference(self):
        reference=np.array([2.,0.]);target=np.array([1.])
        chart=ConstrainedCoordinateChart(reference,self.sphere,target_values=target)
        target[0]=9.
        points=chart(np.array([[0.],[.2],[-.3]]))[0]
        np.testing.assert_allclose(np.sum(points*points,axis=-1),1.,atol=1e-10)
        np.testing.assert_allclose(chart.to_free(points)[0],[[0.],[.2],[-.3]],atol=1e-10)
        self.assertFalse(chart.target.flags.writeable)
    def test_default_and_bad_targets(self):
        chart=ConstrainedCoordinateChart([2.,0.],self.sphere)
        np.testing.assert_allclose(chart([0.])[0],[2.,0.])
        for target in [[np.nan],[1.,2.],1.]:
            with self.assertRaises(ValueError):ConstrainedCoordinateChart([2.,0.],self.sphere,target_values=target)
if __name__=='__main__':unittest.main()
