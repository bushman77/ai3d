import json
from pathlib import Path
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from ai3d.studio_equipment_job import build_args, assigned_files, texture_commands


class EquipmentWorkerTests(unittest.TestCase):
    def test_reference_uses_assigned_image_recipe_and_no_character_stages(self):
        generation = dict(seed=42, width=512, height=768, steps=16, cfg_scale=2.5)
        files = {"image-diffusion":"/weights/image.gguf","image-encoder":"/weights/encoder.gguf","image-vae":"/weights/vae.safetensors"}
        with patch("ai3d.studio_equipment_job.assigned_files", return_value=files) as selected:
            args=build_args(Path("/workspace"),Path("/work"),"reference",{"sd":"/tools/sd-cli"},generation)
        selected.assert_called_once_with(Path("/workspace"),"image","qwen-image")
        self.assertIn("--no-views",args)
        self.assertIn("--no-rig",args)
        self.assertIn("/work/prompt.txt",args)
        self.assertIn("reference.diffusion_model="+json.dumps(files["image-diffusion"]),args)

    def test_mesh_uses_approved_image_and_single_view_geometry(self):
        checkpoint="/weights/Hunyuan3D-2mini/hunyuan3d-dit-v2-mini/model.fp16.safetensors"
        with patch("ai3d.studio_equipment_job.assigned_files",return_value={"hunyuan-mini-checkpoint":checkpoint}) as selected:
            args=build_args(Path("/workspace"),Path("/work"),"mesh",{"blender":"/tools/blender"},{"seed":42})
        selected.assert_called_once_with(Path("/workspace"),"geometry","hunyuan-mini")
        self.assertIn("/work/input.png",args)
        self.assertNotIn("--prompt-file",args)
        self.assertIn('shape.model="mini"',args)
        self.assertIn('paths.hunyuan_models="/weights"',args)
        self.assertIn("paint_mesh.target_faces=40000",args)

    def test_missing_assignment_does_not_fall_back_to_other_model(self):
        with patch("ai3d.studio_equipment_job.read_registry",return_value={"assignments":{}}):
            with self.assertRaisesRegex(RuntimeError,"Model Hub"):
                assigned_files(Path("/workspace"),"image","qwen-image")

    def test_texture_uses_existing_mesh_and_prop_profile(self):
        plan=SimpleNamespace(hy_python=Path("/tools/hunyuan"),hunyuan=Path("/runtime/hunyuan"),
                             paint_python=Path("/tools/paint"),kit=Path("/runtime/kit"))
        stages=texture_commands(Path("/work"),plan)
        self.assertEqual([s[0] for s in stages],["cutout","paint"])
        self.assertIn("/work/input.png",stages[0][1])
        self.assertIn("/work/cutout.png",stages[0][1])
        cmd=stages[1][1]
        self.assertIn("/work/input.glb",cmd)
        self.assertIn("/work/cutout.png",cmd)
        self.assertIn("/work/textured.glb",cmd)
        self.assertEqual(cmd[cmd.index("--category")+1],"prop")
        self.assertEqual(cmd[cmd.index("--texture-size")+1],"1024")
