"""Calculate a counterpoise-consistent water-dimer density difference."""
from pathlib import Path
import os,sys,json,time
ROOT=Path(__file__).resolve().parent
sys.dont_write_bytecode=True;sys.path.insert(0,str(ROOT/'runtime'))
CORES=int(os.environ.get('SLURM_CPUS_PER_TASK','1'))
os.environ.update(OMP_NUM_THREADS=str(CORES),OPENBLAS_NUM_THREADS=str(CORES),
    MKL_NUM_THREADS=str(CORES),NUMBA_CACHE_DIR=str(ROOT/'cache/numba'))
import numpy as np,pyscf
from pyscf.dft import numint
from pyscf.tools import cubegen
from McUtils.Scaffolding import NumpyTreeArchive
from Psience.Molecools import Molecule
from Psience.ElectronicStructure import ElectronicStructureBackend

if (ROOT/'data/density_fields.npz').is_file():
    source=NumpyTreeArchive.load(str(ROOT/'data/density_fields.npz')).unpack()
else:
    source=json.loads((ROOT/'generated/mace-omol/water_dimer/molecule.json').read_text())
mol=Molecule(source['atoms'],source['coordinates_bohr'],
    bonds=[(int(i),int(j),float(order)) for i,j,order in source['bonds']]).get_embedded_molecule(embed_properties=False)
coordinates=np.asarray(mol.coords);origin=coordinates.min(axis=0)-4.
extent=np.ptp(coordinates,axis=0)+8.
records={};started=time.perf_counter();cube=None
for label,real in [('dimer',range(6)),('monomer_A',[0,1,2]),('monomer_B',[3,4,5])]:
    ghosts=[i for i in range(len(mol.atoms)) if i not in real]
    backend=ElectronicStructureBackend.from_spec('pyscf',mol.atoms,level_of_theory='pbe0',ghost_atoms=ghosts,
        basis_set='def2-svp',density_fit=True,grid_level=3,threads=CORES,
        scf_options={'conv_tol':1.e-11})
    calculation=backend.run_calculation(coordinates,charge=0,multiplicity=1)
    if cube is None:
        cube=cubegen.Cube(calculation.mol,nx=65,ny=65,nz=49,origin=origin,extent=extent)
        points=cube.get_coords()
    # PySCF evaluates its own Gaussian basis and density matrix on this shared mesh.
    values=[]
    with pyscf.lib.with_omp_threads(CORES):
        for start in range(0,len(points),8000):
            ao=calculation.mol.eval_gto('GTOval',points[start:start+8000])
            values.extend(numint.eval_rho(calculation.mol,ao,calculation.make_rdm1()))
    records[label]=dict(energy_hartree=float(calculation.e_tot),
        electron_density=np.asarray(values,dtype=np.float32).reshape(cube.nx,cube.ny,cube.nz))
    print('Density complete',label,'seconds',time.perf_counter()-started,flush=True)
out=ROOT/'generated/hydrogen_bond_density';out.mkdir(parents=True,exist_ok=True)
NumpyTreeArchive.from_tree(dict(atoms=list(mol.atoms),bonds=mol.bonds,coordinates_bohr=coordinates,
    origin=origin,axes=np.diag(extent/(np.array([cube.nx,cube.ny,cube.nz])-1)),
    steps=[cube.nx,cube.ny,cube.nz],records=records)).save(str(out/'density_fields.npz'))
(out/'provenance.json').write_text(json.dumps(dict(method='PBE0/def2-SVP',density_fit=True,
    grid_level=3,pyscf_version=pyscf.__version__,fragment_basis='full dimer basis with ghost partner atoms',
    geometry='MACE-OMol water-dimer minimum, frozen for all three density calculations',
    cpu_cores=CORES,seconds=time.perf_counter()-started),indent=2)+'\n')
