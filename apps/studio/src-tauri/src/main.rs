// Release installers are GUI applications on Windows. Keep debug builds console-enabled.
#![cfg_attr(all(windows, not(debug_assertions)), windows_subsystem = "windows")]

use serde::{Deserialize, Serialize};
use std::{env, fs, path::{Path, PathBuf}};
use tauri::Manager;
mod hardware;
mod dependencies;
mod managed_install;
mod workspace;
mod asset_library;
mod spacecraft;
mod industrial;
mod inference;
mod inference_runtime;
mod compute;
mod project_view;
mod world_import;
mod steam_discovery;
mod world_source;
mod character_jobs;
mod character_export;
mod character_qa;
mod inference_queue;
mod planetary;
mod publishing;
mod project_manager;

#[derive(Clone, Debug, Serialize, Deserialize)]
struct EngineBudget { ram_gib:f64, swap_gib:f64 }
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
struct EngineResources { qwen:EngineBudget, hunyuan:EngineBudget, paint:EngineBudget, blender:EngineBudget }
impl Default for EngineResources {
    fn default()->Self{
        Self{qwen:EngineBudget{ram_gib:10.0,swap_gib:1.0},hunyuan:EngineBudget{ram_gib:12.0,swap_gib:4.0},
            paint:EngineBudget{ram_gib:12.0,swap_gib:8.0},blender:EngineBudget{ram_gib:10.0,swap_gib:4.0}}
    }
}
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
struct Performance {
    ram_budget_gib: Option<f64>,
    vram_budget_gib: Option<f64>,
    allow_cpu_offload: bool,
    minimum_free_gib: f64,
    hardware_clamp: bool,
    system_ram_reserve_gib: f64,
    swap_budget_gib: Option<f64>,
    engine_resources: EngineResources,
}
impl Default for Performance {
    fn default() -> Self {
        Self { ram_budget_gib: None, vram_budget_gib: None, allow_cpu_offload: true, minimum_free_gib: 2.0, hardware_clamp:true, system_ram_reserve_gib:2.0, swap_budget_gib:None, engine_resources:EngineResources::default() }
    }
}
impl Performance {
    fn validate(&self) -> Result<(), String> {
        for (name,value) in [("RAM",self.ram_budget_gib),("VRAM",self.vram_budget_gib)] {
            if let Some(v)=value {
                if !v.is_finite() || !(0.25..=65536.0).contains(&v) {
                    return Err(format!("{name} budget must be between 0.25 and 65536 GiB, or automatic."));
                }
            }
        }
        if !self.system_ram_reserve_gib.is_finite() || !(0.5..=65536.0).contains(&self.system_ram_reserve_gib){
            return Err("System RAM reserve must be at least 0.5 GiB.".into());
        }
        if self.swap_budget_gib.is_some_and(|v|!v.is_finite()||!(0.0..=65536.0).contains(&v)){
            return Err("Swap budget must be nonnegative or automatic.".into());
        }
        for (name,b) in [("Qwen",&self.engine_resources.qwen),("Hunyuan",&self.engine_resources.hunyuan),("Paint3D",&self.engine_resources.paint),("Blender",&self.engine_resources.blender)]{
            if !b.ram_gib.is_finite()||!(0.25..=65536.0).contains(&b.ram_gib)||!b.swap_gib.is_finite()||!(0.0..=65536.0).contains(&b.swap_gib){
                return Err(format!("Invalid {name} RAM or swap budget."));
            }
        }
        if !self.minimum_free_gib.is_finite() || !(0.0..=65536.0).contains(&self.minimum_free_gib) {
            return Err("Storage reserve must be between 0 and 65536 GiB.".into());
        }
        Ok(())
    }
}
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
struct ImageGeneration {
    width: u32,
    height: u32,
    steps: u32,
    cfg_scale: f64,
    seed: u32,
    preview_mode: String,
    preview_interval: u32,
}
impl Default for ImageGeneration {
    fn default() -> Self {
        Self { width: 512, height: 768, steps: 16, cfg_scale: 2.5, seed: 42,
               preview_mode: "proj".into(), preview_interval: 2 }
    }
}
impl ImageGeneration {
    fn validate(&self) -> Result<(), String> {
        if [self.width,self.height].iter().any(|n| !(64..=2048).contains(n) || *n % 16 != 0) {
            return Err("Image width and height must be multiples of 16 between 64 and 2048.".into());
        }
        if !(1..=150).contains(&self.steps) {
            return Err("Sampling steps must be between 1 and 150.".into());
        }
        if !self.cfg_scale.is_finite() || !(0.0..=20.0).contains(&self.cfg_scale) {
            return Err("CFG scale must be between 0 and 20.".into());
        }
        if self.seed > 2147483647 {
            return Err("Seed must be between 0 and 2147483647.".into());
        }
        if !matches!(self.preview_mode.as_str(), "none"|"proj"|"tae"|"vae") {
            return Err("Unknown image preview mode.".into());
        }
        if !(1..=150).contains(&self.preview_interval) {
            return Err("Preview interval must be between 1 and 150 steps.".into());
        }
        Ok(())
    }
}
#[derive(Clone, Debug, Serialize, Deserialize)]
struct Settings {
    repository: String,
    #[serde(default)]
    last_project: Option<String>,
    #[serde(default)]
    performance: Performance,
    #[serde(default)]
    image_generation: ImageGeneration,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
struct CharacterDesign {
    name: String,
    positive_prompt: String,
    negative_prompt: String,
    generation: ImageGeneration,
}
const DESIGN_FILE: &str = "character_design.json";
impl CharacterDesign {
    fn validate(&self) -> Result<(), String> {
        validate_character_name(&self.name)?;
        if self.positive_prompt.trim().is_empty() || self.positive_prompt.len() > 32768 || self.negative_prompt.len() > 32768 {
            return Err("Enter a positive prompt; each prompt must be at most 32 KiB in UTF-8.".into());
        }
        self.generation.validate()
    }
}
fn validate_character_name(name: &str) -> Result<(), String> {
    let lower = name.to_ascii_lowercase();
    let reserved = ["architecture","unreal","eqemu","con","prn","aux","nul"];
    let numbered_device = lower.len() == 4 &&
        (lower.starts_with("com") || lower.starts_with("lpt")) &&
        matches!(lower.as_bytes()[3], b'0'..=b'9');
    if name.is_empty() || name.len() > 80 ||
        !name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_') ||
        reserved.contains(&lower.as_str()) || numbered_device {
        return Err("Use a unique character name of 1–80 letters, numbers, hyphens or underscores; reserved names are not allowed.".into());
    }
    Ok(())
}
fn read_character_design(root: &Path, name: &str) -> Result<CharacterDesign, String> {
    validate_character_name(name)?;
    let out = root.join("outputs").canonicalize().map_err(|e| e.to_string())?;
    let dir = out.join(name);
    if dir.canonicalize().map_err(|e| e.to_string())? != dir {
        return Err("Character draft must be a direct output directory, not a link.".into());
    }
    let file = dir.join(DESIGN_FILE);
    let meta = fs::symlink_metadata(&file).map_err(|e| e.to_string())?;
    if !meta.is_file() || meta.len() > 256 * 1024 {
        return Err("Invalid character design file.".into());
    }
    let bytes = fs::read(file).map_err(|e| e.to_string())?;
    let design: CharacterDesign = serde_json::from_slice(&bytes).map_err(|e| e.to_string())?;
    if design.name != name { return Err("Character design name does not match its directory.".into()); }
    design.validate()?;
    Ok(design)
}
fn write_character_design(root: &Path, design: &CharacterDesign, update: bool) -> Result<(), String> {
    use std::io::Write;
    design.validate()?;
    let output = root.join("outputs");
    fs::create_dir_all(&output).map_err(|e| e.to_string())?;
    let output = output.canonicalize().map_err(|e| e.to_string())?;
    let dir = output.join(&design.name);
    if update {
        read_character_design(root, &design.name)?;
        if dir.join(".studio-job.json").exists(){return Err("Generation has started; this design is locked to protect pipeline checkpoints.".into());}
        if ["01_reference.png","06_game.glb","07_rigged.glb","03_shape.glb","05_painted.glb"].iter().any(|file| dir.join(file).exists()) {
            return Err("This character already has generated assets; its draft cannot be overwritten here.".into());
        }
    } else {
        fs::create_dir(&dir).map_err(|e| format!("Cannot create character '{}': {e}. Choose an unused name.", design.name))?;
    }
    let result = (|| -> Result<(), String> {
        let mut tmp = tempfile::NamedTempFile::new_in(&dir).map_err(|e| e.to_string())?;
        serde_json::to_writer_pretty(tmp.as_file_mut(), design).map_err(|e| e.to_string())?;
        tmp.as_file_mut().write_all(b"\n").map_err(|e| e.to_string())?;
        tmp.as_file().sync_all().map_err(|e| e.to_string())?;
        if update { tmp.persist(dir.join(DESIGN_FILE)).map_err(|e| e.to_string())?; }
        else { tmp.persist_noclobber(dir.join(DESIGN_FILE)).map_err(|e| e.to_string())?; }
        Ok(())
    })();
    if result.is_err() && !update { let _ = fs::remove_dir(&dir); }
    result
}
#[tauri::command]
fn save_character_design(repository: String, design: CharacterDesign, update: bool) -> Result<CharacterDesign, String> {
    let root = checked_root(&repository)?;
    write_character_design(&root, &design, update)?;
    Ok(design)
}
#[tauri::command]
fn load_character_design(repository: String, name: String) -> Result<CharacterDesign, String> {
    read_character_design(&checked_root(&repository)?, &name)
}
#[derive(Debug, Serialize)]
struct Project {
    name: String,
    kind: &'static str,
    detail: &'static str,
    path: String,
    evidence: String,
    modified: u64,
    has_preview: bool,
    has_design: bool,
    character_complete: bool,
    viewer_available: bool,
}
#[derive(Serialize)]
struct Runtime {
    name: &'static str,
    location: Option<String>,
    detail: &'static str,
}
#[derive(Serialize)]
struct Inventory {
    projects: Vec<Project>,
    runtimes: Vec<Runtime>,
    warnings: Vec<String>,
}

fn default_settings() -> Settings {
    let home = env::var_os("HOME").or_else(|| env::var_os("USERPROFILE"))
        .map(PathBuf::from).unwrap_or_default();
    let cwd = env::current_dir().unwrap_or_default();
    let root = cwd.ancestors().find(|p| p.join("ai3d/cli.py").is_file())
        .map(Path::to_path_buf).unwrap_or_else(|| home.join("ai3d"));
    Settings { repository: root.to_string_lossy().into_owned(), last_project: None, performance: Performance::default(), image_generation: ImageGeneration::default() }
}
// Preserve canonical paths for filesystem operations, but render ordinary
// drive/UNC paths for people and subprocess compatibility.
fn display_path(path:&Path)->String{
    let value=path.to_string_lossy();
    #[cfg(windows)] {
        if let Some(s)=value.strip_prefix(r"\\?\UNC\"){return format!(r"\\{}",s);}
        if let Some(s)=value.strip_prefix(r"\\?\"){
            let b=s.as_bytes();
            if b.len()>=3&&b[0].is_ascii_alphabetic()&&b[1]==b':'&&b[2]==b'\\'{return s.to_owned();}
        }
    }
    value.into_owned()
}
fn checked_root(value: &str) -> Result<PathBuf, String> {
    let root = Path::new(value).canonicalize().map_err(|e| format!("Repository: {e}"))?;
    if !root.join("ai3d/cli.py").is_file() {
        return Err("Choose the AI3D repository directory (containing ai3d/cli.py).".into());
    }
    Ok(root)
}
fn settings_path(app: &tauri::AppHandle) -> Result<PathBuf, String> {
    Ok(app.path().app_config_dir().map_err(|e| e.to_string())?.join("settings.json"))
}
#[tauri::command]
fn load_settings(app: tauri::AppHandle) -> Result<Settings, String> {
    match fs::read(settings_path(&app)?) {
        Ok(bytes) => {
            let mut settings:Settings=serde_json::from_slice(&bytes).map_err(|e|format!("Settings: {e}"))?;
            settings.repository=display_path(Path::new(&settings.repository));
            Ok(settings)
        },
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(default_settings()),
        Err(e) => Err(e.to_string()),
    }
}
#[tauri::command]
fn save_settings(app: tauri::AppHandle, mut settings: Settings) -> Result<Settings, String> {
    settings.performance.validate()?;
    settings.image_generation.validate()?;
    settings.repository = display_path(&checked_root(&settings.repository)?);
    let path = settings_path(&app)?;
    let parent = path.parent().ok_or("Missing settings directory")?;
    fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    let tmp = path.with_extension("tmp");
    let data = serde_json::to_vec_pretty(&settings).map_err(|e| e.to_string())?;
    fs::write(&tmp, data).map_err(|e| e.to_string())?;
    fs::rename(&tmp, &path).map_err(|e| e.to_string())?;
    Ok(settings)
}

fn folders(parent: &Path, warnings: &mut Vec<String>) -> Vec<PathBuf> {
    let mut result = Vec::new();
    let entries = match fs::read_dir(parent) {
        Ok(entries) => entries,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return result,
        Err(e) => { warnings.push(format!("{}: {e}", parent.display())); return result; }
    };
    for (i, entry) in entries.enumerate() {
        if i >= 5000 {
            warnings.push(format!("{}: directory scan capped at 5000 entries", parent.display()));
            break;
        }
        match entry {
            Ok(e) if e.file_type().map(|t| t.is_dir()).unwrap_or(false) => result.push(e.path()),
            Ok(_) => {},
            Err(e) => warnings.push(e.to_string()),
        }
    }
    result.sort();
    result
}
fn add_project(projects: &mut Vec<Project>, path: &Path, kind: &'static str, detail: &'static str, evidence: &str) {
    let file = path.join(evidence);
    if !file.is_file() { return; }
    let modified = fs::metadata(&file).and_then(|m| m.modified()).ok()
        .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok()).map(|d| d.as_secs()).unwrap_or(0);
    projects.push(Project {
        name: path.file_name().unwrap_or_default().to_string_lossy().into_owned(),
        kind, detail, path: path.to_string_lossy().into_owned(), evidence: evidence.into(), modified,
        has_preview: project_view::preview_exists(path), has_design: kind=="Characters" && path.join(DESIGN_FILE).is_file(),
        character_complete:kind=="Characters" && character_jobs::character_complete(path), viewer_available:false,
    });
}
fn world_index(path: &Path) -> bool {
    if planetary::recognized(path) { return true; }
    let index = path.join("index.json");
    // Parse bounded metadata only; never load geometry on the home page.
    if !fs::metadata(&index).map(|m| m.len() <= 32 * 1024 * 1024).unwrap_or(false) { return false; }
    let Ok(bytes) = fs::read(index) else { return false; };
    let Ok(value) = serde_json::from_slice::<serde_json::Value>(&bytes) else { return false; };
    value.get("schema").and_then(|v| v.as_str()) == Some("ai3d.world-preview-pages.v1")
        && path.join("pages").is_dir() && path.join("meshes").is_dir()
}
fn discover(root: &Path) -> (Vec<Project>, Vec<String>) {
    let out = root.join("outputs");
    let mut projects = Vec::new();
    let mut warnings = Vec::new();
    for path in folders(&out, &mut warnings) {
        for (file, detail) in [("07_rigged.glb", "Rigged character"), ("06_game.glb", "Game mesh"),
            ("05_painted.glb", "Textured mesh"), ("03_shape.glb", "Generated shape"), ("01_reference.png", "Reference image"), (DESIGN_FILE, "Character draft")] {
            if path.join(file).is_file() {
                add_project(&mut projects, &path, "Characters", detail, file);
                break;
            }
        }
    }
    let arch = out.join("architecture");
    for path in folders(&arch, &mut warnings) {
        if path.join("modules").is_dir() { add_project(&mut projects, &path, "Architecture", "Module kit", "manifest.json"); }
    }
    for (folder, evidence, detail) in [("buildings", "building.glb", "Building"),
        ("families", "family.json", "Building family"), ("settlements", "layout.json", "Settlement layout"),
        ("game_packs", "pack.json", "Game asset pack")] {
        for path in folders(&arch.join(folder), &mut warnings) {
            add_project(&mut projects, &path, "Architecture", detail, evidence);
        }
    }
    for path in folders(&out.join("unreal"), &mut warnings) {
        if planetary::recognized(&path) { add_project(&mut projects, &path, "Worlds", "Planetary terrain", "index.json"); }
        else if world_index(&path) { add_project(&mut projects, &path, "Worlds", "World page library", "index.json"); }
    }
    for path in folders(&out.join("eqemu"), &mut warnings) {
        let file = format!("{}.eqg", path.file_name().unwrap_or_default().to_string_lossy());
        add_project(&mut projects, &path, "Exports", "EQG archive", &file);
    }
    for p in &mut projects{if p.kind=="Worlds"{p.viewer_available=project_view::viewer_available(root,Path::new(&p.path));}}
    projects.sort_by(|a,b| b.modified.cmp(&a.modified).then_with(|| a.path.cmp(&b.path)));
    (projects, warnings)
}
fn locate(names: &[&str], candidates: &[PathBuf]) -> Option<String> {
    let explicit = candidates.iter().find(|p| p.is_file()).cloned();
    let found = explicit.or_else(|| {
        let paths = env::var_os("PATH")?;
        for dir in env::split_paths(&paths) {
            for name in names {
                let p = dir.join(name);
                if p.is_file() { return Some(p); }
                #[cfg(windows)] {
                    let p = dir.join(format!("{name}.exe"));
                    if p.is_file() { return Some(p); }
                }
            }
        }
        None
    });
    found.map(|p| p.to_string_lossy().into_owned())
}
fn runtimes(root: &Path) -> Vec<Runtime> {
    let home = env::var_os("HOME").or_else(|| env::var_os("USERPROFILE")).map(PathBuf::from).unwrap_or_default();
    let entries = [
        ("Python", vec!["python3","python"], vec![], "Core processing"),
        ("Blender", vec!["blender"], vec![home.join("opt/blender-4.5.17-linux-x64/blender")], "Mesh and rigging"),
        ("NVIDIA utilities", vec!["nvidia-smi"], vec![], "GPU utility (not a CUDA compatibility test)"),
        ("stable-diffusion.cpp", vec!["sd-cli"], vec![root.join("stable-diffusion.cpp/build/bin/sd-cli")], "Image generation"),
        ("Hunyuan3D", vec![], vec![root.join("Hunyuan3D-2/.venv/bin/python")], "Separate Python environment"),
        ("Paint3D", vec![], vec![root.join("AiGameKit/Paint3D/.venv/bin/python")], "Separate Python environment"),
        (".NET", vec!["dotnet"], vec![], "Unreal interchange"),
        ("Native EQG writer", vec![], vec![root.join("ai3d/export/eqemu/native.py")], "Compiler source"),
        ("Wine", vec!["wine"], vec![], "Optional EQGZI compatibility"),
    ];
    entries.into_iter().map(|(name,names,paths,detail)| Runtime {
        name, location: locate(&names, &paths), detail,
    }).collect()
}
#[tauri::command]
async fn scan_workspace(repository: String) -> Result<Inventory, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let root = checked_root(&repository)?;
        let (projects, warnings) = discover(&root);
        Ok(Inventory { projects, runtimes: runtimes(&root), warnings })
    }).await.map_err(|e| e.to_string())?
}

