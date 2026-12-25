//! PM-001: persistent game projects, separate from discovered pipeline outputs.
//! Registration is metadata-only; shared references never move, copy or delete an output.
use serde::{Deserialize, Serialize, de::DeserializeOwned};
use std::{collections::HashSet, fs, io::{Read, Write}, path::{Path, PathBuf, Component}, sync::Mutex};
use tauri_plugin_dialog::DialogExt;

const RELEASE_SCRIPT: &str = include_str!(concat!(env!("OUT_DIR"), "/stage-content-release.py"));
const REGISTRY_SCHEMA: &str = "ai3d.project_registry.v1";
const PROJECT_SCHEMA: &str = "ai3d.project.v1";
const LIMIT: u64 = 1024 * 1024;
const MAX_PROJECTS: usize = 100;
const MAX_ASSETS: usize = 2000;
static LOCK: Mutex<()> = Mutex::new(());

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Entry { id: String, directory: PathBuf }

#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Registry { schema: String, active: Option<String>, projects: Vec<Entry> }

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct AssetRef { relative: String, name: String, kind: String }

#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    schema: String, id: String, name: String, assets: Vec<AssetRef>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    publishing: Option<PublishingSettings>,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
enum PublishingProvider { LocalDirectory, GithubReleases }

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PublishingSettings {
    provider: PublishingProvider,
    staging_directory: String,
    repository: Option<String>,
}

fn validate_publishing(mut settings: PublishingSettings) -> Result<PublishingSettings, String> {
    let directory = settings.staging_directory.trim();
    if directory.is_empty() || directory.len() > 4096 || directory.chars().any(char::is_control)
        || !Path::new(directory).is_absolute()
        || Path::new(directory).components().any(|c| matches!(c, Component::ParentDir)) {
        return Err("Choose an absolute publishing directory without parent traversal.".into());
    }
    settings.staging_directory = directory.to_owned();
    settings.repository = match settings.provider {
        PublishingProvider::LocalDirectory => {
            if settings.repository.is_some() { return Err("Local publishing does not use a remote repository.".into()); }
            None
        },
        PublishingProvider::GithubReleases => {
            let raw = settings.repository.as_deref().ok_or("Enter the GitHub release repository URL.")?;
            let url = crate::publishing::canonical_repository(raw)?;
            Some(url.strip_suffix(".git").unwrap_or(&url).to_owned())
        },
    };
    Ok(settings)
}

#[derive(Serialize)]
struct AssetView { relative: String, path: String, name: String, kind: String }
#[derive(Serialize)]
struct ProjectView { id: String, name: String, directory: String, assets: Vec<AssetView>, publishing: Option<PublishingSettings> }
#[derive(Serialize)]
pub struct Snapshot { active: Option<String>, projects: Vec<ProjectView>, archived: Vec<String> }

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case", deny_unknown_fields)]
pub enum Request {
    Archive { paths: Vec<String> },
    Restore { paths: Vec<String> },
    Create { id: String, name: String, parent: Option<String> },
    Rename { id: String, name: String },
    SetPublishing { id: String, settings: Option<PublishingSettings> },
    Select { id: Option<String> },
    Assign { id: String, path: String },
    AssignMany { id: String, paths: Vec<String> },
    Unassign { id: String, relative: String },
}

pub(crate) fn valid_id(id: &str) -> bool {
    !id.is_empty() && id.len() <= 64 && id.as_bytes()[0].is_ascii_lowercase()
        && id.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
        && !id.ends_with('-')
        && !matches!(id, "con"|"prn"|"aux"|"nul"|"com1"|"com2"|"com3"|"com4"|"com5"|"com6"|"com7"|"com8"|"com9"|"lpt1"|"lpt2"|"lpt3"|"lpt4"|"lpt5"|"lpt6"|"lpt7"|"lpt8"|"lpt9")
}
fn clean_name(name: &str) -> Result<String, String> {
    let name = name.trim();
    if name.is_empty() || name.chars().count() > 100 || name.chars().any(char::is_control) {
        return Err("Enter a project name of 1–100 characters.".into());
    }
    Ok(name.into())
}
fn valid_relative(value: &str) -> bool {
    value.len() <= 4096 && value.starts_with("outputs/") &&
        !value.contains(['\\', ':']) &&
        value.split('/').all(|p| !p.is_empty() && p != "." && p != ".." && !p.chars().any(char::is_control))
}
fn output_path(root: &Path, relative: &str) -> PathBuf {
    relative.split('/').fold(root.to_owned(), |p, part| p.join(part))
}
fn registry_path(root: &Path) -> PathBuf { root.join(".ai3d-projects.json") }

