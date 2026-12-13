//! Local asset kits. Import data only; never execute archive contents.
use serde::{Deserialize,Serialize};
use sha2::{Digest,Sha256};
use std::{collections::{HashMap,HashSet},fs,io::{self,Read,Seek,SeekFrom,Write},path::{Path,PathBuf},sync::Mutex};
use tauri::{Manager,AppHandle};
use tauri_plugin_dialog::DialogExt;
use super::{checked_root,display_path,load_settings};
const MAX_BYTES:u64=2*1024*1024*1024;
const MAX_ENTRIES:usize=20_000;
static LOCK:Mutex<()>=Mutex::new(());
#[derive(Clone,Serialize,Deserialize)]
pub struct AssetKit{
    id:String,name:String,source_archive:String,sha256:String,files:usize,bytes:u64,
    models:Vec<String>,license_files:Vec<String>
}
fn regular_dir(path:&Path)->Result<(),String>{
    match fs::create_dir(path){Ok(())=>(),Err(e) if e.kind()==io::ErrorKind::AlreadyExists=>(),Err(e)=>return Err(e.to_string())}
    let m=fs::symlink_metadata(path).map_err(|e|e.to_string())?;
    #[cfg(windows)]{use std::os::windows::fs::MetadataExt;if m.file_attributes()&0x400!=0{return Err("Asset library cannot be a reparse point.".into());}}
    if !m.is_dir()||m.file_type().is_symlink(){return Err("Asset library must be a real directory.".into());}
    Ok(())
}
fn library(root:&Path)->Result<PathBuf,String>{
    let assets=root.join("assets");regular_dir(&assets)?;
    let kits=assets.join("kits");regular_dir(&kits)?;Ok(kits)
}
fn safe_name(name:&str)->Result<PathBuf,String>{
    let name=name.trim_end_matches('/');
    if name.is_empty()||name.len()>1024||name.contains('\\'){return Err("Unsafe archive path.".into());}
    let mut out=PathBuf::new();
    for part in name.split('/'){
        let stem=part.split('.').next().unwrap_or("").to_ascii_uppercase();
        let reserved=matches!(stem.as_str(),"CON"|"PRN"|"AUX"|"NUL"|"CONIN$"|"CONOUT$")
            ||(stem.len()==4&&(stem.starts_with("COM")||stem.starts_with("LPT"))&&stem.as_bytes()[3].is_ascii_digit());
        if part.is_empty()||part=="."||part==".."||part.len()>240||part.ends_with(['.',' '])||reserved
            ||part.chars().any(|c|c.is_control()||matches!(c,':'|'*'|'?'|'"'|'<'|'>'|'|')){
            return Err(format!("Unsafe archive entry: {name}"));
        }
        out.push(part);
    }
    Ok(out)
}
fn model(path:&str)->bool{
    matches!(Path::new(path).extension().and_then(|s|s.to_str()).unwrap_or("").to_ascii_lowercase().as_str(),
        "glb"|"gltf"|"fbx"|"obj"|"blend"|"dae"|"stl"|"ply"|"usd"|"usdz"|"usda"|"usdc")
}
fn license(path:&str)->bool{
    let name=path.rsplit('/').next().unwrap_or("").to_ascii_lowercase();
    ["license","licence","copying","copyright","attribution","readme","credits"].iter().any(|p|name.starts_with(p))
}
fn read_manifest(path:&Path)->Result<AssetKit,String>{
    let m=fs::symlink_metadata(path).map_err(|e|e.to_string())?;
    if !m.is_file()||m.file_type().is_symlink()||m.len()>32*1024*1024{return Err("Invalid asset kit manifest.".into());}
    serde_json::from_reader(fs::File::open(path).map_err(|e|e.to_string())?).map_err(|e|e.to_string())
}
fn import(root:&Path,source:&Path)->Result<AssetKit,String>{
    let dest=library(root)?;
    let source_archive=source.file_name().and_then(|s|s.to_str()).ok_or("Archive name is not valid UTF-8.")?.to_owned();
    if !source_archive.to_ascii_lowercase().ends_with(".zip"){return Err("Select a ZIP archive.".into());}
    let mut input=fs::File::open(source).map_err(|e|e.to_string())?;
    let meta=input.metadata().map_err(|e|e.to_string())?;
    if !meta.is_file()||meta.len()>MAX_BYTES{return Err("ZIP must be a regular file no larger than 2 GiB.".into());}
    let mut hasher=Sha256::new();let mut buffer=[0u8;64*1024];let mut hashed=0u64;
    loop{let n=input.read(&mut buffer).map_err(|e|e.to_string())?;if n==0{break;}hashed+=n as u64;if hashed>MAX_BYTES{return Err("ZIP exceeds size limit.".into());}hasher.update(&buffer[..n]);}
    let sha256=format!("{:x}",hasher.finalize());
    input.seek(SeekFrom::Start(0)).map_err(|e|e.to_string())?;
    let name=source_archive[..source_archive.len()-4].to_owned();
    let slug:String=name.chars().map(|c|if c.is_ascii_alphanumeric(){c.to_ascii_lowercase()}else{'-'}).take(80).collect();
    let id=format!("{}-{}",slug.trim_matches('-'),&sha256[..12]);
    let target=dest.join(&id);
    if fs::symlink_metadata(&target).is_ok(){
        regular_dir(&target)?;
        let old=read_manifest(&target.join("kit.json"))?;
        if old.sha256==sha256{return Ok(old);}
        return Err("Asset kit destination already exists; left unchanged.".into());
    }
    let mut archive=zip::ZipArchive::new(input).map_err(|e|format!("Invalid ZIP: {e}"))?;
    if archive.len()>MAX_ENTRIES{return Err("ZIP exceeds 20,000 entries.".into());}
    let staging=tempfile::Builder::new().prefix(".import-").tempdir_in(&dest).map_err(|e|e.to_string())?;
    let stage=staging.path().join("kit");let content=stage.join("content");
    fs::create_dir_all(&content).map_err(|e|e.to_string())?;
    let mut kit=AssetKit{id,name,source_archive,sha256,files:0,bytes:0,models:vec![],license_files:vec![]};
    let mut seen=HashSet::new();let mut casing=HashMap::<String,String>::new();
    // Keep all data files and relative paths, including .bin/.mtl/textures.
    for i in 0..archive.len(){
        let mut entry=archive.by_index(i).map_err(|e|e.to_string())?;
        let name=entry.name().trim_end_matches('/').to_owned();
        let rel=safe_name(&name)?;
        if !seen.insert(name.to_lowercase()){return Err(format!("Duplicate or case-conflicting ZIP entry: {name}"));}
        let mut prefix=String::new();
        for part in name.split('/'){
            if !prefix.is_empty(){prefix.push('/');}prefix.push_str(part);
            let key=prefix.to_lowercase();
            if let Some(previous)=casing.get(&key){if previous!=&prefix{return Err(format!("Case-conflicting ZIP path: {prefix}"));}}
            else{casing.insert(key,prefix.clone());}
        }
        if let Some(mode)=entry.unix_mode(){let kind=mode&0o170000;if kind!=0&&kind!=0o100000&&kind!=0o040000{return Err(format!("Non-regular ZIP entry: {name}"));}}
        let out=content.join(rel);
        if entry.is_dir(){fs::create_dir_all(out).map_err(|e|e.to_string())?;continue;}
        let expected=entry.size();
        if expected>MAX_BYTES.saturating_sub(kit.bytes){return Err("Unpacked ZIP exceeds 2 GiB.".into());}
        fs::create_dir_all(out.parent().ok_or("Invalid output path")?).map_err(|e|e.to_string())?;
        let mut file=fs::OpenOptions::new().write(true).create_new(true).open(&out).map_err(|e|format!("{name}: {e}"))?;
        let n=io::copy(&mut (&mut entry).take(expected+1),&mut file).map_err(|e|format!("{name}: {e}"))?;
        if n!=expected{return Err(format!("Archive entry size mismatch: {name}"));}
        kit.bytes+=n;kit.files+=1;
        if model(&name){kit.models.push(name.clone());}
        if license(&name){kit.license_files.push(name);}
    }
    if kit.models.is_empty(){return Err("No supported 3D model files found in this ZIP.".into());}
    kit.models.sort();kit.license_files.sort();
    let mut manifest=fs::File::create(stage.join("kit.json")).map_err(|e|e.to_string())?;
    serde_json::to_writer_pretty(&mut manifest,&kit).map_err(|e|e.to_string())?;
    manifest.flush().map_err(|e|e.to_string())?;drop(manifest);
    fs::rename(&stage,&target).map_err(|e|format!("Could not publish kit: {e}"))?;
    Ok(kit)
}
#[derive(Serialize)]
pub struct AssetLibrary{path:String,kits:Vec<AssetKit>,warnings:Vec<String>}
fn catalog(root:&Path)->Result<AssetLibrary,String>{
    let dir=library(root)?;
    let mut result=AssetLibrary{path:display_path(&dir),kits:vec![],warnings:vec![]};
    for item in fs::read_dir(&dir).map_err(|e|e.to_string())?.take(10_000){
        let item=item.map_err(|e|e.to_string())?;
        let name=item.file_name().to_string_lossy().into_owned();
        if name.starts_with('.')||!item.file_type().map_err(|e|e.to_string())?.is_dir(){continue;}
        match read_manifest(&item.path().join("kit.json")){
            Ok(kit) if kit.id==name=>result.kits.push(kit),
            _=>result.warnings.push(format!("Skipped unrecognized kit: {name}"))
        }
    }
    result.kits.sort_by(|a,b|a.name.to_lowercase().cmp(&b.name.to_lowercase()));Ok(result)
}
fn root(app:AppHandle,repository:&str)->Result<PathBuf,String>{
    let root=checked_root(&load_settings(app)?.repository)?;
    if checked_root(repository)?!=root{return Err("Workspace changed; refresh and retry.".into());}
    Ok(root)
}
#[tauri::command]
pub async fn list_asset_kits(app:AppHandle,repository:String)->Result<AssetLibrary,String>{
    tauri::async_runtime::spawn_blocking(move||catalog(&root(app,&repository)?)).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn import_asset_zip(app:AppHandle,repository:String)->Result<Option<AssetKit>,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let root_path=root(app.clone(),&repository)?;
        let mut dialog=app.dialog().file().set_title("Import 3D asset kit ZIP").add_filter("ZIP archives",&["zip"]);
        if let Ok(downloads)=app.path().download_dir(){dialog=dialog.set_directory(downloads);}
        let Some(file)=dialog.blocking_pick_file()else{return Ok(None);};
        let path=file.into_path().map_err(|e|e.to_string())?;
        let _guard=LOCK.try_lock().map_err(|_|"Another asset kit import is running.")?;
        if root(app,&repository)?!=root_path{return Err("Workspace changed during selection.".into());}
        import(&root_path,&path).map(Some)
    }).await.map_err(|e|e.to_string())?
}
fn preview_metadata(path:&Path)->Result<fs::Metadata,String>{
    let m=fs::symlink_metadata(path).map_err(|e|format!("{}: {e}",display_path(path)))?;
    if m.file_type().is_symlink(){return Err("Linked asset resources are not allowed.".into());}
    #[cfg(windows)]{use std::os::windows::fs::MetadataExt;if m.file_attributes()&0x400!=0{return Err("Linked asset resources are not allowed.".into());}}
    Ok(m)
}
// Resolve case differences introduced by Windows-authored asset packages.
fn case_path(content:&Path,rel:&Path)->Result<Option<PathBuf>,String>{
    let mut current=content.to_path_buf();
    for part in rel.components(){
        let name=part.as_os_str();
        let exact=current.join(name);
        match fs::symlink_metadata(&exact){
            Ok(_)=>{preview_metadata(&exact)?;current=exact;continue;}
            Err(e) if e.kind()==io::ErrorKind::NotFound=>(),
            Err(e)=>return Err(e.to_string())
        }
        let wanted=name.to_string_lossy().to_lowercase();
        let mut found=None;
        for entry in fs::read_dir(&current).map_err(|e|e.to_string())?{
            let entry=entry.map_err(|e|e.to_string())?;
            if entry.file_name().to_string_lossy().to_lowercase()==wanted{
                if found.is_some(){return Err(format!("Ambiguous case-insensitive resource: {}",display_path(rel)));}
                found=Some(entry.path());
            }
        }
        let Some(path)=found else{return Ok(None);};
        preview_metadata(&path)?;current=path;
    }
    Ok(Some(current))
}
// Some kits distribute a shared texture folder separately from model formats.
// Only recover an image when its filename uniquely identifies a local file.
// Never guess mesh buffers or choose arbitrarily between competing textures.
fn unique_texture(content:&Path,rel:&Path)->Result<Option<PathBuf>,String>{
    let name=rel.file_name().ok_or("Missing resource filename")?.to_string_lossy().to_lowercase();
    let mut stack=vec![content.to_path_buf()];let mut count=0;let mut found=None;
    while let Some(dir)=stack.pop(){
        for entry in fs::read_dir(&dir).map_err(|e|e.to_string())?{
            let entry=entry.map_err(|e|e.to_string())?;count+=1;
            if count>MAX_ENTRIES+1024{return Err("Texture lookup exceeded kit entry budget.".into());}
            let path=entry.path();let Ok(m)=preview_metadata(&path)else{continue;};
            if m.is_dir(){stack.push(path);}
            else if m.is_file()&&entry.file_name().to_string_lossy().to_lowercase()==name{
                if found.is_some(){return Err(format!("Multiple texture candidates for {}; no automatic substitution made.",display_path(rel)));}
                found=Some(path);
            }
        }
    }
    Ok(found)
}
fn preview_file(root:&Path,id:&str,relative:&str)->Result<Vec<u8>,String>{
    if id.is_empty()||id.len()>100||!id.bytes().all(|b|b.is_ascii_lowercase()||b.is_ascii_digit()||b==b'-'){return Err("Invalid kit ID.".into());}
    let dir=library(root)?.join(id);
    if !dir.is_dir(){return Err("Kit not found.".into());}
    regular_dir(&dir)?;
    let manifest=read_manifest(&dir.join("kit.json"))?;
    if manifest.id!=id{return Err("Kit manifest mismatch.".into());}
    let content=dir.join("content");if !content.is_dir(){return Err("Missing kit content.".into());}regular_dir(&content)?;
    let rel=safe_name(relative)?;
    let ext=rel.extension().and_then(|v|v.to_str()).unwrap_or("").to_ascii_lowercase();
    if !matches!(ext.as_str(),"glb"|"gltf"|"bin"|"png"|"jpg"|"jpeg"|"webp"|"ktx2"|"obj"|"mtl"|"fbx"){return Err("Unsupported preview resource.".into());}
    let path=match case_path(&content,&rel)?{
        Some(path)=>path,
        None if matches!(ext.as_str(),"png"|"jpg"|"jpeg"|"webp"|"ktx2")=>unique_texture(&content,&rel)?
            .ok_or_else(||format!("Missing texture: {relative} (no unique matching filename in kit)"))?,
        None=>return Err(format!("Missing model resource: {relative}"))
    };
    let path=path.canonicalize().map_err(|e|e.to_string())?;
    if !path.starts_with(content.canonicalize().map_err(|e|e.to_string())?){return Err("Asset is outside kit.".into());}
    let mut file=fs::File::open(path).map_err(|e|e.to_string())?;
    let m=file.metadata().map_err(|e|e.to_string())?;
    const LIMIT:u64=64*1024*1024;
    if !m.is_file()||m.len()>LIMIT{return Err("Preview resource exceeds 64 MiB or is not a file.".into());}
    let mut bytes=Vec::new();Read::by_ref(&mut file).take(LIMIT+1).read_to_end(&mut bytes).map_err(|e|e.to_string())?;
    if bytes.len() as u64>LIMIT{return Err("Preview resource exceeds 64 MiB.".into());}
    Ok(bytes)
}
#[tauri::command]
pub async fn read_kit_preview_file(app:AppHandle,repository:String,kit:String,relative:String)->Result<tauri::ipc::Response,String>{
    tauri::async_runtime::spawn_blocking(move||preview_file(&root(app,&repository)?,&kit,&relative).map(tauri::ipc::Response::new)).await.map_err(|e|e.to_string())?
}
#[cfg(test)]
mod tests{
    use super::*;
    fn archive(path:&Path,entries:&[(&str,&[u8])]){
        let mut zip=zip::ZipWriter::new(fs::File::create(path).unwrap());
        for (name,data) in entries{zip.start_file(*name,zip::write::SimpleFileOptions::default()).unwrap();zip.write_all(data).unwrap();}
        zip.finish().unwrap();
    }
    #[test] fn asset_library_import_preserves_kit_and_deduplicates(){
        let tmp=tempfile::tempdir().unwrap();let zip=tmp.path().join("SciFi[Standard].zip");
        archive(&zip,&[("glTF/Wall.gltf",b"{}"),("glTF/Wall.bin",b"mesh"),("glTF/Textures/a.png",b"image"),("LICENSE.txt",b"CC0")]);
        let kit=import(tmp.path(),&zip).unwrap();assert_eq!(kit.files,4);assert_eq!(kit.models,vec!["glTF/Wall.gltf"]);assert_eq!(kit.license_files,vec!["LICENSE.txt"]);
        assert_eq!(fs::read(tmp.path().join("assets/kits").join(&kit.id).join("content/glTF/Textures/a.png")).unwrap(),b"image");
        assert_eq!(import(tmp.path(),&zip).unwrap().id,kit.id);assert_eq!(catalog(tmp.path()).unwrap().kits.len(),1);assert!(zip.is_file());
        assert_eq!(preview_file(tmp.path(),&kit.id,"glTF/Wall.bin").unwrap(),b"mesh");
        assert!(preview_file(tmp.path(),&kit.id,"../kit.json").is_err());
        assert!(preview_file(tmp.path(),&kit.id,"LICENSE.txt").is_err());
    }
    #[test] fn asset_library_resolves_case_and_unique_shared_texture(){
        let tmp=tempfile::tempdir().unwrap();let zip=tmp.path().join("shared.zip");
        archive(&zip,&[("glTF/Wall.gltf",b"{}"),("glTF/Wall.bin",b"mesh"),("Textures/Metal.PNG",b"image"),("Other/Duplicate.png",b"a"),("Textures/Duplicate.png",b"b")]);
        let kit=import(tmp.path(),&zip).unwrap();
        assert_eq!(preview_file(tmp.path(),&kit.id,"gltf/wall.BIN").unwrap(),b"mesh");
        assert_eq!(preview_file(tmp.path(),&kit.id,"glTF/metal.png").unwrap(),b"image");
        assert!(preview_file(tmp.path(),&kit.id,"glTF/duplicate.png").unwrap_err().contains("Multiple texture"));
        assert!(preview_file(tmp.path(),&kit.id,"Wall.bin").unwrap_err().contains("Missing model resource"));
    }
    #[test] fn asset_library_rejects_case_conflicting_directories(){
        let tmp=tempfile::tempdir().unwrap();let zip=tmp.path().join("case.zip");
        archive(&zip,&[("Models/A.glb",b"a"),("models/B.glb",b"b")]);
        assert!(import(tmp.path(),&zip).is_err());assert!(catalog(tmp.path()).unwrap().kits.is_empty());
    }
    #[test] fn asset_library_rejects_traversal_and_partial_import(){
        let tmp=tempfile::tempdir().unwrap();let zip=tmp.path().join("bad.zip");
        archive(&zip,&[("valid.glb",b"model"),("../escape",b"bad")]);
        assert!(import(tmp.path(),&zip).is_err());assert!(catalog(tmp.path()).unwrap().kits.is_empty());assert!(!tmp.path().join("escape").exists());
        for path in ["C:/a","/absolute","a/../b","a\\b","a/CON.txt","a/evil:stream"]{assert!(safe_name(path).is_err());}
    }
}


