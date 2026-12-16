//! PS-001: named publishing destinations. Configuration contains no credentials.
//! A read-only connection probe reuses Studio's managed Git / Git LFS paths.
use serde::{Deserialize, Serialize};
use std::{fs, io::{Read, Write}, path::{Path, PathBuf}, sync::Mutex};
use tauri::{AppHandle, Manager};

const SCHEMA: &str = "ai3d.publishing_sources.v1";
const LIMIT: u64 = 256 * 1024;
static LOCK: Mutex<()> = Mutex::new(());

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Source {
    pub id: String,
    pub name: String,
    pub provider: String,
    pub repository: String,
    pub branch: String,
    pub catalog: String,
}

#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Registry {
    schema: String,
    sources: Vec<Source>,
}

fn slug(value: &str) -> bool {
    !value.is_empty() && value.len() <= 64
        && value.as_bytes()[0].is_ascii_lowercase()
        && value.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
        && !value.ends_with('-')
}

fn github_segment(value: &str) -> bool {
    !value.is_empty() && value.len() <= 100
        && value.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b,b'-'|b'_'|b'.'))
        && value != "." && value != ".."
}

pub(crate) fn canonical_repository(value: &str) -> Result<String, String> {
    // Deliberately support only GitHub HTTPS URLs, not arbitrary Git transports,
    // credentials, filesystem paths or remote helpers. Auth is Git's own concern.
    let raw = value.trim();
    let path = raw.strip_prefix("https://github.com/")
        .ok_or("Use https://github.com/OWNER/REPOSITORY.git (no embedded credentials).")?;
    let path = path.strip_suffix(".git").unwrap_or(path);
    let mut parts = path.split('/');
    let owner = parts.next().unwrap_or("");
    let repo = parts.next().unwrap_or("");
    if !github_segment(owner) || !github_segment(repo) || parts.next().is_some()
        || owner.starts_with('.') || repo.starts_with('.') {
        return Err("Enter a GitHub owner and repository without a path, query or fragment.".into());
    }
    Ok(format!("https://github.com/{owner}/{repo}.git"))
}

fn valid_branch(value: &str) -> bool {
    // A conservative subset of Git ref syntax, including feature/topic branches.
    !value.is_empty() && value.len() <= 128
        && !value.starts_with('-') && !value.contains("..")
        && value.split('/').all(|part| {
            !part.is_empty() && !part.starts_with('.') && !part.ends_with('.')
                && !part.ends_with(".lock")
                && part.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b,b'_'|b'-'|b'.'))
        })
}

fn validate(mut source: Source) -> Result<Source, String> {
    if !slug(&source.id) { return Err("Source ID must start with a lowercase letter and contain only lowercase letters, digits and hyphens (1–64).".into()); }
    source.name = source.name.trim().to_owned();
    if source.name.is_empty() || source.name.chars().count() > 100 || source.name.chars().any(char::is_control) {
        return Err("Enter a display name of 1–100 characters.".into());
    }
    if source.provider != "git-lfs" || source.catalog != "catalog.json" {
        return Err("This version supports GitHub LFS with catalog.json at the repository root.".into());
    }
    source.repository = canonical_repository(&source.repository)?;
    if !valid_branch(&source.branch) { return Err("Invalid Git branch name.".into()); }
    Ok(source)
}

fn path(app: &AppHandle) -> Result<PathBuf, String> {
    Ok(app.path().app_config_dir().map_err(|e| e.to_string())?.join("publishing_sources.json"))
}

fn read(path: &Path) -> Result<Vec<Source>, String> {
    let mut file = match fs::File::open(path) {
        Ok(file) => file,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(vec![]),
        Err(e) => return Err(e.to_string()),
    };
    let mut bytes = Vec::new();
    (&mut file).take(LIMIT+1).read_to_end(&mut bytes).map_err(|e| e.to_string())?;
    if bytes.len() as u64 > LIMIT { return Err("Publishing source registry exceeds size limit.".into()); }
    let registry: Registry = serde_json::from_slice(&bytes).map_err(|e| format!("Publishing sources: {e}"))?;
    if registry.schema != SCHEMA || registry.sources.len() > 100 { return Err("Unsupported publishing source registry.".into()); }
    let mut sources = Vec::new();
    for source in registry.sources {
        let source = validate(source)?;
        if sources.iter().any(|s: &Source| s.id == source.id) {
            return Err("Duplicate publishing source ID.".into());
        }
        sources.push(source);
    }
    Ok(sources)
}

fn write(path: &Path, sources: Vec<Source>) -> Result<Vec<Source>, String> {
    let parent = path.parent().ok_or("Missing configuration directory")?;
    fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    let registry = Registry { schema: SCHEMA.into(), sources };
    let mut tmp = tempfile::NamedTempFile::new_in(parent).map_err(|e| e.to_string())?;
    serde_json::to_writer_pretty(tmp.as_file_mut(), &registry).map_err(|e| e.to_string())?;
    tmp.write_all(b"\n").map_err(|e| e.to_string())?;
    tmp.as_file().sync_all().map_err(|e| e.to_string())?;
    tmp.persist(path).map_err(|e| e.to_string())?;
    Ok(registry.sources)
}

#[tauri::command]
pub fn publishing_sources(app: AppHandle) -> Result<Vec<Source>, String> {
    read(&path(&app)?)
}

