//! Native picker for local AI3D heightfield atlases. No caller-provided commands.
use super::{checked_root, load_settings};
use serde::Serialize;
use std::{fs, path::PathBuf, process::{Command, Stdio}, sync::Mutex};
use tauri::AppHandle;
use tauri_plugin_dialog::DialogExt;

static IMPORT: Mutex<()> = Mutex::new(());

#[derive(serde::Deserialize, Serialize)]
pub struct Receipt {
    name: String,
    tiles: usize,
    pages: usize,
    mismatches: usize,
}

fn workspace(app: &AppHandle, repository: &str) -> Result<PathBuf, String> {
    let root = checked_root(repository)?;
    if root != checked_root(&load_settings(app.clone())?.repository)? {
        return Err("Workspace changed. Choose the atlas again.".into());
    }
    Ok(root)
}

#[tauri::command]
pub async fn import_world_atlas(app: AppHandle, repository: String) -> Result<Option<Receipt>, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let _guard = IMPORT.try_lock().map_err(|_| "Another atlas import is running.")?;
        let root = workspace(&app, &repository)?;
        let selection = app.dialog().file()
            .set_title("Import AI3D heightfield atlas and adjacent scene pages")
            .add_filter("AI3D atlas manifest", &["json"])
            .blocking_pick_file();
        let Some(file) = selection else { return Ok(None); };
        let path = file.into_path().map_err(|e| e.to_string())?;
        if !path.is_absolute() || !path.is_file() || workspace(&app, &repository)? != root {
            return Err("Choose a local manifest in the active workspace session.".into());
        }

        // Run helpers from this build, never Python modules in the selected folder.
        let python = crate::dependencies::model_hub_python(&app, &root)?;
        let temp = tempfile::tempdir().map_err(|e| e.to_string())?;
        for (name, source) in [
            ("import_world_library.py", include_str!(concat!(env!("OUT_DIR"), "/import_world_library.py"))),
            ("terrain_viewer.py", include_str!(concat!(env!("OUT_DIR"), "/terrain_viewer.py"))),
            ("world_scene_pages.py", include_str!(concat!(env!("OUT_DIR"), "/world_scene_pages.py"))),
        ] {
            fs::write(temp.path().join(name), source).map_err(|e| e.to_string())?;
        }
        let mut cmd = Command::new(python);
        cmd.current_dir(temp.path()).args(["-I", "-B", "import_world_library.py"])
            .arg(&root).arg(&path).stdin(Stdio::null());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(0x08000000);
        }
        let output = cmd.output().map_err(|e| format!("Start atlas import: {e}"))?;
        if !output.status.success() {
            let message = String::from_utf8_lossy(&output.stderr);
            return Err(if message.trim().is_empty() {
                format!("Atlas import stopped ({})", output.status)
            } else {
                message.trim().chars().take(1024).collect::<String>()
            });
        }
        serde_json::from_slice::<Receipt>(&output.stdout).map(Some)
            .map_err(|e| format!("Read import result: {e}. Refresh Worlds before retrying."))
    }).await.map_err(|e| e.to_string())?
}
