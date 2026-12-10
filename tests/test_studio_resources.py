import unittest
from unittest.mock import patch
from ai3d.studio_resources import (GIB, memory_envelope, stage_envelope, parse_meminfo,
    parse_swaps, apply_stage_limits, ResourceBlocked)

class StudioResourceTests(unittest.TestCase):
    def hardware(self):
        return dict(total_ram_bytes=15*GIB, available_ram_bytes=10*GIB,
                    free_swap_bytes=16*GIB, disk_swap_free_bytes=4*GIB, zram_free_bytes=12*GIB)
    def policy(self):
        return dict(hardware_clamp=True, system_ram_reserve_gib=2, allow_cpu_offload=True)
    def test_stage_limits_and_zram(self):
        h,p=self.hardware(),self.policy()
        paint=stage_envelope("paint",h,p)
        self.assertEqual((paint["ram_bytes"],paint["swap_bytes"]),(8*GIB,8*GIB))
        qwen=stage_envelope("reference",h,p)
        self.assertEqual((qwen["ram_bytes"],qwen["swap_bytes"]),(8*GIB,GIB))
        h["disk_swap_free_bytes"]=0
        self.assertEqual(stage_envelope("paint",h,p)["swap_bytes"],4*GIB)
    def test_user_ceilings_and_disabled_clamp(self):
        h,p=self.hardware(),self.policy()
        p.update(ram_budget_gib=6,swap_budget_gib=0)
        self.assertEqual(stage_envelope("paint",h,p)["ram_bytes"],6*GIB)
        self.assertEqual(stage_envelope("paint",h,p)["swap_bytes"],0)
        p.update(hardware_clamp=False,ram_budget_gib=None)
        self.assertEqual(stage_envelope("paint",h,p)["ram_bytes"],12*GIB)
    def test_no_shared_or_aggregate_gpu_capacity(self):
        h=self.hardware()
        h["gpus"]=[dict(dedicated_bytes=6*GIB,free_dedicated_bytes=4*GIB,shared_bytes=20*GIB),
                   dict(dedicated_bytes=2*GIB,free_dedicated_bytes=2*GIB)]
        self.assertEqual(memory_envelope(h,self.policy())["vram_bytes"],4*GIB)
    def test_linux_inventory(self):
        m=parse_meminfo("MemTotal: 100 kB\nMemAvailable: 50 kB\nSwapTotal: 40 kB\nSwapFree: 30 kB\n")
        self.assertEqual(m["available_ram_bytes"],50*1024)
        s=parse_swaps("Filename Type Size Used Priority\n/dev/zram0 partition 100 20 100\n/dev/dm-0 partition 50 10 -1\n")
        self.assertEqual(s,dict(disk_swap_free_bytes=40*1024,zram_free_bytes=80*1024))
    @patch("ai3d.studio_resources.live_nvidia_memory",return_value=[])
    @patch("ai3d.studio_resources.scope_usage",return_value={"memory.current":100})
    @patch("ai3d.studio_resources.subprocess.run")
    @patch("ai3d.studio_resources.live_linux_memory")
    def test_limits_applied_and_offload_block(self, live, run, usage, gpu):
        live.return_value=self.hardware()
        apply_stage_limits("test.scope","paint",self.policy())
        self.assertIn("MemoryMax="+str(8*GIB),run.call_args.args[0])
        self.assertIn("MemorySwapMax="+str(8*GIB),run.call_args.args[0])
        run.reset_mock()
        with self.assertRaises(ResourceBlocked):
            apply_stage_limits("test.scope","paint",dict(self.policy(),allow_cpu_offload=False))
        run.assert_not_called()
