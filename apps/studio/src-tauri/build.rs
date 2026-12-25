// Generate a small original Studio icon before Tauri's context macro reads it.
// PNG is RGBA, 32x32; ICO wraps that PNG for Windows development builds.
const PNG: &[u8] = &[137,80,78,71,13,10,26,10,0,0,0,13,73,72,68,82,0,0,0,32,0,0,0,32,8,6,0,0,0,115,122,122,244,0,0,0,189,73,68,65,84,120,218,229,151,193,17,2,49,12,3,47,91,201,53,64,17,12,181,240,162,158,123,81,11,181,193,139,247,69,178,60,25,6,55,160,181,99,57,246,216,47,215,247,182,48,216,22,199,239,3,220,30,207,117,0,95,241,10,4,169,204,93,8,146,101,119,32,72,191,185,10,65,71,195,41,16,84,197,95,199,189,4,65,66,188,2,65,42,115,23,130,100,217,29,8,82,226,46,4,73,113,7,130,180,184,10,65,135,184,2,65,210,211,78,53,73,15,22,181,154,116,76,55,229,41,73,217,201,237,35,146,158,118,154,152,148,157,92,7,145,176,83,197,190,67,185,11,20,39,204,206,14,18,131,165,50,184,228,149,204,253,140,162,75,169,250,29,183,172,229,179,11,73,235,97,114,182,146,205,196,248,251,235,248,3,148,52,127,119,33,195,125,249,0,0,0,0,73,69,78,68,174,66,96,130];
fn main() {
    // Match the helpers to the Studio binary, not the user's mutable workspace.
    // Packaging stages pipeline-payload before cargo; development uses the checkout.
    let manifest=std::path::PathBuf::from(std::env::var_os("CARGO_MANIFEST_DIR").unwrap());
    let out=std::path::PathBuf::from(std::env::var_os("OUT_DIR").unwrap());
    for (folder, name) in [
        ("ai3d", "studio_model_hub.py"),
        ("ai3d", "studio_runtime_releases.py"),
        ("ai3d", "studio_resources.py"),
        ("scripts", "stage-content-release.py"),
        ("tools/unreal", "import_world_library.py"),
        ("tools/unreal", "terrain_viewer.py"),
        ("tools/unreal", "world_scene_pages.py"),
    ] {
        let bundled=manifest.join("pipeline-payload").join(folder).join(name);
        let checkout=manifest.join("../../..").join(folder).join(name);
        println!("cargo:rerun-if-changed={}",bundled.display());
        println!("cargo:rerun-if-changed={}",checkout.display());
        let source=if bundled.is_file(){bundled}else{checkout};
        std::fs::copy(&source,out.join(name)).unwrap_or_else(|e|panic!("Cannot embed {}: {e}",source.display()));
    }
    let dir = std::path::PathBuf::from(std::env::var_os("CARGO_MANIFEST_DIR").unwrap()).join("icons");
    std::fs::create_dir_all(&dir).expect("Create icon directory");
    let png = dir.join("icon.png");
    if !png.exists() { std::fs::write(&png, PNG).expect("Write Studio icon"); }
    let ico = dir.join("icon.ico");
    if !ico.exists() {
        let mut bytes = vec![0,0,1,0,1,0,32,32,0,0,1,0,32,0];
        bytes.extend_from_slice(&(PNG.len() as u32).to_le_bytes());
        bytes.extend_from_slice(&22u32.to_le_bytes());
        bytes.extend_from_slice(PNG);
        std::fs::write(&ico, bytes).expect("Write Studio Windows icon");
    }
    tauri_build::build();
}
