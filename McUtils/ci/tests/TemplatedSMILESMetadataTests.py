"""Deduplication keeps molecular attachment metadata intact."""
import unittest
from McUtils.ExternalPrograms import templated_smiles_iterator,remove_smiles_binding_sites,RDMolecule


class TemplatedSMILESMetadataTests(unittest.TestCase):
    def test_metadata_uses_same_canonical_deduplication_as_plain_smiles(self):
        scaffold='O=C1[CH:1]=[CH:2]C(=O)O1'
        fragments=['[CH3:1]','[F:1]','[C:1]#N']
        for return_fragments,return_bonds in [(True,False),(False,True),(True,True)]:
            records=list(templated_smiles_iterator(scaffold,fragments,[0,1],quiet=True,
                return_fragment_indices=return_fragments,return_new_bonds=return_bonds))
            plain=list(templated_smiles_iterator(scaffold,fragments,[0,1],quiet=True))
            self.assertEqual(len(records),6)
            self.assertEqual([r[0] for r in records],plain)
            self.assertTrue(all(len(record)==1+return_fragments+return_bonds for record in records))
            chem=RDMolecule.allchem_api()
            canonical=[chem.CanonSmiles(remove_smiles_binding_sites(r[0])) for r in records]
            self.assertEqual(len(set(canonical)),6)


if __name__=='__main__':unittest.main()
