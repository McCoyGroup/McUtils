"""A small documented calculation using an existing McUtils potential."""
from McUtils.Data import PotentialData


def bond_scan(r, *, depth=.18, width=1.1, equilibrium=2.1):
    """Evaluate an illustrative Morse bond scan in consistent atomic units.

    Parameters
    ----------
    r : array
        Bond lengths in bohr.
    depth : float
        Well depth in Hartree.
    width : float
        Inverse-bohr range parameter.
    equilibrium : float
        Equilibrium bond length in bohr.
    """
    return PotentialData["MorsePotential"](r,De=depth,alpha=width,re=equilibrium)
