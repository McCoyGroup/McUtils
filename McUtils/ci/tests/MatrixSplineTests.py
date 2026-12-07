import unittest
import numpy as np
from McUtils.Zachary import Interpolator

class MatrixSplineTests(unittest.TestCase):
    def test_product_grid_preserves_tensor_values_and_partial_derivatives(self):
        axes=[np.linspace(-1,1,9),np.linspace(-2,2,11)]
        grid=np.stack(np.meshgrid(*axes,indexing='ij'),axis=-1)
        x,y=grid[...,0],grid[...,1]
        values=np.stack([x*x+y, x*y, 3*x-y*y, x**3+y**3],axis=-1).reshape(x.shape+(2,2))
        interpolator=Interpolator(grid,values,interpolation_order=3)
        q=np.array([[-.7,.8],[.2,-.3],[.6,1.1]])
        a,b=q.T
        expected=np.stack([a*a+b,a*b,3*a-b*b,a**3+b**3],axis=-1).reshape(-1,2,2)
        np.testing.assert_allclose(interpolator(q),expected,atol=1.e-12)
        mixed=np.stack([0*a,np.ones_like(a),0*a,0*a],axis=-1).reshape(-1,2,2)
        np.testing.assert_allclose(interpolator.derivative([1,1])(q),mixed,atol=1.e-11)

    def test_matrix_values_and_derivatives_preserve_component_axes(self):
        x=np.linspace(-1,1,17)
        values=np.stack([x**3,2*x,x*x,np.ones_like(x)],axis=-1).reshape(-1,2,2)
        interpolator=Interpolator(x,values,interpolation_order=3)
        q=np.array([-.73,.13,.89])
        expected=np.stack([q**3,2*q,q*q,np.ones_like(q)],axis=-1).reshape(-1,2,2)
        np.testing.assert_allclose(interpolator(q),expected,atol=1.e-13)
        expected_second=np.stack([6*q,np.zeros_like(q),np.full_like(q,2.),np.zeros_like(q)],axis=-1).reshape(-1,2,2)
        np.testing.assert_allclose(interpolator.derivative(2)(q),expected_second,atol=1.e-12)

    def test_periodic_matrix_metric_wraps_values_and_derivatives(self):
        x=np.linspace(-np.pi,np.pi,129)
        values=np.stack([2+.2*np.cos(x),.03*np.cos(2*x),.03*np.cos(2*x),1+.1*np.sin(x)],axis=-1).reshape(-1,2,2)
        values[-1]=values[0]
        interpolator=Interpolator(x,values,interpolation_order=3,periodic=True)
        q=np.array([-.7,.2,2.8])
        np.testing.assert_allclose(interpolator(q),interpolator(q+4*np.pi),atol=1.e-13)
        second=interpolator.derivative(2)
        expected=np.stack([-.2*np.cos(q),-.12*np.cos(2*q),-.12*np.cos(2*q),-.1*np.sin(q)],axis=-1).reshape(-1,2,2)
        np.testing.assert_allclose(second(q),expected,atol=2.e-4)
        np.testing.assert_allclose(second(q),second(q-2*np.pi),atol=1.e-13)
