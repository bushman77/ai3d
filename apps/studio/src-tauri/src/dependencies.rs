//! Dependency inventory and explicitly approved allowlisted runtime and package installation.
use super::{checked_root, load_settings, locate};
use crate::hardware::run;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::{collections::BTreeMap, env, fs, io::Read, path::{Path, PathBuf}};
use tauri::Manager;

#[derive(Debug, Serialize, Deserialize)]
struct Package {
    name: String,
    version: Option<String>,
    #[serde(default)]
    installable: bool,
}
#[derive(Debug, Serialize, Deserialize)]
struct Dependency {
    id: String,
    name: String,
    category: String,
    purpose: String,
    path: Option<String>,
    version: Option<String>,
    status: String,
    evidence: String,
    packages: Vec<Package>,
    official_source: Option<String>,
    #[serde(default)]
    configured_path: Option<String>,
    #[serde(default)]
    configurable: bool,
}
#[derive(Debug, Serialize, Deserialize)]
pub struct DependencyProfile {
    schema: String,
    repository: String,
    captured_at_unix_ms: u64,
    entries: Vec<Dependency>,
    warnings: Vec<String>,
    #[serde(default)]
    install_locations: InstallLocations,
}
fn item(id:&str,name:&str,category:&str,purpose:&str,source:Option<&str>)->Dependency{
    Dependency{id:id.into(),name:name.into(),category:category.into(),purpose:purpose.into(),
        path:None,version:None,status:"Not detected".into(),evidence:"No matching installation found in known locations or PATH.".into(),
        packages:vec![],official_source:source.map(str::to_owned),configured_path:None,configurable:CONFIGURABLE.contains(&id)}
}
pub(crate) type Overrides=BTreeMap<String,String>;
const CONFIGURABLE:&[&str]=&["git","git-lfs","node","npm","rustc","cargo","cmake","ninja","python","gcc","g++","make","systemd-run","webkit","msvc","nvml","cuda","vulkan","hip","sycl","blender","llama","ollama","sd","hunyuan","paint","hub","dotnet","wine"];
fn valid_executable(id:&str,path:&Path)->bool{
    if !path.is_absolute()||!path.is_file(){return false;}
    #[cfg(windows)] {
        let ext=path.extension().and_then(|s|s.to_str()).unwrap_or("");
        let name=path.file_name().and_then(|s|s.to_str()).unwrap_or("");
        if id=="npm" {return name.eq_ignore_ascii_case("npm.cmd")||name.eq_ignore_ascii_case("npm-cli.js")||name.eq_ignore_ascii_case("npm.exe");}
        return ext.eq_ignore_ascii_case("exe");
    }
    #[cfg(not(windows))] {let _=id;true}
}
#[cfg(windows)]
fn registry_environment()->BTreeMap<String,String>{
    let mut values=BTreeMap::new();
    let Some(system)=env::var_os("SystemRoot") else{return values;};
    let reg=PathBuf::from(system).join("System32/reg.exe");
    let Some(reg)=reg.to_str() else{return values;};
    for (key,scope) in [(r"HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Environment","machine"),(r"HKCU\Environment","user")]{
        if let Ok(output)=run(reg,&["query",key],4){
            for line in output.lines(){
                let line=line.trim();
                let marker=line.find("    REG_EXPAND_SZ    ").map(|i|(i,"    REG_EXPAND_SZ    ".len()))
                    .or_else(||line.find("    REG_SZ    ").map(|i|(i,"    REG_SZ    ".len())));
                if let Some((i,n))=marker{
                    let name=line[..i].trim().to_ascii_uppercase();
                    let value=line[i+n..].trim().to_owned();
                    if name=="PATH"{values.insert(format!("{scope}_PATH"),value);}
                    else{values.insert(name,value);}
                }
            }
        }
    }
    values
}
#[cfg(windows)]
fn expand_env(value:&str,values:&BTreeMap<String,String>)->String{
    let mut output=value.to_owned();
    for _ in 0..4{
        let mut next=String::new();
        let mut rest=output.as_str();
        while let Some(start)=rest.find('%'){
            next.push_str(&rest[..start]);
            let tail=&rest[start+1..];
            let Some(end)=tail.find('%')else{next.push_str(&rest[start..]);rest="";break;};
            let key=&tail[..end];
            if let Some(value)=values.get(&key.to_ascii_uppercase()).cloned().or_else(||env::var(key).ok()){
                next.push_str(&value);
            }else{next.push('%');next.push_str(key);next.push('%');}
            rest=&tail[end+1..];
        }
        next.push_str(rest);
        if next==output{break;}
        output=next;
    }
    output
}
fn rust_candidates(name:&str)->Vec<PathBuf>{
    let base=env::var_os("CARGO_HOME").map(PathBuf::from).unwrap_or_else(||home().join(".cargo")).join("bin");
    let mut paths=local_exe(&base,name);
    #[cfg(windows)]{
        // A GUI launched before a PATH edit inherits stale environment variables.
        // Consult the saved Windows environment on each Rust/Cargo scan.
        let values=registry_environment();
        if let Some(base)=values.get("CARGO_HOME"){
            let base=PathBuf::from(expand_env(base,&values));
            if base.is_absolute(){paths.extend(local_exe(&base.join("bin"),name));}
        }
        for key in ["user_PATH","machine_PATH"]{
            if let Some(value)=values.get(key){
                let expanded=expand_env(value,&values);
                for dir in env::split_paths(&expanded).take(512){
                    if dir.is_absolute(){paths.push(dir.join(format!("{name}.exe")));}
                }
            }
        }
    }
    paths.retain(|p|p.is_absolute());
    paths
}
fn override_target(id:&str,value:&str)->Option<String>{
    let value=value.trim().trim_matches('"');
    if value.len()>4096{return None;}
    let path=PathBuf::from(value);
    if valid_executable(id,&path){return Some(value.to_owned());}
    if ["rustc","cargo"].contains(&id)&&path.is_absolute()&&path.is_dir(){
        for base in [path.clone(),path.join("bin")]{
            for candidate in local_exe(&base,id){
                if valid_executable(id,&candidate){return Some(candidate.to_string_lossy().into_owned());}
            }
        }
    }
    None
}
#[cfg(windows)]
fn npm_node_cli(path:&Path)->Option<(PathBuf,PathBuf)>{
    let name=path.file_name()?.to_str()?;
    let base=if name.eq_ignore_ascii_case("npm-cli.js"){
        // Standard layout: node_modules/npm/bin/npm-cli.js.
        path.parent()?.parent()?.parent()?.parent()?
    }else if name.eq_ignore_ascii_case("npm.cmd"){
        path.parent()?
    }else{return None;};
    let node=base.join("node.exe");
    let cli=base.join("node_modules/npm/bin/npm-cli.js");
    (node.is_file()&&cli.is_file()).then_some((node,cli))
}
fn run_probe(id:&str,path:&str,args:&[&str])->Result<String,String>{
    #[cfg(windows)] if id=="npm"&&!path.to_ascii_lowercase().ends_with(".exe"){
        // Do not execute shell scripts or interpolate into cmd.exe. Invoke the
        // installed npm CLI with its adjacent Node interpreter and fixed args.
        let (node,cli)=npm_node_cli(Path::new(path)).ok_or("Choose npm.cmd or npm-cli.js in a complete Node.js installation containing node.exe and node_modules/npm/bin/npm-cli.js.")?;
        let cli=cli.to_str().ok_or("Invalid npm CLI path")?;
        let mut actual=vec![cli];actual.extend_from_slice(args);
        return run(node.to_str().ok_or("Invalid Node.js path")?,&actual,6);
    }
    if ["rustc","cargo"].contains(&id){
        // Rustup proxies need the installation's state directories, not
        // merely the executable location. Refresh persisted Windows values
        // for these child processes only; do not modify the user's environment.
        #[allow(unused_mut)] // Windows adds persisted state directories.
        let mut variables=vec![("RUSTUP_AUTO_INSTALL".to_owned(),"0".to_owned())];
        #[cfg(windows)]{
            let values=registry_environment();
            for key in ["CARGO_HOME","RUSTUP_HOME"]{
                if let Some(value)=values.get(key){
                    let expanded=expand_env(value,&values);
                    if Path::new(&expanded).is_absolute(){
                        variables.push((key.to_owned(),expanded));
                    }
                }
            }
        }
        let home=home();
        let directory=home.is_dir().then_some(home.as_path());
        return crate::hardware::run_capture(path,args,15,&variables,directory)
            .map(|(stdout,stderr)|if stdout.trim().is_empty(){stderr}else{stdout});
    }
    crate::hardware::run_capture(path,args,6,&[],None)
        .map(|(stdout,stderr)|if stdout.trim().is_empty(){stderr}else{stdout})
}
fn system_candidates(id:&str,overrides:&Overrides)->Vec<PathBuf>{
    #[allow(unused_mut)]
    let mut paths=match id{"rustc"|"cargo"=>rust_candidates(id),_=>vec![]};
    #[cfg(windows)]{
        if id=="node"||id=="npm"{
            if id=="npm"{
                if let Some(node)=overrides.get("node"){
                    if let Some(dir)=Path::new(node).parent(){paths.push(dir.join("npm.cmd"));paths.push(dir.join("node_modules/npm/bin/npm-cli.js"));}
                }
            }
            for var in ["ProgramW6432","ProgramFiles","ProgramFiles(x86)","LOCALAPPDATA"]{
                if let Some(p)=env::var_os(var){
                    for base in [PathBuf::from(&p).join("nodejs"),PathBuf::from(&p).join("Programs/nodejs")]{
                        paths.push(base.join(if id=="node"{"node.exe"}else{"npm.cmd"}));
                    }
                }
            }
        }
    }
    let _=overrides;
    paths
}
fn resolve_executable(d:&mut Dependency,names:&[&str],paths:&[PathBuf],overrides:&Overrides){
    if let Some(p)=overrides.get(&d.id){
        d.configured_path=Some(p.clone());
        if valid_executable(&d.id,Path::new(p)){d.path=Some(p.clone());}
        else{d.status="Configured path missing".into();d.evidence="Configured executable unavailable; no silent fallback.".into();}
    }else{d.path=locate(names,paths);}
}
fn version_line(id:&str,output:&str)->Option<String>{
    let mut lines=output.lines().map(str::trim);
    let line=if id=="vulkan"{
        lines.find(|l|l.starts_with("Vulkan Instance Version:"))
    }else if id=="cuda"{
        lines.find(|l|l.contains("release ")&&l.chars().any(|c|c.is_ascii_digit()))
    }else{
        lines.find(|l|l.chars().any(|c|c.is_ascii_digit())&&!l.starts_with("WARNING")&&!l.starts_with("Warning"))
    };
    line.map(|s|s.chars().take(250).collect())
}
fn probe(mut d:Dependency,names:&[&str],paths:&[PathBuf],args:&[&str],overrides:&Overrides)->Dependency{
    resolve_executable(&mut d,names,paths,overrides);
    if let Some(path)=&d.path {
        match run_probe(&d.id,path,args){
            Ok(v)=>{
                d.version=version_line(&d.id,&v);
                d.status=if d.version.is_some(){"Version detected"}else{"Present"}.into();
                d.evidence="Command responded; functional and backend compatibility not tested.".into();
            }
            Err(e)=>{d.status="Present, unverified".into();d.evidence=e;}
        }
    }
    d
}
fn local_exe(base:&Path,name:&str)->Vec<PathBuf>{
    let mut paths=vec![base.join(name),base.join(format!("{name}.exe"))];
    paths.extend([base.join("Release").join(format!("{name}.exe")),base.join("Release").join(name)]);
    paths
}
#[cfg(windows)]
fn saved_path_candidates(name:&str)->Vec<PathBuf>{
    let values=registry_environment();
    let mut paths=vec![];
    for key in ["user_PATH","machine_PATH"]{
        if let Some(value)=values.get(key){
            let expanded=expand_env(value,&values);
            for dir in env::split_paths(&expanded).take(512){
                if dir.is_absolute(){paths.push(dir.join(format!("{name}.exe")));}
            }
        }
    }
    paths
}
pub(crate) fn llama_candidates(root:&Path)->Vec<PathBuf>{
    let mut paths=local_exe(&root.join("llama.cpp/build/bin"),"llama-server");
    for base in [root.join("runtimes/llama.cpp"),home().join("llama.cpp/build/bin"),home().join("llama.cpp"),home().join("llama.cpp/bin")]{paths.extend(local_exe(&base,"llama-server"));}
    #[cfg(windows)]{
        for var in ["LOCALAPPDATA","ProgramW6432","ProgramFiles","ProgramFiles(x86)"]{
            if let Some(base)=env::var_os(var){
                let base=PathBuf::from(base);
                for dir in ["llama.cpp","llama.cpp/bin","Programs/llama.cpp","Programs/llama.cpp/bin"]{
                    paths.extend(local_exe(&base.join(dir),"llama-server"));
                }
            }
        }
        paths.extend(saved_path_candidates("llama-server"));
    }
    paths
}
pub(crate) fn ollama_candidates()->Vec<PathBuf>{
    let mut paths=vec![];
    if let Some(p)=env::var_os("LOCALAPPDATA"){paths.push(PathBuf::from(p).join("Programs/Ollama/ollama.exe"));}
    if let Some(p)=env::var_os("ProgramFiles"){paths.push(PathBuf::from(p).join("Ollama/ollama.exe"));}
    #[cfg(windows)] paths.extend(saved_path_candidates("ollama"));
    paths
}
pub(crate) fn lmstudio_candidates()->Vec<PathBuf>{
    let mut paths=local_exe(&home().join(".lmstudio/bin"),"lms");
    #[cfg(windows)]{
        for var in ["LOCALAPPDATA","ProgramW6432","ProgramFiles","ProgramFiles(x86)"]{
            if let Some(base)=env::var_os(var){
                let base=PathBuf::from(base);
                for dir in ["LM Studio","LM Studio/resources/app/.webpack/lms","Programs/LM Studio","Programs/LM Studio/resources/app/.webpack/lms"]{
                    paths.extend(local_exe(&base.join(dir),"lms"));
                }
            }
        }
        paths.extend(saved_path_candidates("lms"));
    }
    paths
}
fn version_dirs(base:&Path, prefix:&str, binary:&str)->Vec<PathBuf>{
    let mut rows=vec![];
    if let Ok(entries)=fs::read_dir(base){
        for entry in entries.take(256).flatten(){
            let name=entry.file_name().to_string_lossy().into_owned();
            if !name.to_ascii_lowercase().starts_with(prefix){continue;}
            let parts:Vec<u32>=name.split(|c:char|!c.is_ascii_digit()).filter_map(|p|p.parse().ok()).collect();
            let path=entry.path().join(binary);
            if path.is_file(){rows.push((parts,path));}
        }
    }
    rows.sort_by(|a,b|b.0.cmp(&a.0).then_with(||a.1.cmp(&b.1)));
    rows.into_iter().map(|(_,p)|p).collect()
}
fn blender_candidates(root:&Path)->Vec<PathBuf>{
    let mut paths=vec![];
    #[cfg(windows)] {
        for var in ["ProgramW6432","ProgramFiles","ProgramFiles(x86)","LOCALAPPDATA"]{
            if let Some(p)=env::var_os(var){
                let p=PathBuf::from(p);
                paths.extend(version_dirs(&p.join("Blender Foundation"),"blender","blender.exe"));
                paths.extend(version_dirs(&p.join("Programs/Blender Foundation"),"blender","blender.exe"));
                paths.extend([p.join("Blender Foundation/Blender/blender.exe"),p.join("Programs/Blender/blender.exe"),p.join("Steam/steamapps/common/Blender/blender.exe")]);
            }
        }
        paths.push(root.join("runtimes/blender/blender.exe"));
    }
    #[cfg(not(windows))] {
        paths.extend(version_dirs(&home().join("opt"),"blender","blender"));
        paths.extend(version_dirs(Path::new("/opt"),"blender","blender"));
        paths.extend([root.join("runtimes/blender/blender"),PathBuf::from("/snap/bin/blender")]);
    }
    paths
}
fn python_paths(env:&Path)->Vec<PathBuf>{vec![env.join("bin/python"),env.join("Scripts/python.exe")]}
fn home()->PathBuf{env::var_os("HOME").or_else(||env::var_os("USERPROFILE")).map(PathBuf::from).unwrap_or_default()}
fn configured(root:&Path,config:&Value,key:&str,fallback:&str)->PathBuf{
    let value=config["paths"][key].as_str().unwrap_or(fallback);
    if let Some(s)=value.strip_prefix("~/").or_else(||value.strip_prefix("~\\")){return home().join(s);}
    let p=PathBuf::from(value);
    if p.is_absolute(){p}else{root.join(p)}
}
const PACKAGE_SCRIPT:&str=r#"
import sys, json, importlib.metadata as m
out = []
for name in sys.argv[1:]:
    try:
        version = m.version(name)
    except m.PackageNotFoundError:
        version = None
    out.append({"name": name, "version": version})