fn read_json<T: DeserializeOwned>(path: &Path) -> Result<Option<T>, String> {
    match fs::symlink_metadata(path) {
        Ok(meta) if meta.is_file() && !meta.file_type().is_symlink() => {},
        Ok(_) => return Err(format!("Not a regular metadata file: {}", path.display())),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(None),
        Err(e) => return Err(e.to_string()),
    }
    let file = fs::File::open(path).map_err(|e| e.to_string())?;
    let mut data = Vec::new();
    file.take(LIMIT + 1).read_to_end(&mut data).map_err(|e| e.to_string())?;
    if data.len() as u64 > LIMIT { return Err("Project metadata exceeds size limit.".into()); }
    serde_json::from_slice(&data).map(Some).map_err(|e| format!("{}: {e}", path.display()))
}
fn write_json<T: Serialize>(path: &Path, value: &T) -> Result<(), String> {
    // Reject existing symlinks or nonregular files; do not overwrite unknown paths.
    match fs::symlink_metadata(path) {
        Ok(meta) if meta.is_file() && !meta.file_type().is_symlink() => {},
        Ok(_) => return Err("Unsafe project metadata destination.".into()),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {},
        Err(e) => return Err(e.to_string()),
    }
    let mut data = serde_json::to_vec_pretty(value).map_err(|e| e.to_string())?;
    data.push(b'\n');
    if data.len() as u64 > LIMIT { return Err("Project metadata exceeds size limit.".into()); }
    let mut tmp = tempfile::NamedTempFile::new_in(path.parent().ok_or("Missing metadata parent")?).map_err(|e| e.to_string())?;
    tmp.write_all(&data).map_err(|e| e.to_string())?;
    tmp.as_file().sync_all().map_err(|e| e.to_string())?;
    tmp.persist(path).map_err(|e| e.to_string())?;
    Ok(())
}
fn load_registry(root: &Path) -> Result<Registry, String> {
    let registry: Registry = read_json(&registry_path(root))?.unwrap_or_else(|| Registry {
        schema: REGISTRY_SCHEMA.into(), active: None, projects: vec![],
    });
    if registry.schema != REGISTRY_SCHEMA || registry.projects.len() > MAX_PROJECTS {
        return Err("Unsupported project registry.".into());
    }
    let mut ids = HashSet::new();
    let mut paths = HashSet::new();
    for e in &registry.projects {
        if !valid_id(&e.id) || !e.directory.is_absolute() || !ids.insert(&e.id) || !paths.insert(&e.directory) {
            return Err("Invalid or duplicate project registry entry.".into());
        }
    }
    if registry.active.as_ref().is_some_and(|id| !ids.contains(id)) {
        return Err("Active project is not registered.".into());
    }
    Ok(registry)
}
fn load_manifest(entry: &Entry) -> Result<Manifest, String> {
    if entry.directory.canonicalize().map_err(|e| format!("Project {}: {e}", entry.id))? != entry.directory || !entry.directory.is_dir() {
        return Err(format!("Project directory changed or is unavailable: {}", entry.id));
    }
    let manifest: Manifest = read_json(&entry.directory.join("project.json"))?.ok_or_else(|| format!("Missing project.json for {}", entry.id))?;
    if manifest.schema != PROJECT_SCHEMA || manifest.id != entry.id || clean_name(&manifest.name)? != manifest.name || manifest.assets.len() > MAX_ASSETS {
        return Err(format!("Invalid manifest for {}", entry.id));
    }
    if let Some(settings) = &manifest.publishing {
        if validate_publishing(settings.clone())? != *settings { return Err("Noncanonical publishing settings.".into()); }
    }
    let mut refs = HashSet::new();
    for asset in &manifest.assets {
        if !valid_relative(&asset.relative) || !refs.insert(&asset.relative) ||
            !matches!(asset.kind.as_str(), "Characters"|"Architecture"|"Worlds"|"Exports") ||
            asset.name.is_empty() || asset.name.len() > 4096 || asset.name.chars().any(char::is_control) {
            return Err(format!("Invalid asset reference in {}", entry.id));
        }
    }
    Ok(manifest)
}
fn manifests(registry: &Registry) -> Result<Vec<Manifest>, String> {
    registry.projects.iter().map(load_manifest).collect()
}
// Hold the same lock as assignment through physical archive operations.
// The closure must not call another project-manager operation.
pub(crate) fn with_unreferenced_output<T>(root: &Path, path: &Path, operation: impl FnOnce() -> Result<T,String>) -> Result<T,String> {
    let _guard = LOCK.lock().map_err(|_| "Project registry is busy.")?;
    let docs = manifests(&load_registry(root)?)?;
    let owners: Vec<_> = docs.iter().filter(|m| m.assets.iter().any(|a| output_path(root,&a.relative)==path))
        .map(|m| m.name.as_str()).collect();
    if !owners.is_empty() {
        return Err(format!("This asset is referenced by {}. Unassign it from all projects before archiving.",owners.join(", ")));
    }
    operation()
}

