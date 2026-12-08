# **************************************************************************
# *
# * This program is free software; you can redistribute it and/or modify
# * it under the terms of the GNU General Public License as published by
# * the Free Software Foundation; either version 3 of the License, or
# * (at your option) any later version.
# *
# * This program is distributed in the hope that it will be useful,
# * but WITHOUT ANY WARRANTY; without even the implied warranty of
# * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# * GNU General Public License for more details.
# *
# **************************************************************************
""" Moves an atomic model as a rigid body (x' = R x + t, in Å), or each chain with its own move, and writes it to
a new file, keeping everything else the file holds. PDB files are rewritten line by line (only the coordinates
and the anisotropic displacements change); mmCIF files keep all their categories.

Chains are named as Biopython reads them: the author chain id (auth_asym_id in mmCIF, column 22 in PDB), "_"
for a blank one. """
import json

import numpy as np

PDB_EXTENSIONS = (".pdb", ".ent")
CIF_COORDS = ("_atom_site.Cartn_x", "_atom_site.Cartn_y", "_atom_site.Cartn_z")
# Order of the six values of an anisotropic displacement, in PDB ANISOU records and mmCIF
ANISO_PAIRS = ((0, 0), (1, 1), (2, 2), (0, 1), (0, 2), (1, 2))


def parse_values(text, count, name):
    """ The numbers of a comma or space separated text, which must be count of them. """
    try:
        values = [float(value) for value in str(text).replace(",", " ").split()]
    except ValueError:
        raise ValueError("The %s must be numbers: %s" % (name, text))
    if len(values) != count or not all(np.isfinite(values)):
        raise ValueError("The %s needs %d numbers: %s" % (name, count, text))
    return values


def parse_rotation(text, tolerance=1e-3):
    """ The 3x3 rotation of 9 values given row by row. It must be a proper rotation (no scaling, no mirror). """
    rotation = np.array(parse_values(text, 9, "rotation"), dtype=np.float64).reshape(3, 3)
    if (np.abs(rotation @ rotation.T - np.eye(3)).max() > tolerance
            or abs(np.linalg.det(rotation) - 1.0) > tolerance):
        raise ValueError("The rotation is not a proper rotation matrix: %s" % text)
    # Makes it exactly orthonormal, so rounding in the text does not scale the model
    u, _, vt = np.linalg.svd(rotation)
    return u @ vt


def parse_translation(text):
    return np.array(parse_values(text, 3, "translation"), dtype=np.float64)


def parse_chain_moves(text):
    """ The moves of single chains: a JSON object {chain: [9 rotation values row by row, 3 translation values]}.
    Returns {chain: (rotation, translation)}; empty for an empty text. """
    if not str(text or "").strip():
        return {}
    try:
        data = json.loads(text)
    except ValueError:
        raise ValueError("The moves of the chains are not valid JSON: %s" % text)
    if not isinstance(data, dict):
        raise ValueError("The moves of the chains must be an object by chain: %s" % text)
    moves = {}
    for chain, values in data.items():
        if not isinstance(values, (list, tuple)) or len(values) != 12:
            raise ValueError("The move of chain %s needs 12 numbers" % chain)
        rotation = parse_rotation(" ".join(str(value) for value in values[:9]))
        moves[str(chain)] = (rotation, parse_translation(" ".join(str(value) for value in values[9:])))
    return moves


# Atoms of the hinge residue that go with the part after it (the carbonyl) or before it (the amide): the part
# turns about the alpha carbon of the hinge, so the chain stays joined there
HINGE_AFTER_ATOMS = {"C", "O", "OXT"}
HINGE_BEFORE_ATOMS = {"N", "H", "H1", "H2", "H3"}


class MovePart:
    """ What a move step moves: the whole model, a chain, residues from-to of a chain, or the side of a chain
    after (or before) a hinge residue. Residues are the author numbers. """

    def __init__(self, chain=None, first=None, last=None, hinge=None, side=None):
        self.chain = None if chain in (None, "") else _chain_name(chain)
        self.first = None if first is None else int(first)
        self.last = None if last is None else int(last)
        self.hinge = None if hinge is None else int(hinge)
        self.side = side
        if self.hinge is not None and side not in ("after", "before"):
            raise ValueError("The side of a hinge must be 'after' or 'before': %s" % side)
        if (self.first is None) != (self.last is None):
            raise ValueError("A range of residues needs its first and last residues")
        if (self.first is not None or self.hinge is not None) and self.chain is None:
            raise ValueError("A range of residues or a hinge needs its chain")

    def contains(self, chain, residue, atomName):
        if self.chain is not None and _chain_name(chain) != self.chain:
            return False
        if self.first is not None:
            return residue is not None and self.first <= residue <= self.last
        if self.hinge is not None:
            if residue is None:
                return False
            if self.side == "after":
                return residue > self.hinge or (residue == self.hinge and atomName in HINGE_AFTER_ATOMS)
            return residue < self.hinge or (residue == self.hinge and atomName in HINGE_BEFORE_ATOMS)
        return True


