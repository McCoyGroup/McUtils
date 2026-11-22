import scipy.special as funcs, numpy as np

data = {}

def harmonic(r, *, re=1, freq=1, mass=1, deriv_order=None):
    r = np.asanyarray(r)
    c = r - re
    k = (mass*(freq**2))
    vals = k/2 * c**2
    if deriv_order is not None:
        vals = [vals]
        for n in range(1, deriv_order+1):
            if n == 1:
                vals.append(k*c)
            elif n == 2:
                if not isinstance(k, np.ndarray):
                    k = np.full(r.shape, k)
                vals.append(k)
            else:
                vals.append(np.zeros(r.shape))
    return vals
data['HarmonicPotential'] = {
        "Name":"HarmonicPotential",
        "Parameters":{
            "re":"Equilibrium bond length",
            "freq":"Frequency of the oscillator",
            "mass":"Mass of the oscillator"
        },
        "Defaults":{
            "re":1,
            "freq":1,
            "mass":1
        },
        "Function": harmonic
    }

def morse(r, *, re=1, De=1, alpha=1, deriv_order=None):
    r = np.asanyarray(r)
    c = alpha * (r - re)
    vals = De * (1 - np.exp(-c)) ** 2
    if deriv_order is not None:
        vals = [vals]
        for n in range(1, deriv_order+1):
            d = (-1) **(n + 1) *( 2 * De * alpha**n) * np.exp(-2 * c) * (np.exp(c) - (2**(n - 1)))
            vals.append(d)
    return vals
data["MorsePotential"] = {
        "Name":"MorsePotential",
        "Parameters":{
            "re":"Equilibrium bond length",
            "De":"Dissociation energy",
            "alpha":"Width of the well"
        },
        "Defaults":{
            "re":1,
            "De":1,
            "alpha":1
        },
        "Function": morse
    }

def lennard_jones(r, *, sigma=1., epsilon=1., deriv_order=None):
    """12-6 Lennard-Jones energy and analytic radial derivatives through order 2.

    sigma is the zero-crossing distance; epsilon is the well depth. Inputs
    and parameters must use a consistent length/energy unit system.
    """
    r, sigma, epsilon = np.broadcast_arrays(np.asarray(r, dtype=float), sigma, epsilon)
    if (np.any(r <= 0) or not np.all(np.isfinite(r)) or np.any(sigma <= 0)
            or not np.all(np.isfinite(sigma)) or np.any(epsilon < 0) or not np.all(np.isfinite(epsilon))):
        raise ValueError('r and sigma must be positive and epsilon nonnegative, all finite')
    if deriv_order is not None and (isinstance(deriv_order, (bool, np.bool_))
            or not isinstance(deriv_order, (int, np.integer)) or not 0 <= deriv_order <= 2):
        raise ValueError('Lennard-Jones derivatives support orders 0, 1, and 2')
    s6 = (sigma / r) ** 6
    values = 4 * epsilon * (s6 * s6 - s6)
    if deriv_order is None:
        return values
    result = [values]
    if deriv_order >= 1:
        result.append(24 * epsilon * (s6 - 2 * s6 * s6) / r)
    if deriv_order >= 2:
        result.append(24 * epsilon * (26 * s6 * s6 - 7 * s6) / (r * r))
    return result


data['LennardJonesPotential'] = {
    'Name': 'LennardJonesPotential',
    'Parameters': {'sigma': 'Zero-crossing distance', 'epsilon': 'Well depth'},
    'Defaults': {'sigma': 1., 'epsilon': 1.},
    'Function': lennard_jones
}
