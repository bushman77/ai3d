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

// Uniform global previews avoid mixed-LOD cracks and limit memory/IPC. L4/L5
// remain available through individual zone reconstruction.
#[derive(Serialize)]
pub struct GlobeDetail { revision:String, level:u32, side:usize, faces:Vec<FacePreview> }
#[derive(Serialize)]
pub struct ZoneDetail {
    revision:String, face:String, level:u32, x:usize, y:usize,
    source_level:u32, source_x:usize, source_y:usize, heights_m:Vec<f64>,
}

fn open_project(app:AppHandle,project:&str,revision:&str)->Result<(PathBuf,PlanetIndex,Manifest),String>{
    let root=checked_root(&load_settings(app)?.repository)?;
    let worlds=root.join("outputs/unreal");
    real_directory(&root.join("outputs"))?;real_directory(&worlds)?;
    let path=Path::new(project).canonicalize().map_err(|e|e.to_string())?;
    if path.parent()!=Some(worlds.as_path()) || !recognized(&path) {
        return Err("Select an imported planetary world.".into());
    }
    real_directory(&path)?;
    let index=index_at(&path)?;
    let terrain=path.join("terrain");
    let (manifest,_)=manifest_at(&terrain)?;
    if index.revision!=revision || manifest.revision!=index.revision ||
       manifest.max_level!=index.max_level || manifest.datum!=index.datum {
        return Err("Planetary revision changed; reopen the world.".into());
    }
    Ok((terrain,index,manifest))
}

fn read_i32(raw:&[u8],index:usize)->i32{
    i32::from_le_bytes(raw[index*4..index*4+4].try_into().unwrap())
}

fn stitch_face(raw:&[u8],level:u32)->Result<Vec<i32>,String>{
    if level>3{return Err("Global preview capped at L3.".into());}
    let n=1usize<<level;let side=32*n+1;
    if raw.len()!=TILE_BYTES*n*n{return Err("Incorrect face pack length.".into());}
    let mut samples=vec![0;side*side];let mut written=vec![false;side*side];
    for y in 0..n{for x in 0..n{
        let tile=(y*n+x)*33*33;
        for j in 0..33{for i in 0..33{
            let target=(32*y+j)*side+32*x+i;
            let value=read_i32(raw,tile+j*33+i);
            if written[target]&&samples[target]!=value{return Err("Adjacent terrain samples disagree.".into());}
            samples[target]=value;written[target]=true;
        }}
    }}
    Ok(samples)
}

fn globe_detail(dir:&Path,m:&Manifest,level:u32)->Result<GlobeDetail,String>{
    if level>3||level>m.max_level{return Err("Requested global preview level unavailable.".into());}
    let mut faces=Vec::new();
    for p in m.packs.iter().filter(|p|p.level==level){
        faces.push(FacePreview{face:p.face.clone(),samples:stitch_face(&pack_bytes(dir,p)?,level)?});
    }
    Ok(GlobeDetail{revision:m.revision.clone(),level,side:(32usize<<level)+1,faces})
}

fn interpolate_tile(raw:&[u8],u:f64,v:f64)->Result<f64,String>{
    if raw.len()!=TILE_BYTES||!u.is_finite()||!v.is_finite()||!(0.0..=1.0).contains(&u)||!(0.0..=1.0).contains(&v){
        return Err("Invalid terrain interpolation request.".into());
    }
    let gx=u*32.0;let gy=v*32.0;
    let i=(gx.floor() as usize).min(31);let j=(gy.floor() as usize).min(31);
    let s=gx-i as f64;let t=gy-j as f64;
    let samples=[read_i32(raw,j*33+i),read_i32(raw,j*33+i+1),read_i32(raw,(j+1)*33+i),read_i32(raw,(j+1)*33+i+1)];
    if samples.contains(&NODATA){return Err("Zone contains unavailable elevations.".into());}
    let [a,b,c,d]=samples.map(|h|h as f64/10.0);
    // The fixed b-c diagonal matches SpaceNova's server/client sampler.
    Ok(if s+t<=1.0{a+s*(b-a)+t*(c-a)}else{d+(1.0-s)*(c-d)+(1.0-t)*(b-d)})
}