def parse_move_steps(text):
    """ The moves made one after the other: a JSON list of {"chain", "first", "last", "hinge", "side" (all
    optional: see MovePart), "move": [9 rotation values row by row, 3 translation values in Å]}.
    Returns [(MovePart, rotation, translation)]; empty for an empty text. """
    if not str(text or "").strip():
        return []
    try:
        data = json.loads(text)
    except ValueError:
        raise ValueError("The move steps are not valid JSON: %s" % text)
    if not isinstance(data, list):
        raise ValueError("The move steps must be a list: %s" % text)
    steps = []
    for step in data:
        if not isinstance(step, dict):
            raise ValueError("A move step must be an object: %s" % step)
        values = step.get("move")
        if not isinstance(values, (list, tuple)) or len(values) != 12:
            raise ValueError("A move step needs a move of 12 numbers: %s" % step)
        try:
            part = MovePart(step.get("chain"), step.get("first"), step.get("last"), step.get("hinge"),
                            step.get("side"))
        except (TypeError, ValueError) as error:
            raise ValueError("A move step has a wrong part: %s (%s)" % (step, error))
        rotation = parse_rotation(" ".join(str(value) for value in values[:9]))
        steps.append((part, rotation, parse_translation(" ".join(str(value) for value in values[9:]))))
    return steps


def _chain_name(value):
    value = str(value or "").strip()
    return "_" if value in ("", "?", ".") else value


