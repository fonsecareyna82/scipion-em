""" The rigid-body move of atomic model files used by 'fit atomic model by hand' (no Scipion project needed). """
import os
import tempfile
import unittest

import numpy as np

from pwem.convert.rigid_fit import (MovePart, parse_chain_moves, parse_move_steps, parse_rotation,
                                    parse_translation, transform_atom_struct_file, transform_pdb_lines)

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

    def test_chain_moves(self):
        moves = parse_chain_moves('{"B": [0, -1, 0, 1, 0, 0, 0, 0, 1, 0, 0, 5]}')
        self.assertEqual(list(moves), ["B"])
        self.assertEqual(parse_chain_moves(""), {})
        for bad in ("[1]", '{"A": [1, 2]}', "not json", '{"A": [2,0,0,0,1,0,0,0,1,0,0,0]}'):
            with self.assertRaises(ValueError):
                parse_chain_moves(bad)

        pdb = (PDB.replace("ALA A   1", "ALA B   1", 2)).splitlines(True)  # atom 1 (and its ANISOU) in chain B
        lines = transform_pdb_lines(pdb, np.eye(3), np.array([1.0, 0.0, 0.0]), moves)
        # Chain B by its own move, chain A by the one of the whole model
        self.assertEqual([float(lines[1][30:38]), float(lines[1][38:46]), float(lines[1][46:54])], [-20.0, 10.0, 35.0])
        self.assertEqual([int(lines[2][28 + 7 * k:35 + 7 * k]) for k in range(3)], [1000, 2000, 3000])
        self.assertEqual([float(lines[3][30:38]), float(lines[3][38:46]), float(lines[3][46:54])], [-0.5, 0.0, 2.25])

    def test_chain_moves_in_cif(self):
        cif = CIF.replace("_atom_site.label_asym_id\n", "_atom_site.label_asym_id\n_atom_site.auth_asym_id\n")
        cif = cif.replace("ATOM 1 N N ALA A 1", "ATOM 1 N N ALA A X 1").replace("ATOM 2 C CA ALA A 1", "ATOM 2 C CA ALA A Y 1")
        with tempfile.TemporaryDirectory() as folder:
            source, target = os.path.join(folder, "m.cif"), os.path.join(folder, "out.cif")
            with open(source, "w") as handle:
                handle.write(cif)
            # Chains go by their author id (X, Y), as the viewer names them
            transform_atom_struct_file(source, target, np.eye(3), [0.0, 0.0, 0.0],
                                       parse_chain_moves('{"Y": [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1]}'))
            from Bio.PDB.MMCIF2Dict import MMCIF2Dict
            data = MMCIF2Dict(target)
            self.assertEqual(data["_atom_site.Cartn_z"], ["30.000", "31.000"])


    def test_move_parts(self):
        rangeB = MovePart("B", 3, 5)
        self.assertTrue(rangeB.contains("B", 4, "CA"))
        self.assertFalse(rangeB.contains("B", 6, "CA"))
        self.assertFalse(rangeB.contains("A", 4, "CA"))
        after = MovePart("A", hinge=10, side="after")
        self.assertTrue(after.contains("A", 11, "N"))
        self.assertTrue(after.contains("A", 10, "C"))
        self.assertFalse(after.contains("A", 10, "CA"))
        self.assertFalse(after.contains("A", 9, "C"))
        before = MovePart("A", hinge=10, side="before")
        self.assertTrue(before.contains("A", 10, "N"))
        self.assertFalse(before.contains("A", 10, "CA"))
        self.assertTrue(MovePart().contains("Z", None, ""))
        for bad in (dict(first=1, last=2), dict(chain="A", first=1), dict(chain="A", hinge=3, side="up")):
            with self.assertRaises(ValueError):
                MovePart(**bad)

    def test_steps_move_ranges_and_hinges_in_order(self):
        def atom(serial, name, residue, x):
            return "ATOM  %5d  %-3s ALA A%4d    %8.3f%8.3f%8.3f  1.00 40.00           C\n" % (
                serial, name, residue, x, 0.0, 0.0)
        lines = [atom(1, "CA", 1, 0.0), atom(2, "CA", 2, 1.0), atom(3, "C", 2, 2.0), atom(4, "CA", 3, 3.0)]
        steps = parse_move_steps(
            '[{"chain": "A", "first": 3, "last": 3, "move": [1,0,0,0,1,0,0,0,1, 0,1,0]},'
            ' {"chain": "A", "hinge": 2, "side": "after", "move": [1,0,0,0,1,0,0,0,1, 0,0,1]}]')
        moved = transform_pdb_lines(lines, np.eye(3), np.zeros(3), None, steps)
        xyz = [[float(line[30:38]), float(line[38:46]), float(line[46:54])] for line in moved]
        # Residue 1 and the alpha carbon of the hinge stay; its C and residue 3 go with the hinge; residue 3
        # also took the first step
        self.assertEqual(xyz, [[0, 0, 0], [1, 0, 0], [2, 0, 1], [3, 1, 1]])
        self.assertEqual(parse_move_steps(""), [])
        for bad in ('{"a": 1}', '[{"move": [1, 2]}]', '[{"chain": "A", "first": 1, "move": [1,0,0,0,1,0,0,0,1,0,0,0]}]'):
            with self.assertRaises(ValueError):
                parse_move_steps(bad)


if __name__ == "__main__":
    unittest.main()