fn archive_path(root: &Path) -> PathBuf { root.join(".ai3d-output-archive.json") }
fn load_archive(root: &Path) -> Result<Vec<String>, String> {
    let entries: Vec<String> = read_json(&archive_path(root))?.unwrap_or_default();
    let mut unique = HashSet::new();
    if entries.len() > 10000 || entries.iter().any(|v| !valid_relative(v) || !unique.insert(v)) {
        return Err("Invalid output archive metadata.".into());
    }
    Ok(entries)
}
fn change_archive(root: &Path, docs: &[Manifest], paths: Vec<String>, archive: bool) -> Result<(), String> {
    if paths.is_empty() || paths.len() > 10000 { return Err("Select between 1 and 10000 outputs.".into()); }
    let mut entries = load_archive(root)?;
    if archive {
        for path in paths {
            let asset = discovered_ref(root, &path)?;
            if docs.iter().any(|m| m.assets.iter().any(|a| a.relative == asset.relative)) {
                return Err(format!("Unassign {} before archiving.", asset.name));
            }
            if !entries.contains(&asset.relative) { entries.push(asset.relative); }
        }
    } else {
        for path in paths {
            let relative = entries.iter().find(|v| output_path(root, v).to_string_lossy().as_ref() == path.as_str()).cloned().ok_or("Output is not archived.")?;
            entries.retain(|v| v != &relative);
        }
    }
    if entries.len()>10000 {return Err("Archive limit reached.".into());}
    entries.sort();
    write_json(&archive_path(root), &entries)
}
fn snapshot(root: &Path, registry: &Registry, manifests: Vec<Manifest>) -> Result<Snapshot,String> {
    Ok(Snapshot {
        archived: load_archive(root)?.iter().map(|v| output_path(root,v).to_string_lossy().into_owned()).collect(),
        active: registry.active.clone(),
        projects: registry.projects.iter().zip(manifests).map(|(entry, m)| ProjectView {
            id: m.id, name: m.name, directory: super::display_path(&entry.directory),
            publishing: m.publishing,
            assets: m.assets.into_iter().map(|a| AssetView {
                path: output_path(root, &a.relative).to_string_lossy().into_owned(),
                relative: a.relative, name: a.name, kind: a.kind,
            }).collect(),
        }).collect(),
    })
}
fn create_project(root: &Path, registry: &mut Registry, id: String, name: String, parent: Option<String>) -> Result<(), String> {
    if !valid_id(&id) { return Err("Use a stable lowercase project ID, beginning with a letter (letters, digits, hyphens only).".into()); }
    let name = clean_name(&name)?;
    if registry.projects.len() >= MAX_PROJECTS || registry.projects.iter().any(|e| e.id == id) {
        return Err("Project ID already exists or project limit reached.".into());
    }
    let parent = if let Some(value) = parent.filter(|s| !s.trim().is_empty()) {
        let p = PathBuf::from(value);
        if !p.is_absolute() || !p.is_dir() { return Err("Choose an existing absolute project storage directory.".into()); }
        p.canonicalize().map_err(|e| e.to_string())?
    } else {
        let p = root.join("projects");
        if let Ok(meta) = fs::symlink_metadata(&p) {
            if !meta.is_dir() || meta.file_type().is_symlink() { return Err("Unsafe default project storage directory.".into()); }
        }
        fs::create_dir_all(&p).map_err(|e| e.to_string())?;
        p.canonicalize().map_err(|e| e.to_string())?
    };
    if parent.starts_with(root.join("outputs")) { return Err("Choose project storage outside generated outputs.".into()); }
    let directory = parent.join(&id);
    // Never adopt or overwrite an existing directory.
    fs::create_dir(&directory).map_err(|e| format!("Create new project folder: {e}"))?;
    let manifest_path = directory.join("project.json");
    let manifest = Manifest { schema: PROJECT_SCHEMA.into(), id: id.clone(), name, assets: vec![], publishing: None };
    let result = (|| {
        let canonical = directory.canonicalize().map_err(|e| e.to_string())?;
        write_json(&manifest_path, &manifest)?;
        registry.projects.push(Entry { id: id.clone(), directory: canonical });
        registry.active = Some(id);
        write_json(&registry_path(root), registry)
    })();
    if result.is_err() {
        // Only clean up metadata we just created; never recursively delete.
        let _ = fs::remove_file(&manifest_path);
        let _ = fs::remove_dir(&directory);
    }
    result
}
fn discovered_ref(root: &Path, path: &str) -> Result<AssetRef, String> {
    // Resolve only an exact discovered output; arbitrary client paths are not accepted.
    let (outputs, _) = super::discover(root);
    let output = outputs.into_iter().find(|p| p.path == path).ok_or("Output is not in the current workspace inventory.")?;
    let source = Path::new(&output.path);
    let relative = source.strip_prefix(root).map_err(|_| "Output is outside workspace.")?;
    let mut parts = Vec::new();
    for c in relative.components() {
        match c { Component::Normal(v) => parts.push(v.to_str().ok_or("Unsupported output path encoding.")?), _ => return Err("Unsafe output path.".into()) }
    }
    let relative = parts.join("/");
    if !valid_relative(&relative) || source.canonicalize().map_err(|e| e.to_string())? != output_path(root, &relative) {
        return Err("Output path is not canonical or traverses a symlink.".into());
    }
    Ok(AssetRef { relative, name: output.name, kind: output.kind.into() })
}
fn apply(root: &Path, request: Request) -> Result<Snapshot, String> {
    let mut registry = load_registry(root)?;
    let mut docs = manifests(&registry)?;
    let index = |id: &str, registry: &Registry| registry.projects.iter().position(|e| e.id == id).ok_or_else(|| "Project not found.".to_string());
    match request {
        Request::Archive { paths } => change_archive(root, &docs, paths, true)?,
        Request::Restore { paths } => change_archive(root, &docs, paths, false)?,
        Request::Create { id, name, parent } => create_project(root, &mut registry, id, name, parent)?,
        Request::Select { id } => {
            if let Some(id) = &id { index(id, &registry)?; }
            registry.active = id;
            write_json(&registry_path(root), &registry)?;
        },
        Request::Rename { id, name } => {
            let i = index(&id, &registry)?;
            docs[i].name = clean_name(&name)?;
            write_json(&registry.projects[i].directory.join("project.json"), &docs[i])?;
        },
        Request::SetPublishing { id, settings } => {
            let i = index(&id, &registry)?;
            if registry.active.as_deref() != Some(id.as_str()) { return Err("Open the intended project first.".into()); }
            docs[i].publishing = settings.map(validate_publishing).transpose()?;
            write_json(&registry.projects[i].directory.join("project.json"), &docs[i])?;
        },
        Request::AssignMany { id, paths } => {
            let i = index(&id, &registry)?;
            if paths.is_empty() || paths.len()>MAX_ASSETS {return Err("Select a valid number of outputs.".into());}
            let archived=load_archive(root)?;
            let mut additions=Vec::new();
            let mut seen=HashSet::new();
            for path in paths {
                let asset=discovered_ref(root,&path)?;
                if archived.contains(&asset.relative) {return Err("Restore archived outputs before assigning.".into());}
                if !docs[i].assets.iter().any(|a|a.relative==asset.relative)&&seen.insert(asset.relative.clone()){additions.push(asset);}
            }
            if docs[i].assets.len()+additions.len()>MAX_ASSETS{return Err("Project asset limit reached.".into());}
            docs[i].assets.extend(additions);
            write_json(&registry.projects[i].directory.join("project.json"),&docs[i])?;
        },
        Request::Assign { id, path } => {
            let i = index(&id, &registry)?;
            let asset = discovered_ref(root, &path)?;
            if load_archive(root)?.contains(&asset.relative) { return Err("Restore this output before assigning it.".into()); }
            if !docs[i].assets.iter().any(|a| a.relative == asset.relative) {
                if docs[i].assets.len() >= MAX_ASSETS { return Err("Project asset limit reached.".into()); }
                docs[i].assets.push(asset);
                write_json(&registry.projects[i].directory.join("project.json"), &docs[i])?;
            }
        },
        Request::Unassign { id, relative } => {
            let i = index(&id, &registry)?;
            if !valid_relative(&relative) { return Err("Invalid asset reference.".into()); }
            let before = docs[i].assets.len();
            docs[i].assets.retain(|a| a.relative != relative);
            if docs[i].assets.len() == before { return Err("Asset is not assigned to this project.".into()); }
            write_json(&registry.projects[i].directory.join("project.json"), &docs[i])?;
        },
    }
    let docs = manifests(&registry)?;
    snapshot(root, &registry, docs)
}