// AL-001: explicit, metadata-only registration of existing kit models.
const REGISTRY_LIMIT: u64 = 16 * 1024 * 1024;
static REGISTRY_LOCK: Mutex<()> = Mutex::new(());
#[derive(Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RegisteredAsset {
    id: String, name: String, category: String, kit_id: String,
    paths: Vec<String>, scope: String, revision: u32, license_status: String,
}
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct AssetRegistry { schema: String, assets: Vec<RegisteredAsset> }
fn registry_file(root: &Path) -> Result<PathBuf,String> {
    library(root)?;
    Ok(root.join("assets").join("registry.json"))
}
fn read_registry(path: &Path) -> Result<AssetRegistry,String> {
    match fs::symlink_metadata(path) {
        Err(e) if e.kind()==io::ErrorKind::NotFound => return Ok(AssetRegistry{schema:"ai3d.asset_registry.v1".into(),assets:vec![]}),
        Ok(m) if m.is_file() && !m.file_type().is_symlink() && m.len()<=REGISTRY_LIMIT => {},
        Ok(_) => return Err("Unsafe or oversized asset registry.".into()),
        Err(e) => return Err(e.to_string()),
    }
    let data:AssetRegistry=serde_json::from_reader(fs::File::open(path).map_err(|e|e.to_string())?).map_err(|e|format!("Asset registry: {e}"))?;
    if data.schema!="ai3d.asset_registry.v1" || data.assets.len()>20_000 {return Err("Unsupported asset registry.".into());}
    Ok(data)
}
fn save_registry(path:&Path,data:&AssetRegistry)->Result<(),String>{
    let bytes=serde_json::to_vec_pretty(data).map_err(|e|e.to_string())?;
    if bytes.len() as u64>REGISTRY_LIMIT{return Err("Asset registry size limit reached.".into());}
    let mut tmp=tempfile::NamedTempFile::new_in(path.parent().ok_or("Missing registry parent")?).map_err(|e|e.to_string())?;
    tmp.write_all(&bytes).map_err(|e|e.to_string())?;
    tmp.as_file().sync_all().map_err(|e|e.to_string())?;
    tmp.persist(path).map_err(|e|e.to_string())?;
    Ok(())
}
fn register_model(root:&Path,kit_id:String,mut paths:Vec<String>,name:String,category:String)->Result<RegisteredAsset,String>{
    let _guard=REGISTRY_LOCK.lock().map_err(|_|"Asset registry lock unavailable.")?;
    if name.trim().is_empty() || name.len()>256 || name.chars().any(char::is_control) ||
        !matches!(category.as_str(),"Architecture"|"Furniture"|"Spacecraft"|"Characters"|"Props & other") ||
        paths.is_empty() || paths.len()>32 {return Err("Invalid model registration.".into());}
    let kits=catalog(root)?;
    let kit=kits.kits.iter().find(|k|k.id==kit_id).ok_or("Unknown source kit.")?;
    paths.sort();paths.dedup();
    let base=library(root)?.join(&kit_id).join("content");
    let canonical=base.canonicalize().map_err(|e|e.to_string())?;
    if canonical!=base{return Err("Unsafe kit content directory.".into());}
    for p in &paths {
        if !kit.models.contains(p){return Err("Model is not in the source kit manifest.".into());}
        let file=base.join(safe_name(p)?);
        if file.canonicalize().map_err(|e|e.to_string())?!=file || !file.is_file(){return Err("Source model missing or unsafe.".into());}
    }
    let key=serde_json::to_vec(&(&kit_id,&paths)).map_err(|e|e.to_string())?;
    let id=format!("asset-{:x}",Sha256::digest(key));
    let file=registry_file(root)?;
    let mut registry=read_registry(&file)?;
    if let Some(a)=registry.assets.iter().find(|a|a.id==id){return Ok(a.clone());}
    if registry.assets.len()>=20_000{return Err("Asset registry limit reached.".into());}
    // Do not register overlapping source variants under different identities.
    if registry.assets.iter().any(|a|a.kit_id==kit_id && a.paths.iter().any(|p|paths.contains(p))){
        return Err("A source model already belongs to another registered asset.".into());
    }
    let asset=RegisteredAsset{id,name:name.trim().into(),category,kit_id,paths,scope:"shared".into(),revision:1,license_status:"review_required".into()};
    registry.assets.push(asset.clone());save_registry(&file,&registry)?;Ok(asset)
}
#[tauri::command]
pub async fn list_registered_assets(app:AppHandle,repository:String)->Result<Vec<RegisteredAsset>,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let _guard=REGISTRY_LOCK.lock().map_err(|_|"Asset registry lock unavailable.")?;
        Ok(read_registry(&registry_file(&root(app,&repository)?)?)?.assets)
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn register_kit_asset(app:AppHandle,repository:String,kit_id:String,paths:Vec<String>,name:String,category:String)->Result<RegisteredAsset,String>{
    tauri::async_runtime::spawn_blocking(move||register_model(&root(app,&repository)?,kit_id,paths,name,category)).await.map_err(|e|e.to_string())?
}

