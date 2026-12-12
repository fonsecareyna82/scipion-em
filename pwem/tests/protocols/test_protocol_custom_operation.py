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

import pwem.objects as emobj
import pwem.protocols as emprot
import pwem.protocols.protocol_custom_operation as customOperation

# inputs is given to the script, read from inputs.json
SCRIPT = """import mrcfile
import numpy as np

volume = inputs[0]
with mrcfile.open(volume['file']) as handle:
    data = handle.data.copy()
with mrcfile.new('output/volume.mrc') as handle:
    handle.set_data(-data)
with open('output/result.txt', 'w') as handle:
    handle.write('%s mean %.1f at %.2f A/px' % (volume['type'], float(data.mean()), volume['samplingRate']))
"""

# A plot drawn with matplotlib, shown in the summary
PLOT_SCRIPT = """import matplotlib.pyplot as plt

plt.plot([1, 2, 3], [1, 4, 9])
plt.savefig('output/b_curve.png')
plt.savefig('output/a_curve.png')
open('output/result.txt', 'w').write('two plots')
"""

# A set comes as a CSV, one row per item, read with rows(N); several maps written become a set of volumes
SET_SCRIPT = """import mrcfile

maps = inputs[0]
items = rows(0)
assert len(items) == 2 and len([row for row in items]) == 2 and items[-1]['id'] == 2
rows = list(items)
assert isinstance(rows[0]['id'], int) and isinstance(rows[0]['_samplingRate'], float)
for number, row in enumerate(rows, 1):
    with mrcfile.open(row['_filename']) as source, mrcfile.new('output/inverted_%d.mrc' % number) as target:
        target.set_data(-source.data)
open('output/result.txt', 'w').write('%s %d %d %s' % (maps['type'], maps['count'], len(rows),
                                                      all(row['_filename'].startswith('/') for row in rows)))
"""

ESCAPE = """open('%s', 'w').write('out')
open('output/result.txt', 'w').write('ran')
"""


