import hashlib
import unittest
import pathlib
import sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from merkle import build, proof, verify

class TestMerkle(unittest.TestCase):
    def test_all_leaves(self):
        owner = "0x" + "ab"*20
        for n in (1,2,3,10,25,50,100):
            digests = [hashlib.sha256(str(i).encode()).digest() for i in range(n)]
            levels = build(digests, owner)
            root = levels[-1][0]
            for i,d in enumerate(digests):
                p = proof(levels,i)
                self.assertTrue(verify(root,i,d,owner,0,p))
                self.assertFalse(verify(root,i,bytes(32),owner,0,p))
                self.assertFalse(verify(root,i,d,owner,1,p))
                self.assertFalse(verify(root,i,d,"0x"+"cd"*20,0,p))
            with self.assertRaises(ValueError):
                proof(levels,n)
    def test_empty(self):
        with self.assertRaises(ValueError):
            build([], "0x"+"ab"*20)

if __name__ == "__main__":
    unittest.main()
