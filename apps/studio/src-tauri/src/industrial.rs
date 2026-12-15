//! IE-001: project-scoped industrial equipment design and local preview artifact.
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use tauri_plugin_dialog::DialogExt;
use std::{fs, io::{Read, Write}, path::{Path, PathBuf}, sync::Mutex};

static LOCK: Mutex<()> = Mutex::new(());
const LIMIT: u64 = 1024 * 1024;

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Design {
    schema: String,
    id: String,
    project_id: String,
    runtime_id: String,
    name: String,
    kind: String,
    dimensions_m: [f64; 3],
    interaction_m: [f64; 3],
    interaction_radius_m: f64,
    color: String,
    #[serde(default, skip_serializing_if = "String::is_empty")]
    prompt: String,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    parts: Vec<Part>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Part {
    name: String,
    shape: String,
    size_m: [f64; 3],
    center_m: [f64; 3],
    rotation_deg: [f64; 3],
    color: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct EquipmentPlan {
    name: String,
    dimensions_m: [f64; 3],
    parts: Vec<Part>,
}

// Use the same conservative XYZ-rotated primitive bounds for fitting and validation.
fn part_half_extents(p: &Part) -> Result<[f64;3], String> {
    if p.name.trim().is_empty() || p.name.len() > 80 || p.name.chars().any(char::is_control)
        || !matches!(p.shape.as_str(), "box" | "cylinder" | "sphere" | "cone")
        || p.color.len()!=7 || !p.color.starts_with('#') || !p.color.as_bytes()[1..].iter().all(|b| b.is_ascii_hexdigit())
        || !p.size_m.iter().all(|x| (0.002..=30.0).contains(x))
        || !p.center_m.iter().all(|x| x.is_finite() && x.abs() <= 60.0)
        || !p.rotation_deg.iter().all(|x| (-180.0..=180.0).contains(x)) {
        return Err("Invalid generated geometry part.".into());
    }
    let [x,y,z] = p.rotation_deg.map(f64::to_radians);
    let (a,b) = (x.cos(),x.sin()); let (c,e) = (y.cos(),y.sin()); let (f,g) = (z.cos(),z.sin());
    let r = [[c*f,-c*g,e],[a*g+b*f*e,a*f-b*g*e,-b*c],[b*g-a*f*e,b*f+a*g*e,a*c]];
    Ok(std::array::from_fn(|i| (0..3).map(|j| r[i][j].abs()*p.size_m[j]/2.0).sum::<f64>()))
}

fn validate_parts(d: &Design) -> Result<(), String> {
    if d.prompt.len() > 4000 || d.parts.len() > 24 || (d.kind == "custom" && d.parts.is_empty()) {
        return Err("Generate a custom model first; maximum 24 parts and 4000 prompt bytes.".into());
    }
    let [w,h,l] = d.dimensions_m;
    let limits = [w/2.0,h/2.0,l/2.0];
    for p in &d.parts {
        let half = part_half_extents(p)?;
        for i in 0..3 {
            let center = p.center_m[i] - if i==1 {h/2.0} else {0.0};
            if center.abs()+half[i] > limits[i]+0.0001 {
                return Err(format!("Part {} exceeds the declared model envelope on axis {}.",p.name,i));
            }
        }
    }
    Ok(())
}

// The LLM supplies an assembly, not trusted geometry calculations. Fit the
// complete assembly as one rigidly translated, uniformly scaled group.
// Never clamp individual pieces, which would alter their relative placement.
fn fit_generated_parts(dimensions: [f64;3], parts: &mut [Part]) -> Result<(), String> {
    if !dimensions.iter().all(|v| (0.05..=30.0).contains(v)) || parts.is_empty() || parts.len()>24 {
        return Err("Invalid generated dimensions or part count.".into());
    }
    let mut min = [f64::INFINITY;3];
    let mut max = [f64::NEG_INFINITY;3];
    for p in parts.iter() {
        let half = part_half_extents(p)?;
        for i in 0..3 {
            min[i] = min[i].min(p.center_m[i]-half[i]);
            max[i] = max[i].max(p.center_m[i]+half[i]);
        }
    }
    let span: [f64;3] = std::array::from_fn(|i| max[i]-min[i]);
    if span.iter().any(|v| !v.is_finite() || *v<=0.0) {
        return Err("Invalid generated assembly bounds.".into());
    }
    // Preserve the requested envelope; only shrink when needed. A large
    // mismatch indicates a malformed plan, not a reasonable fit correction.
    let scale = (0..3).map(|i| dimensions[i]/span[i]).fold(1.0_f64,f64::min);
    if !scale.is_finite() || scale < 0.25 {
        return Err("Generated geometry is more than four times the requested envelope; regenerate.".into());
    }
    let origin = [(min[0]+max[0])/2.0,min[1],(min[2]+max[2])/2.0];
    for p in parts.iter_mut() {
        for i in 0..3 {
            p.center_m[i] = (p.center_m[i]-origin[i])*scale;
            p.size_m[i] *= scale;
        }
    }
    Ok(())
}

#[derive(Debug, PartialEq, Serialize, Deserialize)]
struct Artifact {
    schema: String,
    project_id: String,
    design_id: String,
    runtime_id: String,
    facility_kind: String,
    design_sha256: String,
    glb_sha256: String,
    glb_bytes: usize,
    collision_center_m: [f64; 3],
    collision_size_m: [f64; 3],
    interaction_m: [f64; 3],
    interaction_radius_m: f64,
    coordinate_convention: String,
    commissioned: bool,
}

fn validate(d: &Design, project: &str) -> Result<(), String> {
    if d.schema != "ai3d.industrial_design.v1" || d.project_id != project
        || !super::project_manager::valid_id(&d.id)
        || !super::project_manager::valid_id(&d.runtime_id)
        || !matches!(d.kind.as_str(), "refinery" | "research_bench" | "fabricator" | "equipment_locker" | "territorial_claim" | "custom")
        || d.name.trim().is_empty() || d.name.chars().count() > 100
        || d.name.chars().any(char::is_control)
        || !d.dimensions_m.iter().all(|v| (0.05..=30.0).contains(v))
        || !(0.25..=5.0).contains(&d.interaction_radius_m)
        || d.color.len() != 7 || !d.color.starts_with('#')
        || !d.color.as_bytes()[1..].iter().all(|b| b.is_ascii_hexdigit())
    {
        return Err("Invalid industrial equipment specification.".into());
    }
    let [w,h,l] = d.dimensions_m;
    let [x,y,z] = d.interaction_m;
    // The initial generator uses a conservative full-envelope collider.
    // Interaction must be outside it and near the machine, on its front.
    if !x.is_finite() || !y.is_finite() || !z.is_finite()
        || x.abs() > w / 2.0 || y < 0.0 || y > h
        || z < l / 2.0 + 0.1 || z > l / 2.0 + 5.0 {
        return Err("Interaction point must be in front of the machine, outside its collision envelope.".into());
    }
    validate_parts(d)
}

fn directory(root: &Path, project: &str) -> Result<PathBuf, String> {
    let parent = super::project_manager::active_design_directory(root, project)?;
    let dir = parent.join("industrial");
    match fs::create_dir(&dir) {
        Ok(()) => (),
        Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => (),
        Err(e) => return Err(e.to_string()),
    }
    let meta = fs::symlink_metadata(&dir).map_err(|e| e.to_string())?;
    if !meta.is_dir() || meta.file_type().is_symlink()
        || dir.canonicalize().map_err(|e| e.to_string())? != dir {
        return Err("Unsafe industrial design directory.".into());
    }
    Ok(dir)
}

fn read(path: &Path, project: &str) -> Result<Design, String> {
    let meta = fs::symlink_metadata(path).map_err(|e| e.to_string())?;
    if !meta.is_file() || meta.file_type().is_symlink() || meta.len() > LIMIT {
        return Err("Unsafe industrial metadata.".into());
    }
    let mut bytes = Vec::new();
    fs::File::open(path).map_err(|e| e.to_string())?.take(LIMIT + 1)
        .read_to_end(&mut bytes).map_err(|e| e.to_string())?;
    if bytes.len() as u64 > LIMIT { return Err("Industrial metadata too large.".into()); }
    let design: Design = serde_json::from_slice(&bytes).map_err(|e| e.to_string())?;
    validate(&design, project)?;
    if path.file_stem().and_then(|s| s.to_str()) != Some(design.id.as_str()) {
        return Err("Industrial design filename mismatch.".into());
    }
    Ok(design)
}

fn list(dir: &Path, project: &str) -> Result<Vec<Design>, String> {
    let mut rows = Vec::new();
    for entry in fs::read_dir(dir).map_err(|e| e.to_string())? {
        let path = entry.map_err(|e| e.to_string())?.path();
        if path.extension().and_then(|v| v.to_str()) != Some("json")
            || path.file_name().and_then(|v| v.to_str()).is_some_and(|v| v.ends_with(".preview-manifest.json")) {
            continue;
        }
        if rows.len() >= 2000 { return Err("Industrial design limit reached.".into()); }
        rows.push(read(&path, project)?);
    }
    rows.sort_by(|a,b| a.name.cmp(&b.name));
    Ok(rows)
}

fn write_atomic(path: &Path, bytes: &[u8], update: bool) -> Result<(), String> {
    match fs::symlink_metadata(path) {
        Ok(m) if !m.is_file() || m.file_type().is_symlink() => return Err("Unsafe output destination.".into()),
        Ok(_) if !update => return Err("Output already exists.".into()),
        Ok(_) => (),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => (),
        Err(e) => return Err(e.to_string()),
    }
    let parent = path.parent().ok_or("Missing output directory.")?;
    let mut temp = tempfile::NamedTempFile::new_in(parent).map_err(|e| e.to_string())?;
    temp.write_all(bytes).map_err(|e| e.to_string())?;
    temp.as_file().sync_all().map_err(|e| e.to_string())?;
    if update { temp.persist(path).map_err(|e| e.to_string())?; }
    else { temp.persist_noclobber(path).map_err(|e| e.to_string())?; }
    Ok(())
}

fn save(dir: &Path, project: &str, d: Design, update: bool) -> Result<Design, String> {
    validate(&d, project)?;
    let path = dir.join(format!("{}.json", d.id));
    if update {
        let previous = read(&path, project)?;
        if previous.runtime_id != d.runtime_id || previous.kind != d.kind {
            return Err("Runtime identity and facility kind cannot change after creation.".into());
        }
    }
    let rows = list(dir, project)?;
    if rows.iter().any(|r| r.id != d.id && r.runtime_id == d.runtime_id) {
        return Err("Industrial runtime ID already exists in this project.".into());
    }
    if !update && rows.len() >= 2000 { return Err("Industrial design limit reached.".into()); }
    write_atomic(&path, &serde_json::to_vec_pretty(&d).map_err(|e| e.to_string())?, update)?;
    Ok(d)
}

fn digest(bytes: &[u8]) -> String { format!("{:x}", Sha256::digest(bytes)) }

fn preview_artifact(dir: &Path, project: &str, design: &Design, bytes: &[u8]) -> Result<Artifact, String> {
    validate(design, project)?;
    let saved = read(&dir.join(format!("{}.json", design.id)), project)?;
    if &saved != design { return Err("Saved design changed; regenerate the preview.".into()); }
    artifact_for(project, &saved, bytes)
}

fn artifact_for(project: &str, saved: &Design, bytes: &[u8]) -> Result<Artifact, String> {
    validate(saved, project)?;
    super::spacecraft::validate_preview_glb(bytes)?;
    let [w,h,l] = saved.dimensions_m;
    let manifest = Artifact {
        schema: "ai3d.industrial_preview.v1".into(), project_id: project.into(),
        design_id: saved.id.clone(), runtime_id: saved.runtime_id.clone(), facility_kind: saved.kind.clone(),
        design_sha256: digest(&serde_json::to_vec(saved).map_err(|e| e.to_string())?),
        glb_sha256: digest(bytes), glb_bytes: bytes.len(),
        collision_center_m: [0.0,h/2.0,0.0], collision_size_m: [w,h,l],
        interaction_m: saved.interaction_m, interaction_radius_m: saved.interaction_radius_m,
        coordinate_convention: "metres; Y up; ground origin; front +Z".into(), commissioned: false,
    };
    Ok(manifest)
}

fn store_preview(dir: &Path, project: &str, design: &Design, bytes: &[u8]) -> Result<String, String> {
    let manifest = preview_artifact(dir, project, design, bytes)?;
    let path = dir.join(format!("{}.preview.glb", design.id));
    let manifest_path = dir.join(format!("{}.preview-manifest.json", design.id));
    // If interrupted between files, the old manifest digest cannot validate the new bytes.
    write_atomic(&path, bytes, true)?;
    write_atomic(&manifest_path, &serde_json::to_vec_pretty(&manifest).map_err(|e| e.to_string())?, true)?;
    Ok(super::display_path(&path))
}

fn root(app: tauri::AppHandle, repository: &str) -> Result<PathBuf, String> {
    let root = super::checked_root(&super::load_settings(app)?.repository)?;
    if super::checked_root(repository)? != root { return Err("Workspace changed.".into()); }
    Ok(root)
}

#[tauri::command]
pub async fn industrial_list(app: tauri::AppHandle, repository: String, project_id: String) -> Result<Vec<Design>, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let _guard = LOCK.lock().map_err(|_| "Industrial lock unavailable.")?;
        list(&directory(&root(app, &repository)?, &project_id)?, &project_id)
    }).await.map_err(|e| e.to_string())?
}

