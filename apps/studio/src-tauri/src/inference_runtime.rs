//! Shared local GGUF runtime. Only kill children launched by this request.
use std::{path::{Path,PathBuf},process::{Child,Command,Stdio},net::{TcpStream,SocketAddr},time::{Duration,Instant},sync::{Mutex,atomic::{AtomicBool,Ordering}}};
use serde_json::Value;
use tauri::Manager;
static OWNED:Mutex<Option<Child>>=Mutex::new(None);
static EXITING:AtomicBool=AtomicBool::new(false);
pub(crate) struct Lease;
impl Drop for Lease{fn drop(&mut self){stop_owned();}}
fn stop_owned(){if let Ok(mut slot)=OWNED.lock(){if let Some(mut child)=slot.take(){let _=child.kill();let _=child.wait();}}}
pub(crate) fn stop_on_exit(){EXITING.store(true,Ordering::SeqCst);stop_owned();}
fn path_matches(id:&str,weight:&Path)->bool{
    let p=Path::new(id);p.is_absolute()&&p.canonicalize().ok().as_deref()==Some(weight)
}
fn model_id(list:&Value,weight:&Path)->Result<String,String>{
    let rows=list["data"].as_array().ok_or("Unexpected llama.cpp model list.")?;
    for row in rows{
        let Some(id)=row["id"].as_str() else{continue;};
        if path_matches(id,weight){return Ok(id.into());}
    }
    Err("Port is serving a different model or an unverifiable alias. Stop your manually started server to enable automatic model switching; Studio never terminates external servers.".into())
}
pub(crate) fn acquire(app:&tauri::AppHandle,root:&Path,port:u16,weight:&str)->Result<(String,Option<Lease>),String>{
    acquire_with_projector(app,root,port,weight,None)
}
pub(crate) fn acquire_with_projector(app:&tauri::AppHandle,root:&Path,port:u16,weight:&str,projector:Option<&str>)->Result<(String,Option<Lease>),String>{
    let projector=projector.map(|value|{
        let p=PathBuf::from(value);
        if !p.is_absolute()||!p.extension().and_then(|v|v.to_str()).is_some_and(|v|v.eq_ignore_ascii_case("gguf")){return Err("Vision projector must be an absolute GGUF path.".to_owned());}
        let p=p.canonicalize().map_err(|e|format!("Vision projector: {e}"))?;
        if !p.is_file(){return Err("Vision projector unavailable.".into());}Ok(p)
    }).transpose()?;
    let source=PathBuf::from(weight);
    if !source.is_absolute()||!source.extension().and_then(|v|v.to_str()).is_some_and(|v|v.eq_ignore_ascii_case("gguf")){return Err("Default local model must be an absolute GGUF path.".into());}
    let weight=source.canonicalize().map_err(|e|format!("Model file: {e}"))?;
    if !weight.is_file(){return Err("Model weights unavailable.".into());}
    let addr=SocketAddr::from(([127,0,0,1],port));
    let url=format!("http://127.0.0.1:{port}/v1/models");
    let client=super::inference::api_client(3)?;
    // A responding listener must be identified, never replaced or terminated.
    if TcpStream::connect_timeout(&addr,Duration::from_millis(500)).is_ok(){
        let list=super::inference::api_json(&client,&url,None)?;
        return Ok((model_id(&list,&weight)?,None));
    }
    let overrides=super::dependencies::read_overrides(app,root)?;
    let exe=if let Some(p)=overrides.get("llama"){p.clone()}else{super::locate(&["llama-server"],&super::dependencies::llama_candidates(root)).ok_or("Install or configure llama-server in Dependencies.")?};
    let exe=PathBuf::from(exe).canonicalize().map_err(|e|format!("llama-server: {e}"))?;
    if !exe.is_file(){return Err("llama-server executable unavailable.".into());}
    let performance=super::load_settings(app.clone())?.performance;
    let hw=serde_json::to_value(super::hardware::snapshot()).map_err(|e|e.to_string())?;
    let gpu=hw["gpus"].as_array().into_iter().flatten()
        .filter(|g|g["free_dedicated_bytes"].as_u64().is_some())
        .max_by_key(|g|g["free_dedicated_bytes"].as_u64().unwrap_or(0));
    let free=gpu.and_then(|g|g["free_dedicated_bytes"].as_u64()).unwrap_or(0)/1048576;
    let cap=performance.vram_budget_gib.map(|v|(v*1024.0) as u64).unwrap_or(free).min(free);
    let weights=std::fs::metadata(&weight).map_err(|e|e.to_string())?.len().div_ceil(1048576);
    let projection=projector.as_ref().map(|p|std::fs::metadata(p)).transpose().map_err(|e|e.to_string())?.map(|m|m.len().div_ceil(1048576)).unwrap_or(0);
    let help=super::hardware::run(exe.to_str().ok_or("Invalid llama-server executable path")?,&["--help"],10).unwrap_or_default();
    let fit_supported=help.contains("--fit-target")&&help.contains("--fit ");
    let known_pair=source.file_name().and_then(|v|v.to_str())==Some("Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf")
        &&projector.as_ref().and_then(|p|p.file_name()).and_then(|v|v.to_str())==Some("Qwen2.5-VL-7B-Instruct-mmproj-BF16.gguf");
    let plan=offload_plan(free,cap,weights,projection,projector.is_some(),fit_supported,performance.allow_cpu_offload,known_pair)?;
    let logdir=app.path().app_log_dir().map_err(|e|e.to_string())?;
    std::fs::create_dir_all(&logdir).map_err(|e|e.to_string())?;
    let log=std::fs::File::create(logdir.join("llama-managed.log")).map_err(|e|e.to_string())?;
    let stderr=log.try_clone().map_err(|e|e.to_string())?;
    let mut slot=OWNED.lock().map_err(|_|"Runtime ownership lock unavailable.")?;
    if EXITING.load(Ordering::SeqCst)||slot.is_some(){return Err("Managed runtime unavailable.".into());}
    let mut command=Command::new(exe);command.arg("--model").arg(&source);
    if let Some(p)=&projector{command.arg("--mmproj").arg(p);}
    command.args(["--host","127.0.0.1","--port",&port.to_string(),"--ctx-size",if projector.is_some(){"4096"}else{"8192"},"--parallel","1"]);
    match plan{
        Offload::Fit(margin)=>{command.args(["--fit","on","--fit-target",&margin.to_string()]);}
        Offload::Layers(n)=>{
            command.args(["--n-gpu-layers",&n.to_string()]);
            if n==0&&projector.is_some(){
                if !help.contains("--no-mmproj-offload"){return Err("Not enough verified GPU memory for vision; this llama-server does not advertise CPU projector offload.".into());}
                command.arg("--no-mmproj-offload");
            }
        }
    }
    let child=command.stdin(Stdio::null()).stdout(Stdio::from(log)).stderr(Stdio::from(stderr)).spawn().map_err(|e|format!("Could not launch llama-server: {e}"))?;
    *slot=Some(child);drop(slot);
    let lease=Lease;
    let start=Instant::now();
    while start.elapsed()<Duration::from_secs(90){
        if EXITING.load(Ordering::SeqCst){return Err("Studio is exiting.".into());}
        {let mut slot=OWNED.lock().map_err(|_|"Runtime ownership lock unavailable.")?;
         let child=slot.as_mut().ok_or("Managed server stopped.")?;
         if let Some(status)=child.try_wait().map_err(|e|e.to_string())?{return Err(format!("llama-server exited ({status}); inspect llama-managed.log."));}}
        if let Ok(list)=super::inference::api_json(&client,&url,None){return Ok((model_id(&list,&weight)?,Some(lease)));}
        std::thread::sleep(Duration::from_millis(400));
    }
    Err("llama-server readiness timed out; inspect llama-managed.log.".into())
}
#[derive(Debug,PartialEq,Eq)]
enum Offload{Fit(u64),Layers(u32)}
fn offload_plan(free:u64,cap:u64,weights:u64,projector:u64,vision:bool,fit:bool,cpu:bool,known_pair:bool)->Result<Offload,String>{
    // Disk weight sizes are estimates, not an allocation guarantee.
    let reserve=if vision{1536}else{1024};
    if weights.saturating_add(projector).saturating_add(reserve)<=cap{
        return Ok(Offload::Layers(99));
    }
    if !cpu{return Err("Model plus estimated runtime headroom exceeds the current GPU budget; CPU offloading is disabled.".into());}
    if cap<=projector.saturating_add(reserve){return Ok(Offload::Layers(0));}
    // This exact Qwen pair has been manually validated at 16 layers on a 6 GiB GPU.
    // Keep that profile only when the live budget has sufficient room.
    if known_pair&&vision&&cap>=5500&&weights<=4500&&projector<=1300{return Ok(Offload::Layers(16));}
    if fit{return Ok(Offload::Fit(free.saturating_sub(cap).saturating_add(reserve).saturating_add(projector)));}
    Ok(Offload::Layers(0))
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test] fn offload_respects_budget_and_projector(){
        assert_eq!(offload_plan(6100,6100,2700,0,false,true,true,false).unwrap(),Offload::Layers(99));
        assert_eq!(offload_plan(6100,6100,4466,1292,true,true,true,true).unwrap(),Offload::Layers(16));
        assert_eq!(offload_plan(6100,6100,4466,1292,true,true,true,false).unwrap(),Offload::Fit(2828));
        assert_eq!(offload_plan(6100,3000,4466,1292,true,true,true,false).unwrap(),Offload::Fit(5928));
        assert_eq!(offload_plan(1000,1000,4466,1292,true,true,true,false).unwrap(),Offload::Layers(0));
        assert!(offload_plan(6100,6100,4466,1292,true,true,false,false).is_err());
    }
    #[test] fn refuses_unrelated_model(){
        let dir=tempfile::tempdir().unwrap();let p=dir.path().join("model.gguf");std::fs::write(&p,b"test").unwrap();let p=p.canonicalize().unwrap();
        assert!(model_id(&serde_json::json!({"data":[{"id":"different"}]}),&p).is_err());
        assert_eq!(model_id(&serde_json::json!({"data":[{"id":p.to_str().unwrap()}]}),&p).unwrap(),p.to_str().unwrap());
    }
}
