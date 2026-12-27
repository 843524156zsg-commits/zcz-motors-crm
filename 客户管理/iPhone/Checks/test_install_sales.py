"""Synthetic connection, version and final readback checks. No device calls."""
from datetime import datetime,timedelta,timezone
from unittest.mock import patch
from contextlib import redirect_stdout
from io import StringIO
import unittest

import install_demands as installer
from device_update import Build
from sales_release import VERSION,PRIOR

def record(identifier='A',transport='wired',state='connected',pair='paired',model='DemoA'):
    return dict(hardwareProperties=dict(udid=identifier,productType=model),
                connectionProperties=dict(transportType=transport,tunnelState=state,pairingState=pair),
                deviceProperties=dict(developerModeStatus='enabled'))

class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.models={'A':'Demo A','B':'Demo A'}
        self.release=Build(*VERSION,datetime.now(timezone.utc)+timedelta(hours=1))
        self.calls=[]

    def test_candidates(self):
        for transport in ('wired','USB','localNetwork'):
            self.assertEqual(list(installer.candidates([record(transport=transport)],self.models,connected_only=True)),['A'])
        for row in [record(state='disconnected',transport='localNetwork'),record(state='unavailable'),
                    record(state='connecting'),record(pair='notPaired'),record(identifier='C'),
                    record(transport='unexpected'),record(model='DemoB')]:
            self.assertEqual(list(installer.candidates([row],self.models,connected_only=True)),[])

    def test_probe_only_registered_idle_devices(self):
        from sales_release import prepare_connections
        sample=[record(state='disconnected',transport='localNetwork'),
                record('B',state='disconnected',transport='wired'),
                record('unknown',state='disconnected',transport='localNetwork'),
                record('B',state='disconnected',model='DemoC'),
                record('B',state='unavailable'),record('B',pair='unpaired'),
                record('A',state='disconnected',transport='other'),record('B')]
        with patch.object(installer,'authorized',return_value=(self.models,self.release)), patch.object(installer,'device',return_value=dict(devices=sample)), patch.object(installer,'version') as query:
            prepare_connections()
            self.assertEqual([c.args[0] for c in query.call_args_list],['A','B'])

    def run_mock(self,devices,versions):
        def stub(*args):
            if args==('list','devices'):
                return dict(devices=next(devices))
            self.assertEqual(args[:3],('device','install','app'))
            self.calls.append(args[4])
        file=StringIO()
        with patch.object(installer,'authorized',return_value=(self.models,self.release)), \
             patch.object(installer,'device',side_effect=stub), \
             patch.object(installer,'version',side_effect=versions), redirect_stdout(file):
            installer.main(connected_only=True,expected=VERSION,previous=PRIOR)
        return file.getvalue()

    def test_only_known_upgrade_and_final_readback(self):
        out=self.run_mock(iter([[record()],[record()]]),[PRIOR[0],PRIOR[0],VERSION])
        self.assertEqual(self.calls,['A'])
        self.assertIn('已核实安装',out)

    def test_previous_home_release_and_supported_versions(self):
        self.assertEqual(PRIOR,(('1.0.8',9),('1.0.9',10),('1.0.10',11),('1.0.11',12),('1.0.12',13),('1.0.13',14),('1.0.14',15),('1.0.15',16),('1.0.16',17),('1.0.17',18),('1.0.18',19),('1.0.19',20),('1.0.20',21),('1.0.21',22)))
        for prior in PRIOR:
            self.calls.clear()
            out=self.run_mock(iter([[record()],[record()]]),[prior,prior,VERSION])
            self.assertEqual(self.calls,['A'])
            self.assertIn('已核实安装',out)

    def test_previous_artifact_is_not_a_downgrade_path(self):
        from sales_release import release,DEST
        self.assertEqual(release(),(DEST,PRIOR))
        path,versions=release(('1.0.14',15))
        self.assertEqual(path.parent.name,'1.0.14')
        self.assertEqual(versions,PRIOR[:-8])
        self.assertEqual(release(('1.0.15',16))[1],PRIOR[:-7])
        self.assertEqual(release(('1.0.16',17))[1],PRIOR[:-6])
        self.assertEqual(release(('1.0.17',18))[1],PRIOR[:-5])
        self.assertEqual(release(('1.0.18',19))[1],PRIOR[:-4])
        self.assertEqual(release(('1.0.19',20))[1],PRIOR[:-3])
        self.assertEqual(release(('1.0.20',21))[1],PRIOR[:-2])
        self.assertEqual(release(('1.0.21',22))[1],PRIOR[:-1])
        self.assertNotIn(VERSION,versions)

    def test_disconnect_no_update(self):
        out=self.run_mock(iter([[record()],[]]),[PRIOR[0]])
        self.assertEqual(self.calls,[])
        self.assertIn('设备连接',out)

    def test_downgrade_and_duplicate_skipped(self):
        self.run_mock(iter([[record(),record('B')]]),[('1.0.23',24),VERSION])
        self.assertEqual(self.calls,[])

    def test_unconfirmed_update_does_not_stop_next_device(self):
        live=[record(),record('B',transport='localNetwork')]
        out=self.run_mock(iter([live,live,live]),[PRIOR[0],PRIOR[0],OSError(),PRIOR[2],PRIOR[2],VERSION])
        self.assertEqual(self.calls,['A','B'])
        self.assertIn('更新结果待核',out)
        self.assertIn('已核实安装',out)

if __name__=='__main__':
    unittest.main()
