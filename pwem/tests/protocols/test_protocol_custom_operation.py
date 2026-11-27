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
import os

import numpy as np

from pyworkflow.tests import BaseTest, setupTestProject

import pwem.protocols as emprot

# inputs is given to the script, read from inputs.json
SCRIPT = """import mrcfile
import numpy as np

with mrcfile.open(inputs['volume']['file']) as handle:
    data = handle.data.copy()
with mrcfile.new('output/volume.mrc') as handle:
    handle.set_data(-data)
with open('output/result.txt', 'w') as handle:
    handle.write('mean %.1f at %.2f A/px' % (float(data.mean()), inputs['volume']['samplingRate']))
"""

ESCAPE = """open('%s', 'w').write('out')
open('output/result.txt', 'w').write('ran')
"""


class TestCustomOperation(BaseTest):
    @classmethod
    def setUpClass(cls):
        setupTestProject(cls)
        import mrcfile

        cls.volumeFile = os.path.abspath('small_volume.mrc')
        with mrcfile.new(cls.volumeFile, overwrite=True) as handle:
            handle.set_data(np.full((8, 8, 8), 2.0, dtype=np.float32))
        protImport = cls.newProtocol(emprot.ProtImportVolumes, filesPath=cls.volumeFile, samplingRate=1.5)
        cls.launchProtocol(protImport)
        cls.volume = protImport.outputVolume

    def _operation(self, script, **kwargs):
        protocol = self.newProtocol(emprot.ProtCustomOperation, operation='Negate the map', script=script,
                                    **kwargs)
        protocol.inputVolume.set(self.volume)
        return protocol

    def testScriptMakesAVolumeAndASummary(self):
        protocol = self._operation(SCRIPT)
        self.launchProtocol(protocol)
        output = protocol.outputVolume
        self.assertAlmostEqual(output.getSamplingRate(), 1.5)
        import mrcfile

        with mrcfile.open(output.getFileName()) as handle:
            self.assertEqual(float(handle.data.mean()), -2.0)
        self.assertIn('mean 2.0 at 1.50 A/px', '\n'.join(protocol.summary()))
        self.assertTrue(os.path.exists(protocol._getExtraPath('operation.py')))

    def testValidateNeedsAnInputAndAScriptThatCompiles(self):
        protocol = self.newProtocol(emprot.ProtCustomOperation, script='if True print(1)')
        errors = protocol.validate()
        self.assertTrue(any('at least one input' in error for error in errors))
        self.assertTrue(any('syntax error in line 1' in error for error in errors))

    def testTheSandboxKeepsTheScriptInItsFolder(self):
        import shutil
        import subprocess

        if not shutil.which('bwrap') or subprocess.run(
                ['bwrap', '--ro-bind', '/', '/', '--unshare-all', '/bin/true'], capture_output=True).returncode:
            self.skipTest('No sandbox can start on this machine')
        outside = os.path.abspath('written_from_the_script.txt')
        protocol = self._operation(ESCAPE % outside)
        with self.assertRaises(Exception):
            self.launchProtocol(protocol)
        self.assertFalse(os.path.exists(outside))