#[derive(Clone,Debug,Serialize,Deserialize,PartialEq)]
#[serde(deny_unknown_fields)]
pub(crate) struct ShipComponent {pub kit_id:String,pub path:String,pub slot:String,#[serde(default,skip_serializing_if="Option::is_none")] pub placement:Option<ShipPlacement>}
#[derive(Clone,Debug,Serialize,Deserialize,PartialEq)]
#[serde(deny_unknown_fields)]
pub(crate) struct ShipPlacement{pub anchor:String,pub offset:[f64;3],pub rotation_deg:[f64;3],pub size_fraction:f64,pub mirror:bool}
pub(crate) fn validate_component_layout(parts:&[ShipComponent])->Result<(),String>{
    if parts.len()>8{return Err("At most eight component entries are supported.".into());}
    let mut slots=std::collections::HashSet::new();
    for p in parts{
        if p.path.is_empty()||p.path.len()>1024||p.kit_id.is_empty()||p.kit_id.len()>128{return Err("Invalid component identity.".into());}
        match p.slot.as_str(){
            "engines"|"cockpit"|"sensor"=>{if p.placement.is_some()||!slots.insert(p.slot.as_str()){return Err("Replacement slots must be unique and use default placement.".into());}},
            "propulsion_detail"|"hull_detail"|"cabling"=>{
                let t=p.placement.as_ref().ok_or("Additive detail requires placement.")?;
                if !matches!(t.anchor.as_str(),"engine_top"|"hull_top"|"wing_top"){return Err(format!("Invalid additive anchor for {}: use engine_top, hull_top or wing_top.",p.path));}
                if t.offset.iter().any(|v|!(-0.15..=0.15).contains(v)){return Err(format!("Invalid additive offset for {}: each axis must be within -0.15 to 0.15.",p.path));}
                if t.rotation_deg.iter().any(|v|!(-180.0..=180.0).contains(v)){return Err(format!("Invalid additive rotation for {}: each angle must be within -180 to 180 degrees.",p.path));}
                if !(0.025..=0.18).contains(&t.size_fraction){return Err(format!("Invalid additive size_fraction for {}: must be within 0.025 to 0.18.",p.path));}
                if t.anchor=="engine_top"&&t.mirror{return Err(format!("Invalid additive symmetry for {}: engine_top already replicates per engine, mirror must be false.",p.path));}
                if p.slot=="propulsion_detail"&&t.anchor!="engine_top"{return Err("Propulsion details must use engine_top.".into());}
            },
            _=>return Err("Unknown component slot.".into())
        }
    }
    Ok(())
}
#[derive(Clone,Debug,Serialize)]
pub(crate) struct ShipCandidate {pub kit_id:String,pub path:String,pub slot:String,pub name:String,pub kit:String,pub description:String,pub geometry:Option<GeometryStats>}
fn all_ship_candidates(root:&Path)->Result<Vec<ShipCandidate>,String>{
    let labels=read_semantics(root)?;
    let geometry=read_geometry(root)?;
    let mut out=vec![];
    for kit in catalog(root)?.kits {
        for path in kit.models{
            let name=path.rsplit('/').next().unwrap_or(&path);
            let low=name.to_ascii_lowercase();
            if !(low.ends_with(".glb")||low.ends_with(".gltf")){continue;}
            if let Some(record)=labels.iter().find(|r|r.kit_id==kit.id&&r.path==path){
                for slot in ["engines","cockpit","sensor","propulsion_detail","hull_detail","cabling"]{if record.labels.roles.iter().any(|r|r==slot){out.push(ShipCandidate{kit_id:kit.id.clone(),path:path.clone(),slot:slot.into(),name:name.into(),kit:kit.name.clone(),description:record.labels.description.clone(),geometry:geometry.iter().find(|r|r.kit_id==kit.id&&r.path==path).map(|r|r.stats.clone())});}}
                continue;
            }
            let slot=if ["engine","thruster","propulsion","rocket","nozzle"].iter().any(|s|low.contains(s)){"engines"}
                else if ["cockpit","canopy"].iter().any(|s|low.contains(s)){"cockpit"}
                else if ["antenna","sensor","radar","scanner","dish"].iter().any(|s|low.contains(s)){"sensor"}
                else{continue;};
            out.push(ShipCandidate{kit_id:kit.id.clone(),path:path.clone(),slot:slot.into(),name:name.into(),kit:kit.name.clone(),description:"Filename-based candidate; unreviewed.".into(),geometry:geometry.iter().find(|r|r.kit_id==kit.id&&r.path==path).map(|r|r.stats.clone())});
        }
    }
    out.sort_by(|a,b|a.slot.cmp(&b.slot).then(a.name.cmp(&b.name)).then(a.kit_id.cmp(&b.kit_id)).then(a.path.cmp(&b.path)));
    Ok(out)
}
pub(crate) fn ship_candidates(root:&Path,instruction:&str)->Result<Vec<ShipCandidate>,String>{
    let all=all_ship_candidates(root)?;
    let words:Vec<String>=instruction.to_ascii_lowercase().split(|c:char|!c.is_alphanumeric()).filter(|w|w.len()>3).map(str::to_owned).collect();
    let mut selected=vec![];
    for slot in ["engines","cockpit","sensor","propulsion_detail","hull_detail","cabling"]{
        let mut items:Vec<_>=all.iter().filter(|v|v.slot==slot).collect();
        let lower=instruction.to_ascii_lowercase();
        items.sort_by_key(|v|{let name=v.name.to_ascii_lowercase();let stem=name.rsplit_once('.').map(|(s,_)|s).unwrap_or(&name);let desc=v.description.to_ascii_lowercase();std::cmp::Reverse((!stem.is_empty()&&lower.contains(stem),words.iter().map(|w|if name.contains(w){3}else if desc.contains(w){1}else{0}).sum::<u32>()))});
        selected.extend(items.into_iter().take(4).map(|v|{let mut v=v.clone();v.description=v.description.chars().take(140).collect();v}));
    }
    Ok(selected)
}
pub(crate) fn validate_ship_components(root:&Path,parts:&[ShipComponent])->Result<(),String>{
    validate_component_layout(parts)?;
    if parts.is_empty(){return Ok(());}
    let candidates=all_ship_candidates(root)?;
    for part in parts{if !candidates.iter().any(|v|v.kit_id==part.kit_id&&v.path==part.path&&v.slot==part.slot){return Err("Component is not in the current supported spacecraft catalogue.".into());}}
    Ok(())
}

const SEMANTIC_ROLES:&[&str]=&["architecture","station","interior","furniture","character","terrain","mechanical","engines","cockpit","sensor","propulsion_detail","hull_detail","cabling","lighting","other"];
#[derive(Clone,Debug,Serialize,Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SemanticLabels{pub roles:Vec<String>,pub description:String}
#[derive(Clone,Debug,Serialize,Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SemanticRecord{pub kit_id:String,pub path:String,pub labels:SemanticLabels,pub evidence:String}
#[derive(Serialize,Deserialize)]
#[serde(deny_unknown_fields)]
struct SemanticCatalogue{schema:String,records:Vec<SemanticRecord>}
static SEMANTIC_LOCK:Mutex<()>=Mutex::new(());
pub(crate) fn validate_semantic_labels(labels:&SemanticLabels)->Result<(),String>{
    let mut unique=std::collections::HashSet::new();
    if labels.roles.is_empty()||labels.roles.len()>8{return Err("Expected 1–8 semantic roles.".into());}
    for role in &labels.roles{if !SEMANTIC_ROLES.contains(&role.as_str()){return Err(format!("Unknown semantic role: {:?}",role.chars().take(80).collect::<String>()));}if !unique.insert(role){return Err(format!("Duplicate semantic role: {role}"));}}
    if labels.description.trim().is_empty()||labels.description.len()>600||labels.description.chars().any(char::is_control){return Err("Description must be nonempty plain text, at most 600 bytes, without control characters.".into());}
    Ok(())
}
fn semantic_path(root:&Path)->Result<PathBuf,String>{library(root)?;Ok(root.join("assets/semantic_catalogue.json"))}
fn read_semantics(root:&Path)->Result<Vec<SemanticRecord>,String>{
    let path=semantic_path(root)?;
    match fs::symlink_metadata(&path){
        Err(e) if e.kind()==io::ErrorKind::NotFound=>return Ok(vec![]),
        Ok(m) if m.is_file()&&!m.file_type().is_symlink()&&m.len()<=REGISTRY_LIMIT=>{},
        Ok(_)=>return Err("Unsafe semantic catalogue.".into()),Err(e)=>return Err(e.to_string())
    }
    let data:SemanticCatalogue=serde_json::from_reader(fs::File::open(path).map_err(|e|e.to_string())?).map_err(|e|e.to_string())?;
    if data.schema!="ai3d.semantic_catalogue.v1"||data.records.len()>20_000{return Err("Unsupported semantic catalogue.".into());}
    for r in &data.records{validate_semantic_labels(&r.labels)?;}
    Ok(data.records)
}
fn semantic_source(root:&Path,kit_id:&str,path:&str)->Result<(String,String),String>{
    let catalog=catalog(root)?;
    let kit=catalog.kits.iter().find(|k|k.id==kit_id).ok_or("Unknown kit.")?;
    if !kit.models.iter().any(|p|p==path)||!["glb","gltf"].contains(&path.rsplit('.').next().unwrap_or("").to_ascii_lowercase().as_str()){return Err("Select a manifest-listed GLB/glTF model.".into());}
    let file=library(root)?.join(kit_id).join("content").join(safe_name(path)?);
    if !file.is_file()||file.canonicalize().map_err(|e|e.to_string())?!=file{return Err("Model source unavailable or unsafe.".into());}
    Ok((kit.name.clone(),path.to_owned()))
}
#[tauri::command]
pub async fn semantic_asset_list(app:AppHandle,repository:String)->Result<Vec<SemanticRecord>,String>{
    tauri::async_runtime::spawn_blocking(move||read_semantics(&root(app,&repository)?)).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn semantic_asset_propose(app:AppHandle,repository:String,kit_id:String,path:String)->Result<SemanticLabels,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let workspace=root(app.clone(),&repository)?;
        let (kit,path)=semantic_source(&workspace,&kit_id,&path)?;
        super::inference::classify_asset(&app,&workspace,&kit,&path)
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn semantic_asset_save(app:AppHandle,repository:String,kit_id:String,path:String,labels:SemanticLabels)->Result<SemanticRecord,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let workspace=root(app,&repository)?;
        semantic_source(&workspace,&kit_id,&path)?;validate_semantic_labels(&labels)?;
        let _guard=SEMANTIC_LOCK.lock().map_err(|_|"Semantic catalogue lock unavailable.")?;
        let mut rows=read_semantics(&workspace)?;
        rows.retain(|r|r.kit_id!=kit_id||r.path!=path);
        if rows.len()>=20_000{return Err("Semantic catalogue limit reached.".into());}
        let record=SemanticRecord{kit_id,path,labels,evidence:"user_reviewed_text_metadata".into()};
        rows.push(record.clone());
        let dest=semantic_path(&workspace)?;
        let data=serde_json::to_vec_pretty(&SemanticCatalogue{schema:"ai3d.semantic_catalogue.v1".into(),records:rows}).map_err(|e|e.to_string())?;
        if data.len() as u64>REGISTRY_LIMIT{return Err("Semantic catalogue too large.".into());}
        let mut tmp=tempfile::NamedTempFile::new_in(dest.parent().ok_or("Missing catalogue parent")?).map_err(|e|e.to_string())?;
        tmp.write_all(&data).map_err(|e|e.to_string())?;tmp.as_file().sync_all().map_err(|e|e.to_string())?;tmp.persist(dest).map_err(|e|e.to_string())?;
        Ok(record)
    }).await.map_err(|e|e.to_string())?
}
#[cfg(test)]
mod semantic_tests{
    use super::*;
    #[test] fn rejects_unrecognized_and_duplicate_roles(){
        let mut l=SemanticLabels{roles:vec!["mechanical".into(),"hull_detail".into()],description:"Candidate detail".into()};
        assert!(validate_semantic_labels(&l).is_ok());
        l.roles.push("mechanical".into());assert!(validate_semantic_labels(&l).is_err());
        l.roles=vec!["arbitrary".into()];assert!(validate_semantic_labels(&l).is_err());
    }
}

