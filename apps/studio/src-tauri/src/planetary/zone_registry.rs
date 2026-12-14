//! Sparse authoring registry. Draft records are not publication records.
use super::{open_project,gateway_site,real_directory,read_bounded,PlanetIndex};
use serde::{Deserialize,Serialize};
use std::{fs,path::{Path,PathBuf},io::Write,sync::Mutex};
use tauri::AppHandle;

const REGION:&str="sol:surface:earth:arrival_site";
const SCHEMA:&str="ai3d.zone-draft.v1";
static LOCK:Mutex<()>=Mutex::new(());

#[derive(Debug,Clone,PartialEq,Serialize,Deserialize)]
pub struct ZoneDraft {
    schema:String, region_id:String, name:String, parent_tile:String,
    terrain_revision:String, source_layout_digest:String, status:String,
    anchor_latitude:f64, anchor_longitude:f64, bounds_m:[f64;4],
    coordinate_frame:String,
}

fn gateway_tile(level:u32)->String{
    // Canonical Gateway anchor (45,-110) belongs to +Z. This adapter
    // computes the parent tile at the imported world's segmentation level.
    let lat=45f64.to_radians();let lon=(-110f64).to_radians();
    let x=lat.cos()*lon.cos();let y=lat.cos()*lon.sin();let z=lat.sin();
    let n=1usize<<level;
    let cell=|v:f64|(((v+1.0)*n as f64/2.0).floor().max(0.0) as usize).min(n-1);
    format!("earth/pz/L{level}/{}/{}",cell(y/z),cell(-x/z))
}
fn expected(index:&PlanetIndex,digest:&str)->ZoneDraft{
    ZoneDraft{schema:SCHEMA.into(),region_id:REGION.into(),name:"Continental Gateway".into(),
        parent_tile:gateway_tile(index.zone_level),terrain_revision:index.revision.clone(),
        source_layout_digest:digest.into(),status:"draft".into(),
        anchor_latitude:45.0,anchor_longitude:-110.0,
        bounds_m:[-8000.0,8000.0,-8000.0,8000.0],
        coordinate_frame:"east-up-south-metres".into()}
}
fn folder(terrain:&Path)->Result<PathBuf,String>{
    Ok(terrain.parent().ok_or("Missing world directory.")?.join("zones"))
}
fn read_draft(dir:&Path)->Result<Option<ZoneDraft>,String>{
    match fs::symlink_metadata(dir){
        Err(e) if e.kind()==std::io::ErrorKind::NotFound=>return Ok(None),
        Err(e)=>return Err(e.to_string()),Ok(_)=>real_directory(dir)?,
    }
    let path=dir.join("continental_gateway.json");
    match fs::symlink_metadata(&path){
        Err(e) if e.kind()==std::io::ErrorKind::NotFound=>return Ok(None),
        Err(e)=>return Err(e.to_string()),Ok(_)=>{},
    }
    let draft:ZoneDraft=serde_json::from_slice(&read_bounded(&path,32*1024)?).map_err(|e|e.to_string())?;
    if draft.schema!=SCHEMA||draft.region_id!=REGION||draft.status!="draft"||
       draft.source_layout_digest.len()!=16||!draft.source_layout_digest.bytes().all(|b|b.is_ascii_hexdigit()){
        return Err("Invalid authoring record; no publication authority.".into());
    }
    Ok(Some(draft))
}
#[derive(Serialize)]
pub struct DraftStatus{state:String,draft:Option<ZoneDraft>}
fn status(dir:&Path,index:&PlanetIndex,digest:&str)->Result<DraftStatus,String>{
    let draft=read_draft(dir)?;
    let state=match &draft{
        None=>"undeveloped",Some(v) if *v==expected(index,digest)=>"draft",Some(_)=>"stale",
    };
    Ok(DraftStatus{state:state.into(),draft})
}
fn register(dir:&Path,index:&PlanetIndex,digest:&str)->Result<DraftStatus,String>{
    let _guard=LOCK.lock().map_err(|_|"Zone registry lock unavailable.")?;
    let current=status(dir,index,digest)?;
    if current.state=="draft"{return Ok(current);}
    if current.state=="stale"{return Err("Existing draft source changed; migration/rebuild required. Record preserved.".into());}
    match fs::create_dir(dir){Ok(())=>{},Err(e) if e.kind()==std::io::ErrorKind::AlreadyExists=>{},Err(e)=>return Err(e.to_string())}
    real_directory(dir)?;
    let draft=expected(index,digest);
    let mut temp=tempfile::NamedTempFile::new_in(dir).map_err(|e|e.to_string())?;
    serde_json::to_writer_pretty(temp.as_file_mut(),&draft).map_err(|e|e.to_string())?;
    temp.flush().map_err(|e|e.to_string())?;
    temp.as_file().sync_all().map_err(|e|e.to_string())?;
    temp.persist_noclobber(dir.join("continental_gateway.json")).map_err(|e|e.to_string())?;
    Ok(DraftStatus{state:"draft".into(),draft:Some(draft)})
}

#[tauri::command]
pub async fn planetary_draft_status(app:AppHandle,project:String,revision:String,source:String)->Result<DraftStatus,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let (terrain,index,_)=open_project(app,&project,&revision)?;
        let site=gateway_site(Path::new(&source))?;
        status(&folder(&terrain)?,&index,&site.digest)
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn planetary_register_draft(app:AppHandle,project:String,revision:String,source:String)->Result<DraftStatus,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let (terrain,index,_)=open_project(app,&project,&revision)?;
        let site=gateway_site(Path::new(&source))?;
        register(&folder(&terrain)?,&index,&site.digest)
    }).await.map_err(|e|e.to_string())?
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn planetary_draft_registry_is_sparse_idempotent_and_never_published(){
        let t=tempfile::tempdir().unwrap();let root=t.path().canonicalize().unwrap();
        let dir=root.join("zones");
        let index:PlanetIndex=serde_json::from_value(serde_json::json!({
            "schema":"ai3d.planetary-world.v1","body_id":"earth","revision":"fixture","datum":"EGM2008",
            "max_level":5,"zone_level":5,"zone_count":6144,"source_tiles":8190,"raw_bytes":35675640,"nodata_samples":0
        })).unwrap();
        let digest="0123456789abcdef";
        assert_eq!(status(&dir,&index,digest).unwrap().state,"undeveloped");
        assert!(!dir.exists());
        let draft=register(&dir,&index,digest).unwrap().draft.unwrap();
        assert_eq!(draft.parent_tile,"earth/pz/L5/0/21");
        assert_eq!(draft.status,"draft");assert_eq!(draft.bounds_m,[-8000.0,8000.0,-8000.0,8000.0]);
        assert_eq!(register(&dir,&index,digest).unwrap().draft.unwrap(),draft);
        assert_eq!(status(&dir,&index,"fedcba9876543210").unwrap().state,"stale");
        assert!(register(&dir,&index,"fedcba9876543210").is_err());
        assert_eq!(read_draft(&dir).unwrap().unwrap(),draft);
    }
}