fn zone_detail(dir:&Path,index:&PlanetIndex,m:&Manifest,face:&str,x:usize,y:usize)->Result<ZoneDetail,String>{
    let level=index.zone_level;let n=1usize<<level;
    if !FACES.contains(&face)||x>=n||y>=n{return Err("Invalid zone address.".into());}
    let source_level=level.min(m.max_level);let divisor=1usize<<(level-source_level);
    let source_x=x/divisor;let source_y=y/divisor;let source_n=1usize<<source_level;
    let p=m.packs.iter().find(|p|p.level==source_level&&p.face==face).ok_or("Source tile unavailable.")?;
    let pack=pack_bytes(dir,p)?;
    let offset=(source_y*source_n+source_x)*TILE_BYTES;
    let raw=&pack[offset..offset+TILE_BYTES];
    let mut heights_m=Vec::with_capacity(33*33);
    for j in 0..33{for i in 0..33{
        if divisor==1{
            let h=read_i32(raw,j*33+i);
            if h==NODATA{return Err("Zone contains unavailable elevations.".into());}
            heights_m.push(h as f64/10.0);
        }else{
            let u=((x%divisor) as f64+i as f64/32.0)/divisor as f64;
            let v=((y%divisor) as f64+j as f64/32.0)/divisor as f64;
            heights_m.push(interpolate_tile(raw,u,v)?);
        }
    }}
    Ok(ZoneDetail{revision:m.revision.clone(),face:face.into(),level,x,y,source_level,source_x,source_y,heights_m})
}

#[tauri::command]
pub async fn planetary_globe(app:AppHandle,project:String,revision:String,level:u32)->Result<GlobeDetail,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let (dir,_,m)=open_project(app,&project,&revision)?;
        globe_detail(&dir,&m,level)
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn planetary_zone(app:AppHandle,project:String,revision:String,face:String,x:usize,y:usize)->Result<ZoneDetail,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let (dir,index,m)=open_project(app,&project,&revision)?;
        zone_detail(&dir,&index,&m,&face,x,y)
    }).await.map_err(|e|e.to_string())?
}

// A sparse catalogue of packaged content, separate from base terrain. This
// probes a known local SpaceNova package; it does not copy/render its models.
#[derive(Serialize)]
pub struct ContentSite {
    id:String, name:String, latitude:f64, longitude:f64, building_count:usize,
    source:String, digest:String,
}

