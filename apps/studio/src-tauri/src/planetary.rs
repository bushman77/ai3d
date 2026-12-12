//! SpaceNova cube-sphere terrain import. Local source is never modified.
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{fs, io::Read, path::{Path, PathBuf}, sync::Mutex};
use tauri::{AppHandle, Manager};
use tauri_plugin_dialog::DialogExt;
use super::{checked_root, display_path, load_settings};

const FACES: [&str; 6] = ["px", "nx", "py", "ny", "pz", "nz"];
const TILE_BYTES: usize = 33 * 33 * 4;
const SCHEMA: &str = "ai3d.planetary-world.v1";
const NODATA: i32 = i32::MIN;
static IMPORT_LOCK: Mutex<()> = Mutex::new(());

#[derive(Deserialize)]
struct Manifest {
    format: u32, body_id: String, revision: String, datum: String,
    algorithm: String, encoding: String, side: usize, tile_bytes: usize,
    nodata: i32, max_level: u32, packs: Vec<Pack>,
}
#[derive(Deserialize)]
struct Pack { level: u32, face: String, file: String, bytes: usize, sha256: String, nodata_samples: usize }
#[derive(Serialize, Deserialize)]
pub struct PlanetIndex {
    schema: String, body_id: String, revision: String, datum: String,
    max_level: u32, zone_level: u32, zone_count: u64, source_tiles: u64,
    raw_bytes: u64, nodata_samples: u64,
}
#[derive(Serialize)]
pub struct PlanetPreview { index: PlanetIndex, faces: Vec<FacePreview> }
#[derive(Serialize)]
struct FacePreview { face: String, samples: Vec<i32> }

