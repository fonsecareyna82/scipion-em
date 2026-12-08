""" The rigid-body move of atomic model files used by 'fit atomic model by hand' (no Scipion project needed). """
import os
import tempfile
import unittest

import numpy as np

from pwem.convert.rigid_fit import (parse_rotation, parse_translation, transform_atom_struct_file,
                                    transform_pdb_lines)

PDB = """HEADER    TEST
ATOM      1  N   ALA A   1      10.000  20.000  30.000  1.00 40.00           N
ANISOU    1  N   ALA A   1     2000   1000   3000      0      0      0       N
HETATM    2  O   HOH A   2      -1.500   0.000   2.250  1.00 10.00           O
TER
END
"""

CIF = """data_test
#
loop_
_atom_site.group_PDB
_atom_site.id
_atom_site.type_symbol
_atom_site.label_atom_id
_atom_site.label_comp_id
_atom_site.label_asym_id
_atom_site.label_seq_id
_atom_site.Cartn_x
_atom_site.Cartn_y
_atom_site.Cartn_z
_atom_site.occupancy
_atom_site.B_iso_or_equiv
_atom_site.pdbx_PDB_model_num
ATOM 1 N N ALA A 1 10.000 20.000 30.000 1.00 40.00 1
ATOM 2 C CA ALA A 1 11.000 20.000 30.000 1.00 40.00 1
#
_struct.title 'kept as it is'
"""

# 90 degrees about z: (x, y, z) -> (-y, x, z)
ROT_Z90 = "0 -1 0 1 0 0 0 0 1"


class TestRigidFit(unittest.TestCase):

    def test_rotation_must_be_proper(self):
        np.testing.assert_allclose(parse_rotation(ROT_Z90), [[0, -1, 0], [1, 0, 0], [0, 0, 1]], atol=1e-12)
        for bad in ("2 0 0 0 1 0 0 0 1", "-1 0 0 0 1 0 0 0 1", "1 0 0", "a b c d e f g h i"):
            with self.assertRaises(ValueError):
                parse_rotation(bad)
        with self.assertRaises(ValueError):
            parse_translation("1 2")

    def test_pdb_lines(self):
        lines = transform_pdb_lines(PDB.splitlines(True), parse_rotation(ROT_Z90), np.array([1.0, 2.0, 3.0]))
        self.assertEqual(lines[0], "HEADER    TEST\n")
        atom = lines[1]
        self.assertEqual([float(atom[30:38]), float(atom[38:46]), float(atom[46:54])], [-19.0, 12.0, 33.0])
        self.assertEqual(atom[54:], PDB.splitlines(True)[1][54:])
        self.assertEqual(len(atom), len(PDB.splitlines(True)[1]))
        # U11 and U22 swap places under a 90 degrees turn about z
        aniso = [int(lines[2][28 + 7 * k:35 + 7 * k]) for k in range(6)]
        self.assertEqual(aniso, [1000, 2000, 3000, 0, 0, 0])
        hetatm = lines[3]
        self.assertEqual([float(hetatm[30:38]), float(hetatm[38:46]), float(hetatm[46:54])], [1.0, 0.5, 5.25])
        self.assertEqual(lines[4:], ["TER\n", "END\n"])

    def test_pdb_coordinate_too_big(self):
        with self.assertRaises(ValueError):
            transform_pdb_lines(PDB.splitlines(True), np.eye(3), np.array([10000.0, 0.0, 0.0]))

    def test_files(self):
        with tempfile.TemporaryDirectory() as folder:
            for name, text in (("model.pdb", PDB), ("model.cif", CIF)):
                source = os.path.join(folder, name)
                with open(source, "w") as handle:
                    handle.write(text)
                target = os.path.join(folder, "moved_" + name)
                transform_atom_struct_file(source, target, parse_rotation(ROT_Z90), [0.0, 0.0, 0.0])
                with open(target) as handle:
                    written = handle.read()
                self.assertIn("-20.000", written)
                with open(source) as handle:
                    self.assertEqual(handle.read(), text)
                if name.endswith(".cif"):
                    from Bio.PDB.MMCIF2Dict import MMCIF2Dict
                    data = MMCIF2Dict(target)
                    self.assertEqual(data["_atom_site.Cartn_x"], ["-20.000", "-20.000"])
                    self.assertEqual(data["_atom_site.Cartn_y"], ["10.000", "11.000"])
                    self.assertEqual(data["_struct.title"], ["kept as it is"])


if __name__ == "__main__":
    unittest.main()
