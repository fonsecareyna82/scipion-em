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
"""A short Python script run on a volume, a mask and/or a set of particles, for an operation no other protocol
does. The script is kept as a parameter of the protocol and written to its folder when it runs."""
import csv
import json
import os
import shlex
import shutil
import subprocess
import sys

import pyworkflow.protocol.params as params
from pyworkflow import VERSION_3_0
from pyworkflow.utils import Environ

import pwem.objects as emobj
from pwem.protocols import EMProtocol

SCRIPT_FILE = 'operation.py'
RUNNER_FILE = 'run_operation.py'
INPUTS_FILE = 'inputs.json'
PARTICLES_FILE = 'particles.csv'
OUTPUT_FOLDER = 'output'
OUTPUT_VOLUME = 'volume.mrc'
OUTPUT_TEXT = 'result.txt'
SUMMARY_CHARS = 3000

# Runs the script with the variable inputs already read from inputs.json
RUNNER = """import json
import runpy

with open('inputs.json') as handle:
    inputs = json.load(handle)
runpy.run_path('operation.py', init_globals={'inputs': inputs}, run_name='__main__')
"""

CONTRACT = """The script runs in a folder of its own with:
  inputs        a variable with what inputs.json has (it can also be read from that file)
  inputs.json   the inputs given: "volume" and "mask" ({"file", "index", "samplingRate"}) and
                "particles" ({"file": "particles.csv" with columns id, index, file; "count", "samplingRate"})
It writes its results in output/:
  volume.mrc    becomes the protocol's output volume (with the sampling rate of the first input given)
  result.txt    is shown in the protocol's summary
numpy, scipy and mrcfile can be imported. Where the server can, the script has no network and can write only in
its own folder."""


class ProtCustomOperation(EMProtocol):
    """Runs a short Python script on the inputs given, for an operation no other protocol does (e.g. a filter or a
    measurement of a map). The script is kept with the protocol, so the operation can be run again and checked."""
    _label = 'custom operation'
    _lastUpdateVersion = VERSION_3_0

    def _defineParams(self, form):
        form.addSection(label='Input')
        form.addParam('inputVolume', params.PointerParam, pointerClass='Volume', allowsNull=True,
                      label='Volume', help='A volume the script reads (inputs.json, "volume")')
        form.addParam('inputMask', params.PointerParam, pointerClass='VolumeMask', allowsNull=True,
                      label='Mask', help='A mask the script reads (inputs.json, "mask")')
        form.addParam('inputParticles', params.PointerParam, pointerClass='SetOfParticles', allowsNull=True,
                      label='Particles', help='Particles the script reads (inputs.json, "particles")')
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
            json.dump(self._inputsDescription(folder), handle, indent=2)
        env = Environ(self._getEnviron() or os.environ)
        scratch = os.path.join(folder, '.tmp')
        os.makedirs(scratch, exist_ok=True)
        env.update({'MPLCONFIGDIR': os.path.join(folder, '.cache'), 'HOME': folder, 'TMPDIR': scratch})
        program, arguments = self._command(folder, env)
        self.runJob(program, arguments, cwd=folder, env=env, numberOfMpi=1, numberOfThreads=1)

    def createOutputStep(self):
        volumePath = self._getExtraPath(OUTPUT_FOLDER, OUTPUT_VOLUME)
        if not os.path.exists(volumePath):
            return
        volume = emobj.Volume()
        volume.setFileName(volumePath)
        volume.setSamplingRate(self._samplingRate())
        self._defineOutputs(outputVolume=volume)
        for pointer in (self.inputVolume, self.inputMask, self.inputParticles):
            if pointer.hasValue():
                self._defineSourceRelation(pointer, volume)

    # --------------------------- UTILS functions ----------------------------
    def _given(self):
        return [(name, pointer.get()) for name, pointer in (('volume', self.inputVolume), ('mask', self.inputMask),
                                                            ('particles', self.inputParticles))
                if pointer.hasValue() and pointer.get() is not None]

    def _samplingRate(self):
        for _, item in self._given():
            return item.getSamplingRate()
        return 1.0

    def _inputsDescription(self, folder):
        inputs = {}
        for name, item in self._given():
            if name == 'particles':
                path = os.path.join(folder, PARTICLES_FILE)
                with open(path, 'w', newline='') as handle:
                    writer = csv.writer(handle)
                    writer.writerow(['id', 'index', 'file'])
                    for particle in item.iterItems():
                        index, fileName = particle.getLocation()
                        writer.writerow([particle.getObjId(), index, os.path.abspath(fileName)])
                inputs[name] = {'file': path, 'count': item.getSize(), 'samplingRate': item.getSamplingRate()}
            else:
                index, fileName = item.getLocation()
                inputs[name] = {'file': os.path.abspath(fileName.split(':')[0]), 'index': index,
                                'samplingRate': item.getSamplingRate()}
        return inputs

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
            self.warning('The sandbox cannot start on this machine (%s): the script runs without it. An '
                         'administrator can allow it (on Ubuntu, an AppArmor rule letting bwrap use user '
                         'namespaces).' % (probe.stderr.strip() or 'exit %s' % probe.returncode))
            return python[0], ' '.join(python[1:])
        return sandbox, ' '.join(shlex.quote(item) for item in options + python)

    # --------------------------- INFO functions -----------------------------
    def _validate(self):
        errors = []
        if not self._given():
            errors.append('Give at least one input: a volume, a mask or particles.')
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
        return summary

    def _methods(self):
        if not self.operation.get():
            return []
        return ['A custom operation was run with a Python script: %s' % self.operation.get()]