#[tauri::command]
pub async fn industrial_save(app: tauri::AppHandle, repository: String, project_id: String, design: Design, update: bool) -> Result<Design, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let _guard = LOCK.lock().map_err(|_| "Industrial lock unavailable.")?;
        save(&directory(&root(app, &repository)?, &project_id)?, &project_id, design, update)
    }).await.map_err(|e| e.to_string())?
}

#[tauri::command]
pub async fn industrial_store_preview(app: tauri::AppHandle, repository: String, project_id: String, design: Design, bytes: Vec<u8>) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let _guard = LOCK.lock().map_err(|_| "Industrial lock unavailable.")?;
        store_preview(&directory(&root(app, &repository)?, &project_id)?, &project_id, &design, &bytes)
    }).await.map_err(|e| e.to_string())?
}


// IE-003: game-independent, standalone asset delivery.
// Export freshly generated bytes rather than relying on possibly stale preview files.
#[derive(Debug, Serialize)]
pub struct ExportResult {
    directory: String,
    model: String,
    manifest: String,
    glb_bytes: usize,
}

#[derive(Serialize)]
struct ExportManifest<'a> {
    schema: &'static str,
    asset_kind: &'static str,
    equipment_type: &'a str,
    asset_id: &'a str,
    name: &'a str,
    format: &'static str,
    model_file: &'a str,
    glb_sha256: &'a str,
    glb_bytes: usize,
    design_sha256: &'a str,
    coordinate_convention: &'a str,
    collision: ExportCollision,
    interaction: ExportInteraction,
    world_placement_validated: bool,
}

