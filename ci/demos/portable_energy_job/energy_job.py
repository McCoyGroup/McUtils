"""A small scientific calculation dispatched by SubprocessExecutionEngine."""
import json
from pathlib import Path
import numpy as np
from McUtils.Data import PotentialData

r = np.linspace(1.5, 4.5, 101)
energy = PotentialData["MorsePotential"](r, De=.18, alpha=1.1, re=1.81)
Path("energy_result.json").write_text(json.dumps({"r_bohr":r.tolist(),"energy_hartree":energy.tolist(),
    "model":{"depth_hartree":.18,"alpha_per_bohr":1.1,"equilibrium_bohr":1.81},
    "minimum_sampled_energy":float(energy.min()),"samples":len(r)}))