#[tauri::command]
pub async fn project_manager_snapshot(repository: String) -> Result<Snapshot, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let root = super::checked_root(&repository)?;
        let _guard = LOCK.lock().map_err(|_| "Project registry is busy.")?;
        let registry = load_registry(&root)?;
        let docs = manifests(&registry)?;
        snapshot(&root, &registry, docs)
    }).await.map_err(|e| e.to_string())?
}
#[tauri::command]
pub async fn project_manager_update(repository: String, request: Request) -> Result<Snapshot, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let root = super::checked_root(&repository)?;
        let _guard = LOCK.lock().map_err(|_| "Project registry is busy.")?;
        let action = match &request {
            Request::Assign { id, path } => format!("assign id={id} path={path}"),
            Request::AssignMany { id, paths } => format!("assign_many id={id} count={}",paths.len()),
            Request::Archive { paths } => format!("archive count={}", paths.len()),
            Request::Restore { paths } => format!("restore count={}", paths.len()),
            Request::Create { .. } => "create".into(),
            Request::Rename { .. } => "rename".into(),
            Request::SetPublishing { .. } => "set_publishing".into(),
            Request::Select { id } => format!("select {id:?}"),
            Request::Unassign { .. } => "unassign".into(),
        };
        eprintln!("[PM-TRACE] received {action}");
        let result = apply(&root, request);
        match &result {
            Ok(snapshot) => eprintln!("[PM-TRACE] completed {action}; active={:?}; assigned={}", snapshot.active, snapshot.projects.iter().map(|p| p.assets.len()).sum::<usize>()),
            Err(error) => eprintln!("[PM-TRACE] failed {action}: {error}"),
        }
        result
    }).await.map_err(|e| e.to_string())?
}
#[tauri::command]
pub async fn project_manager_browse(app: tauri::AppHandle) -> Result<Option<String>, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let Some(folder) = app.dialog().file().set_title("Choose directory").blocking_pick_folder() else { return Ok(None); };
        let path = folder.into_path().map_err(|e| e.to_string())?;
        if !path.is_absolute() || !path.is_dir() { return Err("Choose an existing directory.".into()); }
        Ok(Some(super::display_path(&path)))
    }).await.map_err(|e| e.to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;
    fn new_project(root: &Path, id: &str, parent: Option<String>) -> Snapshot {
        apply(root, Request::Create { id: id.into(), name: "Test Game".into(), parent }).unwrap()
    }
    #[test]
    fn registry_create_rename_select_and_reopen() {
        let temp = tempfile::tempdir().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let external = tempfile::tempdir().unwrap();
        let s = new_project(&root, "test-game", Some(external.path().to_string_lossy().into_owned()));
        assert_eq!(s.active.as_deref(), Some("test-game"));
        assert!(external.path().join("test-game/project.json").is_file());
        let s = apply(&root, Request::Rename { id: "test-game".into(), name: "Renamed Game".into() }).unwrap();
        assert_eq!(s.projects[0].name, "Renamed Game");
        assert!(apply(&root, Request::Select { id: Some("missing".into()) }).is_err());
        apply(&root, Request::Select { id: None }).unwrap();
        let r = load_registry(&root).unwrap();
        assert!(r.active.is_none());
        assert_eq!(manifests(&r).unwrap()[0].name, "Renamed Game");
    }
    #[test]
    fn publishing_is_optional_persistent_and_project_scoped() {
        let temp = tempfile::tempdir().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let first = new_project(&root, "game-one", None);
        assert!(first.projects[0].publishing.is_none());
        let path = root.join("not-created-by-settings").to_string_lossy().into_owned();
        let config = PublishingSettings {
            provider: PublishingProvider::GithubReleases, staging_directory: path.clone(),
            repository: Some("https://github.com/example/game-assets.git".into()),
        };
        let saved = apply(&root, Request::SetPublishing { id: "game-one".into(), settings: Some(config.clone()) }).unwrap();
        let expected = validate_publishing(config.clone()).unwrap();
        assert_eq!(saved.projects[0].publishing.as_ref(), Some(&expected));
        assert_eq!(expected.repository.as_deref(), Some("https://github.com/example/game-assets"));
        assert!(!Path::new(&path).exists());
        new_project(&root, "game-two", None);
        assert!(apply(&root, Request::SetPublishing { id: "game-one".into(), settings: None }).is_err());
        let local = PublishingSettings { provider: PublishingProvider::LocalDirectory, staging_directory: path, repository: None };
        apply(&root, Request::SetPublishing { id: "game-two".into(), settings: Some(local.clone()) }).unwrap();
        let registry = load_registry(&root).unwrap();
        let reopened = manifests(&registry).unwrap();
        assert_eq!(reopened[0].publishing.as_ref(), Some(&expected));
        assert_eq!(reopened[1].publishing.as_ref(), Some(&local));
        apply(&root, Request::Rename { id: "game-two".into(), name: "Renamed".into() }).unwrap();
        assert_eq!(manifests(&load_registry(&root).unwrap()).unwrap()[1].publishing.as_ref(), Some(&local));
        apply(&root, Request::SetPublishing { id: "game-two".into(), settings: None }).unwrap();
        assert!(manifests(&load_registry(&root).unwrap()).unwrap()[1].publishing.is_none());
    }
    #[test]
    fn publishing_rejects_relative_paths_and_unsafe_remote_urls() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().canonicalize().unwrap().to_string_lossy().into_owned();
        for repo in ["https://token@github.com/a/b", "https://github.com/a/b?secret=x", "https://github.com/a/b/releases", "file:///tmp/repo"] {
            assert!(validate_publishing(PublishingSettings { provider: PublishingProvider::GithubReleases, staging_directory: path.clone(), repository: Some(repo.into()) }).is_err());
        }
        assert!(validate_publishing(PublishingSettings { provider: PublishingProvider::LocalDirectory, staging_directory: "relative/path".into(), repository: None }).is_err());
        assert!(validate_publishing(PublishingSettings { provider: PublishingProvider::GithubReleases, staging_directory: path, repository: None }).is_err());
    }
    #[test]
    fn assignment_is_explicit_shared_and_non_destructive() {
        let temp = tempfile::tempdir().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let asset = root.join("outputs/architecture/buildings/terminal");
        fs::create_dir_all(&asset).unwrap();
        fs::write(asset.join("building.glb"), b"unchanged fixture").unwrap();
        new_project(&root, "game-one", None);
        new_project(&root, "game-two", None);
        let path = asset.to_string_lossy().into_owned();
        let s = apply(&root, Request::Assign { id: "game-one".into(), path: path.clone() }).unwrap();
        assert_eq!(s.projects[0].assets.len(), 1);
        assert_eq!(s.projects[0].assets[0].path, path);
        let shared=apply(&root, Request::Assign { id: "game-two".into(), path: path.clone() }).unwrap();
        assert_eq!(shared.projects[1].assets[0].relative, shared.projects[0].assets[0].relative);
        assert!(with_unreferenced_output(&root,&asset,||Ok(())).is_err());
        assert!(apply(&root, Request::Assign { id: "game-one".into(), path: root.to_string_lossy().into_owned() }).is_err());
        let relative = s.projects[0].assets[0].relative.clone();
        let s = apply(&root, Request::Unassign { id: "game-one".into(), relative }).unwrap();
        assert!(s.projects[0].assets.is_empty());
        assert_eq!(s.projects[1].assets.len(),1);
        assert!(with_unreferenced_output(&root,&asset,||Ok(())).is_err());
        let relative=s.projects[1].assets[0].relative.clone();
        apply(&root, Request::Unassign{id:"game-two".into(),relative}).unwrap();
        assert!(with_unreferenced_output(&root,&asset,||Ok(())).is_ok());
        assert_eq!(fs::read(asset.join("building.glb")).unwrap(), b"unchanged fixture");
    }
    #[test]
    fn archive_restore_is_persistent_and_protects_assignments() {
        let temp = tempfile::tempdir().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let asset = root.join("outputs/architecture/buildings/terminal");
        fs::create_dir_all(&asset).unwrap();
        fs::write(asset.join("building.glb"), b"unchanged fixture").unwrap();
        new_project(&root, "game-one", None);
        let path = asset.to_string_lossy().into_owned();
        let s = apply(&root, Request::Archive { paths: vec![path.clone()] }).unwrap();
        assert_eq!(s.archived, vec![path.clone()]);
        assert_eq!(load_archive(&root).unwrap(), vec!["outputs/architecture/buildings/terminal".to_string()]);
        assert!(apply(&root, Request::Assign { id:"game-one".into(), path:path.clone() }).is_err());
        assert!(apply(&root, Request::Restore { paths:vec![path.clone()] }).unwrap().archived.is_empty());
        apply(&root, Request::Assign { id:"game-one".into(), path:path.clone() }).unwrap();
        assert!(apply(&root, Request::Archive { paths:vec![path] }).is_err());
        assert_eq!(fs::read(asset.join("building.glb")).unwrap(), b"unchanged fixture");
    }
    #[test]
    fn rejects_unsafe_ids_paths_existing_folders_and_corrupt_metadata() {
        let temp = tempfile::tempdir().unwrap();
        let root = temp.path().canonicalize().unwrap();
        for id in ["../escape", "CON", "con", "bad/name", "game-"] {
            assert!(apply(&root, Request::Create { id: id.into(), name: "Game".into(), parent: None }).is_err());
        }
        assert!(!valid_relative("outputs/../secret"));
        assert!(!valid_relative("outputs/a\\b"));
        fs::create_dir_all(root.join("projects/existing")).unwrap();
        fs::write(root.join("projects/existing/keep.txt"), b"keep").unwrap();
        assert!(apply(&root, Request::Create { id: "existing".into(), name: "Game".into(), parent: None }).is_err());
        assert!(root.join("projects/existing/keep.txt").is_file());
        fs::write(registry_path(&root), b"broken").unwrap();
        assert!(apply(&root, Request::Select { id: None }).is_err());
        assert_eq!(fs::read(registry_path(&root)).unwrap(), b"broken");
    }
}

 // SC-001: use the validated active project directory, never a caller-supplied path.
 pub(crate) fn active_design_directory(root: &Path, id: &str) -> Result<PathBuf,String> {
     let _guard=LOCK.lock().map_err(|_|"Project registry lock unavailable.")?;
     let registry=load_registry(root)?;
     if registry.active.as_deref()!=Some(id){return Err("Open the intended game project first.".into());}
     let entry=registry.projects.iter().find(|e|e.id==id).ok_or("Unknown project.")?;
     load_manifest(entry)?;
     Ok(entry.directory.clone())
 }