#[derive(Serialize)]
struct ExportCollision {
    shape: &'static str,
    center_m: [f64; 3],
    size_m: [f64; 3],
}

#[derive(Serialize)]
struct ExportInteraction {
    position_m: [f64; 3],
    radius_m: f64,
}

fn self_contained_model(bytes: &[u8]) -> Result<(), String> {
    // Header, version, length and JSON chunk bounds have already been checked
    // by preview_artifact. Do not allow resource URLs in the standalone GLB.
    let len = u32::from_le_bytes(bytes[12..16].try_into().unwrap()) as usize;
    let doc: serde_json::Value = serde_json::from_slice(&bytes[20..20+len]).map_err(|e| e.to_string())?;
    let meshes = doc["meshes"].as_array().ok_or("GLB has no meshes.")?;
    if meshes.is_empty() || !meshes.iter().any(|m| m["primitives"].as_array().is_some_and(|p| !p.is_empty())) {
        return Err("GLB has no mesh primitives.".into());
    }
    for key in ["buffers", "images"] {
        if let Some(rows) = doc.get(key) {
            let entries = rows.as_array().ok_or("Invalid GLB resource list.")?;
            if entries.iter().any(|row| !row.is_object() || row.get("uri").is_some()) {
                return Err("Export requires a self-contained GLB without external resource URIs.".into());
            }
        }
    }
    Ok(())
}