fn real_directory(path: &Path) -> Result<(), String> {
    let m = fs::symlink_metadata(path).map_err(|e| e.to_string())?;
    if !m.is_dir() || m.file_type().is_symlink() || path.canonicalize().map_err(|e|e.to_string())? != path {
        return Err(format!("Unsafe or aliased directory: {}", display_path(path)));
    }
    #[cfg(windows)] {
        use std::os::windows::fs::MetadataExt;
        if m.file_attributes() & 0x400 != 0 { return Err("Reparse-point directory is not supported.".into()); }
    }
    Ok(())
}
fn read_bounded(path: &Path, cap: usize) -> Result<Vec<u8>, String> {
    let m = fs::symlink_metadata(path).map_err(|e|format!("{}: {e}", display_path(path)))?;
    if !m.is_file() || m.file_type().is_symlink() || m.len() > cap as u64 {
        return Err(format!("Invalid or oversized terrain file: {}", display_path(path)));
    }
    #[cfg(windows)] {
        use std::os::windows::fs::MetadataExt;
        if m.file_attributes() & 0x400 != 0 { return Err("Reparse-point file is not supported.".into()); }
    }
    let mut data = Vec::new();
    fs::File::open(path).map_err(|e|e.to_string())?.take(cap as u64 + 1).read_to_end(&mut data).map_err(|e|e.to_string())?;
    if data.len() > cap { return Err("Terrain file exceeded its size limit.".into()); }
    Ok(data)
}
fn count(level: u32) -> u64 { 6 * (1u64 << (2 * level)) }
fn manifest_at(dir: &Path) -> Result<(Manifest, Vec<u8>), String> {
    let raw = read_bounded(&dir.join("manifest.json"), 128 * 1024)?;
    let m: Manifest = serde_json::from_slice(&raw).map_err(|e|format!("Terrain manifest: {e}"))?;
    if m.format != 1 || m.body_id != "earth" || m.datum != "EGM2008" ||
       m.algorithm != "cube-bilinear-v1" || m.encoding != "int32-le-decimetres" ||
       m.side != 33 || m.tile_bytes != TILE_BYTES || m.nodata != NODATA ||
       m.max_level > 5 || m.revision.is_empty() || m.revision.len() > 256 ||
       m.packs.len() != 6 * (m.max_level as usize + 1) {
        return Err("Unsupported SpaceNova terrain manifest (expected Earth cube-bilinear v1, L0–L5).".into());
    }
    for level in 0..=m.max_level {
        for face in FACES {
            let entries: Vec<_> = m.packs.iter().filter(|p|p.level==level && p.face==face).collect();
            if entries.len()!=1 { return Err("Missing or duplicate face pack.".into()); }
            let p=entries[0];
            let expected=TILE_BYTES * (1usize << (2 * level));
            if p.file != format!("L{level:02}_{face}.bin") || p.bytes!=expected ||
               p.sha256.len()!=64 || !p.sha256.bytes().all(|b|b.is_ascii_hexdigit()) {
                return Err("Invalid face pack name, size or SHA256.".into());
            }
        }
    }
    Ok((m,raw))
}
fn pack_bytes(dir:&Path,p:&Pack)->Result<Vec<u8>,String>{
    let raw=read_bounded(&dir.join(&p.file),p.bytes)?;
    if raw.len()!=p.bytes || !format!("{:x}", Sha256::digest(&raw)).eq_ignore_ascii_case(&p.sha256) {
        return Err(format!("Terrain checksum/length mismatch: {}",p.file));
    }
    let mut missing=0;
    for b in raw.chunks_exact(4){
        let sample=i32::from_le_bytes(b.try_into().unwrap());
        if sample==NODATA{missing+=1;}else if !(-1_000_000..=1_000_000).contains(&sample){return Err(format!("Out-of-range elevation: {}",p.file));}
    }
    if missing!=p.nodata_samples {return Err(format!("No-data count mismatch: {}",p.file));}
    Ok(raw)
}
fn import(root:&Path,source:&Path,zone_level:u32)->Result<PlanetIndex,String>{
    if zone_level>10 {return Err("Choose zone level 0–10.".into());}
    let source=source.canonicalize().map_err(|e|e.to_string())?;
    real_directory(&source)?;
    let (m,raw)=manifest_at(&source)?;
    let outputs=root.join("outputs");
    let worlds=outputs.join("unreal"); // existing recoverable world-library root
    for folder in [&outputs,&worlds] {
        if !folder.exists(){fs::create_dir(folder).map_err(|e|e.to_string())?;}
        real_directory(folder)?;
    }
    let destination=worlds.join("Earth");
    if fs::symlink_metadata(&destination).is_ok(){return Err("Earth already exists. Archive it before reimporting.".into());}
    let staging=tempfile::tempdir_in(&worlds).map_err(|e|e.to_string())?;
    let project=staging.path().join("Earth");
    let terrain=project.join("terrain");
    fs::create_dir_all(&terrain).map_err(|e|e.to_string())?;
    let mut bytes=0u64;let mut missing=0u64;
    for p in &m.packs {
        let data=pack_bytes(&source,p)?;
        fs::write(terrain.join(&p.file),&data).map_err(|e|e.to_string())?;
        bytes+=data.len() as u64;missing+=p.nodata_samples as u64;
    }
    fs::write(terrain.join("manifest.json"),raw).map_err(|e|e.to_string())?;
    let index=PlanetIndex{schema:SCHEMA.into(),body_id:m.body_id,revision:m.revision,datum:m.datum,
        max_level:m.max_level,zone_level,zone_count:count(zone_level),
        source_tiles:(0..=m.max_level).map(count).sum(),raw_bytes:bytes,nodata_samples:missing};
    fs::write(project.join("index.json"),serde_json::to_vec_pretty(&index).map_err(|e|e.to_string())?).map_err(|e|e.to_string())?;
    match fs::symlink_metadata(&destination){
        Ok(_)=>return Err("Earth already exists.".into()),
        Err(e) if e.kind()==std::io::ErrorKind::NotFound=>{},
        Err(e)=>return Err(e.to_string()),
    }
    #[cfg(not(windows))]
    fs::create_dir(&destination).map_err(|e|e.to_string())?;
    if let Err(e)=fs::rename(&project,&destination){
        #[cfg(not(windows))] {let _=fs::remove_dir(&destination);}
        return Err(format!("Could not publish planetary world: {e}"));
    }
    Ok(index)
}
fn index_at(dir:&Path)->Result<PlanetIndex,String>{
    let index:PlanetIndex=serde_json::from_slice(&read_bounded(&dir.join("index.json"),64*1024)?).map_err(|e|e.to_string())?;
    if index.schema!=SCHEMA || index.body_id!="earth" || index.max_level>5 || index.zone_level>10 ||
       index.zone_count!=count(index.zone_level) || index.source_tiles!=(0..=index.max_level).map(count).sum::<u64>() {
        return Err("Invalid planetary index.".into());
    }
    Ok(index)
}
pub fn recognized(dir:&Path)->bool{
    index_at(dir).is_ok() && real_directory(&dir.join("terrain")).is_ok()
}
fn workspace(app:&AppHandle,repository:&str)->Result<PathBuf,String>{
    let root=checked_root(&load_settings(app.clone())?.repository)?;
    if checked_root(repository)?!=root{return Err("Workspace changed; retry.".into());}
    Ok(root)
}
#[tauri::command]
pub async fn import_planetary_world(app:AppHandle,repository:String,zone_level:u32)->Result<Option<PlanetIndex>,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let root=workspace(&app,&repository)?;
        let mut dialog=app.dialog().file().set_title("Select SpaceNova planetary terrain directory (manifest.json)");
        if let Ok(home)=app.path().home_dir(){
            let preferred=home.join(".cache/sunracer/terrain/etopo2022-l5");
            if preferred.is_dir(){dialog=dialog.set_directory(preferred);}
        }
        let Some(folder)=dialog.blocking_pick_folder() else{return Ok(None);};
        let path=folder.into_path().map_err(|e|e.to_string())?;
        let _guard=IMPORT_LOCK.try_lock().map_err(|_|"Another planetary import is running.")?;
        if workspace(&app,&repository)?!=root{return Err("Workspace changed; retry.".into());}
        import(&root,&path,zone_level).map(Some)
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn planetary_preview(app:AppHandle,project:String)->Result<PlanetPreview,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let root=checked_root(&load_settings(app)?.repository)?;
        let path=Path::new(&project).canonicalize().map_err(|e|e.to_string())?;
        if path.parent()!=Some(root.join("outputs/unreal").as_path()) || !recognized(&path){
            return Err("Select an imported planetary world.".into());
        }
        real_directory(&path)?;
        let index=index_at(&path)?;
        let terrain=path.join("terrain");
        let (manifest,_)=manifest_at(&terrain)?;
        if manifest.revision!=index.revision || manifest.max_level!=index.max_level || manifest.datum!=index.datum {
            return Err("Planetary index and manifest disagree.".into());
        }
        let mut faces=Vec::new();
        for p in manifest.packs.iter().filter(|p|p.level==0){
            let raw=pack_bytes(&terrain,p)?;
            let samples=raw.chunks_exact(4).map(|b|i32::from_le_bytes(b.try_into().unwrap())).collect();
            faces.push(FacePreview{face:p.face.clone(),samples});
        }
        Ok(PlanetPreview{index,faces})
    }).await.map_err(|e|e.to_string())?
}

