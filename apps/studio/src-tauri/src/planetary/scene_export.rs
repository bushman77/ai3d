//! Explicit user-selected static scene export. Never grants play access.
use super::{open_project,verify_glb,display_path};
use base64::{engine::general_purpose::STANDARD,Engine as _};
use serde::Serialize;
use std::{io::Write,path::Path};
use tauri::AppHandle;
use tauri_plugin_dialog::DialogExt;

const LIMIT:usize=128*1024*1024;

fn validate(format:&str,raw:&[u8])->Result<(),String>{
    if raw.is_empty()||raw.len()>LIMIT{return Err("Empty or oversized export.".into());}
    match format{
        "glb"=>verify_glb(raw),
        "gltf"=>{
            let doc:serde_json::Value=serde_json::from_slice(raw).map_err(|e|e.to_string())?;
            if doc["asset"]["version"].as_str()!=Some("2.0")||!doc["meshes"].as_array().is_some_and(|v|!v.is_empty()){
                return Err("Invalid glTF scene.".into());
            }
            for name in ["buffers","images"]{
                if let Some(items)=doc[name].as_array(){
                    for item in items{
                        if let Some(uri)=item.get("uri"){
                            if !uri.as_str().is_some_and(|s|s.starts_with("data:")){
                                return Err("External glTF resources are not supported.".into());
                            }
                        }
                    }
                }
            }
            Ok(())
        }
        "obj"=>{
            let text=std::str::from_utf8(raw).map_err(|e|e.to_string())?;
            if !text.starts_with("# AI3D static geometry; metres; no material library\n")||
               !text.lines().any(|l|l.starts_with("v "))||!text.lines().any(|l|l.starts_with("f ")){
                return Err("Invalid OBJ geometry.".into());
            }
            Ok(())
        }
        "stl"=>{
            if raw.len()<84{return Err("Truncated STL.".into());}
            let triangles=u32::from_le_bytes(raw[80..84].try_into().unwrap()) as usize;
            if triangles==0||triangles>2_000_000||triangles.checked_mul(50).and_then(|n|n.checked_add(84))!=Some(raw.len()){
                return Err("Invalid binary STL length.".into());
            }
            Ok(())
        }
        _=>Err("Unsupported scene export format.".into())
    }
}

fn save_new(path:&Path,raw:&[u8])->Result<(),String>{
    let parent=path.parent().ok_or("Missing export directory.")?;
    let mut temp=tempfile::NamedTempFile::new_in(parent).map_err(|e|e.to_string())?;
    temp.write_all(raw).map_err(|e|e.to_string())?;
    temp.as_file().sync_all().map_err(|e|e.to_string())?;
    temp.persist_noclobber(path).map_err(|e|format!("Could not save new export (existing files are never overwritten): {e}"))?;
    Ok(())
}

#[derive(Serialize)]
pub struct SavedExport{path:String,bytes:usize}
#[tauri::command]
pub async fn planetary_save_export(app:AppHandle,project:String,revision:String,format:String,filename:String,payload:String)->Result<Option<SavedExport>,String>{
    tauri::async_runtime::spawn_blocking(move||{
        open_project(app.clone(),&project,&revision)?;
        let label=match format.as_str(){"glb"=>"Binary glTF","gltf"=>"Embedded glTF","obj"=>"Wavefront OBJ","stl"=>"Binary STL","eqg"=>"EQG zone archive",_=>return Err("Unsupported scene export format.".into())};
        if filename.len()>128||!filename.ends_with(&format!(".{format}"))||
           !filename.bytes().all(|c|c.is_ascii_alphanumeric()||matches!(c,b'_'|b'-'|b'.')){
            return Err("Invalid suggested export filename.".into());
        }
        if payload.len()>((LIMIT+2)/3)*4{return Err("Export exceeds size limit.".into());}
        let raw=STANDARD.decode(payload.as_bytes()).map_err(|e|e.to_string())?;
        drop(payload);
        if format!="eqg"{validate(&format,&raw)?;}
        let Some(file)=app.dialog().file().set_title("Save world scene export").set_file_name(&filename)
            .add_filter(label,&[format.as_str()]).blocking_save_file() else{return Ok(None);};
        let mut path=file.into_path().map_err(|e|e.to_string())?;
        match path.extension().and_then(|v|v.to_str()){
            None=>{path.set_extension(&format);},
            Some(ext) if ext.eq_ignore_ascii_case(&format)=>{},
            _=>return Err(format!("Choose a .{format} filename.")),
        }
        // Recheck world identity after the native dialog. No automatic write
        // into the source world and no implicit overwrite.
        open_project(app,&project,&revision)?;
        if path.exists(){return Err("Export already exists; choose a new filename.".into());}
        let output=if format=="eqg"{
            let zone=path.file_stem().and_then(|s|s.to_str()).ok_or("Missing EQG zone name.")?;
            super::eqg_compile::compile(&raw,zone)?
        }else{raw};
        save_new(&path,&output)?;
        Ok(Some(SavedExport{path:display_path(&path),bytes:output.len()}))
    }).await.map_err(|e|e.to_string())?
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn planetary_export_rejects_bad_payloads(){
        assert!(validate("eqg",b"not eqg").is_err());
        assert!(validate("glb",b"glTF").is_err());
        assert!(validate("gltf",br#"{"asset":{"version":"2.0"},"meshes":[{}],"buffers":[{"uri":"https://example.com/file.bin"}]}"#).is_err());
        assert!(validate("gltf",br#"{"asset":{"version":"2.0"},"meshes":[{}],"buffers":[{"uri":"data:application/octet-stream;base64,AA=="}]}"#).is_ok());
        let mut stl=vec![0;134];stl[80]=1;assert!(validate("stl",&stl).is_ok());stl.pop();assert!(validate("stl",&stl).is_err());
        assert!(validate("obj",b"# AI3D static geometry; metres; no material library\nv 0 0 0\nf 1 2 3\n").is_ok());
    }
    #[test]
    fn planetary_export_never_overwrites_existing_files(){
        let t=tempfile::tempdir().unwrap();let path=t.path().join("world.obj");
        save_new(&path,b"first").unwrap();assert!(save_new(&path,b"second").is_err());
        assert_eq!(std::fs::read(path).unwrap(),b"first");
    }
}