fn export_to(project: &str, design: &Design, bytes: &[u8], parent: &Path) -> Result<ExportResult, String> {
    let artifact = artifact_for(project, design, bytes)?;
    self_contained_model(bytes)?;
    if !parent.is_absolute() || !parent.is_dir() {
        return Err("Choose an existing export directory.".into());
    }
    let parent = parent.canonicalize().map_err(|e| e.to_string())?;
    let model_file = format!("{}.glb", design.runtime_id);
    let manifest_file = format!("{}.asset.json", design.runtime_id);
    let manifest = ExportManifest {
        schema: "ai3d.asset_export.v1", asset_kind: "industrial_equipment",
        equipment_type: &design.kind, asset_id: &design.runtime_id, name: &design.name,
        format: "glb", model_file: &model_file,
        glb_sha256: &artifact.glb_sha256, glb_bytes: artifact.glb_bytes,
        design_sha256: &artifact.design_sha256, coordinate_convention: &artifact.coordinate_convention,
        collision: ExportCollision { shape: "box", center_m: artifact.collision_center_m, size_m: artifact.collision_size_m },
        interaction: ExportInteraction { position_m: artifact.interaction_m, radius_m: artifact.interaction_radius_m },
        world_placement_validated: false,
    };
    let metadata = serde_json::to_vec_pretty(&manifest).map_err(|e| e.to_string())?;
    // Reserve a new directory exclusively. An existing export (including a
    // symlink) is never overwritten; repeated exports get a numbered sibling.
    let mut destination = None;
    for n in 1..=1000 {
        let name = if n == 1 { design.runtime_id.clone() } else { format!("{}-{}", design.runtime_id, n) };
        let candidate = parent.join(name);
        match fs::create_dir(&candidate) {
            Ok(()) => { destination = Some(candidate); break; }
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
            Err(e) => return Err(e.to_string()),
        }
    }
    let dest = destination.ok_or("Too many existing export folders; select another location.")?;
    let model = dest.join(&model_file);
    let manifest_path = dest.join(&manifest_file);
    // The manifest is the completion marker, written last. If IO fails, leave
    // the incomplete directory visible and report it instead of deleting data.
    if let Err(e) = write_atomic(&model, bytes, false).and_then(|_| write_atomic(&manifest_path, &metadata, false)) {
        return Err(format!("Export incomplete at {}: {e}", super::display_path(&dest)));
    }
    Ok(ExportResult { directory: super::display_path(&dest), model: super::display_path(&model),
        manifest: super::display_path(&manifest_path), glb_bytes: bytes.len() })
}

