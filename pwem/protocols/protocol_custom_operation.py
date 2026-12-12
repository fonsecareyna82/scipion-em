# -*- coding: utf-8 -*-
# **************************************************************************
# *
# * Authors:     Yunior C. Fonseca Reyna
# *
# * Unidad de  Bioinformatica of Centro Nacional de Biotecnologia , CSIC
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
# * You should have received a copy of the GNU General Public License
# * along with this program; if not, write to the Free Software
# * Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA
# * 02111-1307  USA
# *
# *  All comments concerning this program package may be sent to the
# *  e-mail address 'scipion@cnb.csic.es'
# *
# **************************************************************************
"""A short Python script run on any outputs of the project (volumes, micrographs, CTFs, particles, classes…), for an
operation no other protocol does. The script is kept as a parameter of the protocol and written to its folder when it runs."""
import csv
import json
import os
import re
import shlex
import shutil
import subprocess
import sys

import pyworkflow.protocol.params as params
from pyworkflow import VERSION_3_0
from pyworkflow.protocol import Protocol
from pyworkflow.utils import Environ

import pwem.objects as emobj
from pwem.protocols import EMProtocol

SCRIPT_FILE = 'operation.py'
RUNNER_FILE = 'run_operation.py'
INPUTS_FILE = 'inputs.json'
SET_FILE = 'input_%d.csv'
TILTS_FILE = 'input_%d_tilts.csv'
OUTPUT_FOLDER = 'output'
OUTPUT_VOLUME = 'volume.mrc'
OUTPUT_MASK = 'mask.mrc'
TOMOGRAMS_FOLDER = 'tomograms'
TOMO_MASKS_FOLDER = 'tomomasks'
OUTPUT_TEXT = 'result.txt'
SUMMARY_CHARS = 3000
PLOT_EXTENSIONS = ('.png', '.jpg', '.jpeg')
KEEP_FILE = 'keep_%d.txt'
SUBSET_OUTPUT = 'outputSubset%d'
MAX_PLOTS = 12

# Runs the script with the variable inputs already read from inputs.json, and rows(N) to read a set's items
RUNNER = """import csv
import json
import runpy


class _Entry(dict):
    \"\"\"A dict whose keys are read either way: entry['file'] or entry.file.\"\"\"

    def __getattr__(self, name):
        if name == 'rows' and 'count' in self:
            # A set's items, as rows(N) gives them: inputs[N].rows()
            return lambda: _Rows(self['file'], self['count'])
        if name == 'tilts' and 'tiltsFile' in self:
            # The tilt images of a set of tilt series, as tilts(N) gives them
            return lambda: _Rows(self['tiltsFile'], self['tiltsCount'])
        try:
            return self[name]
        except KeyError:
            raise AttributeError(name)


with open('inputs.json') as handle:
    inputs = json.load(handle, object_hook=_Entry)


def _value(text):
    for kind in (int, float):
        try:
            return kind(text)
        except (TypeError, ValueError):
            pass
    return None if text == '' else text


class _Rows:
    \"\"\"The items of a set like a list (len, loops as often as wanted, [i]), read from its file each time.\"\"\"

    def __init__(self, path, count):
        self._path, self._count = path, count

    def __iter__(self):
        with open(self._path, newline='') as handle:
            for row in csv.DictReader(handle):
                yield _Entry((key, _value(value)) for key, value in row.items())

    def __len__(self):
        return self._count

    def __getitem__(self, index):
        return list(self)[index]


def rows(number=0):
    \"\"\"The items of inputs[number] (a set), one dict each by column name, numbers as numbers.\"\"\"
    return _Rows(inputs[number]['file'], inputs[number]['count'])


def tilts(number=0):
    \"\"\"The tilt images of inputs[number] (tilt series or their CTFs), one dict each: tsId, seriesId, id, enabled
    and their values by name.\"\"\"
    if 'tiltsFile' not in inputs[number]:
        raise ValueError('Input %d (%s) has no tilt images' % (number, inputs[number]['type']))
    return _Rows(inputs[number]['tiltsFile'], inputs[number]['tiltsCount'])


runpy.run_path('operation.py', init_globals={'inputs': inputs, 'rows': rows, 'tilts': tilts}, run_name='__main__')
"""

