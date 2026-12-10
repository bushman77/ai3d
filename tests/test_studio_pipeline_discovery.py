import unittest
from ai3d.studio_model_hub import GIB, memory_budget, screen_weight, weight_candidates

class PipelineDiscoveryTests(unittest.TestCase):
    def test_budget_uses_one_gpu_and_excludes_shared_swap(self):
        h={"total_ram_bytes":16*GIB,"available_ram_bytes":8*GIB,
           "swap_bytes":40*GIB,"gpus":[
               {"name":"GPU A","dedicated_bytes":6*GIB,"free_dedicated_bytes":5*GIB,"shared_bytes":20*GIB},
               {"name":"GPU B","dedicated_bytes":2*GIB,"free_dedicated_bytes":2*GIB}]}
        b=memory_budget(h,{"ram_budget_gib":4,"vram_budget_gib":4,"allow_cpu_offload":True})
        self.assertEqual(b["gpu"],"GPU A")
        self.assertEqual(b["gpu_weight_budget"],3*GIB)
        self.assertEqual(b["cpu_weight_budget"],3*GIB)
        self.assertEqual(screen_weight(2*GIB,b),"gpu_candidate")
        self.assertEqual(screen_weight(5*GIB,b),"offload_candidate")
        self.assertEqual(screen_weight(7*GIB,b),"oversize")
        self.assertEqual(screen_weight(None,b),"unknown")
        b["allow_cpu_offload"]=False
        self.assertEqual(screen_weight(5*GIB,b),"oversize")

    def test_unknown_free_vram_is_only_nominal_capacity(self):
        b=memory_budget({"gpus":[{"dedicated_bytes":8*GIB,"free_dedicated_bytes":None}]},{})
        self.assertFalse(b["free_vram_measured"])
        self.assertEqual(screen_weight(2*GIB,b),"capacity_candidate")

    def test_no_auxiliary_or_sharded_gguf(self):
        rows=[{"name":name,"bytes":1} for name in
              ("model-Q4.gguf","mmproj.gguf","model-00001-of-00002.gguf","vae.gguf","model.safetensors")]
        self.assertEqual([f["name"] for f in weight_candidates(rows,"image")],["model-Q4.gguf"])
        self.assertEqual(weight_candidates(rows,"geometry"),[])
        recipe={"files":[{"default_path":"models/model.safetensors"}]}
        self.assertEqual(weight_candidates(rows,"geometry",recipe),[rows[-1]])

if __name__=="__main__":
    unittest.main()
