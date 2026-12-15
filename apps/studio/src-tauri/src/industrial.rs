//! IE-001: project-scoped industrial equipment design and local preview artifact.
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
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
}

#[derive(Debug, Serialize, Deserialize)]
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
        || !matches!(d.kind.as_str(), "refinery" | "research_bench" | "fabricator" | "equipment_locker" | "territorial_claim")
        || d.name.trim().is_empty() || d.name.chars().count() > 100
        || d.name.chars().any(char::is_control)
        || !d.dimensions_m.iter().all(|v| (0.5..=30.0).contains(v))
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
    Ok(())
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

fn store_preview(dir: &Path, project: &str, design: &Design, bytes: &[u8]) -> Result<String, String> {
    validate(design, project)?;
    let saved = read(&dir.join(format!("{}.json", design.id)), project)?;
    if &saved != design { return Err("Saved design changed; regenerate the preview.".into()); }
    super::spacecraft::validate_preview_glb(bytes)?;
    let [w,h,l] = saved.dimensions_m;
    let manifest = Artifact {
        schema: "ai3d.industrial_preview.v1".into(), project_id: project.into(),
        design_id: saved.id.clone(), runtime_id: saved.runtime_id.clone(), facility_kind: saved.kind.clone(),
        design_sha256: digest(&serde_json::to_vec(&saved).map_err(|e| e.to_string())?),
        glb_sha256: digest(bytes), glb_bytes: bytes.len(),
        collision_center_m: [0.0,h/2.0,0.0], collision_size_m: [w,h,l],
        interaction_m: saved.interaction_m, interaction_radius_m: saved.interaction_radius_m,
        coordinate_convention: "metres; Y up; ground origin; front +Z".into(), commissioned: false,
    };
    let path = dir.join(format!("{}.preview.glb", saved.id));
    let manifest_path = dir.join(format!("{}.preview-manifest.json", saved.id));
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

#[cfg(test)]
mod tests {
    use super::*;
    fn sample() -> Design {
        Design { schema: "ai3d.industrial_design.v1".into(), id: "public-refinery".into(),
            project_id: "spacenova".into(), runtime_id: "public-refinery".into(), name: "Public refinery".into(),
            kind: "refinery".into(), dimensions_m: [4.0,3.0,3.0], interaction_m: [0.0,0.0,2.5],
            interaction_radius_m: 1.0, color: "#607d8b".into() }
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