class TestCustomOperation(BaseTest):
    @classmethod
    def setUpClass(cls):
        setupTestProject(cls)
        import mrcfile

        folder = os.path.abspath('maps')
        os.makedirs(folder, exist_ok=True)
        for name in ('small_volume.mrc', 'other_volume.mrc'):
            with mrcfile.new(os.path.join(folder, name), overwrite=True) as handle:
                handle.set_data(np.full((8, 8, 8), 2.0, dtype=np.float32))
        protImport = cls.newProtocol(emprot.ProtImportVolumes, filesPath=os.path.join(folder, 'small_volume.mrc'),
                                     samplingRate=1.5)
        cls.launchProtocol(protImport)
        cls.volume = protImport.outputVolume
        protImportSet = cls.newProtocol(emprot.ProtImportVolumes, filesPath=folder, filesPattern='*.mrc',
                                        samplingRate=1.5)
        cls.launchProtocol(protImportSet)
        cls.volumes = protImportSet.outputVolumes
        cls.volumesProtocolId = protImportSet.getObjId()

    def _operation(self, script, **kwargs):
        protocol = self.newProtocol(emprot.ProtCustomOperation, operation='Negate the map', script=script,
                                    **kwargs)
        protocol.inputs.append(self._pointerTo(self.volume))
        return protocol

    @staticmethod
    def _pointerTo(item):
        from pyworkflow.object import Pointer

        return Pointer(item)

    def testScriptMakesAVolumeAndASummary(self):
        protocol = self._operation(SCRIPT)
        self.launchProtocol(protocol)
        output = protocol.outputVolume
        self.assertAlmostEqual(output.getSamplingRate(), 1.5)
        import mrcfile

        with mrcfile.open(output.getFileName()) as handle:
            self.assertEqual(float(handle.data.mean()), -2.0)
        self.assertIn('Volume mean 2.0 at 1.50 A/px', '\n'.join(protocol.summary()))
        self.assertTrue(os.path.exists(protocol._getExtraPath('operation.py')))

    def testTheInputSaysItsProtocolAndOutputEvenWhenPointedDirectly(self):
        script = ("open('output/result.txt', 'w').write('%s %s' % (inputs[0].protocolId, inputs[0].output))\n")
        protocol = self.newProtocol(emprot.ProtCustomOperation, operation='Where from', script=script)
        protocol.inputs.append(self._pointerTo(self.volumes))
        self.launchProtocol(protocol)
        self.assertIn('%s outputVolumes' % self.volumesProtocolId, '\n'.join(protocol.summary()))

    def testAMaskIsAMask(self):
        script = ("import mrcfile\nimport numpy as np\n"
                  "data = mrcfile.open(inputs[0]['file']).data\n"
                  "with mrcfile.new('output/mask.mrc') as handle:\n"
                  "    handle.set_data((data > 1).astype(np.float32))\n")
        protocol = self._operation(script)
        self.launchProtocol(protocol)
        mask = protocol.outputMask
        self.assertEqual(mask.getClassName(), 'VolumeMask')
        self.assertAlmostEqual(mask.getSamplingRate(), 1.5)
        self.assertFalse(protocol.hasAttribute('outputVolumes'))

    def testInputsAndRowsAreReadWithADotToo(self):
        script = ("first = rows(0)[0]\n"
                  "assert inputs[0].file == inputs[0]['file'] and first.id == first['id']\n"
                  "assert len(inputs[0].rows()) == 2 and inputs[0].rows()[0].id == first.id\n"
                  "open('output/result.txt', 'w').write('%s %d' % (inputs[0].type, inputs[0].count))\n")
        protocol = self.newProtocol(emprot.ProtCustomOperation, operation='Read with dots', script=script)
        protocol.inputs.append(self._pointerTo(self.volumes))
        self.launchProtocol(protocol)
        self.assertIn('SetOfVolumes 2', '\n'.join(protocol.summary()))

    def testAFlatMaskIsA2DMask(self):
        script = ("import mrcfile\nimport numpy as np\n"
                  "y, x = np.ogrid[:64, :64]\n"
                  "circle = ((x - 32) ** 2 + (y - 32) ** 2 <= 20 ** 2).astype(np.float32)\n"
                  "with mrcfile.new('output/mask.mrc') as handle:\n"
                  "    handle.set_data(circle)\n")
        protocol = self.newProtocol(emprot.ProtCustomOperation, operation='A circle', script=script,
                                    samplingRate=0.79)
        self.launchProtocol(protocol)
        self.assertEqual(protocol.outputMask.getClassName(), 'Mask')
        self.assertAlmostEqual(protocol.outputMask.getSamplingRate(), 0.79)

    def testASetComesAsACsv(self):
        protocol = self.newProtocol(emprot.ProtCustomOperation, operation='Count the maps', script=SET_SCRIPT)
        protocol.inputs.append(self._pointerTo(self.volumes))
        self.launchProtocol(protocol)
        self.assertIn('SetOfVolumes 2 2 True', '\n'.join(protocol.summary()))
        self.assertFalse(protocol.hasAttribute('outputVolume'))
        self.assertEqual(protocol.outputVolumes.getSize(), 2)
        self.assertAlmostEqual(protocol.outputVolumes.getSamplingRate(), 1.5)

    def testA3DCoordinateGetsItsPositionFromTheCorner(self):
        class Coordinate3D:
            def getVolumeOrigin(self):
                return (-50, -50, -25)

            def getPosition(self, originFunction):
                # As the tomography plugin does: stored from the centre, moved to the corner
                return tuple(stored - origin - corner for stored, origin, corner
                             in zip((10, -20, 0), self.getVolumeOrigin(), originFunction(None)))

        class Lost(Coordinate3D):
            def getPosition(self, originFunction):
                raise Exception('3D coordinate must be referred to a volume to get its origin.')

        corner = emprot.ProtCustomOperation._cornerPosition
        self.assertEqual(corner(Coordinate3D()), {'x_px': 60, 'y_px': 30, 'z_px': 25})
        self.assertEqual(corner(Lost()), {'x_px': None, 'y_px': None, 'z_px': None})
        self.assertEqual(corner(self.volume), {})

    def testPlotsAreLinkedInTheSummary(self):
        protocol = self._operation(PLOT_SCRIPT)
        self.launchProtocol(protocol)
        summary = protocol.summary()
        links = [line for line in summary if line.startswith('[[')]
        self.assertEqual(links, ['[[%s][a_curve.png]]' % protocol._getExtraPath('output', 'a_curve.png'),
                                 '[[%s][b_curve.png]]' % protocol._getExtraPath('output', 'b_curve.png')])
        self.assertTrue(os.path.exists(os.path.join(self.proj.getPath(), protocol._getExtraPath('output',
                                                                                                'a_curve.png'))))

    def testResultsWrittenNextToTheScriptAreMovedToTheOutput(self):
        protocol = self._operation("open('result.txt', 'w').write('in the wrong place')\n")
        self.launchProtocol(protocol)
        self.assertIn('in the wrong place', '\n'.join(protocol.summary()))
        self.assertTrue(os.path.exists(protocol._getExtraPath('inputs.json')))

    def testTheIdsKeptBecomeASubsetOfTheSameKind(self):
        script = ("import csv\n"
                  "rows = list(csv.DictReader(open(inputs[0]['file'])))\n"
                  "open('output/keep_1.txt', 'w').write(rows[-1]['id'] + '\\n999\\n')\n")
        protocol = self.newProtocol(emprot.ProtCustomOperation, operation='Keep the last map', script=script)
        protocol.inputs.append(self._pointerTo(self.volumes))
        self.launchProtocol(protocol)
        subset = protocol.outputSubset1
        self.assertEqual(subset.getClassName(), 'SetOfVolumes')
        self.assertEqual(subset.getSize(), 1)
        self.assertAlmostEqual(subset.getSamplingRate(), 1.5)
        self.assertEqual([item.getObjId() for item in subset], [max(self.volumes.getIdSet())])

    def testClassesAreKeptWithTheirItems(self):
        # Classes as the stored output of a protocol (one class per map)
        owner = self.newProtocol(emprot.ProtCustomOperation)
        self.proj.saveProtocol(owner)
        os.makedirs(owner._getPath(), exist_ok=True)
        classSet = emobj.SetOfClasses3D.create(owner._getPath())
        classSet.setImages(self.volumes)
        for classId, volume in enumerate(self.volumes, 1):
            newClass = emobj.Class3D(objId=classId)
            newClass.copyInfo(self.volumes)
            classSet.append(newClass)
            newClass.append(volume.clone())
            classSet.update(newClass)
        classSet.write()
        owner._defineOutputs(outputClasses=classSet)
        self.proj._storeProtocol(owner)
        from pyworkflow.object import Pointer

        protocol = self.newProtocol(emprot.ProtCustomOperation, operation='Keep class 2',
                                    script="open('output/keep_1.txt', 'w').write('2')\n")
        protocol.inputs.append(Pointer(owner, extended='outputClasses'))
        self.launchProtocol(protocol)
        kept = list(protocol.outputSubset1)
        self.assertEqual([item.getObjId() for item in kept], [2])
        self.assertEqual(kept[0].getSize(), 1)

    def testIdsAreReadWhateverSeparatesThem(self):
        path = os.path.abspath('keep_ids.txt')
        with open(path, 'w') as handle:
            handle.write('16\\n17\\n18\\n, 20\n21')
        self.assertEqual(emprot.ProtCustomOperation._readIds(path), {16, 17, 18, 20, 21})

    def testKeepingNothingIsSaidInTheSummary(self):
        protocol = self.newProtocol(emprot.ProtCustomOperation, operation='Keep none',
                                    script="open('output/keep_1.txt', 'w').write('')\n")
        protocol.inputs.append(self._pointerTo(self.volumes))
        self.launchProtocol(protocol)
        self.assertFalse(protocol.hasAttribute('outputSubset1'))
        self.assertIn('keep_1.txt keeps no item: no subset of input 1 was made', protocol.summary())

    def testKeepingItemsOfSomethingThatIsNotASetFails(self):
        protocol = self._operation("open('output/keep_1.txt', 'w').write('1')\n")
        with self.assertRaises(Exception):
            self.launchProtocol(protocol)

    def testValidateNeedsAnInputOrAPixelSizeAndAScriptThatCompiles(self):
        protocol = self.newProtocol(emprot.ProtCustomOperation, script='if True print(1)')
        errors = protocol.validate()
        self.assertTrue(any('give the pixel size' in error for error in errors))
        self.assertTrue(any('syntax error in line 1' in error for error in errors))
        withSize = self.newProtocol(emprot.ProtCustomOperation, script='print(1)', samplingRate=0.7)
        self.assertEqual(withSize.validate(), [])

    def testAMaskMadeFromNothing(self):
        script = ("import mrcfile\nimport numpy as np\n"
                  "assert inputs == []\n"
                  "z, y, x = np.ogrid[:32, :32, :32]\n"
                  "sphere = ((x - 16) ** 2 + (y - 16) ** 2 + (z - 16) ** 2 <= 10 ** 2).astype(np.float32)\n"
                  "with mrcfile.new('output/mask.mrc') as handle:\n"
                  "    handle.set_data(sphere)\n")
        protocol = self.newProtocol(emprot.ProtCustomOperation, operation='A sphere of radius 10 px',
                                    script=script, samplingRate=0.7)
        self.launchProtocol(protocol)
        self.assertEqual(protocol.outputMask.getClassName(), 'VolumeMask')
        self.assertAlmostEqual(protocol.outputMask.getSamplingRate(), 0.7)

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