fn gateway_site(dir:&Path)->Result<ContentSite,String>{
    let dir=dir.canonicalize().map_err(|e|e.to_string())?;
    real_directory(&dir)?;
    let raw=read_bounded(&dir.join("manifest.json"),1024*1024)?;
    let doc:serde_json::Value=serde_json::from_slice(&raw).map_err(|e|format!("Gateway manifest: {e}"))?;
    let digest=doc["digest"].as_str().filter(|s|s.len()==16&&s.bytes().all(|b|b.is_ascii_hexdigit())).ok_or("Invalid gateway layout digest.")?;
    let buildings=doc["buildings"].as_array().filter(|v|v.len()==6).ok_or("Expected six Gateway buildings.")?;
    let expected=[("terminal","shuttle_terminal"),("freight","freight_depot"),("inspection","inspection_office"),("power","power_station"),("habitation","habitation_module"),("research","research_facility")];
    let mut seen=std::collections::HashSet::new();
    let mut files=std::collections::HashSet::new();
    let infrastructure=doc["infrastructure"].as_str().ok_or("Missing infrastructure model.")?;
    files.insert(infrastructure);
    for b in buildings{
        let id=b["id"].as_str().ok_or("Missing building id.")?;
        let kind=b["building"].as_str().ok_or("Missing building kind.")?;
        if !expected.contains(&(id,kind))||!seen.insert(id){return Err("Unexpected or duplicate Gateway building.".into());}
        let bounds=b["bounds_xy"].as_array().filter(|v|v.len()==4).ok_or("Missing building footprint.")?;
        let bounds:Vec<f64>=bounds.iter().map(|v|v.as_f64().filter(|v|v.is_finite()&&v.abs()<=70.0).ok_or("Invalid building footprint.")).collect::<Result<_,_>>()?;
        if bounds[0]>=bounds[2]||bounds[1]>=bounds[3]{return Err("Invalid building footprint.".into());}
        let position=b["position"].as_array().filter(|v|v.len()==3).ok_or("Missing building position.")?;
        if !position.iter().all(|v|v.as_f64().is_some_and(|v|v.is_finite()))||
           !b["yaw_deg"].as_f64().is_some_and(|v|v.is_finite()){return Err("Invalid building transform.".into());}
        let file=doc["assets"][kind]["file"].as_str().ok_or("Missing building model.")?;
        files.insert(file);
    }
    for name in files{
        let stem=name.strip_suffix(".glb").ok_or("Expected a GLB model.")?;
        if stem.is_empty()||stem.len()>100||!stem.bytes().all(|b|b.is_ascii_lowercase()||b.is_ascii_digit()||b==b'_'){
            return Err("Unsafe model filename.".into());
        }
        let path=dir.join(name);
        let m=fs::symlink_metadata(&path).map_err(|e|format!("{name}: {e}"))?;
        if !m.is_file()||m.file_type().is_symlink()||m.len()<20||m.len()>128*1024*1024{return Err(format!("Invalid model file: {name}"));}
        #[cfg(windows)] {
            use std::os::windows::fs::MetadataExt;
            if m.file_attributes()&0x400!=0{return Err("Linked model file is not supported.".into());}
        }
        let mut header=[0;12];fs::File::open(&path).map_err(|e|e.to_string())?.read_exact(&mut header).map_err(|e|e.to_string())?;
        if &header[..4]!=b"glTF"||u32::from_le_bytes(header[4..8].try_into().unwrap())!=2||
           u32::from_le_bytes(header[8..12].try_into().unwrap()) as u64!=m.len(){
            return Err(format!("Invalid GLB header: {name}"));
        }
    }
    // The canonical SpaceNova development arrival anchor, not a coordinate
    // inferred from GLB assets. Buildings are within its +/-70m footprint.
    Ok(ContentSite{id:"continental_gateway".into(),name:"Continental Gateway".into(),latitude:45.0,longitude:-110.0,
        building_count:buildings.len(),source:display_path(&dir),digest:digest.into()})
}

