//! Sparse authoring registry. Draft records are not publication records.
use super::{open_project,gateway_site,real_directory,read_bounded,zone_detail,PlanetIndex,FACES};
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

// Terrain selections are separate from settlement-specific development drafts.
// They describe exact source tile identity, not a playable footprint.
const TILE_SCHEMA:&str="ai3d.terrain-tile-draft.v1";
const MAX_TILE_DRAFTS:usize=512;

#[derive(Debug,Clone,PartialEq,Serialize,Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TerrainTileDraft {
    schema:String, body_id:String, terrain_revision:String, face:String,
    level:u32, x:usize, y:usize, parent_tile:String, source_level:u32, status:String,
}
#[derive(Serialize)]
pub struct TerrainTileView {
    #[serde(flatten)]
    draft:TerrainTileDraft,
    stale:bool,
}
fn tile_key(body:&str,face:&str,level:u32,x:usize,y:usize)->String{
    format!("{body}/{face}/L{level}/{x}/{y}")
}
fn tile_filename(face:&str,level:u32,x:usize,y:usize)->String{
    format!("{face}-L{level}-{x}-{y}.json")
}
fn tile_valid(d:&TerrainTileDraft)->bool{
    d.schema==TILE_SCHEMA&&d.body_id=="earth"&&d.status=="draft"&&
        !d.terrain_revision.is_empty()&&d.level<=10&&d.source_level<=d.level&&
        FACES.contains(&d.face.as_str())&&d.x<(1usize<<d.level)&&d.y<(1usize<<d.level)&&
        d.parent_tile==tile_key(&d.body_id,&d.face,d.level,d.x,d.y)
}
fn tile_directory(terrain:&Path)->Result<PathBuf,String>{
    Ok(folder(terrain)?.join("terrain_tiles"))
}
fn read_tiles(dir:&Path,index:&PlanetIndex)->Result<Vec<TerrainTileView>,String>{
    match fs::symlink_metadata(dir){
        Err(e) if e.kind()==std::io::ErrorKind::NotFound=>return Ok(vec![]),
        Err(e)=>return Err(e.to_string()),Ok(_)=>real_directory(dir)?,
    }
    let mut result=Vec::new();
    for entry in fs::read_dir(dir).map_err(|e|e.to_string())? {
        let entry=entry.map_err(|e|e.to_string())?;
        if entry.path().extension().and_then(|s|s.to_str())!=Some("json"){continue;}
        if result.len()>=MAX_TILE_DRAFTS{return Err("Terrain draft registry limit reached.".into());}
        let draft:TerrainTileDraft=serde_json::from_slice(&read_bounded(&entry.path(),32*1024)?)
            .map_err(|e|e.to_string())?;
        if !tile_valid(&draft)||entry.file_name().to_str()!=Some(tile_filename(&draft.face,draft.level,draft.x,draft.y).as_str()){
            return Err("Invalid terrain draft record; preserved for review.".into());
        }
        let stale=draft.terrain_revision!=index.revision||draft.level!=index.zone_level;
        result.push(TerrainTileView{draft,stale});
    }
    result.sort_by(|a,b|a.draft.parent_tile.cmp(&b.draft.parent_tile));
    Ok(result)
}
fn register_tile(dir:&Path,index:&PlanetIndex,draft:TerrainTileDraft)->Result<TerrainTileView,String>{
    let _guard=LOCK.lock().map_err(|_|"Zone registry lock unavailable.")?;
    if !tile_valid(&draft)||draft.terrain_revision!=index.revision||draft.level!=index.zone_level{
        return Err("Invalid terrain tile draft.".into());
    }
    let existing=read_tiles(dir,index)?;
    if let Some(view)=existing.iter().find(|v|v.draft.parent_tile==draft.parent_tile){
        if view.stale||view.draft!=draft{return Err("Terrain draft is stale; original record preserved.".into());}
        return Ok(TerrainTileView{draft,stale:false});
    }
    if existing.len()>=MAX_TILE_DRAFTS{return Err("Terrain draft registry limit reached.".into());}
    let parent=dir.parent().ok_or("Missing zone directory.")?;
    for path in [parent,dir]{
        match fs::create_dir(path){Ok(())=>{},Err(e) if e.kind()==std::io::ErrorKind::AlreadyExists=>{},Err(e)=>return Err(e.to_string())}
        real_directory(path)?;
    }
    let filename=tile_filename(&draft.face,draft.level,draft.x,draft.y);
    let mut temp=tempfile::NamedTempFile::new_in(dir).map_err(|e|e.to_string())?;
    serde_json::to_writer_pretty(temp.as_file_mut(),&draft).map_err(|e|e.to_string())?;
    temp.flush().map_err(|e|e.to_string())?;
    temp.as_file().sync_all().map_err(|e|e.to_string())?;
    temp.persist_noclobber(dir.join(filename)).map_err(|e|e.to_string())?;
    Ok(TerrainTileView{draft,stale:false})
}
#[tauri::command]
pub async fn planetary_terrain_tiles(app:AppHandle,project:String,revision:String)->Result<Vec<TerrainTileView>,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let (terrain,index,_)=open_project(app,&project,&revision)?;
        read_tiles(&tile_directory(&terrain)?,&index)
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn planetary_register_terrain_tile(app:AppHandle,project:String,revision:String,face:String,x:usize,y:usize)->Result<TerrainTileView,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let (terrain,index,manifest)=open_project(app,&project,&revision)?;
        // Verify the real elevation pack and reject missing data before registration.
        let tile=zone_detail(&terrain,&index,&manifest,&face,x,y)?;
        let draft=TerrainTileDraft{schema:TILE_SCHEMA.into(),body_id:index.body_id.clone(),
            terrain_revision:index.revision.clone(),face:face.clone(),level:index.zone_level,x,y,
            parent_tile:tile_key(&index.body_id,&face,index.zone_level,x,y),
            source_level:tile.source_level,status:"draft".into()};
        register_tile(&tile_directory(&terrain)?,&index,draft)
    }).await.map_err(|e|e.to_string())?
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn terrain_tile_registry_preserves_neighbours_and_stale_records(){
        let t=tempfile::tempdir().unwrap();
        let root=t.path().canonicalize().unwrap();
        let dir=root.join("zones/terrain_tiles");
        let mut index:PlanetIndex=serde_json::from_value(serde_json::json!({
            "schema":"ai3d.planetary-world.v1","body_id":"earth","revision":"fixture","datum":"EGM2008",
            "max_level":5,"zone_level":5,"zone_count":6144,"source_tiles":8190,"raw_bytes":35675640,"nodata_samples":0
        })).unwrap();
        let make=|x|TerrainTileDraft{schema:TILE_SCHEMA.into(),body_id:"earth".into(),
            terrain_revision:"fixture".into(),face:"pz".into(),level:5,x,y:21,
            parent_tile:tile_key("earth","pz",5,x,21),source_level:5,status:"draft".into()};
        assert!(read_tiles(&dir,&index).unwrap().is_empty());
        assert_eq!(register_tile(&dir,&index,make(0)).unwrap().draft,make(0));
        assert_eq!(register_tile(&dir,&index,make(0)).unwrap().draft,make(0));
        assert_eq!(register_tile(&dir,&index,make(1)).unwrap().draft,make(1));
        assert!(register_tile(&dir,&index,make(32)).is_err());
        assert_eq!(read_tiles(&dir,&index).unwrap().len(),2);
        index.revision="new".into();
        assert!(read_tiles(&dir,&index).unwrap().iter().all(|v|v.stale));
        assert!(register_tile(&dir,&index,make(0)).is_err());
    }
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
