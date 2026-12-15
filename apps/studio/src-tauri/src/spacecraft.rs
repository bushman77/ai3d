//! SC-001: persistent editable spacecraft specifications, no geometry generation.
use serde::{Deserialize,Serialize};
use std::{fs,io::{Read,Write},path::{Path,PathBuf},sync::Mutex};
const LIMIT:u64=1024*1024;
static LOCK:Mutex<()>=Mutex::new(());
#[derive(Clone,Debug,Serialize,Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Design {
    schema:String,id:String,project_id:String,name:String,runtime_id:String,role:String,
    crew:u32,length_m:f64,width_m:f64,engines:u32,prompt:String,
    #[serde(default)] tuning:Tuning,
    #[serde(default)] components:Vec<super::asset_library::ShipComponent>,
    #[serde(default)] budget:GeometryBudget,
    #[serde(default)] runtime_budget:Option<GeometryBudget>,
    #[serde(default)] optimization_profile:Option<OptimizationProfile>,
}
#[derive(Clone,Debug,Serialize,Deserialize)]
#[serde(deny_unknown_fields)]
pub struct OptimizationProfile{version:u32,inventory_sha256:String}
impl OptimizationProfile{fn validate(&self)->Result<(),String>{
    if self.version!=1||self.inventory_sha256.len()!=64||!self.inventory_sha256.bytes().all(|b|b.is_ascii_digit()||(b'a'..=b'f').contains(&b)){return Err("Invalid texture optimization profile.".into());}Ok(())
}}
#[derive(Clone,Debug,Serialize,Deserialize)]
#[serde(deny_unknown_fields)]
pub struct GeometryBudget{pub triangles:u64,pub materials:u32,pub textures:u32,pub texture_mib:u32,pub mode:String}
impl Default for GeometryBudget{fn default()->Self{Self{triangles:30000,materials:24,textures:16,texture_mib:128,mode:"warn".into()}}}
impl GeometryBudget{pub(crate) fn validate(&self)->Result<(),String>{
    if !(1..=10_000_000).contains(&self.triangles)||!(1..=4096).contains(&self.materials)||!(1..=4096).contains(&self.textures)||!(1..=32768).contains(&self.texture_mib)||!matches!(self.mode.as_str(),"warn"|"strict"){return Err("Invalid geometry performance budget.".into());}Ok(())
}}
#[derive(Clone,Debug,Serialize,Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Tuning { pub hull_height:f64,pub hull_width:f64,pub wing_sweep:f64,pub engine_length:f64,pub cockpit_length:f64,pub detail_count:u32,pub primary_color:String }
impl Default for Tuning {fn default()->Self{Self{hull_height:0.20,hull_width:0.56,wing_sweep:0.26,engine_length:0.25,cockpit_length:0.145,detail_count:5,primary_color:"#345d83".into()}}}
impl Tuning {pub(crate) fn validate(&self)->Result<(),String>{
    if !(0.12..=0.36).contains(&self.hull_height)||!(0.35..=0.85).contains(&self.hull_width)||!(0.12..=0.38).contains(&self.wing_sweep)||!(0.15..=0.36).contains(&self.engine_length)||!(0.08..=0.22).contains(&self.cockpit_length)||self.detail_count>12||self.primary_color.len()!=7||!self.primary_color.starts_with('#')||!self.primary_color.as_bytes()[1..].iter().all(|b|b.is_ascii_hexdigit()){return Err("Invalid generator tuning; proposal rejected.".into());}Ok(())
}}
fn directory(root:&Path,project:&str)->Result<PathBuf,String>{
    let parent=super::project_manager::active_design_directory(root,project)?;
    let dir=parent.join("spacecraft");
    match fs::create_dir(&dir){Ok(())=>(),Err(e) if e.kind()==std::io::ErrorKind::AlreadyExists=>(),Err(e)=>return Err(e.to_string())}
    let meta=fs::symlink_metadata(&dir).map_err(|e|e.to_string())?;
    if !meta.is_dir()||meta.file_type().is_symlink()||dir.canonicalize().map_err(|e|e.to_string())?!=dir{return Err("Unsafe spacecraft directory.".into());}
    Ok(dir)
}
fn validate(d:&Design,project:&str)->Result<(),String>{
    d.tuning.validate()?;d.budget.validate()?;
    if let Some(budget)=&d.runtime_budget{budget.validate()?;}
    if let Some(profile)=&d.optimization_profile{profile.validate()?;}
    super::asset_library::validate_component_layout(&d.components)?;
    if d.schema!="ai3d.spacecraft_design.v1"||d.project_id!=project||!super::project_manager::valid_id(&d.id)||!super::project_manager::valid_id(&d.runtime_id){return Err("Invalid spacecraft identity.".into());}
    if d.name.trim().is_empty()||d.name.chars().count()>100||d.role.trim().is_empty()||d.role.chars().count()>100||d.name.chars().any(char::is_control)||d.role.chars().any(char::is_control)||d.prompt.trim().is_empty()||d.prompt.len()>16000||!(1..=10000).contains(&d.crew)||!(1..=128).contains(&d.engines)||!d.length_m.is_finite()||!d.width_m.is_finite()||!(0.1..=100000.0).contains(&d.length_m)||!(0.1..=100000.0).contains(&d.width_m){return Err("Invalid spacecraft specification.".into());}
    Ok(())
}
fn read(path:&Path,project:&str)->Result<Design,String>{
    let meta=fs::symlink_metadata(path).map_err(|e|e.to_string())?;
    if !meta.is_file()||meta.file_type().is_symlink()||meta.len()>LIMIT{return Err("Unsafe spacecraft metadata.".into());}
    let mut bytes=Vec::new();fs::File::open(path).map_err(|e|e.to_string())?.take(LIMIT+1).read_to_end(&mut bytes).map_err(|e|e.to_string())?;
    if bytes.len() as u64>LIMIT{return Err("Spacecraft metadata too large.".into());}
    let d:Design=serde_json::from_slice(&bytes).map_err(|e|e.to_string())?;validate(&d,project)?;
    if path.file_stem().and_then(|s|s.to_str())!=Some(d.id.as_str()){return Err("Spacecraft filename mismatch.".into());}Ok(d)
}
fn list(dir:&Path,project:&str)->Result<Vec<Design>,String>{
    let mut out=Vec::new();
    for item in fs::read_dir(dir).map_err(|e|e.to_string())?{
        let path=item.map_err(|e|e.to_string())?.path();
        if path.extension().and_then(|v|v.to_str())!=Some("json"){continue;}
        if out.len()>=2000{return Err("Spacecraft design limit reached.".into());}
        out.push(read(&path,project)?);
    }
    out.sort_by(|a,b|a.name.cmp(&b.name));Ok(out)
}
fn save(dir:&Path,project:&str,design:Design,update:bool)->Result<Design,String>{
    validate(&design,project)?;
    let path=dir.join(format!("{}.json",design.id));
    match fs::symlink_metadata(&path){
        Ok(_) if update=>{let old=read(&path,project)?;if old.runtime_id!=design.runtime_id{return Err("Runtime identity cannot change after creation.".into());}},
        Ok(_)=>return Err("A design with this ID already exists.".into()),
        Err(e) if e.kind()==std::io::ErrorKind::NotFound&&!update=>(),
        Err(e)=>return Err(e.to_string()),
    }
    let rows=list(dir,project)?;
    if rows.iter().any(|d|d.id!=design.id&&d.runtime_id==design.runtime_id){return Err("Runtime model ID already exists in this project.".into());}
    if !update&&rows.len()>=2000{return Err("Spacecraft design limit reached.".into());}
    let mut temp=tempfile::NamedTempFile::new_in(dir).map_err(|e|e.to_string())?;
    serde_json::to_writer_pretty(&mut temp,&design).map_err(|e|e.to_string())?;
    temp.write_all(b"\n").map_err(|e|e.to_string())?;temp.as_file().sync_all().map_err(|e|e.to_string())?;
    if update{temp.persist(&path).map_err(|e|e.to_string())?;}else{temp.persist_noclobber(&path).map_err(|e|e.to_string())?;}
    Ok(design)
}
// Delete only the two known project-owned files, under the same lock as save
// and preview storage. The preview is regenerable, so remove it first.
fn delete_design(dir:&Path,project:&str,id:&str,confirmed:bool)->Result<(),String>{
    if !confirmed{return Err("Confirm spacecraft deletion first.".into());}
    if !super::project_manager::valid_id(id){return Err("Invalid design ID.".into());}
    let design_path=dir.join(format!("{id}.json"));
    let preview_path=dir.join(format!("{id}.preview.glb"));
    read(&design_path,project)?;
    let has_preview=match fs::symlink_metadata(&preview_path){
        Ok(m) if m.is_file()&&!m.file_type().is_symlink()=>true,
        Ok(_)=>return Err("Unsafe preview destination; nothing deleted.".into()),
        Err(e) if e.kind()==std::io::ErrorKind::NotFound=>false,
        Err(e)=>return Err(e.to_string()),
    };
    if has_preview{fs::remove_file(&preview_path).map_err(|e|format!("Could not remove spacecraft preview: {e}"))?;}
    fs::remove_file(&design_path).map_err(|e|format!("Could not remove spacecraft design: {e}. The local preview may have been removed; regenerate it if needed."))?;
    Ok(())
}
fn root(app:tauri::AppHandle,repository:&str)->Result<PathBuf,String>{
    let root=super::checked_root(&super::load_settings(app)?.repository)?;
    if super::checked_root(repository)?!=root{return Err("Workspace changed.".into());}Ok(root)
}
#[tauri::command]
pub async fn spacecraft_list(app:tauri::AppHandle,repository:String,project_id:String)->Result<Vec<Design>,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let _guard=LOCK.lock().map_err(|_|"Spacecraft lock unavailable.")?;
        list(&directory(&root(app,&repository)?,&project_id)?,&project_id)
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn spacecraft_save(app:tauri::AppHandle,repository:String,project_id:String,design:Design,update:bool)->Result<Design,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let _guard=LOCK.lock().map_err(|_|"Spacecraft lock unavailable.")?;
        let workspace=root(app,&repository)?;
        super::asset_library::validate_ship_components(&workspace,&design.components)?;
        save(&directory(&workspace,&project_id)?,&project_id,design,update)
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn spacecraft_delete(app:tauri::AppHandle,repository:String,project_id:String,design_id:String,confirmed:bool)->Result<(),String>{
    tauri::async_runtime::spawn_blocking(move||{
        let _guard=LOCK.lock().map_err(|_|"Spacecraft lock unavailable.")?;
        let workspace=root(app,&repository)?;
        delete_design(&directory(&workspace,&project_id)?,&project_id,&design_id,confirmed)
    }).await.map_err(|e|e.to_string())?
}
#[cfg(test)]
mod tests{
    use super::*;
    fn sample()->Design{Design{schema:"ai3d.spacecraft_design.v1".into(),id:"sunracer".into(),project_id:"spacenova".into(),name:"SunRacer".into(),runtime_id:"spacenova".into(),role:"Explorer".into(),crew:1,length_m:12.0,width_m:10.0,engines:2,prompt:"Design a blue scout.".into(),tuning:Tuning::default(),components:vec![],budget:GeometryBudget::default(),runtime_budget:None,optimization_profile:None}}
    #[test] fn legacy_design_defaults_budget(){let mut value=serde_json::to_value(sample()).unwrap();value.as_object_mut().unwrap().remove("budget");let d:Design=serde_json::from_value(value).unwrap();assert_eq!(d.budget.triangles,30000);assert_eq!(d.budget.mode,"warn");}
    #[test] fn legacy_design_defaults_optional_runtime_profile(){
        let mut value=serde_json::to_value(sample()).unwrap();
        value.as_object_mut().unwrap().remove("runtime_budget");
        value.as_object_mut().unwrap().remove("optimization_profile");
        let d:Design=serde_json::from_value(value).unwrap();
        assert!(d.runtime_budget.is_none());assert!(d.optimization_profile.is_none());
    }
    #[test] fn persists_profile_and_independent_runtime_budget(){
        let dir=tempfile::tempdir().unwrap();let mut d=sample();
        d.optimization_profile=Some(OptimizationProfile{version:1,inventory_sha256:"a".repeat(64)});
        d.runtime_budget=Some(GeometryBudget{texture_mib:64,mode:"strict".into(),..GeometryBudget::default()});
        save(dir.path(),"spacenova",d.clone(),false).unwrap();
        let loaded=list(dir.path(),"spacenova").unwrap().remove(0);
        assert_eq!(loaded.optimization_profile.unwrap().inventory_sha256,"a".repeat(64));
        assert_eq!(loaded.runtime_budget.unwrap().texture_mib,64);assert_eq!(loaded.budget.texture_mib,128);
        d.optimization_profile.as_mut().unwrap().version=2;assert!(save(dir.path(),"spacenova",d.clone(),true).is_err());
        d.optimization_profile.as_mut().unwrap().version=1;d.optimization_profile.as_mut().unwrap().inventory_sha256="bad".into();assert!(save(dir.path(),"spacenova",d,true).is_err());
    }
    #[test] fn spacecraft_delete_removes_only_selected_design_and_preview(){
        let dir=tempfile::tempdir().unwrap();let root=dir.path();let d=sample();
        save(root,"spacenova",d.clone(),false).unwrap();
        let mut other=d.clone();other.id="sunracer-two".into();other.runtime_id="scout-two".into();
        save(root,"spacenova",other,false).unwrap();
        fs::write(root.join("sunracer.preview.glb"),b"preview").unwrap();
        fs::write(root.join("sunracer-two.preview.glb"),b"other preview").unwrap();
        fs::write(root.join("sunracer.published.glb"),b"unrelated artifact").unwrap();
        assert!(delete_design(root,"spacenova","sunracer",false).is_err());
        assert!(delete_design(root,"other","sunracer",true).is_err());
        assert!(delete_design(root,"spacenova","../sunracer",true).is_err());
        assert!(root.join("sunracer.json").exists());
        assert!(root.join("sunracer.preview.glb").exists());
        delete_design(root,"spacenova","sunracer",true).unwrap();
        assert!(!root.join("sunracer.json").exists());
        assert!(!root.join("sunracer.preview.glb").exists());
        assert_eq!(list(root,"spacenova").unwrap()[0].id,"sunracer-two");
        assert!(root.join("sunracer-two.preview.glb").exists());
        assert!(root.join("sunracer.published.glb").exists());
        // A replacement design can reuse its freed design and runtime IDs.
        save(root,"spacenova",d,false).unwrap();
        delete_design(root,"spacenova","sunracer",true).unwrap();
        assert!(!root.join("sunracer.json").exists());
    }
    #[test] fn spacecraft_delete_rejects_unsafe_preview_without_removing_design(){
        let dir=tempfile::tempdir().unwrap();let root=dir.path();
        save(root,"spacenova",sample(),false).unwrap();
        fs::create_dir(root.join("sunracer.preview.glb")).unwrap();
        assert!(delete_design(root,"spacenova","sunracer",true).is_err());
        assert!(root.join("sunracer.json").exists());
        assert!(root.join("sunracer.preview.glb").is_dir());
    }
    #[cfg(unix)]
    #[test] fn spacecraft_delete_rejects_symlink_preview(){
        let dir=tempfile::tempdir().unwrap();let root=dir.path();
        save(root,"spacenova",sample(),false).unwrap();
        fs::write(root.join("other.glb"),b"keep").unwrap();
        std::os::unix::fs::symlink(root.join("other.glb"),root.join("sunracer.preview.glb")).unwrap();
        assert!(delete_design(root,"spacenova","sunracer",true).is_err());
        assert!(root.join("sunracer.json").exists());
        assert_eq!(fs::read(root.join("other.glb")).unwrap(),b"keep");
    }
    #[test] fn spacecraft_create_edit_and_reload(){
        let dir=tempfile::tempdir().unwrap();let d=sample();
        save(dir.path(),"spacenova",d.clone(),false).unwrap();
        assert!(save(dir.path(),"spacenova",d.clone(),false).is_err());
        let mut edited=d.clone();edited.length_m=14.0;
        save(dir.path(),"spacenova",edited,true).unwrap();
        assert_eq!(list(dir.path(),"spacenova").unwrap()[0].length_m,14.0);
        let mut bad=d.clone();bad.id="../escape".into();assert!(save(dir.path(),"spacenova",bad,false).is_err());
        assert!(save(dir.path(),"other",d,false).is_err());
    }
}

 // SC-002D: store a locally generated GLB beside its saved specification.
 #[tauri::command]
 pub async fn spacecraft_store_preview(app:tauri::AppHandle,repository:String,project_id:String,design_id:String,bytes:Vec<u8>)->Result<String,String>{
     tauri::async_runtime::spawn_blocking(move||{
         let _guard=LOCK.lock().map_err(|_|"Spacecraft lock unavailable.")?;
         if !super::project_manager::valid_id(&design_id){return Err("Invalid design ID.".into());}
         let workspace=root(app,&repository)?;
         let dir=directory(&workspace,&project_id)?;
         let design=read(&dir.join(format!("{design_id}.json")),&project_id)?;
         super::asset_library::validate_ship_components(&workspace,&design.components)?;
         validate_preview_glb(&bytes)?;
         let path=dir.join(format!("{design_id}.preview.glb"));
         match fs::symlink_metadata(&path){Ok(m) if !m.is_file()||m.file_type().is_symlink()=>return Err("Unsafe preview destination.".into()),Ok(_)=>(),Err(e) if e.kind()==std::io::ErrorKind::NotFound=>(),Err(e)=>return Err(e.to_string())}
         let mut temp=tempfile::NamedTempFile::new_in(&dir).map_err(|e|e.to_string())?;
         temp.write_all(&bytes).map_err(|e|e.to_string())?;temp.as_file().sync_all().map_err(|e|e.to_string())?;temp.persist(&path).map_err(|e|e.to_string())?;
         Ok(super::display_path(&path))
     }).await.map_err(|e|e.to_string())?
 }