#[tauri::command]
pub async fn planetary_gateway_site(app:AppHandle,project:String,revision:String,browse:bool)->Result<Option<ContentSite>,String>{
    tauri::async_runtime::spawn_blocking(move||{
        open_project(app.clone(),&project,&revision)?;
        let default=app.path().home_dir().ok().map(|p|p.join("SunRacer/clients/tauri/dist/ui/settlement-assets"));
        let source=if browse{
            let mut dialog=app.dialog().file().set_title("Locate Continental Gateway settlement-assets directory");
            if let Some(p)=default.as_ref().filter(|p|p.is_dir()){dialog=dialog.set_directory(p);}
            let Some(folder)=dialog.blocking_pick_folder()else{return Ok(None);};
            folder.into_path().map_err(|e|e.to_string())?
        }else{
            let Some(p)=default.filter(|p|p.is_dir())else{return Ok(None);};
            p
        };
        open_project(app,&project,&revision)?;
        gateway_site(&source).map(Some)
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
    fn planetary_stitch_and_zone_sampling(){
        let mut raw=Vec::new();
        // L1 fixture: global face samples are a deterministic coordinate ramp.
        for y in 0..2{for x in 0..2{for j in 0..33{for i in 0..33{
            let h:i32=(32*x+i)+100*(32*y+j);
            raw.extend_from_slice(&h.to_le_bytes());
        }}}}
        let stitched=stitch_face(&raw,1).unwrap();
        assert_eq!(stitched.len(),65*65);
        assert_eq!(stitched[64*65+64],6464);
        assert_eq!(stitched[32*65+32],3232);
        let corrupt=(33*33)*4;
        raw[corrupt..corrupt+4].copy_from_slice(&99999i32.to_le_bytes());
        assert!(stitch_face(&raw,1).is_err());
        let mut tile=vec![0;TILE_BYTES];
        for (k,h) in [(0,0i32),(1,100),(33,200),(34,400)]{
            tile[k*4..k*4+4].copy_from_slice(&h.to_le_bytes());
        }
        assert_eq!(interpolate_tile(&tile,0.25/32.0,0.25/32.0).unwrap(),7.5);
        assert_eq!(interpolate_tile(&tile,0.75/32.0,0.75/32.0).unwrap(),27.5);
        tile[0..4].copy_from_slice(&NODATA.to_le_bytes());
        assert!(interpolate_tile(&tile,0.0,0.0).is_err());
    }
    #[test]
    fn planetary_zone_virtual_parent(){
        let t=tempfile::tempdir().unwrap();let root=t.path().canonicalize().unwrap();
        let source=root.join("source");fs::create_dir(&source).unwrap();fixture(&source);
        let index=import(&root,&source,5).unwrap();
        let dir=root.join("outputs/unreal/Earth/terrain");
        let (m,_)=manifest_at(&dir).unwrap();
        let zone=zone_detail(&dir,&index,&m,"pz",14,21).unwrap();
        assert_eq!(zone.source_level,0);assert_eq!(zone.source_x,0);assert_eq!(zone.source_y,0);
        assert_eq!(zone.heights_m,vec![0.0;1089]);
        assert!(zone_detail(&dir,&index,&m,"pz",32,0).is_err());
        assert!(zone_detail(&dir,&index,&m,"invalid",0,0).is_err());
        assert_eq!(globe_detail(&dir,&m,0).unwrap().faces.len(),6);
        assert!(globe_detail(&dir,&m,1).is_err());
    }
    #[test]
    fn planetary_gateway_site_requires_manifest_and_model_headers(){
        use serde_json::{json,Map,Value};
        let t=tempfile::tempdir().unwrap();let dir=t.path();
        let kinds=[("terminal","shuttle_terminal"),("freight","freight_depot"),("inspection","inspection_office"),("power","power_station"),("habitation","habitation_module"),("research","research_facility")];
        // Minimal header fixtures: discovery checks container headers, not full scenes.
        let mut glb=Vec::from(&b"glTF"[..]);
        glb.extend_from_slice(&2u32.to_le_bytes());glb.extend_from_slice(&20u32.to_le_bytes());glb.extend_from_slice(&[0;8]);
        let mut assets=Map::new();let mut buildings=vec![];
        for (id,kind) in kinds{
            let file=format!("{kind}.glb");
            fs::write(dir.join(&file),&glb).unwrap();
            assets.insert(kind.into(),json!({"file":file}));
            buildings.push(json!({"id":id,"building":kind,"bounds_xy":[-5,-5,5,5],"position":[0,0,0],"yaw_deg":0}));
        }
        fs::write(dir.join("infrastructure.glb"),&glb).unwrap();
        let doc=json!({"digest":"0123456789abcdef","infrastructure":"infrastructure.glb","buildings":buildings,"assets":Value::Object(assets)});
        fs::write(dir.join("manifest.json"),serde_json::to_vec(&doc).unwrap()).unwrap();
        let site=gateway_site(dir).unwrap();
        assert_eq!(site.building_count,6);assert_eq!(site.latitude,45.0);assert_eq!(site.longitude,-110.0);
        fs::remove_file(dir.join("research_facility.glb")).unwrap();
        assert!(gateway_site(dir).is_err());
        fs::write(dir.join("research_facility.glb"),b"not a glb").unwrap();
        assert!(gateway_site(dir).is_err());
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
