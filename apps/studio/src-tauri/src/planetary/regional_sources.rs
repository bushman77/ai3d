//! One-way, non-destructive import of the existing regional source data.
use super::{open_project,real_directory,read_bounded,gateway_site,regional_dem_from,regional_vegetation,regional_materials,regional_trees,PlanetIndex};
use serde::{Deserialize,Serialize};
use sha2::{Digest,Sha256};
use std::{fs,path::{Path,PathBuf},sync::Mutex};
use tauri::{AppHandle,Manager};

const SCHEMA:&str="ai3d.regional-sources.v1";
const PACK:&str="outputs/architecture/game_packs/continental_gateway_game_v1";
const FILES:[(&str,usize);5]=[
    ("earth_dem_data.mjs",1024*1024),
    ("earth_arrival.b64",1024*1024),
    ("earth_vegetation_data.mjs",2*1024*1024),
    ("earth_material_data.mjs",24*1024*1024),
    ("earth_tree_models_data.mjs",64*1024*1024),
];
static LOCK:Mutex<()>=Mutex::new(());

#[derive(Serialize,Deserialize,Debug,PartialEq)]
struct FileRecord{file:String,bytes:usize,sha256:String}
#[derive(Serialize,Deserialize,Debug)]
struct Receipt{schema:String,region_id:String,terrain_revision:String,layout_digest:String,files:Vec<FileRecord>}
#[derive(Serialize)]
pub struct SourceStatus{pub state:String,pub files:usize,pub bytes:u64}

fn root(terrain:&Path)->Result<&Path,String>{terrain.ancestors().nth(4).ok_or("Missing workspace root.".into())}
pub(super) fn original_pack(terrain:&Path)->Result<PathBuf,String>{Ok(root(terrain)?.join(PACK))}
fn destination(terrain:&Path)->Result<PathBuf,String>{
    Ok(terrain.parent().ok_or("Missing world directory.")?.join("regions/continental_gateway"))
}
fn exists(path:&Path)->Result<bool,String>{
    match fs::symlink_metadata(path){Ok(_)=>Ok(true),Err(e) if e.kind()==std::io::ErrorKind::NotFound=>Ok(false),Err(e)=>Err(e.to_string())}
}
fn record(name:&str,bytes:&[u8])->FileRecord{
    FileRecord{file:name.into(),bytes:bytes.len(),sha256:format!("{:x}",Sha256::digest(bytes))}
}
fn verify_files(dir:&Path,receipt:&Receipt)->Result<(),String>{
    real_directory(dir)?;
    if receipt.files.len()!=FILES.len(){return Err("Regional source inventory mismatch.".into());}
    for (name,cap) in FILES{
        let raw=read_bounded(&dir.join(name),cap)?;
        let expected=record(name,&raw);
        if receipt.files.iter().filter(|r|**r==expected).count()!=1{
            return Err(format!("Regional source checksum mismatch: {name}"));
        }
    }
    Ok(())
}
fn validate_sources(dir:&Path)->Result<(),String>{
    regional_dem_from(dir,dir)?;
    regional_vegetation(dir)?;
    regional_materials(dir)?;
    regional_trees(dir)?;
    Ok(())
}
fn read_receipt(dir:&Path,index:&PlanetIndex)->Result<Receipt,String>{
    real_directory(dir.parent().ok_or("Missing regions directory.")?)?;
    real_directory(dir)?;
    let raw=read_bounded(&dir.join("receipt.json"),32*1024)?;
    let receipt:Receipt=serde_json::from_slice(&raw).map_err(|e|e.to_string())?;
    if receipt.schema!=SCHEMA||receipt.region_id!="sol:surface:earth:arrival_site"||receipt.terrain_revision!=index.revision||
       receipt.layout_digest.len()!=16||!receipt.layout_digest.bytes().all(|b|b.is_ascii_hexdigit()){
        return Err("Regional source receipt is invalid or belongs to a different terrain revision.".into());
    }
    verify_files(&dir.join("sources"),&receipt)?;
    Ok(receipt)
}
pub(super) fn managed_dir(terrain:&Path,index:&PlanetIndex)->Result<Option<PathBuf>,String>{
    let dir=destination(terrain)?;
    if !exists(&dir)?{return Ok(None);}
    let receipt=read_receipt(&dir,index)?;
    let site=gateway_site(&original_pack(terrain)?)?;
    if site.digest!=receipt.layout_digest{return Err("Original AI3D game pack changed since migration; source revision must be reviewed.".into());}
    Ok(Some(dir.join("sources")))
}
fn status(terrain:&Path,index:&PlanetIndex)->Result<SourceStatus,String>{
    let dir=destination(terrain)?;
    if !exists(&dir)?{return Ok(SourceStatus{state:"legacy".into(),files:0,bytes:0});}
    let receipt=read_receipt(&dir,index)?;
    let site=gateway_site(&original_pack(terrain)?)?;
    if site.digest!=receipt.layout_digest{return Err("Original AI3D game pack changed since migration.".into());}
    Ok(SourceStatus{state:"managed".into(),files:receipt.files.len(),bytes:receipt.files.iter().map(|r|r.bytes as u64).sum()})
}
fn migrate(terrain:&Path,index:&PlanetIndex,game:&Path)->Result<SourceStatus,String>{
    let _guard=LOCK.lock().map_err(|_|"Regional migration lock unavailable.")?;
    let dir=destination(terrain)?;
    if exists(&dir)?{return status(terrain,index);}
    let pack=original_pack(terrain)?;
    // Require the original AI3D package, not a staged SpaceNova build.
    real_directory(&pack)?;
    read_bounded(&pack.join("pack.json"),1024*1024)?;
    let site=gateway_site(&pack)?;
    let game=game.canonicalize().map_err(|e|format!("Locate the existing SunRacer checkout: {e}"))?;
    let js=game.join("apps/sunracer_web/assets/js/game");
    let core=game.join("apps/core/priv/terrain");
    real_directory(&js)?;real_directory(&core)?;
    let parent=dir.parent().ok_or("Missing regional parent.")?;
    match fs::create_dir(parent){Ok(())=>{},Err(e) if e.kind()==std::io::ErrorKind::AlreadyExists=>{},Err(e)=>return Err(e.to_string())}
    real_directory(parent)?;
    let temp=tempfile::tempdir_in(parent).map_err(|e|e.to_string())?;
    let staged=temp.path().join("region");let sources=staged.join("sources");
    fs::create_dir(&staged).map_err(|e|e.to_string())?;fs::create_dir(&sources).map_err(|e|e.to_string())?;
    let mut files=Vec::new();
    for (name,cap) in FILES{
        let source=if name=="earth_arrival.b64"{&core}else{&js};
        let bytes=read_bounded(&source.join(name),cap)?;
        fs::write(sources.join(name),&bytes).map_err(|e|e.to_string())?;
        files.push(record(name,&bytes));
    }
    let receipt=Receipt{schema:SCHEMA.into(),region_id:"sol:surface:earth:arrival_site".into(),terrain_revision:index.revision.clone(),layout_digest:site.digest,files};
    verify_files(&sources,&receipt)?;
    validate_sources(&sources)?;
    fs::write(staged.join("receipt.json"),serde_json::to_vec_pretty(&receipt).map_err(|e|e.to_string())?).map_err(|e|e.to_string())?;
    // Check inputs again before publishing the complete directory.
    if gateway_site(&pack)?.digest!=receipt.layout_digest{return Err("Original pack changed during migration.".into());}
    if exists(&dir)?{return Err("Regional sources already exist; no overwrite.".into());}
    fs::rename(&staged,&dir).map_err(|e|e.to_string())?;
    status(terrain,index)
}

