use base64::{engine::general_purpose::STANDARD, Engine};
use std::{io::Write, path::Path};
use tauri_plugin_dialog::DialogExt;

const MAX_BYTES: usize = 5 * 1024 * 1024;

fn decode_model(encoded: &str) -> Result<Vec<u8>, String> {
    if encoded.len() > ((MAX_BYTES + 2) / 3) * 4 {
        return Err("The character exceeds the 5 MiB export limit.".into());
    }
    let data = STANDARD.decode(encoded).map_err(|e| e.to_string())?;
    if data.len() < 20
        || data.len() > MAX_BYTES
        || !data.starts_with(b"glTF\x02\0\0\0")
        || data[8..12] != (data.len() as u32).to_le_bytes()
        || &data[16..20] != b"JSON"
    {
        return Err("Expected a binary glTF 2.0 character.".into());
    }
    Ok(data)
}

fn write_new(path: &Path, data: &[u8]) -> Result<(), String> {
    if !path.is_absolute()
        || !path.extension().and_then(|s| s.to_str()).is_some_and(|s| s.eq_ignore_ascii_case("glb"))
    {
        return Err("Choose an absolute path ending in .glb.".into());
    }
    let parent = path.parent().ok_or("Choose a destination folder.")?;
    let mut tmp = tempfile::NamedTempFile::new_in(parent).map_err(|e| e.to_string())?;
    tmp.write_all(data).map_err(|e| e.to_string())?;
    tmp.persist_noclobber(path).map_err(|e| {
        if e.error.kind() == std::io::ErrorKind::AlreadyExists {
            "That file already exists. Choose a new name.".to_owned()
        } else {
            e.to_string()
        }
    })?;
    Ok(())
}

// The frontend supplies model bytes only. The native dialog selects the destination.
#[tauri::command]
pub async fn save_creator_glb(app: tauri::AppHandle, encoded: String) -> Result<Option<String>, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let bytes = decode_model(&encoded)?;
        let selected = app.dialog().file()
            .set_title("Export character to a new GLB")
            .add_filter("GLB", &["glb"])
            .set_file_name("earth_transit.glb")
            .blocking_save_file();
        let Some(file) = selected else { return Ok(None) };
        let mut path = file.into_path().map_err(|e| e.to_string())?;
        if path.extension().is_none() {
            path.set_extension("glb");
        }
        write_new(&path, &bytes)?;
        Ok(Some(crate::display_path(&path)))
    }).await.map_err(|e| e.to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn accept_starter_and_reject_truncation() {
        let model = include_bytes!("../../src/characters/transit.glb");
        assert_eq!(decode_model(&STANDARD.encode(model)).unwrap().as_slice(), &model[..]);
        assert!(decode_model(&STANDARD.encode(&model[..50])).is_err());
        assert!(decode_model("AAAA").is_err());
    }

    #[test]
    fn only_create_new_glbs() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("crew.glb");
        assert!(write_new(&dir.path().join("crew.txt"), b"first").is_err());
        write_new(&path, b"first").unwrap();
        assert!(write_new(&path, b"second").is_err());
        assert_eq!(std::fs::read(path).unwrap(), b"first");
    }
}