#[tauri::command]
pub fn save_publishing_source(app: AppHandle, source: Source, update: bool) -> Result<Vec<Source>, String> {
    let source = validate(source)?;
    let _guard = LOCK.lock().map_err(|_| "Publishing source registry is busy.")?;
    let path = path(&app)?;
    let mut sources = read(&path)?;
    match sources.iter().position(|s| s.id == source.id) {
        Some(i) if update => sources[i] = source,
        Some(_) => return Err("Source ID already exists. Edit the existing source or choose a new ID.".into()),
        None if update => return Err("Source no longer exists.".into()),
        None if sources.len() >= 100 => return Err("Publishing source limit reached.".into()),
        None => sources.push(source),
    }
    write(&path, sources)
}

#[tauri::command]
pub fn remove_publishing_source(app: AppHandle, id: String, confirmed: bool) -> Result<Vec<Source>, String> {
    if !confirmed || !slug(&id) { return Err("Confirm removal of a valid source ID.".into()); }
    let _guard = LOCK.lock().map_err(|_| "Publishing source registry is busy.")?;
    let path = path(&app)?;
    let mut sources = read(&path)?;
    let i = sources.iter().position(|s| s.id == id).ok_or("Source no longer exists.")?;
    sources.remove(i);
    write(&path, sources)
}

#[derive(Serialize)]
pub struct Probe {
    git_version: String,
    lfs_version: String,
    branch_commit: String,
}

#[tauri::command]
pub async fn test_publishing_source(app: AppHandle, id: String) -> Result<Probe, String> {
    let source = read(&path(&app)?)?.into_iter().find(|s| s.id == id).ok_or("Save the publishing source first.")?;
    let root = crate::checked_root(&crate::load_settings(app.clone())?.repository)?;
    let overrides = crate::dependencies::read_overrides(&app, &root)?;
    tauri::async_runtime::spawn_blocking(move || {
        let resolve = |id: &str| -> Result<String,String> {
            if let Some(value) = overrides.get(id) {
                let path = Path::new(value);
                if path.is_absolute() && path.is_file() { return Ok(value.clone()); }
                return Err(format!("Configured {id} executable is missing. Check Dependencies."));
            }
            crate::locate(&[id], &[]).ok_or_else(|| format!("{id} not found. Use the Dependency Manager."))
        };
        let git = resolve("git")?;
        let lfs = resolve("git-lfs")?;
        let dir = tempfile::tempdir().map_err(|e| e.to_string())?;
        let variables = vec![
            ("GIT_TERMINAL_PROMPT".into(), "0".into()),
            ("GCM_INTERACTIVE".into(), "never".into()),
        ];
        let run = |exe: &str,args: &[&str],seconds: u64| {
            crate::hardware::run_capture(exe,args,seconds,&variables,Some(dir.path()))
                .map(|(out,err)| if out.trim().is_empty() {err} else {out})
        };
        let git_version = run(&git,&["--version"],6).map_err(|_| "Git version check failed.")?;
        let lfs_version = run(&lfs,&["version"],6).map_err(|_| "Git LFS version check failed.")?;
        let git_version = git_version.lines().find(|v| v.starts_with("git version ")).ok_or("Unexpected Git version output.")?.to_owned();
        let lfs_version = lfs_version.lines().find(|v| v.starts_with("git-lfs/")).ok_or("Unexpected Git LFS version output.")?.to_owned();
        let reference = format!("refs/heads/{}",source.branch);
        // Do not clone, check out, initialize a repository, run remote hooks
        // or change global Git configuration. Use the user's credential helper.
        let refs = run(&git,&["-c","protocol.file.allow=never","-c","protocol.ext.allow=never",
            "ls-remote","--exit-code","--heads",&source.repository,&reference],30)
            .map_err(|_| "Cannot read the GitHub branch. Check the URL, branch, network and Git credentials. The repository must already exist with an initial commit.")?;
        let commit = refs.lines().find_map(|line| {
            let (sha, name) = line.split_once('\t')?;
            (name == reference && sha.len() == 40 && sha.bytes().all(|b| b.is_ascii_hexdigit())).then(||sha.to_owned())
        }).ok_or("Remote did not return the requested branch.")?;
        Ok(Probe { git_version, lfs_version, branch_commit: commit })
    }).await.map_err(|e| e.to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;
    fn example() -> Source {
        Source { id:"spacenova-production".into(),name:"SpaceNova Production".into(),provider:"git-lfs".into(),
            repository:"https://github.com/bushman77/SpaceNova-Assets".into(),branch:"main".into(),catalog:"catalog.json".into() }
    }
    #[test]
    fn source_validation_rejects_unsafe_urls_and_refs() {
        assert_eq!(validate(example()).unwrap().repository,"https://github.com/bushman77/SpaceNova-Assets.git");
        for bad in ["file:///tmp/repo","https://token@github.com/a/b","https://github.com/a/b?token=secret",
                    "https://github.com/a/b/../c","https://github.com.evil/a/b","ext::command"] {
            let mut s=example();s.repository=bad.into();assert!(validate(s).is_err(),"{bad}");
        }
        for bad in ["-bad","a/../b","a//b","a.lock","a@{b","refs/heads/a?"] {
            let mut s=example();s.branch=bad.into();assert!(validate(s).is_err(),"{bad}");
        }
        let mut s=example();s.id="../source".into();assert!(validate(s).is_err());
    }
    #[test]
    fn registry_roundtrips_and_rejects_duplicate_ids() {
        let dir=tempfile::tempdir().unwrap();let file=dir.path().join("publishing_sources.json");
        assert!(read(&file).unwrap().is_empty());
        let source=validate(example()).unwrap();
        write(&file,vec![source.clone()]).unwrap();
        assert_eq!(read(&file).unwrap(),vec![source.clone()]);
        write(&file,vec![source.clone(),source]).unwrap();assert!(read(&file).is_err());
    }
}