#[tauri::command]
pub async fn planetary_regional_sources_status(app:AppHandle,project:String,revision:String)->Result<SourceStatus,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let (terrain,index,_)=open_project(app,&project,&revision)?;
        status(&terrain,&index)
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn planetary_import_regional_sources(app:AppHandle,project:String,revision:String)->Result<SourceStatus,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let (terrain,index,_)=open_project(app.clone(),&project,&revision)?;
        let game=app.path().home_dir().map_err(|e|e.to_string())?.join("SunRacer");
        migrate(&terrain,&index,&game)
    }).await.map_err(|e|e.to_string())?
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn planetary_regional_source_receipt_rejects_missing_or_modified_files(){
        let t=tempfile::tempdir().unwrap();let dir=t.path().canonicalize().unwrap();
        let mut files=Vec::new();
        for (name,_) in FILES{let bytes=name.as_bytes();fs::write(dir.join(name),bytes).unwrap();files.push(record(name,bytes));}
        let mut receipt=Receipt{schema:SCHEMA.into(),region_id:"sol:surface:earth:arrival_site".into(),terrain_revision:"test".into(),layout_digest:"0123456789abcdef".into(),files};
        assert!(verify_files(&dir,&receipt).is_ok());
        fs::write(dir.join(FILES[0].0),b"modified").unwrap();
        assert!(verify_files(&dir,&receipt).is_err());
        fs::write(dir.join(FILES[0].0),FILES[0].0.as_bytes()).unwrap();
        receipt.files.pop();assert!(verify_files(&dir,&receipt).is_err());
    }
}