#[tauri::command]
pub async fn spacecraft_ai_plan(app:tauri::AppHandle,repository:String,project_id:String,design_id:String,instruction:String,additive_only:Option<bool>,tuning_only:Option<bool>)->Result<super::inference::ShipProposal,String>{
    tauri::async_runtime::spawn_blocking(move||{
        if !super::project_manager::valid_id(&design_id)||instruction.trim().is_empty()||instruction.len()>4000{return Err("Enter a valid design and refinement request (up to 4000 bytes).".into());}
        let workspace=root(app.clone(),&repository)?;
        let design={let _guard=LOCK.lock().map_err(|_|"Spacecraft lock unavailable.")?;read(&directory(&workspace,&project_id)?.join(format!("{design_id}.json")),&project_id)?};
        super::inference::plan_ship(&app,&workspace,serde_json::to_value(design).map_err(|e|e.to_string())?,&instruction,additive_only.unwrap_or(false),tuning_only.unwrap_or(false))
    }).await.map_err(|e|e.to_string())?
}

const PREVIEW_LIMIT:usize=16*1024*1024;
pub(crate) fn validate_preview_glb(bytes:&[u8])->Result<(),String>{
    if bytes.len()>PREVIEW_LIMIT{return Err(format!("Preview GLB is {:.2} MiB; limit is 16 MiB. Reduce component or texture complexity.",bytes.len() as f64/1048576.0));}
    if bytes.len()<20{return Err(format!("GLB header truncated: {} bytes.",bytes.len()));}
    if &bytes[..4]!=b"glTF"{return Err("GLB magic header is invalid.".into());}
    if u32::from_le_bytes(bytes[4..8].try_into().unwrap())!=2{return Err("Expected GLB version 2.".into());}
    let declared=u32::from_le_bytes(bytes[8..12].try_into().unwrap()) as usize;
    if declared!=bytes.len(){return Err(format!("GLB length mismatch: header declares {declared}, received {} bytes.",bytes.len()));}
    let json_len=u32::from_le_bytes(bytes[12..16].try_into().unwrap()) as usize;
    if &bytes[16..20]!=b"JSON"||json_len==0||json_len>bytes.len()-20||json_len%4!=0{return Err("Invalid GLB JSON chunk.".into());}
    let json:serde_json::Value=serde_json::from_slice(&bytes[20..20+json_len]).map_err(|e|format!("Invalid GLB JSON: {e}"))?;
    if json["asset"]["version"]!="2.0"{return Err("GLB JSON lacks a glTF 2.0 asset declaration.".into());}
    Ok(())
}
#[cfg(test)]
mod preview_validation_tests{
    use super::*;
    #[test] fn distinguishes_size_and_header_errors(){
        assert!(validate_preview_glb(&vec![0;PREVIEW_LIMIT+1]).unwrap_err().contains("16 MiB"));
        assert!(validate_preview_glb(&[0;20]).unwrap_err().contains("magic"));
        let mut json=br#"{"asset":{"version":"2.0"}}"#.to_vec();while json.len()%4!=0{json.push(b' ');}
        let mut bytes=b"glTF".to_vec();bytes.extend(2u32.to_le_bytes());bytes.extend(((20+json.len()) as u32).to_le_bytes());bytes.extend((json.len() as u32).to_le_bytes());bytes.extend(b"JSON");bytes.extend(json);
        assert!(validate_preview_glb(&bytes).is_ok());
        bytes[8]=0;assert!(validate_preview_glb(&bytes).unwrap_err().contains("length mismatch"));
    }
}
