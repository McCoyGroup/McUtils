"""Serial/parallel parity for physical source row ranges and path inputs."""
from pathlib import Path
import multiprocessing
import tempfile
import unittest
from McUtils.ExternalPrograms import SMILESSupplier, consume_smiles_supplier
from McUtils.Devutils import StreamInterface

def identity(value):
    return value

class SupplierWorkflowTests(unittest.TestCase):
    def test_parallel_ranges_match_serial_with_spawned_workers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'source.smi'
            path.write_text('HEADER\nC\nCC\nCCC\nO\nCO\nN\nCN\nC=O\n')
            with multiprocessing.get_context('spawn').Pool(4) as pool:
                for start,stop in [(1,9),(3,6),(8,9),(9,9),(3,3),(0,99),(0,0),(0,None)]:
                    with self.subTest(start=start,stop=stop):
                        serial=consume_smiles_supplier(SMILESSupplier(path),identity,start_at=start,upto=stop)
                        parallel=consume_smiles_supplier(SMILESSupplier(path),identity,pool=pool,start_at=start,upto=stop)
                        self.assertEqual(parallel,serial)

    def test_created_pool_handles_fewer_entries_than_workers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'tiny.smi';path.write_text('C\nO\n')
            self.assertEqual(consume_smiles_supplier(SMILESSupplier(path),identity,pool=4),['C','O'])

    def test_empty_source_and_existing_pool_are_supported(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'empty.smi';path.write_text('')
            with multiprocessing.get_context('spawn').Pool(2) as pool:
                self.assertEqual(consume_smiles_supplier(SMILESSupplier(path),identity,pool=pool),[])
                self.assertEqual(pool.map(abs,[-1]),[1])

    def test_path_input_keeps_parentheses_literal(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'source(1).smi';path.write_text('C\n')
            stream=StreamInterface(path,mode='rb')
            self.assertEqual(stream.get_encoding(),'utf-8')
            self.assertTrue(stream.is_binary())
            with stream as opened:self.assertEqual(opened.read(),b'C\n')

if __name__=='__main__':unittest.main()
