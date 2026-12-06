"""Importable worker functions for native McUtils multiprocessing/spawn."""
import numpy as np
from McUtils.Data import PotentialData, AtomData, UnitsData
from Psience.DVR import CartesianDVR


def evaluate_scan(alpha):
    masses=np.array([AtomData[a,'Mass'] for a in ['O','H']])*UnitsData.convert('AtomicMassUnits','AtomicUnitOfMass')
    mu=np.prod(masses)/np.sum(masses)
    depth=.18
    potential=lambda r:PotentialData['MorsePotential'](r,De=depth,alpha=float(alpha),re=1.81)
    result=CartesianDVR(domain=(.8,7.),divs=151).run(potential_function=potential,mass=mu,num_wfns=2)
    return float(np.diff(result.wavefunctions.energies)[0]*UnitsData.convert('Hartrees','Wavenumbers'))


def run_scan(widths,parallelizer):
    """Enter the collective map on every rank through Parallelizer.apply."""
    return parallelizer.map(evaluate_scan,widths,vectorized=False,aggregate=True)