#[tauri::command]
pub async fn industrial_export(app: tauri::AppHandle, repository: String, project_id: String, design: Design, bytes: Vec<u8>) -> Result<Option<ExportResult>, String> {
    tauri::async_runtime::spawn_blocking(move || {
        // Validate the current draft and active project before opening the dialog.
        // Export is independent of design persistence and never auto-saves.
        super::project_manager::active_design_directory(&root(app.clone(), &repository)?, &project_id)?;
        artifact_for(&project_id, &design, &bytes)?;
        self_contained_model(&bytes)?;
        let Some(folder) = app.dialog().file().set_title("Choose asset export folder").blocking_pick_folder() else {
            return Ok(None);
        };
        let parent = folder.into_path().map_err(|e| e.to_string())?;
        let _guard = LOCK.lock().map_err(|_| "Industrial lock unavailable.")?;
        super::project_manager::active_design_directory(&root(app, &repository)?, &project_id)?;
        export_to(&project_id, &design, &bytes, &parent).map(Some)
    }).await.map_err(|e| e.to_string())?
}


fn apply_plan(mut d: Design, project: &str, instruction: &str, content: &str) -> Result<Design, String> {
    let trimmed = content.trim();
    let json = trimmed.strip_prefix("```json").and_then(|v| v.strip_suffix("```")).unwrap_or(trimmed).trim();
    let plan: EquipmentPlan = serde_json::from_str(json).map_err(|e| format!("Model returned invalid equipment JSON: {e}"))?;
    if plan.parts.is_empty() { return Err("Model returned no geometry parts.".into()); }
    d.name = plan.name;
    d.dimensions_m = plan.dimensions_m;
    d.interaction_m = [0.0,0.0,d.dimensions_m[2]/2.0+0.45];
    d.interaction_radius_m = 0.75;
    d.prompt = instruction.to_owned();
    d.parts = plan.parts;
    fit_generated_parts(d.dimensions_m, &mut d.parts)?;
    validate(&d,project)?;
    Ok(d)
}

