//! Studio commands for character inspection and repair.
//!
//! These run the same `ai3d.character_qa` implementation the terminal uses, so
//! Studio and the CLI can never drift apart. No shell is involved: the
//! configured Python runtime is invoked directly with a structured argument
//! list, and every path is validated to sit inside the workspace before it is
//! passed on. Inspection is CPU only and needs neither Blender nor a GPU.
use super::{checked_root, display_path, load_settings, validate_character_name};
use serde_json::{json, Value};
use std::{
    fs,
    io::Read,
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::Mutex,
};

const MAX_REPORT_BYTES: usize = 24 * 1024 * 1024;
// Only the pipeline's own character assets may be inspected or repaired.
const ALLOWED_FILES: [&str; 2] = ["07_rigged.glb", "06_game.glb"];

struct Active {
    child: Child,
    name: String,
}
static ACTIVE: Mutex<Option<Active>> = Mutex::new(None);

fn reap(slot: &mut Option<Active>) {
    if let Some(active) = slot.as_mut() {
        if matches!(active.child.try_wait(), Ok(Some(_))) {
            *slot = None;
        }
    }
}

/// Resolve `outputs/<directory>/<file>` and prove it stays inside the workspace.
///
/// `directory` may be the character itself or one of its repair revisions, so
/// a revision can be re-inspected and compared. Symlinks are refused outright
/// rather than followed, and the canonical path must still be under the
/// workspace, which blocks both traversal and link escapes.
fn checked_asset(root: &Path, directory: &str, file: &str) -> Result<PathBuf, String> {
    validate_character_name(directory)?;
    if !ALLOWED_FILES.contains(&file) {
        return Err(format!(
            "Only {} may be inspected.",
            ALLOWED_FILES.join(" or ")
        ));
    }
    let outputs = root.join("outputs");
    let canonical_outputs = outputs
        .canonicalize()
        .map_err(|e| format!("Cannot resolve the outputs folder: {e}"))?;
    let home = canonical_outputs.join(directory);
    if !fs::symlink_metadata(&home)
        .map(|m| m.is_dir())
        .unwrap_or(false)
    {
        return Err("That character directory does not exist.".into());
    }
    if home.canonicalize().map_err(|e| e.to_string())? != home {
        return Err("Linked character directories are not supported.".into());
    }
    let asset = home.join(file);
    if !fs::symlink_metadata(&asset)
        .map(|m| m.is_file())
        .unwrap_or(false)
    {
        return Err(format!("{file} is not present in {directory}."));
    }
    let real = asset.canonicalize().map_err(|e| e.to_string())?;
    if real != asset || !real.starts_with(&canonical_outputs) {
        return Err("Linked character assets are not supported.".into());
    }
    Ok(real)
}

fn run_qa(
    app: &tauri::AppHandle,
    root: &Path,
    name: &str,
    args: Vec<String>,
) -> Result<Value, String> {
    let python = super::dependencies::model_hub_python(app, root)?;
    if !root.join("ai3d/character_qa/cli.py").is_file() {
        return Err("This workspace predates character inspection. Select an \
                    updated AI3D checkout in Settings."
            .into());
    }
    let mut slot = ACTIVE.lock().map_err(|_| "Inspection lock unavailable")?;
    reap(&mut slot);
    if slot.is_some() {
        return Err("Another inspection or repair is already running.".into());
    }
    let mut child = Command::new(python)
        .args(["-u", "-X", "utf8", "-m", "ai3d.character_qa.cli"])
        .args(&args)
        .current_dir(root)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("Cannot start the inspector: {e}"))?;
    // Take the pipes before the child goes into the slot, so this thread can
    // read them while the child itself stays cancellable. Using
    // wait_with_output would mean removing the child from the slot for the
    // whole run, which would silently make cancellation a no-op.
    let mut out = child.stdout.take().ok_or("No inspector output stream")?;
    let mut err = child.stderr.take().ok_or("No inspector error stream")?;
    *slot = Some(Active {
        child,
        name: name.to_owned(),
    });
    drop(slot);

    // Both reads are bounded, and both end when the child exits or is killed.
    let mut stdout_buf = Vec::new();
    let mut stderr_buf = Vec::new();
    let read = std::thread::scope(|scope| {
        let handle = scope.spawn(|| {
            let mut sink = Vec::new();
            let result = err.by_ref().take(64 * 1024).read_to_end(&mut sink);
            (result, sink)
        });
        let primary = out
            .by_ref()
            .take(MAX_REPORT_BYTES as u64 + 1)
            .read_to_end(&mut stdout_buf);
        let (secondary, sink) = handle.join().unwrap_or_else(|_| (Ok(0), Vec::new()));
        stderr_buf = sink;
        primary.and(secondary)
    });

    let status = {
        let mut slot = ACTIVE.lock().map_err(|_| "Inspection lock unavailable")?;
        match slot.take() {
            Some(mut active) => active
                .child
                .wait()
                .map_err(|e| format!("The inspector did not finish: {e}"))?,
            // Cancelled: the child was already killed and reaped.
            None => return Err("The inspection was cancelled.".into()),
        }
    };
    read.map_err(|e| format!("Could not read the inspector's output: {e}"))?;
    if stdout_buf.len() > MAX_REPORT_BYTES {
        return Err("The inspection report is unexpectedly large.".into());
    }

    let stderr = String::from_utf8_lossy(&stderr_buf).trim().to_owned();
    // Exit 0 is clean, 1 means findings, 2 means a human must look. Only a
    // higher code is a tool failure; findings are a normal result.
    let code = status.code().unwrap_or(-1);
    if !(0..=2).contains(&code) {
        return Err(if stderr.is_empty() {
            format!("The inspector exited with code {code}.")
        } else {
            stderr
        });
    }
    serde_json::from_slice::<Value>(&stdout_buf).map_err(|e| {
        if stderr.is_empty() {
            format!("The inspector returned unreadable output: {e}")
        } else {
            stderr
        }
    })
}

