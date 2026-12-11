//! Read-only source discovery and authorized mounted map enumeration.
use serde::Serialize;
use std::{fs,io::{BufRead,BufReader},path::{Path,PathBuf},sync::Mutex};
use super::{checked_root,display_path,load_settings,steam_discovery::verified_game};
static INDEX_LOCK:Mutex<()>=Mutex::new(());
#[derive(Debug,Serialize)]
struct ContainerFolder{path:String,pak:usize,utoc:usize,ucas:usize,bytes:u64}
#[derive(Debug,Serialize)]
pub struct AssetScan{engine:String,profile:Option<String>,folders:Vec<ContainerFolder>,warnings:Vec<String>}
fn reparse(m:&fs::Metadata)->bool{
    #[cfg(windows)] {use std::os::windows::fs::MetadataExt; if m.file_attributes()&0x400!=0{return true;}}
    m.file_type().is_symlink()
}
fn inspect(root:&Path,name:&str)->AssetScan{
    let mut out=AssetScan{engine:"Unknown".into(),profile:None,folders:vec![],warnings:vec![]};
    let mut dirs=vec![(root.to_path_buf(),0usize)];let mut visited=0usize;let mut entries=0usize;
    'scan: while let Some((dir,depth))=dirs.pop(){
        visited+=1;if visited>10_000{out.warnings.push("Directory scan limit reached.".into());break;}
        let children=match fs::read_dir(&dir){Ok(c)=>c,Err(e)=>{if out.warnings.len()<100{out.warnings.push(format!("{}: {e}",display_path(&dir)));}continue;}};
        let is_paks=dir.file_name().is_some_and(|s|s.to_string_lossy().eq_ignore_ascii_case("Paks"))&&dir.parent().and_then(Path::file_name).is_some_and(|s|s.to_string_lossy().eq_ignore_ascii_case("Content"));
        let mut folder=ContainerFolder{path:display_path(&dir),pak:0,utoc:0,ucas:0,bytes:0};
        for item in children{
            entries+=1;if entries>200_000{out.warnings.push("File scan limit reached; results incomplete.".into());break 'scan;}
            let Ok(item)=item else{continue;};let path=item.path();let Ok(m)=fs::symlink_metadata(&path)else{continue;};
            if reparse(&m){continue;}
            if m.is_dir()&&depth<6&&!is_paks{dirs.push((path,depth+1));continue;}
            if !m.is_file()||!is_paks{continue;}
            match path.extension().and_then(|v|v.to_str()).unwrap_or("").to_ascii_lowercase().as_str(){
                "pak"=>folder.pak+=1,"utoc"=>folder.utoc+=1,"ucas"=>folder.ucas+=1,_=>continue
            }
            folder.bytes=folder.bytes.saturating_add(m.len());
        }
        if folder.pak+folder.utoc+folder.ucas>0{out.folders.push(folder);}
    }
    out.folders.sort_by(|a,b|a.path.cmp(&b.path));
    if !out.folders.is_empty(){
        out.engine="Unreal Engine (cooked container layout detected)".into();
        // Profile is a known adapter choice, not inferred engine minor version.
        let dune_layout=root.join("DuneSandbox/Content/Paks");
        if name.eq_ignore_ascii_case("Dune: Awakening")&&dune_layout.canonicalize().ok().is_some_and(|dune|out.folders.iter().any(|p|Path::new(&p.path).canonicalize().ok().as_ref()==Some(&dune))){
            out.profile=Some("GAME_DuneAwakening".into());
        }
    }
    out
}
#[tauri::command]
pub async fn scan_game_assets(library:String,appid:String,installation:String)->Result<AssetScan,String>{
    tauri::async_runtime::spawn_blocking(move||{let (root,name)=verified_game(&library,&appid,&installation)?;Ok(inspect(&root,&name))}).await.map_err(|e|e.to_string())?
}
fn project(app:tauri::AppHandle,repository:&str)->Result<(PathBuf,PathBuf),String>{
    let root=checked_root(&load_settings(app)?.repository)?;
    if checked_root(repository)?!=root{return Err("Workspace changed; refresh and retry.".into());}
    let project=root.join("tools/unreal/UnrealInterchange.csproj");
    if !project.is_file(){return Err("Unreal adapter source missing in this workspace. Select an updated AI3D checkout in Settings.".into());}
    Ok((root,project))
}
#[tauri::command]
pub async fn prepare_unreal_adapter(app:tauri::AppHandle,repository:String)->Result<String,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let _lock=INDEX_LOCK.try_lock().map_err(|_|"An Unreal adapter operation is already running.")?;
        let (root,p)=project(app,&repository)?;
        super::hardware::run_capture("dotnet",&["build",&display_path(&p),"--nologo"],600,&[],Some(&root)).map(|_|"Unreal adapter built successfully.".into())
            .map_err(|e|format!("Adapter build failed. .NET 10 SDK and package restore access are required: {e}"))
    }).await.map_err(|e|e.to_string())?
}
#[derive(Serialize)]
pub struct MapScan{maps:Vec<String>,diagnostics:String,mounted_containers:Option<usize>}
fn read_maps(path:&Path)->Result<Vec<String>,String>{
    let m=fs::metadata(path).map_err(|e|e.to_string())?;
    if m.len()>16*1024*1024{return Err("Map index exceeds 16 MiB; no partial results returned.".into());}
    let mut maps=vec![];
    for line in BufReader::new(fs::File::open(path).map_err(|e|e.to_string())?).lines(){
        let line=line.map_err(|e|e.to_string())?;
        if line.is_empty(){continue;}
        if line.len()>4096||!line.to_ascii_lowercase().ends_with(".umap"){return Err("Unexpected map index record.".into());}
        maps.push(line);
        if maps.len()>100_000{return Err("Map index exceeds 100,000 entries.".into());}
    }
    maps.sort();maps.dedup();
    if maps.is_empty(){return Err("No readable map packages found.".into());}
    Ok(maps)
}
#[tauri::command]
pub async fn scan_game_maps(app:tauri::AppHandle,repository:String,library:String,appid:String,installation:String,container:String,confirmed:bool)->Result<MapScan,String>{
    if !confirmed{return Err("Confirm that you have authorization to inspect these assets.".into());}
    tauri::async_runtime::spawn_blocking(move||{
        let _lock=INDEX_LOCK.try_lock().map_err(|_|"An Unreal adapter operation is already running.")?;
        let (game,name)=verified_game(&library,&appid,&installation)?;
        let source=inspect(&game,&name);
        let profile=source.profile.ok_or("No verified compatible map indexing profile for this game.")?;
        let requested=Path::new(&container).canonicalize().map_err(|e|e.to_string())?;
        if !source.folders.iter().any(|f|Path::new(&f.path).canonicalize().ok().as_ref()==Some(&requested)){return Err("Select a detected container folder.".into());}
        let (root,p)=project(app,&repository)?;
        let dll=p.parent().ok_or("Missing adapter directory")?.join("bin/Debug/net10.0/UnrealInterchange.dll");
        if !dll.is_file(){return Err("Unreal adapter is not built. Click Prepare Unreal Adapter, then retry Discover Maps.".into());}
        let tmp=tempfile::tempdir().map_err(|e|e.to_string())?;
        let index=tmp.path().join("maps.txt");
        let (stdout,stderr)=super::hardware::run_capture("dotnet",&[&display_path(&dll),"index-mounted-maps",&display_path(&requested),&profile,&display_path(&index),"--authorized"],300,&[],Some(&root))
            .map_err(|e|format!("Map indexing failed. If the adapter is not built, use Prepare Unreal Adapter. No encrypted or inaccessible packages are bypassed. {e}"))?;
        let maps=read_maps(&index)?;
        let mounted_containers=stdout.lines().find_map(|s|s.trim().strip_prefix("Mounted containers: ").and_then(|v|v.parse().ok()));
        let diagnostics=format!("{stdout}\n{stderr}").chars().take(8000).collect();
        Ok(MapScan{maps,diagnostics,mounted_containers})
    }).await.map_err(|e|e.to_string())?
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test] fn world_source_detects_containers_and_only_known_profile(){
        let temp=tempfile::tempdir().unwrap();let root=temp.path();
        let p=root.join("DuneSandbox/Content/Paks");fs::create_dir_all(&p).unwrap();
        for name in ["a.pak","a.utoc","a.ucas","readme.txt"]{fs::write(p.join(name),b"test").unwrap();}
        let r=inspect(root,"Dune: Awakening");assert_eq!(r.profile.as_deref(),Some("GAME_DuneAwakening"));assert_eq!(r.folders.len(),1);
        assert_eq!(r.folders[0].pak,1);assert_eq!(r.folders[0].utoc,1);assert_eq!(r.folders[0].ucas,1);assert_eq!(r.folders[0].bytes,12);
        assert!(inspect(root,"Other Game").profile.is_none());
    }
    #[test] fn world_source_map_index_validates_actual_records(){
        let temp=tempfile::tempdir().unwrap();let p=temp.path().join("maps.txt");
        fs::write(&p,"Maps/Z.umap\nMaps/A.umap\nMaps/A.umap\n").unwrap();
        assert_eq!(read_maps(&p).unwrap(),vec!["Maps/A.umap","Maps/Z.umap"]);
        fs::write(&p,"Maps/Z.uasset\n").unwrap();assert!(read_maps(&p).is_err());
    }
}