// Serialize registry changes and downloads; never expose an arbitrary command runner.
static MODEL_HUB_LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());
#[tauri::command]
async fn browse_model_cache(app:tauri::AppHandle)->Result<Option<String>,String>{
    use tauri_plugin_dialog::DialogExt;
    tauri::async_runtime::spawn_blocking(move||{
        let Some(folder)=app.dialog().file().set_title("Choose Hugging Face model cache directory").blocking_pick_folder() else{return Ok(None);};
        let path=folder.into_path().map_err(|e|e.to_string())?;
        if !path.is_absolute()||!path.is_dir(){return Err("Choose an existing absolute directory.".into());}
        Ok(Some(display_path(&path)))
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
async fn browse_model_weight(app:tauri::AppHandle,suffix:String)->Result<Option<String>,String>{
    use tauri_plugin_dialog::DialogExt;
    let extension=match suffix.as_str(){".gguf"=>"gguf",".safetensors"=>"safetensors",_=>return Err("Unsupported model file type".into())};
    tauri::async_runtime::spawn_blocking(move||{
        let selected=app.dialog().file().set_title("Locate existing model weights")
            .add_filter("Model weights",&[extension]).blocking_pick_file();
        let Some(file)=selected else{return Ok(None);};
        let path=file.into_path().map_err(|e|e.to_string())?;
        if !path.is_absolute()||!path.is_file()||!path.extension().and_then(|s|s.to_str()).map(|s|s.eq_ignore_ascii_case(extension)).unwrap_or(false){
            return Err(format!("Choose an existing .{extension} file."));
        }
        Ok(Some(display_path(&path)))
    }).await.map_err(|e|e.to_string())?
}

#[tauri::command]
async fn model_hub(app: tauri::AppHandle, repository: String, mut request: serde_json::Value) -> Result<serde_json::Value, String> {
    if request.get("action").and_then(|v|v.as_str()) == Some("discover_pipeline") {
        let settings=load_settings(app.clone())?;
        settings.performance.validate()?;
        // Reuse the same native inventory as Settings / Hardware. Do not trust
        // frontend-provided capacity, or sum shared VRAM and swap.
        let hw=hardware::hardware_snapshot(app.clone()).await?;
        request["hardware"]=serde_json::to_value(hw).map_err(|e|e.to_string())?;
        request["performance"]=serde_json::to_value(&settings.performance).map_err(|e|e.to_string())?;
    }
    if request.get("action").and_then(|v|v.as_str()) == Some("download") {
        let settings=load_settings(app.clone())?;
        settings.performance.validate()?;
        request["minimum_free_gib"] = serde_json::json!(settings.performance.minimum_free_gib);
    }
    tauri::async_runtime::spawn_blocking(move || {
        use std::{io::Write, process::{Command, Stdio}};
        let _guard = MODEL_HUB_LOCK.try_lock().map_err(|_| "Another Model Hub operation is running.")?;
        let root = checked_root(&repository)?;
        let python=dependencies::model_hub_python(&app,&root)?;
        let root_path=display_path(&root);
        let helper=concat!(include_str!(concat!(env!("OUT_DIR"),"/studio_resources.py")),"\n",include_str!(concat!(env!("OUT_DIR"),"/studio_model_hub.py")));
        let request_bytes = serde_json::to_vec(&request).map_err(|e| e.to_string())?;
        if request_bytes.len() > 65536 { return Err("Model Hub request too large".into()); }
        // Keep the trusted embedded source off the Windows command line
        // (CreateProcess has a finite UTF-16 command-line length).
        let input=serde_json::to_vec(&serde_json::json!({"source":helper,"request":request})).map_err(|e|e.to_string())?;
        let bootstrap=r#"import io,json,sys; payload=json.load(sys.stdin); sys.stdin=io.StringIO(json.dumps(payload["request"])); exec(compile(payload["source"], "<embedded model hub>", "exec"), {"__name__":"__main__"})"#;
        let mut cmd=Command::new(python);
        cmd.args(["-I","-X","utf8","-c",bootstrap]).current_dir(root_path)
            .env("PYTHONUTF8","1").env("HF_HUB_DISABLE_PROGRESS_BARS","1");
        #[cfg(windows)] {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(0x08000000);
        }
        let mut child=cmd
            .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped())
            .spawn().map_err(|e| format!("Model Hub: {e}"))?;
        let written = child.stdin.take().ok_or("Model Hub stdin unavailable")
            .and_then(|mut stdin| stdin.write_all(&input).map_err(|_| "Model Hub input failed"));
        if let Err(e) = written { let _ = child.kill(); let _ = child.wait(); return Err(e.into()); }
        let output = child.wait_with_output().map_err(|e| e.to_string())?;
        if !output.status.success() {
            let stderr = String::from_utf8_lossy(&output.stderr);
            return Err(stderr.chars().take(1800).collect());
        }
        serde_json::from_slice(&output.stdout).map_err(|e| format!("Invalid Model Hub result: {e}"))
    }).await.map_err(|e| e.to_string())?
}

fn main() {
    if std::env::args().nth(1).as_deref()==Some("--compute-probe"){
        compute::child_main();
        return;
    }
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .setup(|app|{inference_queue::start(app.handle().clone());Ok(())})
        .invoke_handler(tauri::generate_handler![character_export::save_creator_glb, industrial::industrial_list, industrial::industrial_save, industrial::industrial_store_preview, industrial::industrial_export, industrial::industrial_ai_plan, industrial::industrial_concept, industrial::industrial_mesh, industrial::industrial_texture, industrial::industrial_media, spacecraft::spacecraft_list, spacecraft::spacecraft_save, spacecraft::spacecraft_delete, spacecraft::spacecraft_store_preview, spacecraft::spacecraft_ai_plan, inference::spacecraft_visual_review, project_manager::project_manager_snapshot, project_manager::project_manager_update, project_manager::project_manager_browse, project_manager::project_release_pick, project_manager::project_prepare_release, project_manager::project_release_action, publishing::publishing_sources, publishing::save_publishing_source, publishing::remove_publishing_source, publishing::test_publishing_source, load_settings, save_settings, save_character_design, load_character_design, character_jobs::start_character_job, inference_queue::inference_queue_snapshot, inference_queue::inference_queue_action, character_jobs::cancel_character_job, character_jobs::character_library_action, character_jobs::character_jobs_snapshot, character_qa::character_qa_inspect, character_qa::character_qa_repair, character_qa::character_qa_revisions, character_qa::character_qa_cancel, scan_workspace, asset_library::asset_geometry_list, asset_library::asset_geometry_save, asset_library::semantic_batch_auto, asset_library::semantic_batch_propose, asset_library::semantic_batch_save, asset_library::semantic_asset_list, asset_library::semantic_asset_propose, asset_library::semantic_asset_save, asset_library::list_registered_assets, asset_library::register_kit_asset, asset_library::list_asset_kits, asset_library::import_asset_zip, asset_library::read_kit_preview_file, model_hub, browse_model_weight, browse_model_cache, hardware::hardware_snapshot, hardware::hardware_cached, dependencies::dependencies_cached, dependencies::dependencies_snapshot, dependencies::configure_dependency, dependencies::install_python_package, dependencies::managed_install_plan, dependencies::install_managed_runtime, dependencies::runtime_releases, workspace::initialize_workspace, dependencies::browse_dependency, dependencies::browse_install_location, dependencies::save_install_location, inference::inference_snapshot, inference::inference_preference, inference::save_inference_preference, inference::model_capabilities_cached, inference::detect_model_capability, inference::test_provider_model, inference::test_managed_model, compute::compute_snapshot, world_import::import_world_atlas, planetary::import_planetary_world, planetary::planetary_preview, planetary::planetary_globe, planetary::planetary_zone, planetary::planetary_gateway_site, planetary::planetary_regional_scene, planetary::regional_sources::planetary_regional_sources_status, planetary::regional_sources::planetary_import_regional_sources, planetary::zone_registry::planetary_draft_status, planetary::zone_registry::planetary_register_draft, planetary::zone_registry::planetary_terrain_tiles, planetary::zone_registry::planetary_register_terrain_tile, planetary::scene_export::planetary_save_export, project_view::archive_world_project, project_view::list_archived_worlds, project_view::archived_world_action, project_view::project_thumbnail, project_view::choose_project_preview, project_view::open_world_viewer, project_view::stop_world_viewer, project_view::project_assets, project_view::read_project_asset, project_view::project_geometry, steam_discovery::scan_steam_games, steam_discovery::browse_steam_library, world_source::scan_game_assets, world_source::scan_game_maps, world_source::prepare_unreal_adapter])
        .build(tauri::generate_context!())
        .expect("Unable to start AI3D Studio")
        .run(|_,event|{if matches!(event,tauri::RunEvent::Exit){industrial::stop_on_exit();inference_runtime::stop_on_exit();inference_queue::stop_on_exit();project_view::stop_on_exit();character_jobs::stop_on_exit();character_qa::stop_on_exit();}});
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn character_design_create_reopen_and_protect_existing_outputs() {
        let tmp = tempfile::tempdir().unwrap();
        let root = tmp.path();
        let mut draft = CharacterDesign { name: "pilot_v1".into(), positive_prompt: "A pilot.".into(),
            negative_prompt: "Extra limbs.".into(), generation: ImageGeneration::default() };
        write_character_design(root, &draft, false).unwrap();
        assert_eq!(read_character_design(root, "pilot_v1").unwrap().positive_prompt, "A pilot.");
        assert!(write_character_design(root, &draft, false).is_err());
        let (projects, _) = discover(root);
        assert_eq!(projects[0].detail, "Character draft");
        draft.positive_prompt = "A new pilot.".into();
        write_character_design(root, &draft, true).unwrap();
        assert_eq!(read_character_design(root, "pilot_v1").unwrap().positive_prompt, "A new pilot.");
        fs::write(root.join("outputs/pilot_v1/01_reference.png"), "image").unwrap();
        assert!(write_character_design(root, &draft, true).is_err());
        let (projects, _) = discover(root);
        assert_eq!(projects[0].detail, "Reference image");
        for name in ["../pilot","architecture","CON","LPT1",""] {
            draft.name=name.into();
            assert!(write_character_design(root, &draft, false).is_err());
        }
    }
    #[test]
    fn character_completion_requires_full_checkpoint_and_rig(){
        let tmp=tempfile::tempdir().unwrap();
        let root=tmp.path();
        let design=CharacterDesign{name:"pilot".into(),positive_prompt:"A pilot.".into(),negative_prompt:"".into(),generation:ImageGeneration::default()};
        write_character_design(root,&design,false).unwrap();
        let dir=root.join("outputs/pilot");
        let complete=|root:&Path|discover(root).0.into_iter().find(|p|p.name=="pilot").unwrap().character_complete;
        assert!(!complete(root));
        fs::write(dir.join("07_rigged.glb"),b"glTF").unwrap();
        assert!(!complete(root));
        let mut state=serde_json::json!({"name":"pilot","phase":"running","stage":"report","completed":["reference","views","cutout","shape","paint-mesh","paint","texture-views","game","rig"]});
        let save=|v:&serde_json::Value|fs::write(dir.join(".studio-job.json"),serde_json::to_vec(v).unwrap()).unwrap();
        save(&state);assert!(!complete(root));
        state["phase"]=serde_json::json!("failed");save(&state);assert!(!complete(root));
        state["phase"]=serde_json::json!("completed");save(&state);assert!(!complete(root));
        state["completed"].as_array_mut().unwrap().push(serde_json::json!("report"));
        save(&state);assert!(complete(root));
        fs::write(dir.join("07_rigged.glb"),b"").unwrap();assert!(!complete(root));
        fs::remove_file(dir.join("07_rigged.glb")).unwrap();assert!(!complete(root));
    }
    #[test]
    fn performance_resource_policy_migrates_and_validates(){
        let old:Performance=serde_json::from_str(r#"{"ram_budget_gib":10,"allow_cpu_offload":true}"#).unwrap();
        assert!(old.hardware_clamp);
        assert_eq!(old.engine_resources.paint.swap_gib,8.0);
        assert_eq!(old.ram_budget_gib,Some(10.0));
        assert!(old.validate().is_ok());
        let mut p=old.clone();p.engine_resources.paint.swap_gib=-1.0;assert!(p.validate().is_err());
        let mut p=old;p.system_ram_reserve_gib=0.0;assert!(p.validate().is_err());
    }
    #[test]
    fn image_generation_defaults_migrate_existing_settings() {
        let old:Settings=serde_json::from_str(r#"{"repository":"ai3d"}"#).unwrap();
        assert_eq!(old.image_generation.preview_mode,"proj");
        assert_eq!(old.image_generation.preview_interval,2);
        assert_eq!(old.image_generation.width,512);
        assert!(old.image_generation.validate().is_ok());
        let saved=serde_json::to_string(&old).unwrap();
        let restored:Settings=serde_json::from_str(&saved).unwrap();
        assert_eq!(restored.image_generation.height,768);
    }
    #[test]
    fn image_generation_rejects_invalid_settings() {
        let mut g=ImageGeneration::default();
        g.preview_interval=0;assert!(g.validate().is_err());
        g.preview_interval=2;g.preview_mode="bad".into();assert!(g.validate().is_err());
        g.preview_mode="none".into();g.width=513;assert!(g.validate().is_err());
        g.width=512;g.cfg_scale=f64::NAN;assert!(g.validate().is_err());
    }
    #[cfg(windows)]
    #[test]
    fn ordinary_windows_paths_for_display(){
        assert_eq!(display_path(Path::new(r"\\?\H:\AISystem\Tools\Ai3D")),r"H:\AISystem\Tools\Ai3D");
        assert_eq!(display_path(Path::new(r"\\?\UNC\host\share\ai3d")),r"\\host\share\ai3d");
    }
    #[test]
    fn discovers_only_recognized_local_outputs() {
        let root = env::temp_dir().join(format!("ai3d-studio-test-{}-{}", std::process::id(),
            std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()));
        let paths = ["outputs/mara/07_rigged.glb", "outputs/mara/06_game.glb",
            "outputs/architecture/families/gateway/family.json", "outputs/eqemu/test/test.eqg",
            "outputs/unrelated/random.json"];
        for file in paths {
            let p = root.join(file);
            fs::create_dir_all(p.parent().unwrap()).unwrap();
            fs::write(p, "").unwrap();
        }
        let world = root.join("outputs/unreal/world");
        fs::create_dir_all(world.join("pages")).unwrap();
        fs::create_dir_all(world.join("meshes")).unwrap();
        fs::write(world.join("index.json"), r#"{"schema":"ai3d.world-preview-pages.v1"}"#).unwrap();
        let (projects, warnings) = discover(&root);
        fs::remove_dir_all(root).unwrap();
        assert!(warnings.is_empty());
        assert_eq!(projects.len(), 4);
        assert!(projects.iter().any(|p| p.kind=="Worlds"));
        assert!(projects.iter().any(|p| p.name=="mara" && p.evidence=="07_rigged.glb"));
        assert!(!projects.iter().any(|p| p.name=="unrelated"));
    }
}