print(json.dumps({"python": sys.version.split()[0], "packages": out}))
"#;
fn repairable(id:&str,package:&str)->bool{
    match id{
        "paint"=>["pymeshlab","xatlas","omegaconf"].contains(&package),
        "hunyuan"=>["diffusers","transformers","accelerate","safetensors","einops","omegaconf","Pillow","rembg","numpy","trimesh"].contains(&package),
        "hub"=>package=="huggingface_hub",
        _=>false,
    }
}
fn inspect_python(mut d:Dependency,paths:&[PathBuf],names:&[&str],packages:&[&str],overrides:&Overrides)->Dependency{
    resolve_executable(&mut d,names,paths,overrides);
    if let Some(path)=&d.path{
        let mut args=vec!["-I","-c",PACKAGE_SCRIPT];
        args.extend_from_slice(packages);
        match run(path,&args,12).and_then(|s|serde_json::from_str::<Value>(&s).map_err(|e|e.to_string())){
            Ok(v)=>{
                d.version=v["python"].as_str().map(str::to_owned);
                match serde_json::from_value::<Vec<Package>>(v["packages"].clone()){
                    Ok(mut p)=>{
                        for package in &mut p {package.installable=package.version.is_none()&&repairable(&d.id,&package.name);}
                        d.packages=p;
                        let missing=d.packages.iter().filter(|p|p.version.is_none()).count();
                        d.status=if missing==0{"Packages detected"}else{"Incomplete inventory"}.into();
                        d.evidence=format!("{missing} of {} listed distribution(s) not found. Metadata only; imports and GPU execution not tested.",packages.len());
                    }
                    Err(e)=>{d.status="Present, unverified".into();d.evidence=e.to_string();}
                }
            }
            Err(e)=>{d.status="Present, unverified".into();d.evidence=e;}
        }
    }
    d
}
fn source_file(mut d:Dependency,path:PathBuf)->Dependency{
    if path.is_file(){
        d.path=Some(path.to_string_lossy().into_owned());
        d.status="Source present".into();
        d.evidence="Source file found; not compiled or executed.".into();
    }
    d
}
// Share the same image-runtime discovery between Dependencies and Model Hub.
fn sd_dependency(root:&Path,config:&Value,overrides:&Overrides)->Dependency{
    let mut candidates=vec![configured(root,config,"sd_cli","stable-diffusion.cpp/build/bin/sd-cli")];
    candidates.extend(local_exe(&root.join("stable-diffusion.cpp/build/bin"),"sd-cli"));
    candidates.extend(local_exe(&root.join("runtimes/stable-diffusion.cpp"),"sd-cli"));
    candidates.extend(local_exe(&home().join("stable-diffusion.cpp/build/bin"),"sd-cli"));
    probe(item("sd","stable-diffusion.cpp","AI engines","Image generation and editing",Some("https://github.com/leejet/stable-diffusion.cpp/releases")),&["sd-cli"],&candidates,&["--version"],overrides)
}
#[derive(Serialize)]
pub(crate) struct ImageRuntime{
    id:String,name:String,path:Option<String>,version:Option<String>,status:String,evidence:String,
}
pub(crate) fn character_runtime_paths(app:&tauri::AppHandle,root:&Path)->Result<Overrides,String>{
    let mut result=read_overrides(app,root)?;
    let config=fs::read(root.join("config/default.json")).ok().and_then(|b|serde_json::from_slice::<Value>(&b).ok()).unwrap_or(Value::Null);
    if !result.contains_key("sd"){
        if let Some(path)=sd_dependency(root,&config,&result).path{result.insert("sd".into(),path);}
    }
    if !result.contains_key("blender"){
        let mut candidates=blender_candidates(root);
        if config["paths"]["blender"].as_str().unwrap_or("blender")!="blender"{candidates.insert(0,configured(root,&config,"blender","blender"));}
        if let Some(path)=locate(&["blender"],&candidates){result.insert("blender".into(),path);}
    }
    Ok(result)
}
pub(crate) fn image_runtime(root:&Path,overrides:&Overrides)->ImageRuntime{
    let config=fs::read(root.join("config/default.json")).ok().and_then(|b|serde_json::from_slice::<Value>(&b).ok()).unwrap_or(Value::Null);
    let d=sd_dependency(root,&config,overrides);
    ImageRuntime{id:d.id,name:d.name,path:d.path,version:d.version,status:d.status,evidence:d.evidence}
}
fn collect(root:&Path,overrides:&Overrides)->DependencyProfile{
    let mut warnings=vec![];
    let config=match fs::read(root.join("config/default.json")).ok().and_then(|b|serde_json::from_slice::<Value>(&b).ok()){
        Some(v)=>v,None=>{warnings.push("Default pipeline config unavailable; using conventional paths.".into());Value::Null}
    };
    let mut entries=vec![];
    let systems=[
        ("git","Git","Source management",vec!["git"],vec!["--version"],"https://git-scm.com/downloads"),
        ("git-lfs","Git LFS","Large-file source management (optional)",vec!["git-lfs"],vec!["version"],"https://git-lfs.com/"),
        ("node","Node.js","Studio development only",vec!["node"],vec!["--version"],"https://nodejs.org/en/download"),
        ("npm","npm","Studio development only",if cfg!(windows){vec!["npm.cmd","npm.exe"]}else{vec!["npm"]},vec!["--version"],"https://nodejs.org/en/download"),
        ("rustc","Rust","Studio source builds only",vec!["rustc"],vec!["--version"],"https://rustup.rs/"),
        ("cargo","Cargo","Studio source builds only",vec!["cargo"],vec!["--version"],"https://rustup.rs/"),
        ("cmake","CMake","Native source builds",vec!["cmake"],vec!["--version"],"https://cmake.org/download/"),
        ("ninja","Ninja","Native source builds",vec!["ninja"],vec!["--version"],"https://ninja-build.org/"),
    ];
    for (id,name,purpose,names,args,url) in systems {
        entries.push(probe(item(id,name,"System tools",purpose,Some(url)),&names,&system_candidates(id,overrides),&args,overrides));
    }
    entries.push(inspect_python(item("python","System Python","System tools","Python orchestration; pip metadata is checked",Some("https://www.python.org/downloads/")),&[],&["python3","python"],&["pip"],overrides));
    #[cfg(target_os="linux")]
    {
        for (id,name,args) in [("gcc","GCC",vec!["--version"]),("g++","G++",vec!["--version"]),
            ("make","Make",vec!["--version"]),("systemd-run","systemd-run",vec!["--version"])] {
            entries.push(probe(item(id,name,"System tools","Linux build tools or existing launcher",None),&[id],&[],&args,overrides));
        }
        let mut d=probe(item("webkit","WebKitGTK 4.1","System tools","Tauri Linux development headers",None),&["pkg-config"],&[],&["--modversion","webkit2gtk-4.1"],overrides);
        if d.status!="Version detected"{d.status="Not verified".into();}
        entries.push(d);
    }
    #[cfg(windows)]
    {
        entries.push(probe(item("msvc","MSVC compiler","System tools","Source builds; may require a Developer Command Prompt",Some("https://visualstudio.microsoft.com/visual-cpp-build-tools/")),&["cl"],&[],&["/Bv"],overrides));
        let mut d=item("webview2","WebView2","System tools","Tauri Windows runtime",Some("https://developer.microsoft.com/microsoft-edge/webview2/"));
        d.status="Not tested".into();d.evidence="Running the Studio window provides indirect evidence; installed runtime version not queried.".into();entries.push(d);
    }
    for (id,name,purpose,names,args,url) in [
        ("nvml","NVIDIA driver utility","NVIDIA telemetry, not a CUDA execution test",vec!["nvidia-smi"],vec!["--query-gpu=driver_version","--format=csv,noheader"],None),
        ("cuda","CUDA toolkit","Compiler only; not required for every prebuilt runtime",vec!["nvcc"],vec!["--version"],Some("https://developer.nvidia.com/cuda-downloads")),
        ("vulkan","Vulkan tools","Optional diagnostic utility",vec!["vulkaninfo"],vec!["--summary"],Some("https://vulkan.lunarg.com/")),
        ("hip","HIP compiler","AMD source builds where supported",vec!["hipcc"],vec!["--version"],Some("https://rocm.docs.amd.com/")),
        ("sycl","Intel oneAPI compiler","Optional Intel source builds",vec!["icpx"],vec!["--version"],Some("https://www.intel.com/content/www/us/en/developer/tools/oneapi/toolkits.html")),
    ]{entries.push(probe(item(id,name,"Compute backends",purpose,url),&names,&[],&args,overrides));}

    entries.push(probe(item("llama","llama.cpp","AI engines","Optional local LLM/VLM server",Some("https://github.com/ggml-org/llama.cpp/releases")),&["llama-server"],&llama_candidates(root),&["--version"],overrides));
    entries.push(probe(item("ollama","Ollama","AI engines","Optional local LLM/VLM server",Some("https://ollama.com/download")),&["ollama"],&ollama_candidates(),&["--version"],overrides));
    entries.push(sd_dependency(root,&config,overrides));
    let h=configured(root,&config,"hunyuan","Hunyuan3D-2");
    let p=configured(root,&config,"aigamekit","AiGameKit").join("Paint3D");
    entries.push(inspect_python(item("hunyuan","Hunyuan3D environment","Python environments","Shape generation and background removal",Some("https://github.com/Tencent-Hunyuan/Hunyuan3D-2")),&python_paths(&h.join(".venv")),&[],
        &["torch","torchvision","diffusers","transformers","accelerate","safetensors","einops","omegaconf","Pillow","rembg","onnxruntime","numpy","trimesh"],overrides));
    entries.push(inspect_python(item("paint","Paint3D environment","Python environments","Texture generation",Some("https://github.com/maikramer/AiGameKit")),&python_paths(&p.join(".venv")),&[],
        &["torch","torchvision","nvdiffrast","xatlas","pymeshlab","omegaconf","paint3d","aigamekit-shared"],overrides));
    entries.push(inspect_python(item("hub","Model Hub environment","Python environments","Hugging Face discovery and downloads",Some("https://huggingface.co/docs/huggingface_hub/installation")),&python_paths(&root.join("apps/studio/.model-hub-venv")),&["python3","python"],&["huggingface_hub"],overrides));
    let mut blender=blender_candidates(root);
    let configured_blender=config["paths"]["blender"].as_str().unwrap_or("blender");
    if configured_blender!="blender"{blender.insert(0,configured(root,&config,"blender","blender"));}
    entries.push(probe(item("blender","Blender","Asset processing","Mesh operations, glTF, rigging and baking",Some("https://www.blender.org/releases/4-5/")),&["blender"],&blender,&["--version"],overrides));
    entries.push(probe(item("dotnet",".NET SDK","Game interchange","Unreal interchange targets net10.0",Some("https://dotnet.microsoft.com/en-us/download/dotnet/10.0")),&["dotnet"],&[],&["--list-sdks"],overrides));
    entries.push(source_file(item("cue4parse","CUE4Parse project","Game interchange","Unreal interchange package reference; restore/build not checked",None),root.join("tools/unreal/UnrealInterchange.csproj")));
    entries.push(source_file(item("eqg","Native EQG writer","Game interchange","EQG export compiler source",None),root.join("ai3d/export/eqemu/native.py")));
    #[cfg(target_os="linux")]
    entries.push(probe(item("wine","Wine","Game interchange","Optional EQGZI compatibility",Some("https://www.winehq.org/")),&["wine"],&[],&["--version"],overrides));
    DependencyProfile{schema:"ai3d.dependencies.v1".into(),repository:root.to_string_lossy().into_owned(),
        captured_at_unix_ms:std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_millis() as u64,
        entries,warnings,install_locations:InstallLocations::default()}
}
static LOCK:std::sync::Mutex<()>=std::sync::Mutex::new(());
#[derive(Default,Serialize,Deserialize)]
struct RuntimePaths { repository:String, paths:Overrides }
fn override_path(app:&tauri::AppHandle)->Result<PathBuf,String>{
    Ok(app.path().app_config_dir().map_err(|e|e.to_string())?.join("runtime_paths.json"))
}
pub(crate) fn read_overrides(app:&tauri::AppHandle,root:&Path)->Result<Overrides,String>{
    let path=override_path(app)?;
    match fs::read(path){
        Ok(b)=>{
            if b.len()>65536{return Err("Runtime paths file too large".into());}
            let config:RuntimePaths=serde_json::from_slice(&b).map_err(|e|e.to_string())?;
            if Path::new(&config.repository)!=root{return Ok(Overrides::new());}
            Ok(config.paths)
        },
        Err(e) if e.kind()==std::io::ErrorKind::NotFound=>Ok(Overrides::new()),
        Err(e)=>Err(e.to_string()),
    }
}
#[tauri::command]
pub async fn browse_dependency(app:tauri::AppHandle,id:String)->Result<Option<String>,String>{
    use tauri_plugin_dialog::DialogExt;
    if !CONFIGURABLE.contains(&id.as_str()){return Err("Unsupported executable".into());}
    tauri::async_runtime::spawn_blocking(move||{
        let picker=app.dialog().file().set_title("Choose trusted installed executable");
        #[cfg(windows)]
        let picker=if id=="npm"{picker.add_filter("npm launcher or CLI",&["cmd","js","exe"])}else{picker.add_filter("Executable",&["exe"])};
        match picker.blocking_pick_file(){
            Some(file)=>{
                let path=file.into_path().map_err(|e|e.to_string())?;
                if !valid_executable(&id,&path){return Err("Choose an existing executable (npm.cmd or npm-cli.js for npm).".into());}
                if id=="blender" {
                    let name=path.file_name().and_then(|p|p.to_str()).unwrap_or("");
                    if !name.eq_ignore_ascii_case("blender")&&!name.eq_ignore_ascii_case("blender.exe"){
                        return Err("Select the Blender executable (blender.exe on Windows), not a shortcut or folder.".into());
                    }
                }
                Ok(Some(path.to_string_lossy().into_owned()))
            }
            None=>Ok(None)
        }
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub fn configure_dependency(app:tauri::AppHandle,id:String,path:String)->Result<(),String>{
    let _guard=LOCK.try_lock().map_err(|_|"Wait for dependency scan to finish")?;
    if !CONFIGURABLE.contains(&id.as_str()){return Err("This dependency does not support custom paths".into());}
    let root=checked_root(&load_settings(app.clone())?.repository)?;
    let mut paths=read_overrides(&app,&root)?;
    let path=path.trim();
    if path.is_empty(){paths.remove(&id);}
    else{
        let selected=override_target(&id,path).ok_or_else(||format!("{}: choose an existing absolute executable path{} or leave blank to reset.",id,if ["rustc","cargo"].contains(&id.as_str()){", or its installation/bin directory,"}else if id=="npm"{" (npm.cmd or npm-cli.js on Windows),"}else{","}))?;
        // Retain the original venv interpreter path; canonicalizing its symlink
        // could resolve to the system interpreter and lose virtualenv semantics.
        paths.insert(id,selected);
    }
    write_overrides(&app,&root,paths)
}
fn write_overrides(app:&tauri::AppHandle,root:&Path,paths:Overrides)->Result<(),String>{
    let dest=override_path(app)?;
    fs::create_dir_all(dest.parent().ok_or("No config directory")?).map_err(|e|e.to_string())?;
    let tmp=dest.with_extension("json.tmp");
    fs::write(&tmp,serde_json::to_vec_pretty(&RuntimePaths{repository:root.to_string_lossy().into_owned(),paths}).map_err(|e|e.to_string())?).map_err(|e|e.to_string())?;
    fs::rename(&tmp,dest).map_err(|e|e.to_string())
}
#[derive(Debug,Default,Serialize,Deserialize)]
#[serde(default)]
struct InstallLocations{
    default_root:String,
    component_dirs:BTreeMap<String,String>,
}
fn install_path(app:&tauri::AppHandle)->Result<PathBuf,String>{
    Ok(app.path().app_config_dir().map_err(|e|e.to_string())?.join("install_locations.json"))
}
fn read_install_locations(app:&tauri::AppHandle)->Result<InstallLocations,String>{
    let mut result=match fs::read(install_path(app)?){
        Ok(b)=>{
            if b.len()>65536{return Err("Installation preferences too large".into());}
            serde_json::from_slice::<InstallLocations>(&b).map_err(|e|e.to_string())?
        }
        Err(e) if e.kind()==std::io::ErrorKind::NotFound=>InstallLocations::default(),
        Err(e)=>return Err(e.to_string()),
    };
    if result.default_root.is_empty(){
        result.default_root=app.path().app_local_data_dir().map_err(|e|e.to_string())?
            .join("runtimes").to_string_lossy().into_owned();
    }
    Ok(result)
}
fn valid_destination(value:&str)->bool{
    let p=Path::new(value);
    value.len()<=4096&&p.is_absolute()&&p.parent().is_some()
        && !p.components().any(|c|matches!(c,std::path::Component::ParentDir))
        && (!p.exists()||p.is_dir())
}
fn managed_base(app:&tauri::AppHandle,id:&str)->Result<PathBuf,String>{
    if !["git-lfs","ninja"].contains(&id){return Err("No managed installer recipe for this dependency".into());}
    let locations=read_install_locations(app)?;
    let base=locations.component_dirs.get(id).map(PathBuf::from)
        .unwrap_or_else(||PathBuf::from(&locations.default_root).join(id));
    if !valid_destination(&base.to_string_lossy()){return Err("Invalid managed installation directory".into());}
    Ok(base)
}
fn ensure_missing(root:&Path,app:&tauri::AppHandle,id:&str)->Result<Overrides,String>{
    let overrides=read_overrides(app,root)?;
    let mut d=item(id,id,"System tools","Managed installation target",None);
    resolve_executable(&mut d,&[id],&system_candidates(id,&overrides),&overrides);
    if d.path.is_some(){return Err("An executable is already detected. Studio will not replace it automatically.".into());}
    // A stale override must not cause a duplicate installation over a PATH executable.
    if locate(&[id],&system_candidates(id,&Overrides::new())).is_some(){
        return Err("An existing executable is available. Clear the stale override and rescan instead.".into());
    }
    Ok(overrides)
}
#[tauri::command]
pub async fn managed_install_plan(app:tauri::AppHandle,id:String)->Result<crate::managed_install::Plan,String>{
    let root=checked_root(&load_settings(app.clone())?.repository)?;
    tauri::async_runtime::spawn_blocking(move||{
        let _guard=LOCK.try_lock().map_err(|_|"Wait for the current dependency operation")?;
        let base=managed_base(&app,&id)?;
        ensure_missing(&root,&app,&id)?;
        crate::managed_install::plan(&id,&base)
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn install_managed_runtime(app:tauri::AppHandle,approved:crate::managed_install::Plan,confirmed:bool)->Result<Value,String>{
    if !confirmed{return Err("Confirm the installation plan first".into());}
    let root=checked_root(&load_settings(app.clone())?.repository)?;
    tauri::async_runtime::spawn_blocking(move||{
        let _guard=LOCK.try_lock().map_err(|_|"Wait for the current dependency operation")?;
        let base=managed_base(&app,&approved.id)?;
        let mut overrides=ensure_missing(&root,&app,&approved.id)?;
        let current=crate::managed_install::plan(&approved.id,&base)?;
        if current!=approved{return Err("Release metadata or installation directory changed. Review a new plan.".into());}
        let (exe,version)=crate::managed_install::install(&current)?;
        let path=exe.to_str().ok_or("Invalid installed executable path")?.to_owned();
        overrides.insert(current.id.clone(),path.clone());
        write_overrides(&app,&root,overrides).map_err(|e|format!("Installed at {path}, but could not save executable override: {e}"))?;
        Ok(serde_json::json!({"path":path,"version":version,"message":"Verified portable executable installed and registered. Global PATH and Git configuration were not modified."}))
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn browse_install_location(app:tauri::AppHandle)->Result<Option<String>,String>{
    use tauri_plugin_dialog::DialogExt;
    tauri::async_runtime::spawn_blocking(move||{
        match app.dialog().file().set_title("Choose runtime installation directory").blocking_pick_folder(){
            Some(folder)=>{
                let p=folder.into_path().map_err(|e|e.to_string())?;
                Ok(Some(p.to_string_lossy().into_owned()))
            }
            None=>Ok(None)
        }
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub fn save_install_location(app:tauri::AppHandle,id:String,path:String)->Result<(),String>{
    let _guard=LOCK.try_lock().map_err(|_|"Wait for dependency scan to finish")?;
    if id!="default"&&!CONFIGURABLE.contains(&id.as_str()){return Err("Unsupported runtime installation preference".into());}
    let mut locations=read_install_locations(&app)?;
    let value=path.trim();
    if !value.is_empty()&&!valid_destination(value){return Err("Choose an absolute directory, not a file or drive root. A new subdirectory may be entered.".into());}
    if id=="default"{locations.default_root=value.into();}
    else if value.is_empty(){locations.component_dirs.remove(&id);}
    else{locations.component_dirs.insert(id,value.into());}
    let dest=install_path(&app)?;
    fs::create_dir_all(dest.parent().ok_or("Missing config directory")?).map_err(|e|e.to_string())?;
    let tmp=dest.with_extension("json.tmp");
    fs::write(&tmp,serde_json::to_vec_pretty(&locations).map_err(|e|e.to_string())?).map_err(|e|e.to_string())?;
    fs::rename(tmp,dest).map_err(|e|e.to_string())
}
pub(crate) fn model_hub_python(app:&tauri::AppHandle,root:&Path)->Result<String,String>{
    let overrides=read_overrides(app,root)?;
    let explicit=|id:&str|->Result<Option<String>,String>{
        if let Some(p)=overrides.get(id){
            if valid_executable(id,Path::new(p)){return Ok(Some(p.clone()));}
            return Err(format!("Configured {id} interpreter is missing. Correct its path in Dependencies."));
        }
        Ok(None)
    };
    if let Some(p)=explicit("hub")?{return Ok(p);}
    #[allow(unused_mut)] // Extended with Windows Python locations below.
    let mut candidates=python_paths(&root.join("apps/studio/.model-hub-venv"));
    if let Some(p)=locate(&[],&candidates){return Ok(p);}
    if let Some(p)=explicit("python")?{return Ok(p);}
    #[cfg(windows)] {
        if let Some(base)=env::var_os("LOCALAPPDATA"){
            candidates.extend(version_dirs(&PathBuf::from(base).join("Programs/Python"),"python","python.exe"));
        }
    }
    locate(&["python3","python"],&candidates).ok_or("Python not detected. Configure an installed interpreter in Settings / Dependencies.".into())
}
#[tauri::command]
pub async fn install_python_package(app:tauri::AppHandle,id:String,package:String,expected_path:String)->Result<Value,String>{
    if !repairable(&id,&package){return Err("This package requires a dedicated installer or source/build setup.".into());}
    let root=checked_root(&load_settings(app.clone())?.repository)?;
    tauri::async_runtime::spawn_blocking(move||{
        let _guard=LOCK.try_lock().map_err(|_|"Wait for the current dependency operation to finish")?;
        let overrides=read_overrides(&app,&root)?;
        // Re-detect instead of accepting an arbitrary executable from the UI.
        let config=fs::read(root.join("config/default.json")).ok().and_then(|b|serde_json::from_slice::<Value>(&b).ok()).unwrap_or(Value::Null);
        let mut entry=item(&id,&id,"Python environments","Repair target",None);
        match id.as_str(){
            "paint"=>resolve_executable(&mut entry,&[],&python_paths(&configured(&root,&config,"aigamekit","AiGameKit").join("Paint3D/.venv")),&overrides),
            "hunyuan"=>resolve_executable(&mut entry,&[],&python_paths(&configured(&root,&config,"hunyuan","Hunyuan3D-2").join(".venv")),&overrides),
            "hub"=>resolve_executable(&mut entry,&["python3","python"],&python_paths(&root.join("apps/studio/.model-hub-venv")),&overrides),
            _=>return Err("Unknown repair environment".into()),
        }
        let path=entry.path.ok_or("Target Python environment not detected")?;
        if path!=expected_path{return Err("Target interpreter changed; rescan before installing.".into());}
        let result=run(&path,&["-I","-X","utf8","-c",include_str!("package_repair.py"),&package],260)?;
        let value:Value=serde_json::from_str(&result).map_err(|e|format!("Invalid package repair result: {e}"))?;
        if let Some(error)=value["error"].as_str(){return Err(error.to_owned());}
        Ok(value)
    }).await.map_err(|e|e.to_string())?
}
fn cache_path(app:&tauri::AppHandle)->Result<PathBuf,String>{
    Ok(app.path().app_config_dir().map_err(|e|e.to_string())?.join("dependencies.json"))
}
fn save(path:&Path,p:&DependencyProfile)->Result<(),String>{
    fs::create_dir_all(path.parent().ok_or("No config directory")?).map_err(|e|e.to_string())?;
    let tmp=path.with_extension("json.tmp");
    fs::write(&tmp,serde_json::to_vec_pretty(p).map_err(|e|e.to_string())?).map_err(|e|e.to_string())?;
    fs::rename(&tmp,path).map_err(|e|e.to_string())
}
fn read(path:&Path,root:&Path)->Result<Option<DependencyProfile>,String>{
    let f=match fs::File::open(path){Ok(f)=>f,Err(e) if e.kind()==std::io::ErrorKind::NotFound=>return Ok(None),Err(e)=>return Err(e.to_string())};
    let mut b=vec![];f.take(4*1024*1024+1).read_to_end(&mut b).map_err(|e|e.to_string())?;
    if b.len()>4*1024*1024{return Err("Dependency cache too large".into());}
    let p:DependencyProfile=serde_json::from_slice(&b).map_err(|e|e.to_string())?;
    if p.schema!="ai3d.dependencies.v1" || Path::new(&p.repository)!=root{return Ok(None);}
    Ok(Some(p))
}
#[tauri::command]
pub fn dependencies_cached(app:tauri::AppHandle)->Result<Option<DependencyProfile>,String>{
    let root=checked_root(&load_settings(app.clone())?.repository)?;
    let mut profile=read(&cache_path(&app)?,&root)?;
    if let Some(p)=profile.as_mut(){p.install_locations=read_install_locations(&app)?;}
    Ok(profile)
}
#[tauri::command]
pub async fn dependencies_snapshot(app:tauri::AppHandle)->Result<DependencyProfile,String>{
    let root=checked_root(&load_settings(app.clone())?.repository)?;
    tauri::async_runtime::spawn_blocking(move||{
        let _guard=LOCK.try_lock().map_err(|_|"Dependency scan already running")?;
        let overrides=read_overrides(&app,&root)?;
        let mut profile=collect(&root,&overrides);
        profile.install_locations=read_install_locations(&app)?;
        if let Err(e)=cache_path(&app).and_then(|p|save(&p,&profile)){profile.warnings.push(format!("Could not save dependency inventory: {e}"));}
        Ok(profile)
    }).await.map_err(|e|e.to_string())?
}
// Read only official release metadata through a fixed Python helper.
// The executable override for Model Hub is intentionally not used here.
#[tauri::command]
pub async fn runtime_releases(app:tauri::AppHandle,id:String)->Result<Value,String>{
    if !["llama","sd"].contains(&id.as_str()){return Err("Unsupported release provider".into());}
    let root=checked_root(&load_settings(app.clone())?.repository)?;
    tauri::async_runtime::spawn_blocking(move||{
        let python=model_hub_python(&app,&root)?;
        let script=include_str!(concat!(env!("OUT_DIR"),"/studio_runtime_releases.py"));
        let result=run(&python,&["-I","-X","utf8","-c",script,&id],25)?;
        serde_json::from_str(&result).map_err(|e|format!("Release metadata: {e}"))
    }).await.map_err(|e|e.to_string())?
}
#[cfg(test)]
mod tests{
    use super::*;
    #[cfg(windows)]
    #[test] fn npm_cli_resolution_uses_adjacent_node(){
        let base=std::env::temp_dir().join(format!("ai3d-npm-{}-{}",std::process::id(),std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_nanos()));
        let cli=base.join("node_modules/npm/bin/npm-cli.js");
        fs::create_dir_all(cli.parent().unwrap()).unwrap();
        fs::write(&cli,b"test").unwrap();
        fs::write(base.join("node.exe"),b"test").unwrap();
        fs::write(base.join("npm.cmd"),b"test").unwrap();
        fs::write(base.join("npm"),b"test").unwrap();
        assert_eq!(npm_node_cli(&base.join("npm.cmd")),Some((base.join("node.exe"),cli.clone())));
        assert_eq!(npm_node_cli(&cli),Some((base.join("node.exe"),cli)));
        assert!(!valid_executable("npm",&base.join("npm")));
        fs::remove_dir_all(base).unwrap();
    }
    #[test] fn rust_override_accepts_installation_directory(){
        let base=std::env::temp_dir().join(format!("ai3d-rust-path-{}-{}",std::process::id(),std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()));
        fs::create_dir_all(base.join("bin")).unwrap();
        let file=base.join("bin").join(if cfg!(windows){"rustc.exe"}else{"rustc"});
        fs::write(&file,b"test").unwrap();
        assert_eq!(override_target("rustc",&base.to_string_lossy()),Some(file.to_string_lossy().into_owned()));
        assert!(override_target("cargo",&base.to_string_lossy()).is_none());
        fs::remove_dir_all(base).unwrap();
    }
    #[test] fn repair_allowlist_excludes_gpu_frameworks_and_global_python(){
        assert!(repairable("paint","pymeshlab"));
        assert!(!repairable("paint","torch"));
        assert!(!repairable("paint","nvdiffrast"));
        assert!(!repairable("python","pip"));
        assert!(!repairable("paint","--upgrade"));
    }
    #[test] fn version_parser_skips_vulkan_banner(){
        let text="==========\nVULKANINFO\n==========\nVulkan Instance Version: 1.4.321\n";
        assert_eq!(version_line("vulkan",text).as_deref(),Some("Vulkan Instance Version: 1.4.321"));
        assert_eq!(version_line("vulkan","====\nVULKANINFO"),None);
        assert_eq!(version_line("cuda","nvcc: NVIDIA compiler\nCuda compilation tools, release 13.0, V13.0.1").as_deref(),Some("Cuda compilation tools, release 13.0, V13.0.1"));
    }
    #[test] fn rejects_relative_install_destination(){
        assert!(!valid_destination("relative/path"));
        let p=std::env::temp_dir().join("ai3d-runtime-destination");
        assert!(valid_destination(&p.to_string_lossy()));
        assert!(!valid_destination(&p.join("../other").to_string_lossy()));
    }
    #[test] fn versioned_blender_locations_are_discovered(){
        let base=std::env::temp_dir().join(format!("ai3d-blender-test-{}-{}",std::process::id(),
            std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_nanos()));
        for name in ["Blender 4.9","Blender 4.10","Blender 5.0","Unrelated"]{
            let dir=base.join(name);fs::create_dir_all(&dir).unwrap();fs::write(dir.join("blender.exe"),b"test").unwrap();
        }
        let paths=version_dirs(&base,"blender","blender.exe");
        assert_eq!(paths.len(),3);
        assert_eq!(paths[0],base.join("Blender 5.0/blender.exe"));
        assert_eq!(paths[1],base.join("Blender 4.10/blender.exe"));
        fs::remove_dir_all(base).unwrap();
    }
    #[test] fn missing_path_is_not_verified(){
        let d=probe(item("test","Test","System tools","test",None),&[],&[],&["--version"],&Overrides::new());
        assert_eq!(d.status,"Not detected");assert!(d.version.is_none());
    }
    #[test] fn config_resolves_relative_paths(){
        assert_eq!(configured(Path::new("root"),&serde_json::json!({"paths":{"hunyuan":"custom"}}),"hunyuan","default"),Path::new("root/custom"));
    }
    #[test] fn package_metadata_preserves_missing(){
        let p:Vec<Package>=serde_json::from_value(serde_json::json!([{"name":"torch","version":null},{"name":"pip","version":"1.0"}])).unwrap();
        assert!(p[0].version.is_none());assert_eq!(p[1].version.as_deref(),Some("1.0"));
    }
}