// PM-004: user-selected exports, explicit rights confirmation, local staging only.
#[tauri::command]
pub async fn project_release_pick(app: tauri::AppHandle, kind: String) -> Result<Option<String>, String> {
    let (label, extension) = match kind.as_str() {
        "world" => ("Commissioned EQG world", "eqg"),
        "equipment" => ("Exported GLB equipment", "glb"),
        _ => return Err("Unsupported content kind.".into()),
    };
    tauri::async_runtime::spawn_blocking(move || {
        let Some(file) = app.dialog().file().set_title(label).add_filter(label, &[extension]).blocking_pick_file() else { return Ok(None); };
        let path = file.into_path().map_err(|e| e.to_string())?;
        if !path.is_absolute() || !path.is_file() { return Err("Select an existing exported file.".into()); }
        Ok(Some(super::display_path(&path)))
    }).await.map_err(|e| e.to_string())?
}

#[derive(Serialize, Deserialize)]
pub struct PreparedRelease {
    directory: String,
    manifest: serde_json::Value,
    manifest_sha256: String,
}

#[tauri::command]
pub async fn project_prepare_release(app: tauri::AppHandle, repository: String, project_id: String, tag: String, world: String, equipment: Vec<String>, confirmed: bool) -> Result<PreparedRelease, String> {
    if !confirmed { return Err("Confirm redistribution rights before staging.".into()); }
    if equipment.len() > 127 { return Err("Select at most 127 equipment exports.".into()); }
    if tag.is_empty() || tag.len() > 80 || !tag.as_bytes()[0].is_ascii_alphanumeric()
        || !tag.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b'-'))
        || tag.ends_with('.') { return Err("Enter a simple release tag, e.g. content-v0.1.0.".into()); }
    for path in std::iter::once(&world).chain(equipment.iter()) {
        if path.len() > 4096 || path.chars().any(char::is_control) || !Path::new(path).is_absolute() {
            return Err("Select absolute export file paths.".into());
        }
    }
    tauri::async_runtime::spawn_blocking(move || {
        let root = super::checked_root(&repository)?;
        // Resolve the actual active project and hold the project lock until staging
        // finishes so a concurrent project edit cannot redirect the package.
        let _guard = LOCK.lock().map_err(|_| "Project registry is busy.")?;
        let registry = load_registry(&root)?;
        if registry.active.as_deref() != Some(project_id.as_str()) { return Err("Open the intended game project first.".into()); }
        let entry = registry.projects.iter().find(|e| e.id == project_id).ok_or("Project not found.")?;
        if load_manifest(entry)?.publishing.is_none() { return Err("Configure Publishing for this project first.".into()); }
        let python = crate::dependencies::model_hub_python(&app, &root)?;
        let project = super::display_path(&entry.directory.join("project.json"));
        let script_dir = tempfile::tempdir().map_err(|e| e.to_string())?;
        let script_path = script_dir.path().join("stage-content-release.py");
        fs::write(&script_path, RELEASE_SCRIPT).map_err(|e| e.to_string())?;
        let mut args = vec!["-I".to_owned(), "-X".into(), "utf8".into(), super::display_path(&script_path),
            format!("--project={project}"), format!("--tag={tag}"), format!("--world={world}"),
            "--confirm-rights".into(), "--json".into()];
        args.extend(equipment.iter().map(|p| format!("--equipment={p}")));
        #[cfg(windows)]
        if args.iter().map(|a| a.encode_utf16().count() + 4).sum::<usize>() > 28000 {
            return Err("Selected paths exceed the Windows command length limit; shorten export paths.".into());
        }
        let argv: Vec<&str> = args.iter().map(String::as_str).collect();
        let (stdout, _) = crate::hardware::run_capture(&python, &argv, 300, &[], Some(&root))?;
        serde_json::from_str(&stdout).map_err(|e| format!("Invalid packaging result: {e}"))
    }).await.map_err(|e| e.to_string())?
}


