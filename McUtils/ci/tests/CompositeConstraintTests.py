"""Fixed constrained charts, composite jet dispatch, and exact finite lifts."""
import inspect
import math
import unittest
from unittest import mock
import numpy as np
from McUtils import Numputils as nput, Coordinerds as co


class CompositeConstraintTests(unittest.TestCase):
    @staticmethod
    def circle(q, order=0):
        return [np.sum(q*q, axis=-1)/2] + ([q] if order else []) + (
            [np.broadcast_to(np.eye(2), q.shape[:-1]+(2,2))] if order > 1 else []) + [0]*max(0, order-2)

    def test_finite_fixed_chart_and_analytic_derivatives_at_displaced_points(self):
        chart = nput.ConstrainedCoordinateChart([2.,0.], self.circle, constraint_tol=1.e-12)
        u = np.array([[[.3],[-.2]],[[.1],[.4]]])
        jet = chart.get_expansion(u, order=4)
        x = np.sqrt(4-u[...,0]**2)
        np.testing.assert_allclose(jet[0], np.stack([x,u[...,0]],axis=-1), atol=2.e-12)
        np.testing.assert_allclose(jet[1][...,0,0], -u[...,0]/x, atol=2.e-12)
        np.testing.assert_allclose(jet[2][...,0,0,0], -4/x**3, atol=2.e-12)
        np.testing.assert_allclose(chart.to_free(jet[0])[0], u, atol=2.e-12)
        for t in nput.tensor_reexpand(jet[1:], nput.constraint_expansion(self.circle,jet[0],4)[1:],4):
            np.testing.assert_allclose(t,0,atol=2.e-10)
        # This distinguishes the frozen chart from a new tangent basis at q(u).
        h=1.e-4
        numerical=(chart(u+h,order=2)[2]-chart(u-h,order=2)[2])/(2*h)
        np.testing.assert_allclose(jet[3][...,0,:,:],numerical,atol=2.e-8)
        with self.assertRaises(ValueError):
            chart([2.2])

    def test_metric_chart_retraction_redundancy_and_full_constraint(self):
        metric=np.array([[3.,.4],[.4,2.]])
        chart=nput.ConstrainedCoordinateChart([2.,0.],self.circle,metric=metric)
        u=np.array([.2])
        q=chart(u,order=3)
        np.testing.assert_allclose(chart.to_free(q[0])[0],u,atol=2.e-12)
        self.assertAlmostEqual(np.sum(q[0]**2),4.,places=10)
        def duplicate(q,order=0):
            return [0 if k > 2 else np.stack([t,2*t],axis=-1) for k,t in enumerate(self.circle(q,order))]
        redundant=nput.ConstrainedCoordinateChart([2.,0.],duplicate)
        self.assertEqual(redundant.dimension,1)
        np.testing.assert_allclose(redundant([.2])[0],nput.ConstrainedCoordinateChart([2.,0.],self.circle)([.2])[0])
        def fixed(q,order=0):
            return [q]+([np.broadcast_to(np.eye(2),q.shape[:-1]+(2,2))] if order else [])+[0]*max(0,order-1)
        frozen=nput.ConstrainedCoordinateChart([1.,2.],fixed)
        self.assertEqual(frozen.dimension,0)
        np.testing.assert_allclose(frozen(np.empty((3,0)),order=3)[0],np.broadcast_to([1.,2.],(3,2)))

    @staticmethod
    def power_system(base, exponent, **opts):
        def forward(x, **kw): return x**exponent
        def inverse(y, **kw): return y**(1/exponent)
        def derivatives(x,order=1,**kw):
            return [(math.prod(range(exponent-k+1,exponent+1))*x**(exponent-k)).reshape(
                x.shape[:-1]+(1,)*(k+1)) if k<=exponent else 0 for k in range(1,order+1)]
        return co.CompositeCoordinateSystem.register(base,forward,inverse_conversion=inverse,
            jacobian=derivatives,pointwise=False,batched=True,dimension=(1,),coordinate_shape=(1,),**opts)

    def test_nonlinear_chained_composites_compose_local_jets(self):
        base=co.CoordinateSystem(dimension=(1,),coordinate_shape=(1,))
        square=self.power_system(base,2)
        sixth=self.power_system(square,3)
        q=np.array([[[.8],[1.1]],[[1.3],[.9]]])
        coords=co.CoordinateSet(q,base)
        result=coords.convert(sixth,order=3,return_derivs=True)
        np.testing.assert_allclose(result,q**6,atol=2.e-14)
        derivatives=coords.jacobian(sixth,order=[1,2,3],allow_fd=False)
        for k,t in enumerate(derivatives,1):
            expected=math.prod(range(7-k,7))*q[...,0]**(6-k)
            np.testing.assert_allclose(t.reshape(expected.shape),expected,atol=3.e-12)
        # Only the forward hook exists: evaluate it at x, then invert at y=x**6.
        inverse=result.jacobian(base,order=[1,2,3],allow_fd=False)
        for k,t in enumerate(inverse,1):
            coefficient=math.prod(1/6-j for j in range(k))
            expected=coefficient*(q[...,0]**6)**(1/6-k)
            np.testing.assert_allclose(t.reshape(expected.shape),expected,atol=4.e-11)

    def test_rectangular_composite_requires_inverse_derivative_hook(self):
        base=co.CoordinateSystem(dimension=(2,),coordinate_shape=(2,))
        system=co.CompositeCoordinateSystem.register(base,lambda x,**kw:x[...,:1],
            inverse_conversion=lambda y,**kw:np.concatenate([y,0*y],axis=-1),
            jacobian=lambda x,order=1,**kw:[np.array([[1.],[0.]])]+[0]*(order-1),
            pointwise=False,dimension=(1,),coordinate_shape=(1,))
        with self.assertRaisesRegex(ValueError,'both directions'):
            co.CoordinateSet([.2],system).jacobian(base,allow_fd=False)

    def test_pointwise_component_lists_and_rectangular_batch_axes(self):
        base=co.CoordinateSystem(dimension=(2,),coordinate_shape=(2,))
        system=co.CompositeCoordinateSystem.register(base,lambda x,y,**kw:[x+y],
            jacobian=lambda q,order=1,**kw:[np.ones((2,1))]+[0]*(order-1),
            dimension=(1,),coordinate_shape=(1,))
        q=np.arange(12.).reshape(2,3,2)
        result=co.CoordinateSet(q,base).convert(system,order=2,return_derivs=True)
        np.testing.assert_allclose(result,np.sum(q,axis=-1,keepdims=True))
        self.assertEqual(result.converter_options['derivs'][1].shape,(2,3,2,2,1))

    def test_composite_uses_supplied_jet_without_duplicate_lift(self):
        conversion=co.ZMatrixCoordinateConversion(co.chain_zmatrix(4))
        q=np.array([[1.1,0,0],[1.3,1.7,0],[1.2,1.9,.7]])
        system=conversion.as_coordinate_system(q,[(0,3)])
        u=co.CoordinateSet(np.array([.01,-.02,.01,.005,-.01]),system)
        with mock.patch.object(system.constraint_chart,'get_expansion',wraps=system.constraint_chart.get_expansion) as lift:
            result=u.convert(system.base_system,order=3,return_derivs=True)
        self.assertEqual(lift.call_count,1)
        self.assertEqual(len(result.converter_options['derivs']),3)
        with mock.patch.object(co,'zmatrix_to_cartesian',side_effect=AssertionError('Cartesian intermediate')), \
             mock.patch.object(co.ZMatrixCoordinateConversion,'__init__',side_effect=AssertionError('recompiled topology')):
            system.constraint_chart.get_expansion(np.asarray(u),order=4)

    def test_zmatrix_finite_batch_lift_and_derivatives_degrees_and_radians(self):
        ordering=co.chain_zmatrix(4)
        q=np.array([[1.1,0,0],[1.3,1.7,0],[1.2,1.9,.7]])
        for degrees in [False,True]:
            raw=q.copy()
            if degrees: raw[:,1:]*=180/np.pi
            coords=co.CoordinateSet(raw,co.ZMatrixCoordinates,converter_options={'ordering':ordering,'use_rad':not degrees})
            conversion=co.ZMatrixCoordinateConversion(ordering,[(0,3)])
            system=conversion.as_coordinate_system(coords,[(0,3)])
            u=np.broadcast_to(np.array([.01,-.02,.01,.005,-.01]),(2,3,5)).copy()
            u[1,2]*=2
            free=co.CoordinateSet(u,system)
            lifted=free.convert(co.ZMatrixCoordinates,order=2,return_derivs=True)
            np.testing.assert_allclose(lifted.convert(system),u,atol=3.e-13)
            native=np.asarray(lifted).copy()
            if degrees: native[...,1:]*=np.pi/180
            values=conversion(native,value_format='matrix',order=0)[0]
            np.testing.assert_allclose(values,conversion(q,value_format='matrix',order=0)[0]+np.zeros((2,3,1)),atol=2.e-10)
            jac,hess=free.jacobian(co.ZMatrixCoordinates,order=[1,2],allow_fd=False)
            self.assertEqual(hess.shape,(2,3,5,5,3,3))
            h=1.e-4
            step=np.array([.3,-.2,.1,.1,-.1])
            def evaluate(v,order=0):
                x=co.CoordinateSet(v,system).convert(co.ZMatrixCoordinates,order=order,return_derivs=bool(order))
                return np.asarray(x) if not order else x.converter_options['derivs'][0]
            fd=(evaluate(u+h*step)-evaluate(u-h*step))/(2*h)
            np.testing.assert_allclose(np.einsum('i,...ijk->...jk',step,jac),fd,atol=2.e-7)
            fd2=(evaluate(u+h*step,1)-evaluate(u-h*step,1))/(2*h)
            np.testing.assert_allclose(np.einsum('i,...iajk->...ajk',step,hess),fd2,atol=2.e-7)

    def test_cartesian_endpoint_placement_derivatives_match_the_value_map(self):
        ordering=co.chain_zmatrix(4)
        q=np.array([[1.1,0,0],[1.3,1.7,0],[1.2,1.9,.7]])
        coords=co.CoordinateSet(q,co.ZMatrixCoordinates,converter_options={'ordering':ordering})
        jac,hess,third=coords.jacobian(co.CartesianCoordinates3D,order=[1,2,3],allow_fd=False)
        v=np.array([[.2,0,0],[-.1,.15,0],[.1,-.1,.2]])
        direction=v.ravel()
        analytic=np.einsum('i,ijo->jo',direction,hess.reshape(9,9,12))
        h=1.e-4
        def jets(x):
            return co.CoordinateSet(x,co.ZMatrixCoordinates,converter_options={'ordering':ordering}).jacobian(
                co.CartesianCoordinates3D,order=[1,2],allow_fd=False)
        plus,minus=jets(q+h*v),jets(q-h*v)
        np.testing.assert_allclose(analytic,(plus[0]-minus[0]).reshape(9,12)/(2*h),atol=2.e-9)
        np.testing.assert_allclose(np.einsum('i,ijko->jko',direction,third.reshape(9,9,9,12)),
                                   (plus[1]-minus[1]).reshape(9,9,12)/(2*h),atol=3.e-9)
        fd=(np.asarray(co.CoordinateSet(q+h*v,co.ZMatrixCoordinates,converter_options={'ordering':ordering}).convert(co.CartesianCoordinates3D))-
            np.asarray(co.CoordinateSet(q-h*v,co.ZMatrixCoordinates,converter_options={'ordering':ordering}).convert(co.CartesianCoordinates3D)))/(2*h)
        np.testing.assert_allclose(direction@jac.reshape(9,12),fd.ravel(),atol=2.e-9)


if __name__=='__main__': unittest.main()
