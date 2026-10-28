import importlib.util,pathlib,unittest
spec=importlib.util.spec_from_file_location('preflight',pathlib.Path('deploy/preflight.py'));m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
M=1024*1024
class Budget(unittest.TestCase):
    def test_old_host_snapshot_does_not_pass_ceiling_alone(self):
        r=m.evaluate(10*M,3*1024*M,147*M,128*M,16*M,32*M,0)
        self.assertTrue(r['memory_envelope_pass']);self.assertFalse(r['headroom_pass'])
    def test_firm_disk_and_negative_input(self):
        self.assertTrue(m.evaluate(10*M,3*1024*M,512*M,128*M,16*M,32*M,0)['disk_pass'])
        self.assertFalse(m.evaluate(2050*M,3*1024*M,512*M,128*M,16*M,32*M,0)['disk_pass'])
        with self.assertRaises(ValueError):m.evaluate(-1,1,1,1,1,1,1)
unittest.main()