def _tomo():
    """The tomography plugin's objects and protocols, or None when it is not installed."""
    try:
        import tomo.objects as tomoObjects
        import tomo.protocols as tomoProtocols
    except ImportError:
        return None
    return tomoObjects, tomoProtocols


# Each input tomogram, denoised (another size: its own centre) and segmented (same size: the source's origin)
TOMOGRAM_SCRIPT = """import os
import mrcfile
import numpy as np

os.makedirs('output/tomograms', exist_ok=True)
os.makedirs('output/tomomasks', exist_ok=True)
for row in rows(0):
    with mrcfile.open(row['_filename']) as handle:
        data = handle.data.copy()
    with mrcfile.new('output/tomograms/%s.mrc' % row['_tsId'], overwrite=True) as handle:
        handle.set_data(data[::2, ::2, ::2].astype(np.float32))
    with mrcfile.new('output/tomomasks/%s.mrc' % row['_tsId'], overwrite=True) as handle:
        handle.set_data((data > 1).astype(np.float32))
"""


class TestCustomOperationTomography(BaseTest):
    @classmethod
    def setUpClass(cls):
        cls.tomo = _tomo()
        if cls.tomo is None:
            return
        setupTestProject(cls)
        import mrcfile

        cls.folder = os.path.abspath('tomograms')
        os.makedirs(cls.folder, exist_ok=True)
        for name in ('TS_01.mrc', 'TS_02.mrc'):
            with mrcfile.new(os.path.join(cls.folder, name), overwrite=True) as handle:
                handle.set_data(np.full((8, 16, 16), 2.0, dtype=np.float32))

    def setUp(self):
        if self.tomo is None:
            self.skipTest('The tomography plugin is not installed')

    def _importTomograms(self):
        tomoObjects, tomoProtocols = self.tomo
        protocol = self.newProtocol(tomoProtocols.ProtImportTomograms, filesPath=self.folder, filesPattern='*.mrc',
                                    samplingRate=2.0)
        self.launchProtocol(protocol)
        return next(output for _, output in protocol.iterOutputAttributes()
                    if isinstance(output, tomoObjects.SetOfTomograms))

    def testMapsOfEachTomogramBecomeTomogramsAndSegmentations(self):
        tomoObjects, _ = self.tomo
        tomograms = self._importTomograms()
        sources = {tomogram.getTsId(): tomogram.clone() for tomogram in tomograms}
        protocol = self.newProtocol(emprot.ProtCustomOperation, operation='Denoise and segment',
                                    script=TOMOGRAM_SCRIPT)
        protocol.inputs.append(TestCustomOperation._pointerTo(tomograms))
        self.launchProtocol(protocol)
        self.assertIsInstance(protocol.outputTomograms, tomoObjects.SetOfTomograms)
        self.assertIsInstance(protocol.outputTomoMasks, tomoObjects.SetOfTomoMasks)
        made = {tomogram.getTsId(): tomogram.clone() for tomogram in protocol.outputTomograms}
        masks = {mask.getTsId(): mask.clone() for mask in protocol.outputTomoMasks}
        self.assertEqual(set(made), set(sources))
        self.assertEqual(set(masks), set(sources))
        for tsId, source in sources.items():
            self.assertEqual(made[tsId].getDim(), (8, 8, 4))
            self.assertEqual(made[tsId].getSamplingRate(), 2.0)
            # Another size: its own centre, not the source's origin
            self.assertEqual(made[tsId].getOrigin().getShifts(), made[tsId]._getDefaultOrigin().getShifts())
            # Same size and pixel size: the source's origin
            self.assertEqual(masks[tsId].getOrigin(force=True).getShifts(), source.getOrigin(force=True).getShifts())
            self.assertEqual(masks[tsId].getVolName(), source.getFileName())
            self.assertEqual(masks[tsId].getAcquisition().getVoltage(), source.getAcquisition().getVoltage())

    def testATomogramNamedAfterNoInputFails(self):
        tomograms = self._importTomograms()
        script = ("import os, mrcfile, numpy as np\n"
                  "os.makedirs('output/tomograms')\n"
                  "with mrcfile.new('output/tomograms/TS_99.mrc') as handle:\n"
                  "    handle.set_data(np.zeros((4, 4, 4), dtype=np.float32))\n")
        protocol = self.newProtocol(emprot.ProtCustomOperation, operation='Wrong name', script=script)
        protocol.inputs.append(TestCustomOperation._pointerTo(tomograms))
        with self.assertRaises(Exception):
            self.launchProtocol(protocol)
        self.assertIn('TS_99.mrc: the name must be the tsId of an input tomogram (TS_01, TS_02)',
                      protocol.getErrorMessage())

    def _tiltSeries(self):
        tomoObjects, _ = self.tomo
        path = os.path.abspath(self.getOutputPath('tilts'))
        os.makedirs(path, exist_ok=True)
        series = tomoObjects.SetOfTiltSeries.create(path)
        series.setSamplingRate(2.0)
        for tsId, angles in (('TS_01', (-3.0, 0.0, 3.0)), ('TS_02', (-6.0, 6.0))):
            ts = tomoObjects.TiltSeries(tsId=tsId)
            series.append(ts)
            for order, angle in enumerate(angles):
                tilt = tomoObjects.TiltImage(tsId=tsId, location=(order + 1, os.path.join(self.folder, 'TS_01.mrc')))
                tilt.setTiltAngle(angle)
                tilt.setAcquisitionOrder(order)
                tilt.setEnabled(angle != 6.0)
                ts.append(tilt)
            series.update(ts)
        series.write()
        return series

    def testTiltSeriesGiveARowPerSeriesAndOnePerTilt(self):
        import csv

        protocol = self.newProtocol(emprot.ProtCustomOperation, operation='Read tilts', script='pass\n')
        folder = os.path.abspath(self.getOutputPath('describe'))
        os.makedirs(folder, exist_ok=True)
        entry = protocol._describe(1, TestCustomOperation._pointerTo(self._tiltSeries()), folder)
        self.assertEqual(entry['count'], 2)
        with open(entry['file']) as handle:
            self.assertEqual([(row['_tsId'], row['size']) for row in csv.DictReader(handle)],
                             [('TS_01', '3'), ('TS_02', '2')])
        self.assertEqual(entry['tiltsCount'], 5)
        self.assertEqual(entry['tiltsColumns'][:4], ['tsId', 'seriesId', 'id', 'enabled'])
        self.assertIn('_tiltAngle', entry['tiltsColumns'])
        with open(entry['tiltsFile']) as handle:
            tilts = [(row['tsId'], float(row['_tiltAngle']), row['enabled']) for row in csv.DictReader(handle)]
        self.assertEqual(tilts, [('TS_01', -3.0, '1'), ('TS_01', 0.0, '1'), ('TS_01', 3.0, '1'),
                                 ('TS_02', -6.0, '1'), ('TS_02', 6.0, '0')])

    def testTheScriptReadsTheTiltsWithTilts(self):
        import json
        import subprocess
        import sys

        script = ("angles = [tilt['_tiltAngle'] for tilt in tilts(0) if tilt['enabled'] and tilt.tsId == 'TS_02']\n"
                  "open('output/result.txt', 'w').write('%d tilts, %s' % (len(inputs[0].tilts()), angles))\n")
        protocol = self.newProtocol(emprot.ProtCustomOperation, operation='Count tilts', script=script)
        folder = os.path.abspath(self.getOutputPath('runTilts'))
        os.makedirs(os.path.join(folder, 'output'), exist_ok=True)
        # What runOperationStep writes, run as it runs it
        entry = protocol._describe(1, TestCustomOperation._pointerTo(self._tiltSeries()), folder)
        with open(os.path.join(folder, 'inputs.json'), 'w') as handle:
            json.dump([entry], handle, default=str)
        with open(os.path.join(folder, 'operation.py'), 'w') as handle:
            handle.write(script)
        with open(os.path.join(folder, 'run_operation.py'), 'w') as handle:
            handle.write(customOperation.RUNNER)
        subprocess.run([sys.executable, '-I', 'run_operation.py'], cwd=folder, check=True)
        with open(os.path.join(folder, 'output', 'result.txt')) as handle:
            self.assertEqual(handle.read(), '5 tilts, [-6.0]')

    def testSubtomogramsWithoutCoordinatesGiveTheirOwnValues(self):
        import csv

        tomoObjects, _ = self.tomo
        path = os.path.abspath(self.getOutputPath('subtomos'))
        os.makedirs(path, exist_ok=True)
        subtomos = tomoObjects.SetOfSubTomograms.create(path)
        subtomos.setSamplingRate(2.0)
        for name in ('TS_01.mrc', 'TS_02.mrc'):
            subtomo = tomoObjects.SubTomogram()
            subtomo.setFileName(os.path.join(self.folder, name))
            subtomo.setSamplingRate(2.0)
            subtomos.append(subtomo)
        subtomos.write()
        protocol = self.newProtocol(emprot.ProtCustomOperation, operation='Read subtomograms', script='pass\n')
        folder = os.path.abspath(self.getOutputPath('describeSubtomos'))
        os.makedirs(folder, exist_ok=True)
        entry = protocol._describe(1, TestCustomOperation._pointerTo(subtomos), folder)
        with open(entry['file']) as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([os.path.basename(row['_filename']) for row in rows], ['TS_01.mrc', 'TS_02.mrc'])
        self.assertNotIn('tiltsFile', entry)
