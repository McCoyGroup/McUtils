"""Real molecular ensemble generation and native archive measurements."""
from pathlib import Path
import gc,json,time,tracemalloc
import numpy as np
from McUtils.Data import UnitsData
from McUtils.ExternalPrograms import RDMolecule
from McUtils.Scaffolding import NumpyTreeArchive
from McUtils.Parallelizers import MultiprocessingParallelizer,SerialNonParallelizer

def generate_one(row,num_conformers=24):
        try:
            conformers=RDMolecule.from_smiles(row['smiles'],sanitize=True,add_implicit_hydrogens=True,
                num_confs=num_conformers,take_min=False,optimize=True,
                confgen_opts={'randomSeed':19311+row['source_row'],'numThreads':1})
            if not isinstance(conformers,list):conformers=[conformers]
            coords=np.asarray([c.coords for c in conformers])
            energy=np.array([c.calculate_energy() for c in conformers])*UnitsData.convert('Kilocalories/Mole','Hartrees')
            assert coords.ndim==3 and np.all(np.isfinite(coords)) and np.all(np.isfinite(energy))
            record={'smi':row['smiles'],'coord':coords,'energy':energy,
                'atoms':np.array(conformers[0].atom_labels),'bonds':np.asarray(conformers[0].bonds),
                'source_row':row['source_row'],'coordinate_units':'Angstroms','energy_units':'Hartrees'}
            return 'row_'+str(row['source_row']),record,None
        except Exception as error:
            return None,None,{'source_row':row['source_row'],'error':str(error)}

def generate_batch(candidates,num_conformers=24,parallelizer=None):
    return parallelizer.map(generate_one,candidates,extra_kwargs={'num_conformers':num_conformers},vectorized=False)

def generate_records(candidates,num_conformers=24,workers=1):
    parallelizer=SerialNonParallelizer() if workers==1 else MultiprocessingParallelizer(processes=workers,initialization_timeout=60)
    with parallelizer:
        results=parallelizer.run(generate_batch,candidates,num_conformers=num_conformers)
    records={key:record for key,record,error in results if error is None}
    failures=[error for key,record,error in results if error is not None]
    return records,failures

def backed_by_memmap(array):
    while isinstance(array,np.ndarray):
        if isinstance(array,np.memmap):return True
        array=array.base
    return False

def measure_archive(path,backend,keys,queries=96):
    gc.collect();tracemalloc.start();started=time.perf_counter()
    archive=NumpyTreeArchive.load(str(path),backend=backend)
    open_seconds=time.perf_counter()-started
    order=np.random.default_rng(187).integers(0,len(keys),size=queries)
    latency=[];checksum=0.
    for index in order:
        start=time.perf_counter()
        field=archive[keys[index]+'/coord']
        checksum+=float(np.sum(field[0]))
        latency.append(time.perf_counter()-start)
    _,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
    mapped=backed_by_memmap(archive[keys[0]+'/coord'])
    archive.close()
    return dict(backend=backend,molecules=len(keys),file_bytes=path.stat().st_size,
        open_seconds=open_seconds,median_query_us=float(np.median(latency)*1.e6),
        p95_query_us=float(np.quantile(latency,.95)*1.e6),peak_traced_bytes=peak,
        memory_mapped_coordinates=mapped,checksum=checksum)

def benchmark(records,directory):
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    sizes=sorted(set([min(4,len(records)),min(16,len(records)),len(records)]));results=[]
    for size in sizes:
        tree={key:records[key] for key in list(records)[:size]}
        for backend in ['npz','nptar']:
            path=directory/('ensemble_'+str(size)+'.'+backend)
            start=time.perf_counter()
            NumpyTreeArchive.from_tree(tree,max_depth=None).save(str(path),backend=backend)
            write=time.perf_counter()-start
            row=measure_archive(path,backend,list(tree));row['write_seconds']=write
            row['conformers']=sum(len(v['coord']) for v in tree.values());results.append(row)
        assert abs(results[-1]['checksum']-results[-2]['checksum'])<1.e-8
    return results
