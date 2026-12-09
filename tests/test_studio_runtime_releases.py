import unittest
from ai3d.studio_runtime_releases import classify, candidate_assets

class ReleaseTests(unittest.TestCase):
    def test_platform_and_backend(self):
        self.assertEqual(classify("llama-b123-win-cuda-12.4-x64.zip"),("windows","x86_64","CUDA"))
        self.assertEqual(classify("sd-linux-x86_64-vulkan.tar.gz"),("linux","x86_64","Vulkan"))
        self.assertEqual(classify("llama-linux-arm64-cpu.tar.gz"),("linux","aarch64","CPU"))
        self.assertEqual(classify("unknown.zip"),("unknown","unknown","unknown"))

    def test_official_assets_only(self):
        repo="ggml-org/llama.cpp"
        def asset(name, url=None):
            return {"name":name,"size":100,"browser_download_url":url or f"https://github.com/{repo}/releases/download/b123/{name}"}
        data={"assets":[asset("llama-win-x64-cuda.zip"),asset("llama-linux-x64-cpu.tar.gz"),
                       asset("unknown.zip"),asset("source.zip"),asset("llama-win-x64-cpu.zip","https://evil.example/file.zip")]}
        rows=candidate_assets(data,repo,"windows","x86_64")
        self.assertEqual([r["name"] for r in rows],["llama-win-x64-cuda.zip","unknown.zip"])
        self.assertTrue(rows[0]["platform_match"])
        self.assertFalse(rows[1]["platform_match"])

if __name__=="__main__":
    unittest.main()