// PM-005: reopen a package by tag, or publish the exact reviewed manifest.
#[tauri::command]
pub async fn project_release_action(app: tauri::AppHandle, repository: String, project_id: String, tag: String,
    action: String, expected_digest: Option<String>, expected_repository: Option<String>, confirmed: bool) -> Result<serde_json::Value, String> {
    if !matches!(action.as_str(), "inspect" | "publish") { return Err("Unsupported release operation.".into()); }
    if tag.is_empty() || tag.len() > 80 || !tag.as_bytes()[0].is_ascii_alphanumeric()
        || !tag.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b'-'))
        || tag.ends_with('.') { return Err("Enter a valid release tag.".into()); }
    if action == "publish" && (!confirmed || !expected_digest.as_deref().is_some_and(|d| d.len() == 64 && d.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)))) {
        return Err("Review the package and explicitly confirm public redistribution.".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        let root = super::checked_root(&repository)?;
        let _guard = LOCK.lock().map_err(|_| "Project registry is busy.")?;
        let registry = load_registry(&root)?;
        if registry.active.as_deref() != Some(project_id.as_str()) { return Err("Open the intended game project first.".into()); }
        let entry = registry.projects.iter().find(|e| e.id == project_id).ok_or("Project not found.")?;
        let settings = load_manifest(entry)?.publishing.ok_or("Configure Publishing first.")?;
        if action == "publish" && (settings.provider != PublishingProvider::GithubReleases || expected_repository.is_none() || settings.repository != expected_repository) { return Err("Publishing destination changed. Reopen and confirm the intended GitHub repository.".into()); }
        let python = crate::dependencies::model_hub_python(&app, &root)?;
        let project = super::display_path(&entry.directory.join("project.json"));
        // Materialize the embedded helper in a private temp folder, avoiding
        // Windows command-line limits as the helper grows.
        let script_dir = tempfile::tempdir().map_err(|e| e.to_string())?;
        let script_path = script_dir.path().join("stage-content-release.py");
        fs::write(&script_path, RELEASE_SCRIPT).map_err(|e| e.to_string())?;
        let mut args = vec!["-I".to_owned(), "-X".into(), "utf8".into(), super::display_path(&script_path),
            format!("--project={project}"), format!("--tag={tag}")];
        if action == "publish" {
            args.extend(["--publish".into(), "--confirm-rights".into(), format!("--expected-digest={}", expected_digest.unwrap_or_default()), format!("--expected-repository={}", expected_repository.unwrap_or_default())]);
        } else { args.push("--inspect".into()); }
        let argv: Vec<&str> = args.iter().map(String::as_str).collect();
        let (stdout, _) = crate::hardware::run_capture(&python, &argv, if action == "publish" { 1800 } else { 300 }, &[], Some(&root))?;
        serde_json::from_str(&stdout).map_err(|e| format!("Invalid release result: {e}"))
    }).await.map_err(|e| e.to_string())?
}
