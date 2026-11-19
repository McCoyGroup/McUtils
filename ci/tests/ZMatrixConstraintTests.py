"""Canonical missing graph coordinates and self-describing constraint packets."""
import itertools
import unittest
import numpy as np
from McUtils import Coordinerds as co, Numputils as nput
from McUtils.ExternalPrograms import ConformerEncoder
from McUtils.Graphs import EdgeGraph


class ZMatrixConstraintTests(unittest.TestCase):
    def setUp(self):
        self.bonds = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (5, 0), (2, 6)]
        self.zmat = co.canonical_fragment_zmatrix(
            EdgeGraph(['C'] * 7, self.bonds).get_canonical_fragments()
        )
        rng = np.random.default_rng(8273)
        self.xyz = rng.normal(size=(7, 3))
        self.flat = co.extract_zmatrix_values(
            co.cartesian_to_zmatrix(self.xyz, self.zmat).coords, partial_embedding=True
        )

    def graph_coordinates(self):
        neighbors = [set() for _ in range(7)]
        for a, b in self.bonds:
            neighbors[a].add(b); neighbors[b].add(a)
        candidates = [tuple(e) for e in self.bonds]
        candidates += [(a, b, c) for b in range(7) for a, c in itertools.combinations(neighbors[b], 2)]
        candidates += [(a, b, c, d) for b, c in self.bonds
                       for a in neighbors[b] - {c} for d in neighbors[c] - {b} if len({a,b,c,d}) == 4]
        return {min(c, c[::-1]) for c in candidates}

    def test_complete_graph_paths_and_exclusions(self):
        stored = {min(c, c[::-1]) for c in co.extract_zmatrix_internals(self.zmat)}
        actual = co.extract_zmatrix_constraints(self.zmat, self.bonds, include_angles=True, include_dihedrals=True)
        self.assertEqual({min(c, c[::-1]) for c in actual}, self.graph_coordinates() - stored)
        self.assertTrue(all(len(set(c)) == len(c) for c in actual))
        default = co.extract_zmatrix_constraints(self.zmat, self.bonds)
        self.assertEqual(len(default), 1)
        generated, constraints = co.canonical_fragment_zmatrix(
            EdgeGraph(['C'] * 7, self.bonds).get_canonical_fragments(),
            bonds=self.bonds, return_constraints=True
        )
        self.assertEqual(generated, self.zmat)
        self.assertEqual(constraints, default)

    def test_order_is_relative_to_rows_not_atom_labels(self):
        base = co.extract_zmatrix_constraints(self.zmat, self.bonds, include_angles=True, include_dihedrals=True)
        rng = np.random.default_rng(133)
        for _ in range(30):
            perm = rng.permutation(7) * 13 + 91
            z = co.reindex_zmatrix(self.zmat, perm)
            bonds = [(perm[b], perm[a]) for a, b in self.bonds]
            rng.shuffle(bonds)
            result = co.extract_zmatrix_constraints(z, bonds, include_angles=True, include_dihedrals=True)
            self.assertEqual(result, [tuple(int(perm[i]) for i in c) for c in base])

    def test_all_selection_packing_and_width_combinations(self):
        for width, options, pack_z, pack_c in itertools.product(
                (16, 32, 64), itertools.product((False, True), repeat=3), (False, True), (False, True)):
            with self.subTest(width=width, options=options, pack_z=pack_z, pack_c=pack_c):
                encoder = ConformerEncoder(width)
                opts = dict(zip(('include_bonds','include_angles','include_dihedrals'), options))
                specs = co.extract_zmatrix_constraints(self.zmat, self.bonds, **opts)
                values = nput.internal_coordinate_tensors(self.xyz, specs, order=0)[0] if specs else []
                supplied = dict(zip(specs, values))
                packet = encoder.encode(self.flat, pack_angles=pack_z, zmatrix=self.zmat,
                    bonds=self.bonds, constraints=supplied, pack_constraints=pack_c, **opts)
                flat, restored, settings = encoder.decode(packet, zmatrix=self.zmat,
                    bonds=self.bonds, return_settings=True)
                np.testing.assert_array_equal(flat, encoder.decode(encoder.encode(self.flat, pack_angles=pack_z), pack_angles=pack_z))
                source_b,source_a,source_d=encoder.stream_packer.split_interleaved_streams(self.flat)
                _,decoded_a,decoded_d=encoder.stream_packer.split_interleaved_streams(flat)
                # The first angle is a full-width header even in packed mode.
                self.assertLess(abs(decoded_a[0]-source_a[0]),np.pi/(2**width-1)+1e-12)
                self.assertEqual(list(restored), specs)
                for key, expected in {**opts, 'pack_angles':pack_z, 'pack_constraints':pack_c, 'byte_size':width}.items():
                    self.assertEqual(settings[key], expected)
                for c, v in zip(specs, values):
                    err = restored[c] - v
                    if len(c) == 4: err = (err + np.pi) % (2 * np.pi) - np.pi
                    # Dataset-specific fallback distance precision; angular bounds
                    # follow the actual full/half-word uniform quantization step.
                    tol = .005 if len(c) == 2 else (2*np.pi/(2**(width//2 if pack_c else width)-1)/2 + 1e-6)
                    self.assertLessEqual(abs(err), tol)
                nb = sum(len(c) == 2 for c in specs); na = len(specs) - nb
                zlen = len(encoder.encode(self.flat, pack_angles=pack_z))
                self.assertEqual(len(packet), 5+(width//8)*(zlen+nb+((na+1)//2 if pack_c else na)))

    def test_automatic_values_and_full_dihedral_reversal(self):
        encoder = ConformerEncoder(16)
        packet = encoder.encode(self.flat, zmatrix=self.zmat, bonds=self.bonds,
                                include_angles=True, include_dihedrals=True)
        _, values = encoder.decode(packet, zmatrix=self.zmat, bonds=self.bonds)
        source = nput.internal_coordinate_tensors(self.xyz, list(values), order=0)[0]
        supplied = {c[::-1]:v for c,v in zip(values, source)}
        self.assertEqual(packet, encoder.encode(self.flat, zmatrix=self.zmat, bonds=self.bonds,
            constraints=supplied, include_angles=True, include_dihedrals=True))
        coords = [c for c in values if len(c)==4]
        np.testing.assert_allclose(nput.internal_coordinate_tensors(self.xyz, coords, order=0)[0],
            nput.internal_coordinate_tensors(self.xyz, [c[::-1] for c in coords], order=0)[0], atol=1e-12)

    def test_packet_is_invariant_to_consistent_atom_relabeling(self):
        e=ConformerEncoder(16)
        original=e.encode(self.flat,zmatrix=self.zmat,bonds=self.bonds,include_angles=True,include_dihedrals=True)
        _,before=e.decode(original,zmatrix=self.zmat,bonds=self.bonds)
        perm=np.array([19,41,7,93,11,22,67])
        z=co.reindex_zmatrix(self.zmat,perm);b=[(int(perm[a]),int(perm[b])) for a,b in self.bonds]
        packet=e.encode(self.flat,zmatrix=z,bonds=b,include_angles=True,include_dihedrals=True)
        self.assertEqual(packet,original)
        _,after=e.decode(packet,zmatrix=z,bonds=b)
        self.assertEqual(after,{tuple(int(perm[i]) for i in c):v for c,v in before.items()})

    def test_reference_only_three_column_ordering(self):
        e=ConformerEncoder(16)
        reduced=[row[1:] for row in self.zmat[1:]]
        a=e.encode(self.flat,zmatrix=self.zmat,bonds=self.bonds,pack_angles=True)
        b=e.encode(self.flat,zmatrix=reduced,bonds=self.bonds,pack_angles=True)
        self.assertEqual(a,b)
        x,c=e.decode(b,zmatrix=reduced,bonds=self.bonds)
        y,d=e.decode(a,zmatrix=self.zmat,bonds=self.bonds)
        np.testing.assert_array_equal(x,y);self.assertEqual(c,d)

    def test_odd_and_cross_type_angular_pairs(self):
        encoder = ConformerEncoder(16)
        # All selection combinations above include A/A, A/D and D/D pairs.
        # Three-membered rings have no proper four-distinct-atom graph torsions.
        zmat = co.chain_zmatrix(3)
        bonds = [(0,1),(1,2),(2,0)]
        specs = co.extract_zmatrix_constraints(zmat,bonds,include_angles=True,include_dihedrals=True)
        self.assertFalse(any(len(c)==4 for c in specs))
        for a,d in ((True,False),(False,True),(True,True)):
            p=encoder.encode(self.flat,zmatrix=self.zmat,bonds=self.bonds,
                include_angles=a,include_dihedrals=d)
            self.assertIsInstance(encoder.decode(p,zmatrix=self.zmat,bonds=self.bonds)[1],dict)

    def test_reject_malformed_packets_and_bad_values(self):
        e=ConformerEncoder(16);p=e.encode(self.flat,zmatrix=self.zmat,bonds=self.bonds,include_model=False)
        for bad in (p[:-1],p+b'\0',b'XX'+p[2:],p[:2]+b'\x02'+p[3:],p[:3]+bytes([p[3]|128])+p[4:]):
            with self.assertRaises(ValueError):e.decode(bad,zmatrix=self.zmat,bonds=self.bonds)
        with self.assertRaises(ValueError):ConformerEncoder(32).decode(p,zmatrix=self.zmat,bonds=self.bonds)
        with self.assertRaises(ValueError):e.encode(self.flat,zmatrix=self.zmat,bonds=self.bonds,constraints={})
        specs=co.extract_zmatrix_constraints(self.zmat,self.bonds)
        with self.assertRaises(ValueError):e.encode(self.flat,zmatrix=self.zmat,bonds=self.bonds,constraints={specs[0]:np.nan})
        with self.assertRaises(ValueError):co.extract_zmatrix_constraints(self.zmat,self.bonds+[(0,99)])

    def test_nonuniform_value_encoders(self):
        from scipy import stats
        e=ConformerEncoder.from_distributions(16,
            angle_distribution=stats.norm(loc=np.pi/2,scale=.7),
            dihedral_distribution=stats.uniform(loc=0,scale=2*np.pi))
        specs=co.extract_zmatrix_constraints(self.zmat,self.bonds,include_angles=True,include_dihedrals=True)
        truth=nput.internal_coordinate_tensors(self.xyz,specs,order=0)[0]
        for packed in (False,True):
            p=e.encode(self.flat,zmatrix=self.zmat,bonds=self.bonds,
                include_angles=True,include_dihedrals=True,pack_constraints=packed)
            flat,values=e.decode(p,zmatrix=self.zmat,bonds=self.bonds)
            np.testing.assert_array_equal(flat,e.decode(e.encode(self.flat)))
            for c,v in zip(specs,truth):
                delta=values[c]-v
                if len(c)==4:delta=(delta+np.pi)%(2*np.pi)-np.pi
                self.assertLess(abs(delta),.04 if packed else .005)

    def test_small_and_disconnected_graphs(self):
        for n,bonds in [(1,[]),(2,[(0,1)]),(4,[(0,1),(2,3)])]:
            z=co.chain_zmatrix(n)
            flat=np.array([]) if n==1 else np.array([1.1]) if n==2 else np.array([1.1,1.2,1.3,1.1,1.4,.7])
            for packed in (False,True):
                e=ConformerEncoder(16);p=e.encode(flat,pack_angles=packed,zmatrix=z,bonds=bonds)
                out,c=e.decode(p,zmatrix=z,bonds=bonds)
                self.assertEqual(c,{})
                np.testing.assert_array_equal(out,e.decode(e.encode(flat,pack_angles=packed),pack_angles=packed))

    def test_quantization_boundaries_do_not_collide_with_escape(self):
        for width in (16,32,64):
            e=ConformerEncoder(width)
            values=np.array([0.,.5,1.314,2.5-1e-12,2.5,3.])
            decoded=e.bond_encoder.decode(e.bond_encoder.encode(values))
            np.testing.assert_allclose(decoded,values,atol=3.06e-5,rtol=0)
            for packing in (-1,0):
                a=np.array([0.,e.angle_range[1],np.pi])
                codes=e.angle_encoder.encode(a,packing_offset=packing)
                np.testing.assert_allclose(e.angle_encoder.decode(codes,packing_offset=packing),np.clip(a,*e.angle_range),atol=1e-12)
            a=np.array([1.7,.8,2.3])
            codes=e.angle_encoder.encode(a,packing_offset=1)
            result=e.angle_encoder.decode(codes,packing_offset=1)
            self.assertLess(abs(result[0]-a[0]),np.pi/(2**width-1)+1e-12)

    def test_independent_settings_and_model_headers(self):
        for width,s,m,pz,pc,model_id in itertools.product(
                (16,32,64),(False,True),(False,True),(False,True),(False,True),range(8)):
            with self.subTest(width=width,settings=s,model=m,model_id=model_id):
                e=ConformerEncoder(width)
                shared=dict(include_bonds=True,include_angles=True,include_dihedrals=True,
                            pack_angles=pz,pack_constraints=pc)
                old=e.encode(self.flat,zmatrix=self.zmat,bonds=self.bonds,include_model=False,**shared)
                packet=e.encode(self.flat,zmatrix=self.zmat,bonds=self.bonds,
                    include_settings=s,include_model=m,model_id=model_id,**shared)
                out,values,settings=e.decode(packet,zmatrix=self.zmat,bonds=self.bonds,
                    include_settings=s,include_model=m,model_id=model_id,
                    settings=shared if not s else None,return_settings=True)
                ref,c=e.decode(old,zmatrix=self.zmat,bonds=self.bonds)
                np.testing.assert_array_equal(out,ref);self.assertEqual(values,c)
                self.assertEqual(settings['model_id'],model_id)
                self.assertEqual(settings['include_model'],m)
                self.assertEqual(settings['include_settings'],s)
                self.assertEqual(len(packet),len(old)-4+4*s+m)
                self.assertEqual(packet[int(m)+4*int(s):],old[4:])
                if m:
                    self.assertEqual(packet[0],0x80|model_id|(8 if s else 0))
                    # The model byte states whether inline settings are present.
                    auto=e.decode(packet,zmatrix=self.zmat,bonds=self.bonds,
                        settings=shared if not s else None,model_id=model_id)
                    np.testing.assert_array_equal(auto[0],ref);self.assertEqual(auto[1],c)

    def test_model_registry_dispatches_real_value_encoders(self):
        from scipy import stats
        models={i:ConformerEncoder.from_distributions(16 if i%2==0 else 32,
                    angle_distribution=stats.norm(loc=1.0+.15*i,scale=.65)) for i in range(8)}
        root=ConformerEncoder(16)
        shared=dict(include_bonds=True,include_angles=True,include_dihedrals=True,
                    pack_angles=True,pack_constraints=True)
        bodies=set()
        for i in range(8):
            for inline in (False,True):
                packet=root.encode(self.flat,zmatrix=self.zmat,bonds=self.bonds,
                    model_id=i,models=models,include_settings=inline,**shared)
                manual=models[i].encode(self.flat,zmatrix=self.zmat,bonds=self.bonds,
                    model_id=i,include_settings=inline,**shared)
                self.assertEqual(packet,manual)
                flat,c,s=root.decode(packet,zmatrix=self.zmat,bonds=self.bonds,
                    settings=shared if not inline else None,models=models,return_settings=True)
                ref,expected=models[i].decode(packet,zmatrix=self.zmat,bonds=self.bonds,
                    settings=shared if not inline else None,model_id=i)
                np.testing.assert_array_equal(flat,ref);self.assertEqual(c,expected)
                self.assertEqual(s['model_id'],i)
                self.assertEqual(s['byte_size'],models[i].byte_size)
                bodies.add(packet[1+4*inline:])
        self.assertGreater(len(bodies),2)

    def test_missing_shared_settings_and_model_mismatches_fail(self):
        e=ConformerEncoder(16)
        shared=dict(include_bonds=True,include_angles=False,include_dihedrals=False,
                    pack_angles=True,pack_constraints=True)
        p=e.encode(self.flat,zmatrix=self.zmat,bonds=self.bonds,model_id=7,
                    include_settings=False,**shared)
        for opts in ({},{'model_id':7},{'settings':shared},{'settings':shared,'model_id':6},
                     {'settings':shared,'models':{0:e}},
                     {'settings':shared,'model_id':7,'include_settings':True}):
            with self.assertRaises(ValueError):e.decode(p,zmatrix=self.zmat,bonds=self.bonds,**opts)
        with self.assertRaises(ValueError):e.decode(p,zmatrix=self.zmat,bonds=self.bonds,
            settings={**shared,'byte_size':32},model_id=7)
        with self.assertRaises(ValueError):e.decode(p,zmatrix=self.zmat,bonds=self.bonds,
            settings={**shared,'byte_size':16.0},model_id=7)
        with self.assertRaises(ValueError):e.decode(bytes([0x90])+p[1:],zmatrix=self.zmat,
            bonds=self.bonds,settings=shared,model_id=7)
        for invalid in (-1,8,True,1.5,'1'):
            with self.assertRaises(ValueError):e.encode(self.flat,zmatrix=self.zmat,bonds=self.bonds,model_id=invalid)
        with self.assertRaises(ValueError):e.encode(self.flat,zmatrix=self.zmat,bonds=self.bonds,models=[e]*9)
        with self.assertRaises(ValueError):e.encode(self.flat,zmatrix=self.zmat,bonds=self.bonds,models={0:object()})

    def test_fully_headerless_stream_with_shared_model(self):
        from scipy import stats
        models={3:ConformerEncoder.from_distributions(16,angle_distribution=stats.norm(1.5,.6))}
        shared=dict(include_bonds=True,include_angles=True,include_dihedrals=False,
                    pack_angles=True,pack_constraints=True)
        e=ConformerEncoder(16)
        packet=e.encode(self.flat,zmatrix=self.zmat,bonds=self.bonds,models=models,model_id=3,
                    include_model=False,include_settings=False,**shared)
        flat,c=e.decode(packet,zmatrix=self.zmat,bonds=self.bonds,models=models,model_id=3,
                    include_model=False,include_settings=False,settings=shared)
        expected=models[3].decode(models[3].encode(self.flat,pack_angles=True),pack_angles=True)
        np.testing.assert_array_equal(flat,expected)
        self.assertEqual(list(c),co.extract_zmatrix_constraints(self.zmat,self.bonds,
                    include_bonds=True,include_angles=True,include_dihedrals=False))


if __name__ == '__main__':unittest.main()