#[tauri::command]
pub async fn character_qa_inspect(
    app: tauri::AppHandle,
    name: String,
    file: Option<String>,
) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let root = checked_root(&load_settings(app.clone())?.repository)?;
        let file = file.unwrap_or_else(|| ALLOWED_FILES[0].to_owned());
        let asset = checked_asset(&root, &name, &file)?;
        let report = run_qa(
            &app,
            &root,
            &name,
            vec![
                "inspect".into(),
                asset.to_string_lossy().into_owned(),
                "--json".into(),
            ],
        )?;
        Ok(json!({"report": report, "file": display_path(&asset)}))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
pub async fn character_qa_repair(
    app: tauri::AppHandle,
    name: String,
    file: Option<String>,
    dry_run: Option<bool>,
) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let root = checked_root(&load_settings(app.clone())?.repository)?;
        let file = file.unwrap_or_else(|| ALLOWED_FILES[0].to_owned());
        let asset = checked_asset(&root, &name, &file)?;
        // Never repair a character that a generation job still owns.
        if super::character_jobs::runner_busy(&root)? {
            return Err("A generation job is running. Finish or cancel it before \
                        repairing a character."
                .into());
        }
        let mut args = vec![
            "repair".into(),
            asset.to_string_lossy().into_owned(),
            "--json".into(),
        ];
        if dry_run.unwrap_or(false) {
            args.push("--dry-run".into());
        }
        let result = run_qa(&app, &root, &name, args)?;
        Ok(result)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
pub async fn character_qa_revisions(app: tauri::AppHandle, name: String) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let root = checked_root(&load_settings(app.clone())?.repository)?;
        validate_character_name(&name)?;
        let home = root.join("outputs").join(&name);
        let rows = run_qa(
            &app,
            &root,
            &name,
            vec![
                "revisions".into(),
                home.to_string_lossy().into_owned(),
                "--json".into(),
            ],
        )?;
        Ok(json!({"revisions": rows}))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
pub async fn character_qa_cancel() -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || {
        let mut slot = ACTIVE.lock().map_err(|_| "Inspection lock unavailable")?;
        reap(&mut slot);
        if let Some(mut active) = slot.take() {
            let _ = active.child.kill();
            let _ = active.child.wait();
        }
        Ok(())
    })
    .await
    .map_err(|e| e.to_string())?
}

pub fn stop_on_exit() {
    if let Ok(mut slot) = ACTIVE.try_lock() {
        if let Some(mut active) = slot.take() {
            let _ = active.child.kill();
            let _ = active.child.wait();
        }
    }
}

/// Name of the character currently being inspected, for the UI's status line.
pub(super) fn active_name() -> Option<String> {
    let mut slot = ACTIVE.try_lock().ok()?;
    reap(&mut slot);
    slot.as_ref().map(|a| a.name.clone())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn workspace() -> (tempfile::TempDir, PathBuf) {
        let tmp = tempfile::tempdir().unwrap();
        let root = tmp.path().canonicalize().unwrap();
        fs::create_dir_all(root.join("outputs/pilot")).unwrap();
        fs::write(root.join("outputs/pilot/07_rigged.glb"), b"glTF").unwrap();
        (tmp, root)
    }

    #[test]
    fn accepts_a_real_character_asset() {
        let (_tmp, root) = workspace();
        let path = checked_asset(&root, "pilot", "07_rigged.glb").unwrap();
        assert!(path.ends_with("outputs/pilot/07_rigged.glb"));
    }

    #[test]
    fn accepts_a_published_repair_revision() {
        let (_tmp, root) = workspace();
        fs::create_dir_all(root.join("outputs/pilot_repaired")).unwrap();
        fs::write(root.join("outputs/pilot_repaired/07_rigged.glb"), b"glTF").unwrap();
        assert!(checked_asset(&root, "pilot_repaired", "07_rigged.glb").is_ok());
    }

    #[test]
    fn rejects_traversal_and_unexpected_files() {
        let (_tmp, root) = workspace();
        assert!(checked_asset(&root, "../pilot", "07_rigged.glb").is_err());
        assert!(checked_asset(&root, "pilot", "../../etc/passwd").is_err());
        assert!(checked_asset(&root, "pilot", "notes.txt").is_err());
        assert!(checked_asset(&root, "missing", "07_rigged.glb").is_err());
        assert!(checked_asset(&root, "pilot", "06_game.glb").is_err());
    }

    #[cfg(unix)]
    #[test]
    fn rejects_symlinked_directories_and_assets() {
        let (_tmp, root) = workspace();
        let outside = root.join("outside");
        fs::create_dir_all(&outside).unwrap();
        fs::write(outside.join("07_rigged.glb"), b"glTF").unwrap();
        std::os::unix::fs::symlink(&outside, root.join("outputs/linked")).unwrap();
        assert!(checked_asset(&root, "linked", "07_rigged.glb").is_err());

        std::os::unix::fs::symlink(
            outside.join("07_rigged.glb"),
            root.join("outputs/pilot/06_game.glb"),
        )
        .unwrap();
        assert!(checked_asset(&root, "pilot", "06_game.glb").is_err());
    }
}