def _residue_number(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


class _Mover:
    """ The move of each atom: the one of its chain (or the move of the whole model), then the steps that
    move it, in order. """

    def __init__(self, rotation, translation, chainMoves=None, steps=None):
        self.default = (np.asarray(rotation, dtype=np.float64), np.asarray(translation, dtype=np.float64))
        self.chains = chainMoves or {}
        self.steps = steps or []
        self._cache = {}

    def of(self, chain, residue=None, atomName=""):
        atomName = str(atomName or "").strip()
        nameKey = atomName if atomName in HINGE_AFTER_ATOMS or atomName in HINGE_BEFORE_ATOMS else ""
        key = (_chain_name(chain), residue, nameKey)
        found = self._cache.get(key)
        if found is None:
            rotation, translation = self.chains.get(key[0], self.default)
            for part, stepRotation, stepTranslation in self.steps:
                if part.contains(chain, residue, atomName):
                    rotation = stepRotation @ rotation
                    translation = stepRotation @ translation + stepTranslation
            found = self._cache[key] = (rotation, translation)
        return found


def _rotate_aniso(values, rotation):
    """ The six values of a displacement tensor in the rotated frame (U' = R U Rt). """
    tensor = np.zeros((3, 3))
    for value, (i, j) in zip(values, ANISO_PAIRS):
        tensor[i, j] = tensor[j, i] = value
    rotated = rotation @ tensor @ rotation.T
    return [rotated[i, j] for i, j in ANISO_PAIRS]


def _pdb_coordinate(value):
    text = "%8.3f" % value
    if len(text) > 8:
        raise ValueError("A coordinate (%.3f Å) does not fit in a PDB file: save the model as mmCIF" % value)
    return text


def transform_pdb_lines(lines, rotation, translation, chainMoves=None, steps=None):
    """ The lines of a PDB file with the atoms (ATOM, HETATM) and their ANISOU records moved. """
    mover = _Mover(rotation, translation, chainMoves, steps)
    result = []
    for line in lines:
        record = line[:6]
        ending = "\n" if line.endswith("\n") else ""
        body = line[:-1] if ending else line
        chainRotation, chainTranslation = mover.of(body[21:22], _residue_number(body[22:26]), body[12:16])
        if record in ("ATOM  ", "HETATM") and len(body) >= 54:
            xyz = np.array([float(body[30:38]), float(body[38:46]), float(body[46:54])])
            moved = chainRotation @ xyz + chainTranslation
            body = body[:30] + "".join(_pdb_coordinate(value) for value in moved) + body[54:]
        elif record == "ANISOU" and len(body) >= 70:
            values = [int(body[28 + 7 * k:35 + 7 * k]) for k in range(6)]
            rotated = _rotate_aniso(values, chainRotation)
            body = body[:28] + "".join("%7d" % int(round(value)) for value in rotated) + body[70:]
        result.append(body + ending)
    return result


def _cif_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _cif_column(data, key):
    value = data.get(key)
    if value is None:
        return None
    return value if isinstance(value, list) else [value]


def transform_cif_dict(data, rotation, translation, chainMoves=None, steps=None):
    """ Moves the atoms of an mmCIF dictionary (as MMCIF2Dict reads it) in place. """
    if not all(key in data for key in CIF_COORDS):
        raise ValueError("The mmCIF file has no atom coordinates")
    mover = _Mover(rotation, translation, chainMoves, steps)
    columns = [_cif_column(data, key) for key in CIF_COORDS]
    xyz = np.array([[float(value) for value in column] for column in columns], dtype=np.float64)
    count = xyz.shape[1]
    chains = (_cif_column(data, "_atom_site.auth_asym_id") or _cif_column(data, "_atom_site.label_asym_id")
              or [""] * count)
    # Residues by their author numbers and atoms by their names, as Biopython reads them
    residues = (_cif_column(data, "_atom_site.auth_seq_id") or _cif_column(data, "_atom_site.label_seq_id")
                or [None] * count)
    names = (_cif_column(data, "_atom_site.label_atom_id") or _cif_column(data, "_atom_site.auth_atom_id")
             or [""] * count)
    atoms = [(chains[index], _residue_number(residues[index]), names[index]) for index in range(count)]
    moved = np.empty_like(xyz)
    for index in range(count):
        chainRotation, chainTranslation = mover.of(*atoms[index])
        moved[:, index] = chainRotation @ xyz[:, index] + chainTranslation
    for key, row in zip(CIF_COORDS, moved):
        data[key] = ["%.3f" % value for value in row]
    # The atom of each anisotropic record, through its id
    atomsById = dict(zip(_cif_column(data, "_atom_site.id") or [], atoms))

    for letter in ("U", "B"):
        keys = ["_atom_site_anisotrop.%s[%d][%d]" % (letter, i + 1, j + 1) for i, j in ANISO_PAIRS]
        if not all(key in data for key in keys):
            continue
        columns = [_cif_column(data, key) for key in keys]
        newColumns = [list(column) for column in columns]
        anisoIds = _cif_column(data, "_atom_site_anisotrop.id") or [None] * len(columns[0])
        for index in range(len(columns[0])):
            values = [_cif_float(column[index]) for column in columns]
            if any(value is None for value in values):
                continue
            chainRotation = mover.of(*atomsById.get(anisoIds[index], ("", None, "")))[0]
            for column, value in zip(newColumns, _rotate_aniso(values, chainRotation)):
                column[index] = "%.4f" % value
        for key, column in zip(keys, newColumns):
            data[key] = column
    return data


def is_pdb_file(fileName):
    return fileName.lower().endswith(PDB_EXTENSIONS)


def transform_atom_struct_file(inFileName, outFileName, rotation, translation, chainMoves=None, steps=None):
    """ Writes outFileName: the model of inFileName moved by x' = R x + t (Å); the chains in chainMoves
    ({chain: (R, t)}) by their own move; then the steps (from parse_move_steps), in order, move the atoms of
    their parts. Both files have the same format. """
    rotation = np.asarray(rotation, dtype=np.float64)
    translation = np.asarray(translation, dtype=np.float64)
    if is_pdb_file(inFileName):
        with open(inFileName) as handle:
            lines = handle.readlines()
        moved = transform_pdb_lines(lines, rotation, translation, chainMoves, steps)
        with open(outFileName, "w") as handle:
            handle.writelines(moved)
        return
    from Bio.PDB.MMCIF2Dict import MMCIF2Dict
    from Bio.PDB.mmcifio import MMCIFIO
    data = transform_cif_dict(MMCIF2Dict(inFileName), rotation, translation, chainMoves, steps)
    io = MMCIFIO()
    io.set_dict(data)
    io.save(outFileName)
