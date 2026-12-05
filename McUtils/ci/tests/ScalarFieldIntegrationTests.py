"""Physical measures, callable marginals and aligned scalar-field integration."""
import unittest
import numpy as np
from McUtils.Zachary import ScalarField
from McUtils.ExternalPrograms import CubePropEvaluator
from McUtils.Readouts import ReadoutPlot
from McUtils.Plots import GraphicsBase


class ScalarFieldIntegrationTests(unittest.TestCase):
    def test_full_signed_integrals_and_quadrature_conventions(self):
        axes = np.array([[.5, .1, 0], [.2, .6, .1], [0, .3, .8]])
        shape = (4, 5, 6)
        field = ScalarField(-2*np.ones(shape), origin=[1, -2, 3], axes=axes)
        volume = abs(np.linalg.det(axes))
        self.assertAlmostEqual(field.integrate(), -2*np.prod(np.array(shape)-1)*volume)
        self.assertAlmostEqual(field.integrate(method='sum'), -2*np.prod(shape)*volume)
        np.testing.assert_allclose(field.integrate(axis=()).values, field.values)

    def test_axis_aligned_marginal_retains_grid_units_and_source(self):
        values = np.arange(4*5*6,dtype=float).reshape(4,5,6)-35
        field = ScalarField(values, origin=[2,3,4], axes=np.diag([.2,.3,.4]), coordinate_units='BohrRadius', order=1)
        projected = field.integrate(axis=2, method='sum')
        self.assertIsInstance(projected, ScalarField)
        np.testing.assert_allclose(projected.values, values.sum(axis=2)*.4)
        np.testing.assert_allclose(projected.origin, [2,3])
        np.testing.assert_allclose(projected.axes, np.diag([.2,.3]))
        np.testing.assert_allclose(projected(projected.grid_coords), projected.values)
        self.assertEqual(projected.coordinate_units, 'BohrRadius')
        self.assertIs(projected.integration_source, field)
        self.assertEqual(projected.integration_metadata['measure_dimension'], 1)

    def test_oblique_marginals_preserve_total_integrals(self):
        rng = np.random.default_rng(13)
        axes = np.array([[.5, .2, .1], [.1, .7, .3], [.2, -.1, .6]])
        field = ScalarField(rng.normal(size=(5,6,7)), axes=axes)
        for method in ['sum','trapezoid']:
            for selected in [0, 1, 2, (0,1), (0,2), (1,2)]:
                with self.subTest(method=method, axis=selected):
                    projected = field.integrate(axis=selected, method=method)
                    self.assertAlmostEqual(projected.integrate(method=method), field.integrate(method=method), places=12)
                    basis = np.array(projected.integration_metadata['coordinate_basis'])
                    np.testing.assert_allclose(basis@basis.T,np.eye(len(basis)),atol=1e-14)
                    np.testing.assert_allclose(basis@axes[np.atleast_1d(selected)].T,0,atol=1e-14)

    def test_axis_order_and_repeated_reduction(self):
        field = ScalarField(np.arange(120.).reshape(4,5,6)-40, axes=[[.5,.2,0],[0,.6,.3],[.1,0,.7]])
        for method in ['sum','trapezoid']:
            a = field.integrate(axis=(2,0),method=method)
            b = field.integrate(axis=(0,2),method=method)
            np.testing.assert_allclose(a.values,b.values)
            a = field.integrate(axis=-1,method=method).integrate(axis=0,method=method)
            self.assertAlmostEqual(a.integrate(method=method),field.integrate(method=method),places=12)

    def test_one_dimensional_and_left_handed_grids(self):
        field = ScalarField(np.array([-1.,0.,1.]),origin=[3],axes=[[-.5]])
        self.assertEqual(field.integrate(),0.)
        self.assertEqual(field.integrate(method='sum'),0.)
        field = ScalarField(np.ones((3,4)),axes=[[-.5,0],[0,.2]])
        self.assertAlmostEqual(field.integrate(),.6)
        self.assertAlmostEqual(field.integrate(axis=0).integrate(),.6)

    def test_invalid_reductions_and_transformations(self):
        field = ScalarField(np.ones((4,5)))
        for axis in [True, 1.5, (0,0), (2,), ('x',)]:
            with self.subTest(axis=axis), self.assertRaises(ValueError):field.integrate(axis=axis)
        with self.assertRaises(ValueError):field.integrate(method='unknown')
        with self.assertRaises(TypeError):field.integrate(axis=0,transformation=np.eye(2))

    def test_gaussian_marginal_matches_analytic_integral(self):
        spacing=.1
        x=np.arange(-5,5+spacing/2,spacing);y=np.arange(-6,6+spacing/2,spacing)
        xx,yy=np.meshgrid(x,y,indexing='ij');sigmas=np.array([.6,1.1]);mean=np.array([.3,-.4])
        values=np.exp(-.5*(((xx-mean[0])/sigmas[0])**2+((yy-mean[1])/sigmas[1])**2))
        field=ScalarField(values,origin=[x[0],y[0]],axes=spacing*np.eye(2),order=1)
        marginal=field.integrate(axis=0)
        q=marginal.grid_coords[...,0]
        expected=np.sqrt(2*np.pi)*sigmas[0]*np.exp(-.5*((q-mean[1])/sigmas[1])**2)
        np.testing.assert_allclose(marginal.values,expected,rtol=1e-12,atol=1e-12)

    def test_reduction_never_constructs_an_interpolator_or_resamples(self):
        from unittest import mock
        field=ScalarField(np.ones((5,6,7)),axes=[[.4,.1,0],[0,.5,.2],[.1,0,.6]])
        self.assertIsNone(field._interpolator)
        with mock.patch.object(field,'evaluate',side_effect=AssertionError('resampling is forbidden')):
            reduced=field.integrate(axis=1)
        self.assertIsNone(field._interpolator)
        self.assertEqual(reduced.values.shape,(5,7))

    def test_cube_inherits_the_same_callable_reduction(self):
        values=np.arange(6*7*8.).reshape(6,7,8)-200
        cube=CubePropEvaluator([1,2,3],np.diag([.2,.3,.4]),values.shape,values,base_data='original cube',order=1)
        marginal=cube.integrate(axis=0,method='sum')
        np.testing.assert_allclose(marginal.values,values.sum(axis=0)*.2)
        self.assertEqual(marginal.coordinate_units,'BohrRadius')
        self.assertIs(marginal.integration_source,cube)
        self.assertAlmostEqual(marginal.integrate(method='sum'),cube.integrate(method='sum'))

    def test_cube_readout_uses_native_integrated_fields_and_plotters(self):
        cube=CubePropEvaluator(np.zeros(3),np.eye(3),(5,6,7),np.arange(210.).reshape(5,6,7)-70)
        report=cube.to_readout(include=['projections'],strict=True,
                              projections={'method':'sum','label':'Spin density (e/a₀²)'})
        plots=[node for _,node in report.walk() if isinstance(node,ReadoutPlot)]
        self.assertEqual(len(plots),3)
        for axis,plot in enumerate(plots):
            graphic=plot.get_graphics()
            self.assertIsInstance(graphic,GraphicsBase)
            self.assertEqual(graphic.figure.axes[-1].get_ylabel(),'Spin density (e/a₀²)')
            np.testing.assert_allclose(plot.data['projection_'+str(axis)].value,cube.integrate(axis=axis,method='sum').values)
            self.assertTrue(plot.to_png().startswith(b'\x89PNG'))


if __name__=='__main__':unittest.main()
