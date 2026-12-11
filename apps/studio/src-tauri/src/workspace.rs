//! First-run provisioning from installer-owned resources. No network or Git.
use super::{checked_root, load_settings, save_settings, Settings};
use std::{fs, path::{Path,PathBuf}};
use tauri::Manager;

const MARKER:&str="ai3d-payload.json";
static LOCK:std::sync::Mutex<()>=std::sync::Mutex::new(());

fn payload_commit(root:&Path)->Result<String,String>{
    let bytes=fs::read(root.join(MARKER)).map_err(|e|format!("Pipeline payload: {e}"))?;
    if bytes.len()>4096{return Err("Invalid pipeline manifest size".into());}
    let m:serde_json::Value=serde_json::from_slice(&bytes).map_err(|e|e.to_string())?;
    let sha=m["commit"].as_str().unwrap_or("");
    if m["schema"]!="ai3d.pipeline-payload.v1" || sha.len()!=40 || !sha.bytes().all(|b|b.is_ascii_hexdigit()){
        return Err("Invalid bundled pipeline manifest".into());
    }
    if !root.join("ai3d/cli.py").is_file()||!root.join("config/default.json").is_file(){
        return Err("Bundled pipeline is incomplete".into());
    }
    Ok(sha.to_owned())
}
fn copy_tree(source:&Path,dest:&Path,count:&mut usize,bytes:&mut u64)->Result<(),String>{
    fs::create_dir(dest).map_err(|e|e.to_string())?;
    for entry in fs::read_dir(source).map_err(|e|e.to_string())?{
        let entry=entry.map_err(|e|e.to_string())?;
        let kind=entry.file_type().map_err(|e|e.to_string())?;
        let target=dest.join(entry.file_name());
        if kind.is_dir(){copy_tree(&entry.path(),&target,count,bytes)?;}
        else if kind.is_file(){
            *count+=1;*bytes+=entry.metadata().map_err(|e|e.to_string())?.len();
            if *count>10000||*bytes>128*1024*1024{return Err("Pipeline resource exceeds size limit".into());}
            fs::copy(entry.path(),target).map_err(|e|e.to_string())?;
        }else{return Err("Unexpected non-regular pipeline resource".into());}
    }
    Ok(())
}
fn provision(source:&Path,root:&Path)->Result<PathBuf,String>{
    let sha=payload_commit(source)?;
    fs::create_dir_all(root).map_err(|e|e.to_string())?;
    let dest=root.join("workspace");
    if dest.exists(){
        // Never merge over user data. Reuse an existing valid workspace.
        if payload_commit(&dest).is_ok(){return checked_root(&dest.to_string_lossy());}
        return Err("Existing workspace is not a valid managed installation; left unchanged.".into());
    }
    let stage=root.join(format!(".workspace-{}-{}",std::process::id(),
        std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_nanos()));
    let result=(||{
        let mut count=0;
        let mut bytes=0;
        copy_tree(source,&stage,&mut count,&mut bytes)?;
        if payload_commit(&stage)?!=sha{return Err("Pipeline copy manifest mismatch".into());}
        for name in ["outputs","models","assets","runtimes","cache","logs"]{
            fs::create_dir_all(stage.join(name)).map_err(|e|e.to_string())?;
        }
        fs::rename(&stage,&dest).map_err(|e|e.to_string())?;
        checked_root(&dest.to_string_lossy())
    })();
    if stage.exists(){let _=fs::remove_dir_all(&stage);}
    result
}

#[tauri::command]
pub async fn initialize_workspace(app:tauri::AppHandle,managed:Option<bool>)->Result<Settings,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let _guard=LOCK.lock().map_err(|_|"Workspace setup lock unavailable")?;
        let mut settings=load_settings(app.clone())?;
        if !managed.unwrap_or(false)&&checked_root(&settings.repository).is_ok(){return Ok(settings);}
        let source=app.path().resource_dir().map_err(|e|e.to_string())?.join("pipeline-payload");
        if !source.join(MARKER).is_file(){
            // Development mode keeps explicit checkout registration available.
            return Err("No bundled pipeline found. Use the AI3D build manager to create an installer, or register an existing development checkout in Settings.".into());
        }
        let root=app.path().app_local_data_dir().map_err(|e|e.to_string())?;
        let dest=provision(&source,&root)?;
        settings.repository=dest.to_string_lossy().into_owned();
        settings.last_project=None;
        save_settings(app,settings)
    }).await.map_err(|e|e.to_string())?
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn provision_preserves_existing_user_files(){
        let root=std::env::temp_dir().join(format!("ai3d-provision-{}-{}",std::process::id(),
            std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()));
        let source=root.join("payload");
        fs::create_dir_all(source.join("ai3d")).unwrap();
        fs::create_dir_all(source.join("config")).unwrap();
        fs::write(source.join("ai3d/cli.py"),"# test").unwrap();
        fs::write(source.join("config/default.json"),"{}").unwrap();
        fs::write(source.join(MARKER),serde_json::json!({"schema":"ai3d.pipeline-payload.v1","commit":"a".repeat(40)}).to_string()).unwrap();
        let install=root.join("install");
        let workspace=provision(&source,&install).unwrap();
        fs::write(workspace.join("outputs/user.txt"),"keep").unwrap();
        assert_eq!(provision(&source,&install).unwrap(),workspace);
        assert_eq!(fs::read_to_string(workspace.join("outputs/user.txt")).unwrap(),"keep");
        fs::remove_dir_all(root).unwrap();
    }
}
