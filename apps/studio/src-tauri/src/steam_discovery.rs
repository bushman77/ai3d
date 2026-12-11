//! Read-only Steam discovery. No game execution, network or package extraction.
use serde::Serialize;
use std::{collections::BTreeSet,fs,io::Read,path::{Path,PathBuf}};
const LIMIT:u64=4*1024*1024;
#[derive(Debug)]
enum Value{Text(String),Object(Vec<(String,Value)>)}
impl Value{
    fn get(&self,key:&str)->Option<&Value>{
        if let Self::Object(items)=self{items.iter().find(|(k,_)|k.eq_ignore_ascii_case(key)).map(|(_,v)|v)}else{None}
    }
    fn text(&self)->Option<&str>{if let Self::Text(s)=self{Some(s)}else{None}}
}
struct Parser<'a>{input:&'a [u8],at:usize,count:usize}
impl Parser<'_>{
    fn skip(&mut self){
        loop{
            while self.input.get(self.at).is_some_and(|b|b.is_ascii_whitespace()){self.at+=1;}
            if self.input.get(self.at..self.at+2)==Some(b"//"){
                while self.input.get(self.at).is_some_and(|b|*b!=b'\n'){self.at+=1;}
            }else{break;}
        }
    }
    fn token(&mut self)->Result<Option<(String,bool)>,String>{
        self.skip();let Some(&first)=self.input.get(self.at)else{return Ok(None);};
        self.count+=1;if self.count>200_000{return Err("Too many VDF tokens.".into());}
        self.at+=1;
        if first==b'{'||first==b'}'{return Ok(Some(((first as char).to_string(),false)));}
        let mut bytes=vec![];
        if first==b'"'{
            loop{
                let b=*self.input.get(self.at).ok_or("Unterminated VDF string")?;self.at+=1;
                if b==b'"'{break;}
                if b==b'\\'{
                    let next=*self.input.get(self.at).ok_or("Incomplete VDF escape")?;
                    if next==b'\\'||next==b'"'{bytes.push(next);self.at+=1;}else{bytes.push(b);}
                }else{bytes.push(b);}
            }
        }else{
            bytes.push(first);
            while let Some(&b)=self.input.get(self.at){
                if b.is_ascii_whitespace()||b==b'{'||b==b'}'{break;}bytes.push(b);self.at+=1;
            }
        }
        String::from_utf8(bytes).map(|s|Some((s,first==b'"'))).map_err(|_|"Invalid UTF-8 in Steam metadata.".into())
    }
    fn object(&mut self,depth:usize)->Result<Value,String>{
        if depth>32{return Err("VDF nesting limit.".into());}
        let mut items=vec![];
        loop{
            let key=match self.token()?{
                None if depth==0=>break,
                None=>return Err("Unclosed VDF object.".into()),
                Some((k,false)) if k=="}"&&depth>0=>break,
                Some((k,false)) if k=="{"||k=="}"=>return Err("Unexpected VDF brace.".into()),
                Some((k,_))=>k,
            };
            let value=match self.token()?.ok_or("Missing VDF value")?{
                (s,false) if s=="{"=>self.object(depth+1)?,
                (s,false) if s=="}"=>return Err("Unexpected VDF closing brace.".into()),
                (s,_)=>Value::Text(s),
            };
            items.push((key,value));
        }
        Ok(Value::Object(items))
    }
}
fn parse(s:&str)->Result<Value,String>{Parser{input:s.trim_start_matches('\u{feff}').as_bytes(),at:0,count:0}.object(0)}
fn read_vdf(path:&Path)->Result<Value,String>{
    let mut bytes=vec![];
    fs::File::open(path).map_err(|e|e.to_string())?.take(LIMIT+1).read_to_end(&mut bytes).map_err(|e|e.to_string())?;
    if bytes.len() as u64>LIMIT{return Err("Steam metadata exceeds 4 MiB.".into());}
    parse(std::str::from_utf8(&bytes).map_err(|e|e.to_string())?)
}
fn library_paths(value:&Value)->Vec<PathBuf>{
    let Some(Value::Object(items))=value.get("libraryfolders")else{return vec![];};
    items.iter().filter(|(k,_)|!k.is_empty()&&k.bytes().all(|b|b.is_ascii_digit()))
        .filter_map(|(_,v)|v.text().or_else(||v.get("path").and_then(Value::text)))
        .map(PathBuf::from).filter(|p|p.is_absolute()).collect()
}
fn steam_roots()->Vec<PathBuf>{
    let mut roots=vec![];
    #[cfg(not(windows))]
    {
        if let Some(home)=std::env::var_os("HOME").map(PathBuf::from){
            for rel in [".steam/steam",".steam/root",".steam/debian-installation",".local/share/Steam",".var/app/com.valvesoftware.Steam/.local/share/Steam","snap/steam/common/.local/share/Steam","Library/Application Support/Steam"]{roots.push(home.join(rel));}
        }
        if let Some(data)=std::env::var_os("XDG_DATA_HOME"){roots.push(PathBuf::from(data).join("Steam"));}
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        for key in ["ProgramFiles(x86)","ProgramFiles","ProgramW6432"]{
            if let Some(p)=std::env::var_os(key){roots.push(PathBuf::from(p).join("Steam"));}
        }
        if let Some(system)=std::env::var_os("SystemRoot"){
            let reg=PathBuf::from(system).join("System32/reg.exe");
            for (key,name) in [(r"HKCU\Software\Valve\Steam","SteamPath"),(r"HKLM\SOFTWARE\WOW6432Node\Valve\Steam","InstallPath"),(r"HKLM\SOFTWARE\Valve\Steam","InstallPath")]{
                if let Ok(out)=std::process::Command::new(&reg).args(["query",key,"/v",name]).creation_flags(0x08000000).output(){
                    if out.status.success(){
                        for line in String::from_utf8_lossy(&out.stdout).lines(){
                            if let Some((_,p))=line.split_once("REG_SZ"){
                                let p=PathBuf::from(p.trim());if p.is_absolute(){roots.push(p);}
                            }
                        }
                    }
                }
            }
        }
    }
    roots
}
#[derive(Debug,Serialize)]
pub struct SteamGame{appid:String,name:String,install_dir:String,library:String,build_id:Option<String>}
#[derive(Debug,Serialize)]
pub struct SteamScan{games:Vec<SteamGame>,libraries:Vec<String>,warnings:Vec<String>}
fn warn(report:&mut SteamScan,s:String){if report.warnings.len()<100{report.warnings.push(s);}}
fn scan_roots(roots:Vec<PathBuf>)->SteamScan{
    let mut report=SteamScan{games:vec![],libraries:vec![],warnings:vec![]};
    let mut libraries=BTreeSet::new();
    for root in roots{
        let Ok(root)=root.canonicalize()else{continue;};
        if !root.join("steamapps").is_dir(){continue;}
        libraries.insert(root.clone());
        for path in [root.join("steamapps/libraryfolders.vdf"),root.join("config/libraryfolders.vdf")]{
            if !path.is_file(){continue;}
            match read_vdf(&path){
                Ok(v)=>for library in library_paths(&v).into_iter().take(256){
                    match library.canonicalize(){
                        Ok(p) if p.join("steamapps").is_dir()=>{libraries.insert(p);},
                        _=>warn(&mut report,format!("Unavailable Steam library: {}",super::display_path(&library)))
                    }
                },
                Err(e)=>warn(&mut report,format!("{}: {e}",super::display_path(&path)))
            }
        }
    }
    let mut seen=BTreeSet::new();
    'libraries: for library in libraries.into_iter().take(256){
        report.libraries.push(super::display_path(&library));
        let apps=library.join("steamapps");
        let entries=match fs::read_dir(&apps){Ok(v)=>v,Err(e)=>{warn(&mut report,format!("{}: {e}",super::display_path(&apps)));continue;}};
        for (n,entry) in entries.enumerate(){
            if n>=20_000{warn(&mut report,"Steam manifest enumeration capped at 20,000 entries per library.".into());break;}
            let Ok(entry)=entry else{continue;};
            let name=entry.file_name();let name=name.to_string_lossy();
            let Some(id)=name.strip_prefix("appmanifest_").and_then(|s|s.strip_suffix(".acf"))else{continue;};
            if id.is_empty()||id.len()>16||!id.bytes().all(|b|b.is_ascii_digit()){continue;}
            if !entry.file_type().map(|t|t.is_file()).unwrap_or(false){continue;}
            let data=match read_vdf(&entry.path()){Ok(v)=>v,Err(e)=>{warn(&mut report,format!("{name}: {e}"));continue;}};
            let Some(state)=data.get("AppState")else{continue;};
            let field=|key|state.get(key).and_then(Value::text);
            if field("appid")!=Some(id){warn(&mut report,format!("{name}: app ID mismatch"));continue;}
            let Some(title)=field("name").filter(|s|!s.trim().is_empty())else{continue;};
            let Some(folder)=field("installdir")else{continue;};
            // Steam's installation directory is a single name below common.
            if folder.is_empty()||folder=="."||folder==".."||folder.contains(['/', '\\', ':']){warn(&mut report,format!("{name}: invalid installation directory"));continue;}
            let common=apps.join("common");
            let Ok(common)=common.canonicalize()else{continue;};
            let Ok(installed)=common.join(folder).canonicalize()else{continue;};
            if !installed.is_dir()||installed.parent()!=Some(common.as_path()){warn(&mut report,format!("{name}: installation is not a direct child of common"));continue;}
            if !seen.insert((id.to_owned(),installed.clone())){continue;}
            if report.games.len()>=10_000{warn(&mut report,"Game inventory capped at 10,000 installations.".into());break 'libraries;}
            report.games.push(SteamGame{appid:id.to_owned(),name:title.to_owned(),install_dir:super::display_path(&installed),library:super::display_path(&library),build_id:field("buildid").map(str::to_owned)});
        }
    }
    report.games.sort_by(|a,b|a.name.to_lowercase().cmp(&b.name.to_lowercase()).then(a.appid.cmp(&b.appid)).then(a.install_dir.cmp(&b.install_dir)));
    report
}
pub(crate) fn verified_game(library:&str,appid:&str,installation:&str)->Result<(PathBuf,String),String>{
    let root=Path::new(library).canonicalize().map_err(|e|format!("Steam library: {e}"))?;
    let install=Path::new(installation).canonicalize().map_err(|e|format!("Game installation: {e}"))?;
    let report=scan_roots(vec![root.clone()]);
    let game=report.games.into_iter().find(|g|g.appid==appid&&Path::new(&g.install_dir).canonicalize().ok().as_ref()==Some(&install)&&Path::new(&g.library).canonicalize().ok().as_ref()==Some(&root))
        .ok_or("Selected game is no longer a verified Steam installation. Rescan Steam Games.")?;
    Ok((install,game.name))
}
#[tauri::command]
pub async fn scan_steam_games()->Result<SteamScan,String>{
    tauri::async_runtime::spawn_blocking(||scan_roots(steam_roots())).await.map_err(|e|e.to_string())
}
#[tauri::command]
pub async fn browse_steam_library(app:tauri::AppHandle)->Result<Option<SteamScan>,String>{
    use tauri_plugin_dialog::DialogExt;
    tauri::async_runtime::spawn_blocking(move||{
        let Some(file)=app.dialog().file().set_title("Choose a Steam library (containing steamapps)").blocking_pick_folder()else{return Ok(None);};
        let path=file.into_path().map_err(|e|e.to_string())?;
        let root=if path.file_name().is_some_and(|s|s=="steamapps"){path.parent().ok_or("Invalid Steam library")?.to_path_buf()}else{path};
        if !root.join("steamapps").is_dir(){return Err("Choose a Steam library directory containing steamapps.".into());}
        let mut roots=steam_roots();roots.push(root);
        Ok(Some(scan_roots(roots)))
    }).await.map_err(|e|e.to_string())?
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test] fn steam_discovery_reads_multiple_libraries_and_ignores_stale_manifests(){
        let temp=tempfile::tempdir().unwrap();let root=temp.path().join("Steam");let extra=temp.path().join("Other drive");
        for p in [&root,&extra]{fs::create_dir_all(p.join("steamapps/common")).unwrap();}
        let escaped=super::super::display_path(&extra).replace('\\',"\\\\");
        fs::write(root.join("steamapps/libraryfolders.vdf"),format!(r#""libraryfolders" {{ "0" {{ "path" "{}" }} "1" {{ "path" "{}" }} "2" "{}" }}"#,escaped,escaped,escaped)).unwrap();
        fs::create_dir_all(extra.join("steamapps/common/DuneAwakening")).unwrap();
        fs::write(extra.join("steamapps/appmanifest_123.acf"),r#""AppState" { "appid" "123" "name" "Dune: Awakening" "installdir" "DuneAwakening" "buildid" "42" }"#).unwrap();
        fs::write(root.join("steamapps/appmanifest_456.acf"),r#""AppState" { "appid" "456" "name" "Stale" "installdir" "Missing" }"#).unwrap();
        fs::write(root.join("steamapps/appmanifest_789.acf"),r#""AppState" { "appid" "789" "name" "Invalid" "installdir" "../outside" }"#).unwrap();
        let report=scan_roots(vec![root.clone(),root]);
        assert_eq!(report.libraries.len(),2);assert_eq!(report.games.len(),1);
        assert_eq!(report.games[0].name,"Dune: Awakening");assert_eq!(report.games[0].build_id.as_deref(),Some("42"));
        assert!(!report.warnings.is_empty());
    }
    #[test] fn steam_discovery_vdf_handles_comments_escapes_and_bad_metadata(){
        let value=parse(r#""libraryfolders" { // comment
            "0" { "path" "D:\\Steam Library" } "1" "/mnt/games" }"#).unwrap();
        let items=value.get("libraryfolders").unwrap();
        assert_eq!(items.get("0").unwrap().get("path").unwrap().text(),Some(r"D:\Steam Library"));
        assert!(parse(r#""root" { "path" "unfinished"#).is_err());
        assert!(parse(r#""root" { "path" "value""#).is_err());
    }
}
