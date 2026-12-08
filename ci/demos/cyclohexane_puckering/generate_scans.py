"""Compare relaxed, rigid, and ring-closure-constrained rigid Z-matrix scans."""
from pathlib import Path
import argparse,hashlib,json,sys,time
import numpy as np

def main(args):
    if args.runtime:sys.path.insert(0,str(Path(args.runtime).resolve()))
    from McUtils.Scaffolding import NumpyTreeArchive
    import McUtils.Numputils as nput
    import McUtils.Coordinerds as co
    from Psience.Molecools import Molecule
    from Psience.ElectronicStructure import MACEBackend
    from mace.calculators import mace_omol
    import torch
    torch.set_num_threads(args.cores);start=time.perf_counter()
    source=json.loads(Path(args.geometry).read_text());zmat=source['zmatrix'];tor=tuple(source['scan_torsion'])
    base=Molecule(source['atoms'],source['coordinates_bohr'],bonds=source['bonds'],internals=zmat,charge=0,spin=1)
    calc=mace_omol(model=Path(args.checkpoint),device='cpu',default_dtype='float64')
    backend=MACEBackend(base.atoms,calculator=calc,charge=0,multiplicity=1)
    cart=base.get_energy_evaluator('mace',backend=backend,use_internals=False)
    evaluator=base.get_energy_evaluator('mace',backend=backend)
    initial=float(nput.internal_coordinate_tensors(np.asarray(base.coords),[tor],order=0)[0].ravel()[0])
    targets=np.linspace(initial,-initial,19)
    if args.relaxed_data:
        archived=NumpyTreeArchive.load(args.relaxed_data).unpack()
        np.testing.assert_allclose(archived['torsions_radians'],targets)
        relaxed=np.asarray(archived['coordinates_bohr']);flags=archived['converged']
        metrics=archived['chart_metrics']
    else:
        flags,relaxed,metadata=base.relaxed_scan([[targets[0]-initial,targets[-1]-initial,len(targets)]],[tor],
            evaluator=evaluator,method='quasi-newton',tol=3e-5,max_iterations=700,max_displacement=.1,
            line_search=True,reembed=False,logger=False,retry_options=[dict(tol=5e-5,max_iterations=1000)])
        relaxed=np.asarray(relaxed).reshape(len(targets),len(base.atoms),3);relaxed[0]=np.asarray(base.coords);metrics=[]
        for geometry in relaxed:
            chart=base.modify(coords=geometry,internals={'zmatrix':zmat,'constraints':[tor]})
            g=chart.get_gmatrix()
            metrics.append(dict(condition_number=np.linalg.cond(g),log_determinant=np.linalg.slogdet(g)[1]))
    assert np.all(flags)
    index=co.zmatrix_indices(zmat,tor)
    rigid=np.asarray(base.get_scan_coordinates([[targets[0]-initial,targets[-1]-initial,len(targets)]],
        internals='convert',which=[index],strip_embedding=True)).reshape(relaxed.shape)
    length=float(np.linalg.norm(np.asarray(base.coords)[0]-np.asarray(base.coords)[1]))
    angle_specs=[(1,0,6),(3,4,15)]
    angle_values=np.asarray(nput.internal_coordinate_tensors(np.asarray(base.coords),angle_specs,order=0)[0]).ravel()
    corrected=[]
    # Continue the rigid internal distortion in small increments. Rebinding the
    # native chart avoids projecting a severely folded, off-constraint geometry
    # through one large normal correction. No energy/force enters these steps.
    for target in targets:
        current=base
        steps=max(1,int(np.ceil(abs(target-initial)/np.radians(3.))))
        for next_target in np.linspace(initial,target,steps+1)[1:]:
            current_torsion=float(nput.internal_coordinate_tensors(np.asarray(current.coords),[tor],order=0)[0].ravel()[0])
            proposal=current.get_displaced_coordinates([float(next_target-current_torsion)],
                which=[index],use_internals='convert',strip_embedding=True)
            chart=current.modify(coords=proposal,internals={'zmatrix':zmat,
                'constraints':[(0,1),tor,*angle_specs],
                'constraint_options':{'target_values':[length,float(next_target),*angle_values],
                    'max_iterations':100}})
            geometry=chart.get_displaced_coordinates(np.zeros(len(chart.get_internals())),use_internals='convert')
            current=base.modify(coords=geometry)
        corrected.append(np.asarray(current.coords))
    corrected=np.asarray(corrected)
    names=['relaxed','rigid','constrained_rigid'];geometries=np.stack([relaxed,rigid,corrected])
    for scan in geometries:np.testing.assert_allclose(scan[0],np.asarray(base.coords),atol=1e-8)
    angle_actual=np.asarray(nput.internal_coordinate_tensors(corrected,angle_specs,order=0)[0])
    np.testing.assert_allclose(angle_actual,np.broadcast_to(angle_values,angle_actual.shape),atol=1e-8)
    energies=np.asarray(base.calculate_energy(geometries,evaluator=cart)).reshape(3,len(targets))
    zero=float(base.calculate_energy(evaluator=cart))
    np.testing.assert_allclose(energies[:,0],zero,atol=1e-10)
    actual=np.asarray(nput.internal_coordinate_tensors(geometries,[tor],order=0)[0])[...,0]
    errors=np.angle(np.exp(1j*(actual-targets)))
    assert np.max(abs(errors))<1e-6
    closure=np.linalg.norm(geometries[:,:,0]-geometries[:,:,1],axis=-1)
    np.testing.assert_allclose(closure[2],length,atol=1e-8)
    output=Path(args.output);output.mkdir(parents=True,exist_ok=True)
    NumpyTreeArchive.from_tree(dict(atoms=source['atoms'],bonds=source['bonds'],zmatrix=zmat,scan_torsion=tor,
        reference_geometry_bohr=np.asarray(base.coords),reference_energy_hartree=zero,closure_atoms=[0,1],
        reference_closure_bohr=length,angle_constraint_atoms=angle_specs,angle_constraint_radians=angle_values,torsions_radians=targets,scan_names=names,coordinates_bohr=geometries,
        energies_hartree=energies,actual_torsions=actual,closure_distances_bohr=closure,
        relaxed_converged=np.asarray(flags),relaxed_chart_metrics=metrics)).save(str(output/'comparison.npz'))
    record=dict(potential='MACE-oMOL-0 extra-large 1024',checkpoint_sha256=hashlib.sha256(Path(args.checkpoint).read_bytes()).hexdigest(),
        target_torsion_atoms_zero_based=tor,closure_atoms_zero_based=[0,1],CCH_angle_atoms_zero_based=angle_specs,reference_CCH_angle_radians=angle_values.tolist(),maximum_CCH_constraint_error_radians=float(np.max(abs(angle_actual-angle_values))),scan_torsion_domain_degrees=np.degrees(targets[[0,-1]]).tolist(),initial_geometry_shared=True,maximum_torsion_error_radians=float(np.max(abs(errors))),
        maximum_closure_error_bohr=float(np.max(abs(closure[2]-length))),energy_zero='same starting optimized chair for all three scans',
        constrained_rigid_method='3-degree rigid Z-matrix increments with native finite constraint correction; no energy relaxation',
        reused_relaxed_geometries=bool(args.relaxed_data),recomputed_all_energies=True,cpu_cores=args.cores,seconds=time.perf_counter()-start)
    (output/'provenance.json').write_text(json.dumps(record,indent=2)+'\n');print(json.dumps(record,indent=2),flush=True)
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ['geometry','checkpoint','output']:p.add_argument('--'+k,required=True)
    p.add_argument('--runtime');p.add_argument('--relaxed-data');p.add_argument('--cores',type=int,default=1)
    main(p.parse_args())