#[tauri::command]
pub async fn semantic_batch_propose(app:AppHandle,repository:String,kit_id:String,paths:Vec<String>)->Result<Vec<SemanticRecord>,String>{
    tauri::async_runtime::spawn_blocking(move||{
        if paths.is_empty()||paths.len()>6{return Err("Select 1–6 models per request.".into());}
        let workspace=root(app.clone(),&repository)?;
        let mut unique=std::collections::HashSet::new();
        let approved=read_semantics(&workspace)?;
        let mut kit_name=String::new();
        for path in &paths{
            if !unique.insert(path)||approved.iter().any(|r|r.kit_id==kit_id&&r.path==*path){return Err("Duplicate or already approved asset; refresh catalogue.".into());}
            kit_name=semantic_source(&workspace,&kit_id,path)?.0;
        }
        let labels=super::inference::classify_asset_batch(&app,&workspace,&kit_name,&paths)?;
        Ok(paths.into_iter().zip(labels).map(|(path,labels)|SemanticRecord{kit_id:kit_id.clone(),path,labels,evidence:"unreviewed_text_metadata".into()}).collect())
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn semantic_batch_save(app:AppHandle,repository:String,kit_id:String,records:Vec<SemanticRecord>)->Result<Vec<SemanticRecord>,String>{
    tauri::async_runtime::spawn_blocking(move||{
        if records.is_empty()||records.len()>2000{return Err("Select 1–2000 reviewed classifications.".into());}
        let workspace=root(app,&repository)?;
        let mut unique=std::collections::HashSet::new();
        for row in &records{
            if row.kit_id!=kit_id||!unique.insert(row.path.as_str()){return Err("Duplicate or mismatched kit source.".into());}
            semantic_source(&workspace,&kit_id,&row.path)?;validate_semantic_labels(&row.labels)?;
        }
        let _guard=SEMANTIC_LOCK.lock().map_err(|_|"Semantic catalogue lock unavailable.")?;
        let mut rows=read_semantics(&workspace)?;
        let mut added=vec![];
        for mut row in records{
            if rows.iter().any(|r|r.kit_id==row.kit_id&&r.path==row.path){continue;}
            row.evidence="user_reviewed_text_metadata".into();rows.push(row.clone());added.push(row);
        }
        if rows.len()>20_000{return Err("Semantic catalogue limit reached.".into());}
        let dest=semantic_path(&workspace)?;
        let data=serde_json::to_vec_pretty(&SemanticCatalogue{schema:"ai3d.semantic_catalogue.v1".into(),records:rows}).map_err(|e|e.to_string())?;
        if data.len() as u64>REGISTRY_LIMIT{return Err("Semantic catalogue too large.".into());}
        let mut tmp=tempfile::NamedTempFile::new_in(dest.parent().ok_or("Missing catalogue parent")?).map_err(|e|e.to_string())?;
        tmp.write_all(&data).map_err(|e|e.to_string())?;tmp.as_file().sync_all().map_err(|e|e.to_string())?;tmp.persist(dest).map_err(|e|e.to_string())?;
        Ok(added)
    }).await.map_err(|e|e.to_string())?
}

#[cfg(test)]
mod additive_tests{
    use super::*;
    #[test] fn validates_additive_layout(){
        let mut p=ShipComponent{kit_id:"kit".into(),path:"fan.gltf".into(),slot:"propulsion_detail".into(),placement:Some(ShipPlacement{anchor:"engine_top".into(),offset:[0.0;3],rotation_deg:[0.0;3],size_fraction:0.08,mirror:false})};
        assert!(validate_component_layout(&[p.clone()]).is_ok());
        p.placement.as_mut().unwrap().mirror=true;assert!(validate_component_layout(&[p.clone()]).is_err());
        p.placement=None;assert!(validate_component_layout(&[p]).is_err());
    }
}

 // Automatically classified records are usable metadata, not human approval or license certification.
fn merge_auto_semantics(rows:&mut Vec<SemanticRecord>,incoming:Vec<SemanticRecord>)->Vec<SemanticRecord>{
    let mut result=Vec::new();
    for mut row in incoming{
        if let Some(old)=rows.iter().find(|r|r.kit_id==row.kit_id&&r.path==row.path){result.push(old.clone());continue;}
        row.evidence="ai_text_metadata".into();
        rows.push(row.clone());result.push(row);
    }
    result
}
fn write_semantics(root:&Path,rows:Vec<SemanticRecord>)->Result<(),String>{
    if rows.len()>20_000{return Err("Semantic catalogue limit reached.".into());}
    let dest=semantic_path(root)?;
    let data=serde_json::to_vec_pretty(&SemanticCatalogue{schema:"ai3d.semantic_catalogue.v1".into(),records:rows}).map_err(|e|e.to_string())?;
    if data.len() as u64>REGISTRY_LIMIT{return Err("Semantic catalogue too large.".into());}
    let mut tmp=tempfile::NamedTempFile::new_in(dest.parent().ok_or("Missing catalogue parent")?).map_err(|e|e.to_string())?;
    tmp.write_all(&data).map_err(|e|e.to_string())?;tmp.as_file().sync_all().map_err(|e|e.to_string())?;tmp.persist(dest).map_err(|e|e.to_string())?;
    Ok(())
}
#[tauri::command]
pub async fn semantic_batch_auto(app:AppHandle,repository:String,kit_id:String,paths:Vec<String>)->Result<Vec<SemanticRecord>,String>{
    tauri::async_runtime::spawn_blocking(move||{
        if paths.is_empty()||paths.len()>6{return Err("Select 1–6 models per request.".into());}
        let workspace=root(app.clone(),&repository)?;
        let mut unique=std::collections::HashSet::new();
        let prior=read_semantics(&workspace)?;
        let mut kit_name=String::new();
        let mut pending=Vec::new();
        for path in &paths{
            if !unique.insert(path){return Err("Duplicate source path.".into());}
            kit_name=semantic_source(&workspace,&kit_id,path)?.0;
            if !prior.iter().any(|r|r.kit_id==kit_id&&r.path==*path){pending.push(path.clone());}
        }
        let incoming=if pending.is_empty(){vec![]}else{
            let labels=super::inference::classify_asset_batch(&app,&workspace,&kit_name,&pending)?;
            pending.into_iter().zip(labels).map(|(path,labels)|SemanticRecord{kit_id:kit_id.clone(),path,labels,evidence:"ai_text_metadata".into()}).collect()
        };
        // Commit in the same native operation, before reporting progress to the UI.
        // Re-read under lock so concurrent manual edits always win.
        let _guard=SEMANTIC_LOCK.lock().map_err(|_|"Semantic catalogue lock unavailable.")?;
        let mut rows=read_semantics(&workspace)?;
        for row in &incoming{semantic_source(&workspace,&kit_id,&row.path)?;validate_semantic_labels(&row.labels)?;}
        let added=!incoming.is_empty();
        merge_auto_semantics(&mut rows,incoming);
        let result=paths.iter().map(|path|rows.iter().find(|r|r.kit_id==kit_id&&r.path==*path).cloned().ok_or_else(||"Classification disappeared during save; retry.".to_owned())).collect::<Result<Vec<_>,_>>()?;
        if added{write_semantics(&workspace,rows)?;}
        Ok(result)
    }).await.map_err(|e|e.to_string())?
}
#[cfg(test)]
mod auto_semantic_tests{
    use super::*;
    fn record(path:&str,evidence:&str,role:&str)->SemanticRecord{SemanticRecord{kit_id:"kit".into(),path:path.into(),labels:SemanticLabels{roles:vec![role.into()],description:"Test label".into()},evidence:evidence.into()}}
    #[test] fn preserves_manual_records_and_marks_new_ai_labels(){
        let mut rows=vec![record("old.glb","user_reviewed_text_metadata","mechanical")];
        let returned=merge_auto_semantics(&mut rows,vec![record("old.glb","unreviewed_text_metadata","other"),record("new.glb","user_reviewed_text_metadata","hull_detail")]);
        assert_eq!(rows.len(),2);assert_eq!(returned[0].labels.roles,vec!["mechanical"]);assert_eq!(returned[0].evidence,"user_reviewed_text_metadata");assert_eq!(returned[1].evidence,"ai_text_metadata");
    }
}

#[derive(Clone,Debug,Serialize,Deserialize)]
#[serde(deny_unknown_fields)]
pub struct GeometryStats{
    pub dimensions:[f64;3],pub bounds_min:[f64;3],pub bounds_max:[f64;3],
    pub triangles:u64,pub meshes:u32,pub materials:u32,pub textures:u32,
    pub pbr_materials:u32,pub transparent_materials:u32,pub skinned_meshes:u32,
    #[serde(default,skip_serializing_if="Option::is_none")]
    pub orientation:Option<OrientationAnalysis>
}
#[derive(Clone,Debug,Serialize,Deserialize)]
#[serde(deny_unknown_fields)]
pub struct OrientationAnalysis{
    pub axis_order:[u8;3],pub shape:String,pub thin_axis:Option<u8>,
    pub support_area:[f64;2],pub mounting_up:Option<[i8;3]>,pub confidence:String,pub reason:String
}
impl OrientationAnalysis{
    fn validate(&self)->Result<(),String>{
        let mut axes=self.axis_order;axes.sort();
        if axes!=[0,1,2]||!matches!(self.shape.as_str(),"flat"|"elongated"|"compact")||self.thin_axis.is_some_and(|n|n>2)||self.support_area.iter().any(|n|!n.is_finite()||*n<0.0)||!matches!(self.confidence.as_str(),"heuristic"|"ambiguous"|"not_analyzed")||!matches!(self.reason.as_str(),"dominant_planar_base"|"no_unique_base"|"not_flat"|"rigged_or_morphed"|"triangle_limit"){return Err("Invalid orientation metadata.".into());}
        if (self.shape=="flat")!=self.thin_axis.is_some()||self.thin_axis.is_some_and(|n|n!=self.axis_order[0]){return Err("Inconsistent thin axis.".into());}
        match self.mounting_up{
            Some(v) if self.confidence=="heuristic"&&self.reason=="dominant_planar_base"&&v.iter().all(|n|(-1..=1).contains(n))&&v.iter().filter(|n|**n!=0).count()==1&&self.thin_axis.is_some_and(|n|v[n as usize]!=0)=>{},
            None if self.confidence!="heuristic"&&self.reason!="dominant_planar_base"=>{},
            _=>return Err("Invalid mounting axis.".into())
        }
        Ok(())
    }
}
impl GeometryStats{
    fn validate(&self)->Result<(),String>{
        if self.meshes==0||self.triangles==0||self.triangles>1_000_000_000||self.meshes>1_000_000||self.materials>1_000_000||self.textures>1_000_000||self.pbr_materials>self.materials||self.transparent_materials>self.materials||self.skinned_meshes>self.meshes{return Err("Invalid geometry counts.".into());}
        for n in 0..3{
            let (lo,hi,d)=(self.bounds_min[n],self.bounds_max[n],self.dimensions[n]);
            if !lo.is_finite()||!hi.is_finite()||!d.is_finite()||lo.abs()>1e12||hi.abs()>1e12||hi<lo||d<0.0||((hi-lo)-d).abs()>1e-7*(1.0+d){return Err("Invalid geometry bounds.".into());}
        }
        if self.dimensions.iter().all(|d|*d==0.0){return Err("Empty geometry bounds.".into());}
        if let Some(o)=&self.orientation{o.validate()?;}
        Ok(())
    }
}
#[derive(Clone,Debug,Serialize,Deserialize)]
#[serde(deny_unknown_fields)]
pub struct GeometryRecord{pub kit_id:String,pub path:String,pub stats:GeometryStats}
#[derive(Serialize,Deserialize)]
#[serde(deny_unknown_fields)]
struct GeometryIndex{schema:String,records:Vec<GeometryRecord>}
static GEOMETRY_LOCK:Mutex<()>=Mutex::new(());
const GEOMETRY_LIMIT:u64=32*1024*1024;
fn geometry_path(root:&Path)->Result<PathBuf,String>{library(root)?;Ok(root.join("assets/geometry_index.json"))}
pub(crate) fn read_geometry(root:&Path)->Result<Vec<GeometryRecord>,String>{
    let path=geometry_path(root)?;
    match fs::symlink_metadata(&path){
        Err(e) if e.kind()==io::ErrorKind::NotFound=>return Ok(vec![]),
        Ok(m) if m.is_file()&&!m.file_type().is_symlink()&&m.len()<=GEOMETRY_LIMIT=>{},
        Ok(_)=>return Err("Unsafe geometry index.".into()),Err(e)=>return Err(e.to_string())
    }
    let data:GeometryIndex=serde_json::from_reader(fs::File::open(path).map_err(|e|e.to_string())?).map_err(|e|e.to_string())?;
    if data.schema!="ai3d.geometry_index.v1"||data.records.len()>20_000{return Err("Unsupported geometry index.".into());}
    for r in &data.records{r.stats.validate()?;}
    Ok(data.records)
}
#[tauri::command]
pub async fn asset_geometry_list(app:AppHandle,repository:String)->Result<Vec<GeometryRecord>,String>{
    tauri::async_runtime::spawn_blocking(move||read_geometry(&root(app,&repository)?)).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn asset_geometry_save(app:AppHandle,repository:String,kit_id:String,path:String,stats:GeometryStats)->Result<GeometryRecord,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let workspace=root(app,&repository)?;
        semantic_source(&workspace,&kit_id,&path)?;stats.validate()?;
        let _guard=GEOMETRY_LOCK.lock().map_err(|_|"Geometry index lock unavailable.")?;
        let mut rows=read_geometry(&workspace)?;
        let record=GeometryRecord{kit_id,path,stats};
        rows.retain(|r|r.kit_id!=record.kit_id||r.path!=record.path);
        if rows.len()>=20_000{return Err("Geometry index limit reached.".into());}
        rows.push(record.clone());
        let dest=geometry_path(&workspace)?;
        let bytes=serde_json::to_vec_pretty(&GeometryIndex{schema:"ai3d.geometry_index.v1".into(),records:rows}).map_err(|e|e.to_string())?;
        if bytes.len() as u64>GEOMETRY_LIMIT{return Err("Geometry index too large.".into());}
        let mut tmp=tempfile::NamedTempFile::new_in(dest.parent().ok_or("Missing index parent")?).map_err(|e|e.to_string())?;
        tmp.write_all(&bytes).map_err(|e|e.to_string())?;tmp.as_file().sync_all().map_err(|e|e.to_string())?;tmp.persist(dest).map_err(|e|e.to_string())?;
        Ok(record)
    }).await.map_err(|e|e.to_string())?
}
#[cfg(test)]
mod geometry_index_tests{
    use super::*;
    #[test] fn accepts_flat_mesh_and_rejects_inconsistent_bounds(){
        let mut s=GeometryStats{dimensions:[2.,0.,3.],bounds_min:[-1.,0.,-1.],bounds_max:[1.,0.,2.],triangles:2,meshes:1,materials:1,textures:0,pbr_materials:1,transparent_materials:0,skinned_meshes:0,orientation:None};
        assert!(s.validate().is_ok());s.dimensions[0]=3.;assert!(s.validate().is_err());
        s.dimensions[0]=2.;s.pbr_materials=2;assert!(s.validate().is_err());
    }
}