#[tauri::command]
pub async fn industrial_ai_plan(app: tauri::AppHandle, repository: String, project_id: String, design: Design, instruction: String) -> Result<Design, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let workspace = root(app.clone(), &repository)?;
        super::project_manager::active_design_directory(&workspace, &project_id)?;
        if instruction.trim().is_empty() || instruction.len()>4000 || design.project_id!=project_id
            || !super::project_manager::valid_id(&design.id) || !super::project_manager::valid_id(&design.runtime_id) {
            return Err("Enter a design prompt (up to 4000 bytes) and valid asset IDs.".into());
        }
        let system = "You are a 3D equipment designer. Return ONLY compact JSON with name (string), dimensions_m [width,height,depth], and parts (3 to 10 objects). Each part has name, shape (box,cylinder,sphere,cone), size_m [width,height,depth], center_m [x,y,z], rotation_deg [x,y,z], color (#RRGGBB). All dimensions in metres, ground at Y=0, origin floor centre, front +Z. Use dimensions between 0.05 and 30. Each rotated part's entire bounding box must fit inside X +/-width/2, Y 0 to height, Z +/-depth/2. Leave generous clearance, especially for angled pieces. Cylinder and cone axis +Y before rotation. Compose recognizable objects using actual distinct parts; avoid generic cuboids when not appropriate. Use concise names. No code, URLs, markdown or prose. Respect the user's prompt. If refining, preserve useful existing parts unless asked otherwise.";
        let current = if design.parts.is_empty() {serde_json::Value::Null} else {serde_json::to_value(&design).map_err(|e|e.to_string())?};
        let messages = serde_json::json!([{"role":"system","content":system},{"role":"user","content":serde_json::json!({"instruction":&instruction,"current":current}).to_string()}]);
        let content = super::inference::reasoning_json(&app,&workspace,messages)?;
        apply_plan(design,&project_id,&instruction,&content).map_err(|e|format!("AI geometry rejected: {e}. No changes applied; try a simpler prompt or specify dimensions."))
    }).await.map_err(|e|e.to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;
    fn sample() -> Design {
        Design { schema: "ai3d.industrial_design.v1".into(), id: "public-refinery".into(),
            project_id: "spacenova".into(), runtime_id: "public-refinery".into(), name: "Public refinery".into(),
            kind: "refinery".into(), dimensions_m: [4.0,3.0,3.0], interaction_m: [0.0,0.0,2.5],
            interaction_radius_m: 1.0, color: "#607d8b".into(), prompt: String::new(), parts: Vec::new() }
    }
    #[test]
    fn generated_geometry_is_not_bound_to_presets_and_rejects_outside_parts() {
        let mut d = sample(); d.kind = "custom".into();
        let json = r##"{"name":"Portable scanner","dimensions_m":[0.4,0.3,0.2],"parts":[{"name":"body","shape":"box","size_m":[0.3,0.2,0.15],"center_m":[0,0.15,0],"rotation_deg":[0,0,0],"color":"#445566"}]}"##;
        let generated=apply_plan(d.clone(),"spacenova","portable scanner",json).unwrap();
        assert_eq!(generated.parts.len(),1);
        assert_eq!(generated.name,"Portable scanner");
        assert_eq!(generated.prompt,"portable scanner");
        assert!(apply_plan(d,"spacenova","invalid", &json.replace("\"shape\":\"box\"","\"shape\":\"unknown\"")).is_err());
        let encoded=serde_json::to_string(&generated).unwrap();
        assert_eq!(serde_json::from_str::<Design>(&encoded).unwrap(),generated);
    }
    #[test]
    fn repairs_pedestal_height_overflow_without_distorting_assembly() {
        let mut d=sample(); d.kind="custom".into();
        let json=r##"{"name":"Territorial Claim","dimensions_m":[0.65,1.25,0.55],"parts":[{"name":"base","shape":"box","size_m":[0.6,0.08,0.5],"center_m":[0,0.04,0],"rotation_deg":[0,0,0],"color":"#333333"},{"name":"pedestal","shape":"box","size_m":[0.2,1.25,0.2],"center_m":[0,0.75,0],"rotation_deg":[0,0,0],"color":"#555555"},{"name":"tablet","shape":"box","size_m":[0.5,0.06,0.4],"center_m":[0,1.4,0],"rotation_deg":[25,0,0],"color":"#227766"}]}"##;
        let result=apply_plan(d,"spacenova","1.25 metre terminal",json).unwrap();
        assert_eq!(result.dimensions_m,[0.65,1.25,0.55]);
        let scale=result.parts[1].size_m[1]/1.25;
        assert!(scale<1.0 && scale>0.7);
        assert!((result.parts[2].size_m[0]/0.5-scale).abs()<1e-10);
        assert!((result.parts[2].center_m[1]-result.parts[1].center_m[1]-0.65*scale).abs()<1e-10);
        assert_eq!(result.parts[2].rotation_deg,[25.0,0.0,0.0]);
        assert!((result.parts[0].center_m[1]-result.parts[0].size_m[1]/2.0).abs()<1e-10);
        assert!(validate(&result,"spacenova").is_ok());
        let mut bad=result.clone();
        bad.parts[2].center_m[1]=5.0;
        assert!(validate(&bad,"spacenova").is_err());
    }

    #[test]
    fn rejects_extreme_spread_or_invalid_parts() {
        let mut parts=vec![
            Part{name:"a".into(),shape:"box".into(),size_m:[0.1;3],center_m:[0.0,0.05,0.0],rotation_deg:[0.0;3],color:"#445566".into()},
            Part{name:"b".into(),shape:"box".into(),size_m:[0.1;3],center_m:[10.0,0.05,0.0],rotation_deg:[0.0;3],color:"#445566".into()}
        ];
        assert!(fit_generated_parts([0.5;3],&mut parts).is_err());
        parts[1].center_m=[0.0,0.05,0.0];
        parts[1].size_m[0]=-0.1;
        assert!(fit_generated_parts([0.5;3],&mut parts).is_err());
    }

    #[test]
    fn persists_and_reloads_project_design_without_replacing_identity() {
        let dir = tempfile::tempdir().unwrap();
        let mut d = sample();
        save(dir.path(), "spacenova", d.clone(), false).unwrap();
        assert!(save(dir.path(), "spacenova", d.clone(), false).is_err());
        d.name = "Updated refinery".into();
        save(dir.path(), "spacenova", d.clone(), true).unwrap();
        assert_eq!(list(dir.path(), "spacenova").unwrap(), vec![d.clone()]);
        d.runtime_id = "changed".into();
        assert!(save(dir.path(), "spacenova", d, true).is_err());
    }
    #[test]
    fn rejects_unsafe_identity_and_interaction_inside_collision() {
        let mut d = sample();
        d.id = "../escape".into();
        assert!(validate(&d, "spacenova").is_err());
        let mut d = sample();
        d.interaction_m = [0.0,0.0,0.0];
        assert!(validate(&d, "spacenova").is_err());
        assert!(validate(&sample(), "other").is_err());
    }
    #[test]
    fn territorial_claim_preset_round_trips() {
        let dir = tempfile::tempdir().unwrap();
        let mut d = sample();
        d.kind = "territorial_claim".into();
        d.id = "territorial-claim".into();
        d.runtime_id = d.id.clone();
        d.name = "Territorial Claim".into();
        d.dimensions_m = [0.65,1.25,0.55];
        d.interaction_m = [0.0,0.0,0.85];
        d.interaction_radius_m = 0.75;
        save(dir.path(), "spacenova", d.clone(), false).unwrap();
        assert_eq!(list(dir.path(), "spacenova").unwrap(), vec![d]);
    }
    fn fixture_glb(external: bool) -> Vec<u8> {
        let mut document = serde_json::json!({"asset":{"version":"2.0"},"meshes":[{"primitives":[{"attributes":{"POSITION":0}}]}]});
        if external { document["buffers"] = serde_json::json!([{"uri":"other.bin"}]); }
        let mut json = serde_json::to_vec(&document).unwrap();
        while json.len() % 4 != 0 { json.push(b' '); }
        let mut bytes = b"glTF".to_vec();
        bytes.extend(2u32.to_le_bytes());
        bytes.extend(((20 + json.len()) as u32).to_le_bytes());
        bytes.extend((json.len() as u32).to_le_bytes());
        bytes.extend(b"JSON"); bytes.extend(json);
        bytes
    }
    #[test]
    fn exports_to_selected_folder_and_never_overwrites() {
        let source = tempfile::tempdir().unwrap();
        let output = tempfile::tempdir().unwrap();
        let d = sample();
        save(source.path(), "spacenova", d.clone(), false).unwrap();
        let bytes = fixture_glb(false);
        let one = export_to("spacenova", &d, &bytes, output.path()).unwrap();
        let two = export_to("spacenova", &d, &bytes, output.path()).unwrap();
        assert_ne!(one.directory, two.directory);
        assert_eq!(fs::read(output.path().join("public-refinery/public-refinery.glb")).unwrap(), bytes);
        let manifest: serde_json::Value = serde_json::from_slice(&fs::read(output.path().join("public-refinery/public-refinery.asset.json")).unwrap()).unwrap();
        assert_eq!(manifest["schema"], "ai3d.asset_export.v1");
        assert_eq!(manifest["model_file"], "public-refinery.glb");
        assert_eq!(manifest["glb_sha256"], digest(&bytes));
        assert_eq!(manifest["collision"]["size_m"], serde_json::json!([4.0,3.0,3.0]));
        assert_eq!(manifest["world_placement_validated"], false);
        assert!(manifest.get("project_id").is_none());
    }
    #[test]
    fn export_rejects_invalid_or_external_assets_before_creating_output() {
        let source = tempfile::tempdir().unwrap();
        let output = tempfile::tempdir().unwrap();
        let mut d = sample();
        save(source.path(), "spacenova", d.clone(), false).unwrap();
        assert!(export_to("spacenova", &d, &fixture_glb(true), output.path()).is_err());
        d.interaction_m = [0.0, 0.0, 0.0];
        assert!(export_to("spacenova", &d, &fixture_glb(false), output.path()).is_err());
        assert_eq!(fs::read_dir(output.path()).unwrap().count(), 0);
    }
    #[test]
    fn exports_unsaved_draft_without_touching_project_storage() {
        let output = tempfile::tempdir().unwrap();
        let mut d = sample();
        d.name = "Unsaved draft".into();
        let result = export_to("spacenova", &d, &fixture_glb(false), output.path()).unwrap();
        let manifest: serde_json::Value = serde_json::from_slice(&fs::read(result.manifest).unwrap()).unwrap();
        assert_eq!(manifest["name"], "Unsaved draft");
        assert!(export_to("different-project", &d, &fixture_glb(false), output.path()).is_err());
    }
    #[test]
    fn rejects_stale_design_and_invalid_glb() {
        let dir = tempfile::tempdir().unwrap();
        let mut d = sample();
        save(dir.path(), "spacenova", d.clone(), false).unwrap();
        assert!(store_preview(dir.path(), "spacenova", &d, b"invalid").is_err());
        d.name = "Changed".into();
        assert!(store_preview(dir.path(), "spacenova", &d, b"invalid").unwrap_err().contains("changed"));
    }
}