CONTRACT = """The script runs in a folder of its own, with the variable inputs (also in inputs.json there): a list,
in the order given, one entry per input with "protocolId", "output" and "type" (its class, e.g. Volume,
SetOfCTFs), and:
  for a set     rows(N) gives its items, one dict each by column name (numbers as numbers): read them so, never
                by position. "count", "samplingRate" (if it has one) and "file": a CSV, one row per item, with the column id
                and the item's values by their names (e.g. _defocusU, _ctfModel._defocusU, _index, _filename;
                files are whole paths); "columns" lists them. 3D coordinates keep _x, _y, _z (from the
                tomogram's centre) and add x_px, y_px, z_px: pixels from the tomogram's corner, as viewers and
                mrcfile count them. Subtomograms have their own values (_filename, their alignment…) and, when
                they have one, their coordinate's (as _coordinate._x and as _x, _y, _z, x_px…)
  tilt series   rows(N) gives one row per series (tsId, size…); tilts(N) one per tilt image, with tsId, seriesId
                (the id of its series), id, enabled and its values (e.g. _tiltAngle, _acqOrder,
                _acquisition._dosePerFrame); for CTFs of tilt series, one per tilt's CTF. "tiltsColumns" lists them
  otherwise     its values by their names, "file" and "index" (if it has a file) and "samplingRate" (if any)
It writes its results in output/:
  volume.mrc    becomes the protocol's output volume (with the pixel size given, else the sampling rate of the
                first input that has one; with no inputs, inputs is an empty list)
  mask.mrc      becomes its output mask (outputMask, that protocols taking a mask accept; values from 0 to 1,
                a soft edge allowed): a 2D mask when it is an image (one slice, e.g. a circle), else a 3D one
Write maps with mrcfile: with mrcfile.new('output/x.mrc', overwrite=True) as handle:
handle.set_data(array.astype(numpy.float32)). The protocol gives its outputs their pixel size: the script need
not set it (if it does: handle.voxel_size = size).
  other *.mrc   become its output set of volumes, in the order of their names (several maps)
  tomograms/<tsId>.mrc   tomograms made from the input tomogram with that tsId (filtered, denoised…): they become
                outputTomograms, a set of tomograms keeping each one's tsId, acquisition and, at the same size and
                pixel size, its origin
  tomomasks/<tsId>.mrc   segmentations of the input tomogram with that tsId (0 to 1): they become outputTomoMasks
  result.txt    is shown in the protocol's summary
  *.png, *.jpg  plots, shown in the summary in the order of their names
  keep_N.txt    the ids (one per line) of the items of input N (counted from 1, a set) to keep: they become the
                output outputSubsetN, a set of the same kind with those items as they are
Besides Python's own modules it can use the libraries installed with Scipion (numpy, scipy, mrcfile,
matplotlib drawing to files only, and where installed scikit-image, scikit-learn, tifffile, emtable for STAR
files of other programs; never for the inputs, which are CSV files read with rows(N)). Where the server can, the script has no network and can write only in
its own folder."""


class _Tilts:
    """The CSV of the tilt images of a set of tilt series, written only when there is one: tsId, seriesId (the id
    of its series), id, enabled and the tilt's values."""

    def __init__(self, path):
        self.path, self.count, self.columns = path, 0, None
        self._handle = self._writer = None

    def write(self, series, tilt, values):
        if self._writer is None:
            self._handle = open(self.path, 'w', newline='')
            self._writer = csv.writer(self._handle)
            self.columns = ['tsId', 'seriesId', 'id', 'enabled'] + [key for key in values if key != '_tsId']
            self._writer.writerow(self.columns)
        row = {'tsId': series.getTsId(), 'seriesId': series.getObjId(), 'id': tilt.getObjId(),
               'enabled': int(tilt.isEnabled())}
        self._writer.writerow([row[key] if key in row else values.get(key) for key in self.columns])
        self.count += 1

    def close(self):
        if self._handle is not None:
            self._handle.close()


