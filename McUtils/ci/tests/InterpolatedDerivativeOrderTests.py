import unittest
import numpy as np
from McUtils.Zachary import RBFDInterpolator

class InterpolatedDerivativeOrderTests(unittest.TestCase):
    def test_identical_neighborhoods_share_one_factorization(self):
        from unittest import mock
        points=np.random.default_rng(933).uniform(-1,1,(18,2))
        model=RBFDInterpolator(points,np.sum(points**2,axis=1),neighborhood_size=18,logger=False)
        queries=np.array([[.1,.2],[-.4,.6],[.7,-.8]])
        with mock.patch.object(model,'construct_interpolation',wraps=model.construct_interpolation) as construct:
            result=model(queries)
            model(-queries)
        self.assertEqual(construct.call_count,1)
        np.testing.assert_allclose(result,model.global_interpolator(queries),atol=1.e-10)

    def test_merged_neighborhoods_preserve_sample_zero(self):
        points=np.arange(8,dtype=float)[:,None]
        model=RBFDInterpolator(points,points[:,0]**2,logger=False)
        groups,mapping=model.create_neighbor_groups(np.array([[0,1,2,-1],[3,1,0,-1]]),merge_limit=2)
        self.assertEqual(len(groups),1)
        np.testing.assert_array_equal(groups[0],[0,1,2,3])
        np.testing.assert_array_equal(np.sort(mapping[0]),[0,1])

    def test_energy_only_data_produces_interpolated_gradients_including_samples(self):
        points=np.random.default_rng(732).uniform(-1,1,(18,2))
        values=np.sin(points[:,0])+.4*points[:,1]**2
        model=RBFDInterpolator(points,values,neighborhood_size=18,logger=False)
        queries=np.concatenate([points[:1],[[.13,-.21],[.33,.17]]])
        values,gradient=model(queries,deriv_order=1)
        self.assertEqual(gradient.shape,queries.shape)
        step=1.e-5
        for axis in range(2):
            delta=np.eye(2)[axis]*step
            expected=(model(queries+delta)-model(queries-delta))/(2*step)
            np.testing.assert_allclose(gradient[:,axis],expected,atol=2.e-6,rtol=2.e-5)

    def test_requesting_lower_order_than_training_data_truncates_return(self):
        points=np.linspace(-1,1,12)[:,None];values=points[:,0]**2
        gradient=2*points;hessian=np.full((12,1,1),2.)
        model=RBFDInterpolator(points,values,gradient,hessian,neighborhood_size=12,logger=False)
        result=model(points[:3],deriv_order=1)
        self.assertEqual(len(result),2)
        np.testing.assert_allclose(result[1],gradient[:3],atol=1.e-12)
