"""Native nonlinear models preserve parameter names and optimizer options."""
import unittest
import numpy as np
from McUtils.Zachary import FittedModel


class FittedModelTests(unittest.TestCase):
    def test_fitted_expansion_coefficient_and_kernel_parameter(self):
        x=np.linspace(0.,3.,41)
        kernel=lambda q,rate:np.exp(-rate*q)
        fitted=FittedModel.fit([(kernel,{'rate':.5})],x,1.7*np.exp(-.8*x),
                              bounds=([.1,.1],[2.,3.]))
        np.testing.assert_allclose(fitted(x),1.7*np.exp(-.8*x),atol=1.e-8)
        self.assertAlmostEqual(fitted.basis_parameters[0]['rate'],.8,places=7)
        self.assertAlmostEqual(fitted.coeffs[0],1.7,places=7)

    def test_fixed_expansion_coefficients_with_two_kernels(self):
        x=np.linspace(0.,2.,61)
        kernel=lambda q,rate:np.exp(-rate*q)
        expected=np.exp(-.7*x)+np.exp(-2.1*x)
        fitted=FittedModel.fit([(kernel,{'rate':.6}),(kernel,{'rate':2.})],x,expected,
            include_expansion_coefficients=False,bounds=([.1,1.5],[1.2,3.]),full_output=True)
        np.testing.assert_allclose(fitted(x),expected,atol=1.e-8)
        np.testing.assert_allclose(fitted.coeffs,[1.,1.])
        self.assertAlmostEqual(fitted.basis_parameters[0]['rate'],.7,places=6)
        self.assertAlmostEqual(fitted.basis_parameters[1]['rate'],2.1,places=6)

    def test_morse_fit_without_an_extra_amplitude(self):
        x=np.linspace(-.2,.3,31)
        def morse(q,depth,alpha):return depth*(1-np.exp(-alpha*q))**2
        expected=morse(x,.19,1.6)
        fitted=FittedModel.fit([(morse,{'depth':.15,'alpha':1.4})],x,expected,
            include_expansion_coefficients=False,bounds=([.01,.2],[1.,5.]),
            ftol=1.e-12,xtol=1.e-12,gtol=1.e-12)
        np.testing.assert_allclose(fitted(x),expected,atol=1.e-9)


if __name__=='__main__':unittest.main()