class ProtCustomOperation(EMProtocol):
    """Runs a short Python script on the inputs given (any outputs of the project), for an operation no other
    protocol does (e.g. a filter or a measurement of a map). The script is kept with the protocol, so the operation can be run again and checked."""
    _label = 'custom operation'
    _lastUpdateVersion = VERSION_3_0

    def _defineParams(self, form):
        form.addSection(label='Input')
        form.addParam('inputs', params.MultiPointerParam, pointerClass='EMObject', minNumObjects=0,
                      allowsNull=True, label='Inputs',
                      help='What the script reads, in this order (the variable inputs); none for something made '
                           'from nothing, e.g. a spherical mask')
        form.addParam('samplingRate', params.FloatParam, default=0.0, label='Pixel size (A/px)',
                      help='Of the maps the script writes. 0 takes the one of the first input that has one; '
                           'needed when there are no inputs.')
        form.addSection(label='Operation')
        form.addParam('operation', params.TextParam, default='', label='What it does',
                      help='The operation in plain words, shown in the summary')
        form.addParam('script', params.TextParam, default='', label='Python script', help=CONTRACT)

    # --------------------------- STEPS functions ----------------------------
    def _insertAllSteps(self):
        self._insertFunctionStep(self.runOperationStep)
        self._insertFunctionStep(self.createOutputStep)

    def runOperationStep(self):
        folder = os.path.abspath(self._getExtraPath())
        output = os.path.join(folder, OUTPUT_FOLDER)
        os.makedirs(output, exist_ok=True)
        with open(os.path.join(folder, SCRIPT_FILE), 'w') as handle:
            handle.write(self.script.get() or '')
        with open(os.path.join(folder, RUNNER_FILE), 'w') as handle:
            handle.write(RUNNER)
        with open(os.path.join(folder, INPUTS_FILE), 'w') as handle:
            json.dump(self._inputsDescription(folder), handle, indent=2, default=str)
        env = Environ(self._getEnviron() or os.environ)
        scratch = os.path.join(folder, '.tmp')
        os.makedirs(scratch, exist_ok=True)
        env.update({'MPLCONFIGDIR': os.path.join(folder, '.cache'), 'MPLBACKEND': 'Agg', 'HOME': folder,
                    'TMPDIR': scratch})
        program, arguments = self._command(folder, env)
        try:
            self.runJob(program, arguments, cwd=folder, env=env, numberOfMpi=1, numberOfThreads=1)
        finally:
            self._gatherResults(folder)

    @staticmethod
    def _gatherResults(folder):
        """Results the script wrote next to its own files instead of in output/ are moved there."""
        own = {SCRIPT_FILE, RUNNER_FILE, INPUTS_FILE, OUTPUT_FOLDER, '.cache', '.tmp'}
        output = os.path.join(folder, OUTPUT_FOLDER)
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            if name in own or (name.startswith('input_') and name.endswith('.csv')) or not os.path.isfile(path):
                continue
            if not os.path.exists(os.path.join(output, name)):
                shutil.move(path, os.path.join(output, name))

    def createOutputStep(self):
        rate = self._samplingRate()
        folder = self._getExtraPath(OUTPUT_FOLDER)
        volumePath = os.path.join(folder, OUTPUT_VOLUME)
        if os.path.exists(volumePath):
            self._register(outputVolume=self._volume(volumePath, rate))
        maskPath = os.path.join(folder, OUTPUT_MASK)
        if os.path.exists(maskPath):
            # A flat one (one slice) is a 2D mask, as for 2D classes; else a 3D one
            mask = emobj.Mask() if self._isFlat(maskPath) else emobj.VolumeMask()
            mask.setFileName(maskPath)
            mask.setSamplingRate(rate)
            self._register(outputMask=mask)
        others = sorted(name for name in os.listdir(folder)
                        if name.endswith('.mrc') and name not in (OUTPUT_VOLUME, OUTPUT_MASK))
        if others:
            volumes = self._createSetOfVolumes()
            volumes.setSamplingRate(rate)
            for name in others:
                volumes.append(self._volume(os.path.join(folder, name), rate))
            self._register(outputVolumes=volumes)
        self._tomograms(folder, TOMOGRAMS_FOLDER)
        self._tomograms(folder, TOMO_MASKS_FOLDER)
        for number, pointer in enumerate(self._pointers(), 1):
            keepPath = os.path.join(folder, KEEP_FILE % number)
            if os.path.exists(keepPath):
                self._keep(number, pointer, keepPath)

    def _tomograms(self, folder, kind):
        """The maps in output/tomograms (or tomomasks), one per input tomogram by its tsId, as a set of tomograms
        (or of segmentations) that keep each source's tsId, acquisition and, at the same size and pixel size,
        its origin."""
        path = os.path.join(folder, kind)
        names = sorted(name for name in os.listdir(path) if name.endswith('.mrc')) if os.path.isdir(path) else []
        if not names:
            return
        from pyworkflow.plugin import Domain
        tomoObjects = Domain.importFromPlugin('tomo.objects', doRaise=True,
                                              errorMsg='Writing in output/%s needs the tomography plugin' % kind)
        sources, sourceSet = self._sourceTomograms(tomoObjects)
        if not sources:
            raise ValueError('output/%s has maps, but no input is a tomogram (or a set of them) to take them from'
                             % kind)
        unknown = [name for name in names if name[:-len('.mrc')] not in sources]
        if unknown:
            raise ValueError('output/%s/%s: the name must be the tsId of an input tomogram (%s)' % (
                kind, ', '.join(unknown), ', '.join(sorted(sources))))
        isMask = kind == TOMO_MASKS_FOLDER
        given = self.samplingRate.get() if self.hasAttribute('samplingRate') else None
        given = given if given and given > 0 else None
        output = (tomoObjects.SetOfTomoMasks if isMask else tomoObjects.SetOfTomograms).create(
            self._getPath(), prefix=kind)
        if sourceSet is not None:
            output.copyInfo(sourceSet)
        for name in names:
            source = sources[name[:-len('.mrc')]]
            item = tomoObjects.TomoMask() if isMask else tomoObjects.Tomogram()
            item.copyInfo(source)
            item.setFileName(os.path.join(path, name))
            rate = given or source.getSamplingRate()
            item.setSamplingRate(rate)
            # Another size or pixel size: the source's origin does not apply, the map's own centre does
            if rate != source.getSamplingRate() or item.getDim() != source.getDim():
                item.setOrigin()
            if isMask:
                item.setVolName(source.getFileName())
            output.append(item)
        output.setSamplingRate(given or output.getFirstItem().getSamplingRate())
        if isMask:
            self._register(outputTomoMasks=output)
        else:
            self._register(outputTomograms=output)

    def _sourceTomograms(self, tomoObjects):
        """{tsId: tomogram} of the inputs that are tomograms (not segmentations), and the first input set of
        them (for the output set's information)."""
        sources, sourceSet = {}, None
        for pointer in self._pointers():
            item = pointer.get()
            if isinstance(item, tomoObjects.SetOfTomograms) and not isinstance(item, tomoObjects.SetOfTomoMasks):
                sourceSet = sourceSet or item
                for tomogram in item.iterItems():
                    sources.setdefault(tomogram.getTsId(), tomogram.clone())
            elif isinstance(item, tomoObjects.Tomogram) and not isinstance(item, tomoObjects.TomoMask):
                sources.setdefault(item.getTsId(), item)
        sources.pop(None, None)
        return sources, sourceSet

    def _keep(self, number, pointer, keepPath):
        """The subset of input number with the items whose ids the script listed."""
        source = pointer.get()
        if not isinstance(source, emobj.EMSet):
            raise ValueError('%s lists items to keep, but input %d (%s) is not a set'
                             % (KEEP_FILE % number, number, source.getClassName()))
        ids = self._readIds(keepPath)
        if not ids:
            self.warning('%s keeps no item: no subset is made' % (KEEP_FILE % number))
            return
        if isinstance(source, emobj.SetOfClasses):
            # Each class kept with its own items
            subset = source.createCopy(self._getPath(), suffix='subset%d' % number, copyInfo=True)
            subset.appendFromClasses(source, filterClassFunc=lambda item: item.getObjId() in ids)
        else:
            subset = source.createCopy(self._getPath(), suffix='subset%d' % number, copyInfo=True,
                                       copyItems=True, itemSelectedCallback=lambda item: item.getObjId() in ids)
        missing = len(ids) - subset.getSize()
        if missing:
            self.warning('%d ids of %s are not items of input %d' % (missing, KEEP_FILE % number, number))
        self._defineOutputs(**{SUBSET_OUTPUT % number: subset})
        self._defineSourceRelation(pointer, subset)

    @staticmethod
    def _readIds(path):
        """The ids listed, whatever separates them (lines, commas, or a written "\\n")."""
        with open(path) as handle:
            return {int(word) for word in re.findall(r'\d+', handle.read())}

    @staticmethod
    def _isFlat(path):
        """Whether the map has a single slice (an image)."""
        try:
            import mrcfile
            with mrcfile.open(path, header_only=True, permissive=True) as handle:
                return int(handle.header.nz) <= 1
        except Exception:
            return False

    @staticmethod
    def _volume(path, rate):
        volume = emobj.Volume()
        volume.setFileName(path)
        volume.setSamplingRate(rate)
        return volume

    def _register(self, **outputs):
        self._defineOutputs(**outputs)
        for output in outputs.values():
            for pointer in self._pointers():
                self._defineSourceRelation(pointer, output)

    # --------------------------- UTILS functions ----------------------------
    def _pointers(self):
        return [pointer for pointer in self.inputs if pointer.hasValue() and pointer.get() is not None]

    def _samplingRate(self):
        given = self.samplingRate.get() if self.hasAttribute('samplingRate') else None
        if given and given > 0:
            return given
        for pointer in self._pointers():
            rate = getattr(pointer.get(), 'getSamplingRate', lambda: None)()
            if rate:
                return rate
        return 1.0

    @staticmethod
    def _values(item):
        """The item's values by their names, with its files as whole paths."""
        values = {}
        for key, value in item.getObjDict().items():
            if key.endswith('_filename') and value:
                value = os.path.abspath(str(value).split(':')[0])
            values[key] = value
        return values

    @staticmethod
    def _cornerPosition(row):
        """A 3D coordinate's position in pixels from its tomogram's corner (x_px, y_px, z_px); stored, it is
        from the centre. Nothing for anything else, or when its tomogram is not known."""
        if not hasattr(row, 'getVolumeOrigin'):
            return {}
        try:
            x, y, z = row.getPosition(lambda dims: (0, 0, 0))
        except Exception:
            return {'x_px': None, 'y_px': None, 'z_px': None}
        return {'x_px': x, 'y_px': y, 'z_px': z}

    def _producerOf(self, pointer):
        """(the protocol that made the input, its output's name): from the pointer when it names them; for one
        that points at the output itself, from the project's protocols."""
        producer = pointer.getObjValue()
        if isinstance(producer, Protocol) and pointer.getExtended():
            return producer.getObjId(), pointer.getExtended()
        item = pointer.get()
        # An output kept by its protocol knows it, and its own name there
        parentId = getattr(item, 'getObjParentId', lambda: None)()
        if parentId:
            name = str(getattr(item, 'getObjName', lambda: None)() or '')
            # Some storages name it after its protocol: "57.outputVolumes"
            prefix = '%s.' % parentId
            return parentId, name[len(prefix):] if name.startswith(prefix) else name
        try:
            for protocol in self.getProject().getRuns(refresh=False):
                for name, output in protocol.iterOutputAttributes():
                    if output.getObjId() == item.getObjId():
                        return protocol.getObjId(), name
        except Exception as error:
            self.warning('Could not find the protocol of input %s: %s' % (item.getObjId(), error))
        return (producer.getObjId() if producer is not None else None), pointer.getExtended() or ''

    def _describe(self, number, pointer, folder):
        item = pointer.get()
        protocolId, output = self._producerOf(pointer)
        entry = {'protocolId': protocolId, 'output': output, 'type': item.getClassName()}
        rate = getattr(item, 'getSamplingRate', lambda: None)()
        if rate:
            entry['samplingRate'] = rate
        if isinstance(item, emobj.EMSet):
            path = os.path.join(folder, SET_FILE % number)
            columns = None
            tilts = _Tilts(os.path.join(folder, TILTS_FILE % number))
            with open(path, 'w', newline='') as handle:
                writer = csv.writer(handle)
                for row, values in self._rowsOf(item):
                    if hasattr(row, 'getSize') and callable(row.getSize):
                        values['size'] = row.getSize()
                    if columns is None:
                        columns = ['id'] + list(values)
                        writer.writerow(columns)
                    writer.writerow([row.getObjId()] + [values.get(key) for key in columns[1:]])
                    # The tilt images of a tilt series (or the CTFs of its tilts), in a file of their own
                    if isinstance(row, emobj.EMSet) and hasattr(row, 'getTsId'):
                        for tilt in row.iterItems():
                            tilts.write(row, tilt, self._values(tilt))
            tilts.close()
            entry.update({'file': path, 'count': item.getSize(), 'columns': columns or ['id']})
            if tilts.count:
                entry.update({'tiltsFile': tilts.path, 'tiltsCount': tilts.count, 'tiltsColumns': tilts.columns})
            return entry
        entry.update(self._values(item))
        if hasattr(item, 'getLocation'):
            index, fileName = item.getLocation()
            if fileName:
                entry.update({'file': os.path.abspath(fileName.split(':')[0]), 'index': index})
        elif hasattr(item, 'getFileName') and item.getFileName():
            entry['file'] = os.path.abspath(item.getFileName())
        return entry

    def _rowsOf(self, item):
        """(row, its values) for each item of the set. Subtomograms give their own values and, when they have
        one, their coordinate's too (flat, as coordinates give them, and from the tomogram's corner); 3D
        coordinates get their tomogram back to tell their corner position."""
        if hasattr(item, 'iterSubtomos'):
            for subtomo in item.iterSubtomos():
                values = self._values(subtomo)
                coordinate = subtomo.getCoordinate3D() if subtomo.hasCoordinate3D() else None
                if coordinate is not None:
                    for key, value in self._values(coordinate).items():
                        values.setdefault(key, value)
                    values.update(self._cornerPosition(coordinate))
                yield subtomo, values
        elif hasattr(item, 'iterCoordinates'):
            for coordinate in item.iterCoordinates():
                if coordinate is None:
                    continue
                values = self._values(coordinate)
                values.update(self._cornerPosition(coordinate))
                yield coordinate, values
        else:
            for row in item.iterItems():
                yield row, self._values(row)

    def _inputsDescription(self, folder):
        return [self._describe(number, pointer, folder) for number, pointer in enumerate(self._pointers(), 1)]

    def _command(self, folder, env):
        """Python on the script; inside a sandbox (read-only system, no network, only its folder writable) when
        bubblewrap is there and the system lets it start (some only let programs with their own rule do it)."""
        python = [sys.executable, '-I', RUNNER_FILE]
        sandbox = shutil.which('bwrap')
        if not sandbox:
            self.warning('No sandbox on this machine (bubblewrap is not installed): the script runs without it.')
            return python[0], ' '.join(python[1:])
        options = ['--ro-bind', '/', '/', '--bind', folder, folder, '--dev', '/dev', '--proc', '/proc',
                   '--unshare-all', '--die-with-parent', '--chdir', folder]
        probe = subprocess.run([sandbox] + options + ['/bin/true'], env=env, capture_output=True, text=True)
        if probe.returncode != 0:
            self.warning('The sandbox cannot start on this machine (the system does not let bwrap use user '
                         'namespaces): the script runs without it. An administrator can allow it (on Ubuntu, an '
                         'AppArmor rule for bwrap).')
            return python[0], ' '.join(python[1:])
        return sandbox, ' '.join(shlex.quote(item) for item in options + python)

    # --------------------------- INFO functions -----------------------------
    def _validate(self):
        errors = []
        given = self.samplingRate.get() if self.hasAttribute('samplingRate') else None
        if not self._pointers() and not (given and given > 0):
            errors.append('Without inputs, give the pixel size of what the script makes.')
        code = self.script.get() or ''
        if not code.strip():
            errors.append('The script is empty.')
        else:
            try:
                compile(code, SCRIPT_FILE, 'exec')
            except SyntaxError as error:
                errors.append('The script has a syntax error in line %s: %s' % (error.lineno, error.msg))
        return errors

    def _summary(self):
        summary = []
        if self.operation.get():
            summary.append(self.operation.get())
        resultPath = self._getExtraPath(OUTPUT_FOLDER, OUTPUT_TEXT)
        if os.path.exists(resultPath):
            with open(resultPath) as handle:
                summary.append(handle.read(SUMMARY_CHARS))
        # A selection that kept nothing makes no subset: said here, not only in the log
        for number in range(1, len(self._pointers()) + 1):
            keepPath = self._getExtraPath(OUTPUT_FOLDER, KEEP_FILE % number)
            if os.path.exists(keepPath) and not self.hasAttribute(SUBSET_OUTPUT % number):
                kept = len(self._readIds(keepPath))
                summary.append('%s keeps %s: no subset of input %d was made' % (
                    KEEP_FILE % number, 'no item' if not kept else '%d ids that input %d does not have'
                    % (kept, number), number))
        # Each plot as a link to its file (the web shows it as an image)
        summary.extend('[[%s][%s]]' % (self._getExtraPath(OUTPUT_FOLDER, name), name) for name in self._plots())
        return summary

    def _plots(self):
        folder = self._getExtraPath(OUTPUT_FOLDER)
        if not os.path.isdir(folder):
            return []
        return sorted(name for name in os.listdir(folder) if name.lower().endswith(PLOT_EXTENSIONS))[:MAX_PLOTS]

    def _methods(self):
        if not self.operation.get():
            return []
        return ['A custom operation was run with a Python script: %s' % self.operation.get()]
