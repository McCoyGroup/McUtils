"""Chemical selection rules for the supplier demo; native supplier/parser APIs."""
from pathlib import Path
import collections,json,multiprocessing,time
import numpy as np
from McUtils.ExternalPrograms import SMILESSupplier,consume_smiles_supplier,RDMolecule

_query=None
PATTERN='[C;X3;!a]=[C;X3;!a]-[C;X3](=[O;X1])'

def inspect_smiles(smiles):
    global _query
    mol=RDMolecule.parse_smiles(smiles,sanitize=True,quiet=True)
    if mol is None:return {'valid':False,'smiles':smiles}
    if _query is None:_query=RDMolecule.allchem_api().MolFromSmarts(PATTERN)
    elements={a.GetAtomicNum() for a in mol.GetAtoms()}
    charge=sum(a.GetFormalCharge() for a in mol.GetAtoms())
    heavy=mol.GetNumHeavyAtoms()
    connected='.' not in smiles
    domain=elements.issubset({1,6,7,8,16})
    motif=bool(mol.HasSubstructMatch(_query))
    return {'valid':True,'smiles':smiles,'heavy_atoms':heavy,'rings':mol.GetRingInfo().NumRings(),
        'charge':charge,'connected':connected,'domain':domain,'activated_alkene':motif,
        'candidate':bool(connected and charge==0 and domain and 6<=heavy<=30 and motif)}

def screen(path,workers=1):
    supplier=SMILESSupplier(str(path));start=time.perf_counter()
    if workers==1:
        rows=consume_smiles_supplier(supplier,inspect_smiles)
    else:
        with multiprocessing.get_context('spawn').Pool(workers) as pool:
            rows=consume_smiles_supplier(supplier,inspect_smiles,pool=pool)
    for index,row in enumerate(rows):row['source_row']=index
    return rows,time.perf_counter()-start

def select(rows,count=32):
    # Round-robin by molecular size and ring count; source rows remain stable.
    groups=collections.defaultdict(list)
    for row in rows:
        if row.get('candidate'):groups[(row['heavy_atoms']//5,min(row['rings'],3))].append(row)
    groups={key:iter(sorted(value,key=lambda r:(r['heavy_atoms'],r['smiles'],r['source_row']))) for key,value in sorted(groups.items())}
    chosen=[];seen=set()
    while groups and len(chosen)<count:
        for key in list(groups):
            for row in groups[key]:
                if row['smiles'] not in seen:
                    seen.add(row['smiles']);chosen.append(row);break
            else:del groups[key]
            if len(chosen)==count:break
    return chosen

if __name__=='__main__':
    import sys
    path=Path(sys.argv[1]);destination=Path(sys.argv[2]);destination.mkdir(parents=True,exist_ok=True)
    rows,seconds=screen(path)
    chosen=select(rows,64)
    (destination/'selected_candidates.json').write_text(json.dumps(chosen,indent=2)+'\n')
    print(json.dumps({'rows':len(rows),'valid':sum(r['valid'] for r in rows),
        'candidates':sum(r.get('candidate',False) for r in rows),'selected':len(chosen),'seconds':seconds}),flush=True)
