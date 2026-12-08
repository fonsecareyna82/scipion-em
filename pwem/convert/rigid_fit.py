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
""" Moves an atomic model as a rigid body (x' = R x + t, in Å) and writes it to a new file, keeping everything
else the file holds. PDB files are rewritten line by line (only the coordinates and the anisotropic
displacements change); mmCIF files keep all their categories. """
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


def transform_pdb_lines(lines, rotation, translation):
    """ The lines of a PDB file with the atoms (ATOM, HETATM) and their ANISOU records moved. """
    result = []
    for line in lines:
        record = line[:6]
        ending = "\n" if line.endswith("\n") else ""
        body = line[:-1] if ending else line
        if record in ("ATOM  ", "HETATM") and len(body) >= 54:
            xyz = np.array([float(body[30:38]), float(body[38:46]), float(body[46:54])])
            moved = rotation @ xyz + translation
            body = body[:30] + "".join(_pdb_coordinate(value) for value in moved) + body[54:]
        elif record == "ANISOU" and len(body) >= 70:
            values = [int(body[28 + 7 * k:35 + 7 * k]) for k in range(6)]
            rotated = _rotate_aniso(values, rotation)
            body = body[:28] + "".join("%7d" % int(round(value)) for value in rotated) + body[70:]
        result.append(body + ending)
    return result


def _cif_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def transform_cif_dict(data, rotation, translation):
    """ Moves the atoms of an mmCIF dictionary (as MMCIF2Dict reads it) in place. """
    if not all(key in data for key in CIF_COORDS):
        raise ValueError("The mmCIF file has no atom coordinates")
    columns = [data[key] if isinstance(data[key], list) else [data[key]] for key in CIF_COORDS]
    xyz = np.array([[float(value) for value in column] for column in columns], dtype=np.float64)
    moved = rotation @ xyz + translation[:, None]
    for key, row in zip(CIF_COORDS, moved):
        data[key] = ["%.3f" % value for value in row]

    for letter in ("U", "B"):
        keys = ["_atom_site_anisotrop.%s[%d][%d]" % (letter, i + 1, j + 1) for i, j in ANISO_PAIRS]
        if not all(key in data for key in keys):
            continue
        columns = [data[key] if isinstance(data[key], list) else [data[key]] for key in keys]
        newColumns = [list(column) for column in columns]
        for index in range(len(columns[0])):
            values = [_cif_float(column[index]) for column in columns]
            if any(value is None for value in values):
                continue
            for column, value in zip(newColumns, _rotate_aniso(values, rotation)):
                column[index] = "%.4f" % value
        for key, column in zip(keys, newColumns):
            data[key] = column
    return data


def is_pdb_file(fileName):
    return fileName.lower().endswith(PDB_EXTENSIONS)


def transform_atom_struct_file(inFileName, outFileName, rotation, translation):
    """ Writes outFileName: the model of inFileName moved by x' = R x + t (Å). Both files have the same format. """
    rotation = np.asarray(rotation, dtype=np.float64)
    translation = np.asarray(translation, dtype=np.float64)
    if is_pdb_file(inFileName):
        with open(inFileName) as handle:
            lines = handle.readlines()
        moved = transform_pdb_lines(lines, rotation, translation)
        with open(outFileName, "w") as handle:
            handle.writelines(moved)
        return
    from Bio.PDB.MMCIF2Dict import MMCIF2Dict
    from Bio.PDB.mmcifio import MMCIFIO
    data = transform_cif_dict(MMCIF2Dict(inFileName), rotation, translation)
    io = MMCIFIO()
    io.set_dict(data)
    io.save(outFileName)