#[cfg(test)]
mod tests{
    use super::*;
    use serde_json::json;
    fn fixture(dir:&Path){
        let raw=vec![0u8;TILE_BYTES];
        let hash=format!("{:x}",Sha256::digest(&raw));
        let packs:Vec<_>=FACES.iter().map(|face|{
            let file=format!("L00_{face}.bin");fs::write(dir.join(&file),&raw).unwrap();
            json!({"level":0,"face":face,"file":file,"bytes":TILE_BYTES,"sha256":hash,"nodata_samples":0})
        }).collect();
        fs::write(dir.join("manifest.json"),serde_json::to_vec(&json!({
            "format":1,"body_id":"earth","revision":"synthetic","datum":"EGM2008",
            "algorithm":"cube-bilinear-v1","encoding":"int32-le-decimetres","side":33,"tile_bytes":TILE_BYTES,
            "nodata":NODATA,"max_level":0,"packs":packs
        })).unwrap()).unwrap();
    }
    #[test]
    fn planetary_import_and_virtual_zone_index(){
        let t=tempfile::tempdir().unwrap();let root=t.path().canonicalize().unwrap();
        let source=root.join("source");fs::create_dir(&source).unwrap();fixture(&source);
        let index=import(&root,&source,10).unwrap();
        assert_eq!(index.zone_count,6_291_456);assert_eq!(index.source_tiles,6);
        let dest=root.join("outputs/unreal/Earth");assert!(recognized(&dest));
        assert_eq!(fs::read(source.join("L00_px.bin")).unwrap(),fs::read(dest.join("terrain/L00_px.bin")).unwrap());
        assert!(import(&root,&source,5).is_err());
    }
    #[test]
    fn planetary_import_rejects_corrupt_pack_without_publishing(){
        let t=tempfile::tempdir().unwrap();let root=t.path().canonicalize().unwrap();
        let source=root.join("source");fs::create_dir(&source).unwrap();fixture(&source);
        fs::write(source.join("L00_px.bin"),vec![1u8;TILE_BYTES]).unwrap();
        assert!(import(&root,&source,5).is_err());
        assert!(!root.join("outputs/unreal/Earth").exists());
    }
}
