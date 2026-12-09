//! Read-only loopback inference discovery and persistent provider choice.
use super::{checked_root, load_settings, locate};
use crate::dependencies::{read_overrides, llama_candidates, ollama_candidates};
use serde::{Deserialize,Serialize};
use serde_json::Value;
use std::{env,fs,io::Read,path::PathBuf,time::Duration};
use tauri::Manager;

#[derive(Clone,Debug,Serialize,Deserialize)]
#[serde(default)]
pub struct Preference{
    engine:String,
    llama_port:u16,
    ollama_port:u16,
    lmstudio_port:u16,
    compatible_port:u16,
}
impl Default for Preference{
    fn default()->Self{Self{engine:"none".into(),llama_port:8080,ollama_port:11434,lmstudio_port:1234,compatible_port:8000}}
}
impl Preference{
    fn validate(&self)->Result<(),String>{
        if !["none","llama","ollama","lmstudio","compatible"].contains(&self.engine.as_str()){
            return Err("Unknown inference engine".into());
        }
        if [self.llama_port,self.ollama_port,self.lmstudio_port,self.compatible_port].contains(&0){
            return Err("Port must be between 1 and 65535".into());
        }
        Ok(())
    }
}
#[derive(Serialize)]
struct Engine{
    id:&'static str,
    name:&'static str,
    executable:Option<String>,
    endpoint:String,
    status:String,
    models:Vec<String>,
    evidence:String,
}
#[derive(Serialize)]
pub struct Snapshot{preference:Preference,engines:Vec<Engine>}
static LOCK:std::sync::Mutex<()>=std::sync::Mutex::new(());
fn path(app:&tauri::AppHandle)->Result<PathBuf,String>{
    Ok(app.path().app_config_dir().map_err(|e|e.to_string())?.join("inference.json"))
}
fn read(app:&tauri::AppHandle)->Result<Preference,String>{
    match fs::read(path(app)?){
        Ok(b)=>{
            if b.len()>16384{return Err("Inference preference too large".into());}
            let p:Preference=serde_json::from_slice(&b).map_err(|e|e.to_string())?;
            p.validate()?;Ok(p)
        }
        Err(e) if e.kind()==std::io::ErrorKind::NotFound=>Ok(Preference::default()),
        Err(e)=>Err(e.to_string()),
    }
}
#[tauri::command]
pub fn inference_preference(app:tauri::AppHandle)->Result<Preference,String>{read(&app)}
#[tauri::command]
pub fn save_inference_preference(app:tauri::AppHandle,preference:Preference)->Result<Preference,String>{
    let _guard=LOCK.lock().map_err(|_|"Inference preference lock unavailable")?;
    preference.validate()?;
    let dest=path(&app)?;
    fs::create_dir_all(dest.parent().ok_or("Missing config directory")?).map_err(|e|e.to_string())?;
    let tmp=dest.with_extension("json.tmp");
    fs::write(&tmp,serde_json::to_vec_pretty(&preference).map_err(|e|e.to_string())?).map_err(|e|e.to_string())?;
    fs::rename(tmp,dest).map_err(|e|e.to_string())?;
    Ok(preference)
}
fn names(v:&Value,ollama:bool)->Result<Vec<String>,String>{
    let (key,field)=if ollama{("models","name")}else{("data","id")};
    let rows=v[key].as_array().ok_or("Unexpected model-list response")?;
    let mut result=Vec::new();
    for row in rows.iter().take(500){
        let name=row[field].as_str().filter(|s|!s.is_empty()&&s.len()<=512).ok_or("Unexpected model identifier")?;
        result.push(name.to_owned());
    }
    result.sort();result.dedup();Ok(result)
}
fn probe(client:&reqwest::blocking::Client,id:&'static str,name:&'static str,port:u16,executable:Option<String>)->Engine{
    let endpoint=format!("http://127.0.0.1:{port}/v1");
    let mut entry=Engine{id,name,executable,endpoint,status:"Not responding".into(),models:vec![],evidence:"No model-list response; server may not be running.".into()};
    let url=if id=="ollama"{format!("http://127.0.0.1:{port}/api/tags")}else{format!("{}/models",entry.endpoint)};
    match client.get(url).send(){
        Ok(response)=>{
            let code=response.status();
            if !code.is_success(){
                entry.status=if code.as_u16()==401||code.as_u16()==403{"Authentication required"}else{"HTTP error"}.into();
                entry.evidence=format!("Local server returned HTTP {code}.");
                return entry;
            }
            let mut bytes=vec![];
            let parsed=response.take(1024*1024+1).read_to_end(&mut bytes)
                .map_err(|e|e.to_string()).and_then(|_|{
                    if bytes.len()>1024*1024{return Err("Model-list response too large".into());}
                    let v:Value=serde_json::from_slice(&bytes).map_err(|e|e.to_string())?;
                    names(&v,id=="ollama")
                });
            match parsed{
                Ok(models)=>{
                    entry.status="API responding".into();entry.models=models;
                    entry.evidence=if id=="ollama"{"Ollama-style API responded; generation not tested."}else{"OpenAI-compatible model-list API responded; server identity and generation not verified."}.into();
                }
                Err(e)=>{entry.status="Unverified API".into();entry.evidence=e;}
            }
        }
        Err(e)=>{if entry.executable.is_some(){entry.status="Executable detected; server offline".into();}
            entry.evidence=if e.is_timeout(){"Local API timed out."}else{"Local API connection failed."}.into();}
    }
    entry
}
#[tauri::command]
pub async fn inference_snapshot(app:tauri::AppHandle)->Result<Snapshot,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let preference=read(&app)?;
        let root=checked_root(&load_settings(app.clone())?.repository)?;
        let overrides=read_overrides(&app,&root)?;
        let exe=|id:&str,names:&[&str],candidates:&[PathBuf]|{
            if let Some(p)=overrides.get(id){
                return std::path::Path::new(p).is_file().then(||p.clone());
            }
            locate(names,candidates)
        };
        let mut lm=vec![];
        if let Some(h)=env::var_os("HOME").or_else(||env::var_os("USERPROFILE")){
            lm.push(PathBuf::from(h).join(".lmstudio/bin/lms"));
            lm.push(PathBuf::from(env::var_os("HOME").or_else(||env::var_os("USERPROFILE")).unwrap_or_default()).join(".lmstudio/bin/lms.exe"));
        }
        let client=reqwest::blocking::Client::builder().no_proxy()
            .redirect(reqwest::redirect::Policy::none()).timeout(Duration::from_secs(3))
            .build().map_err(|e|e.to_string())?;
        let engines=vec![
            probe(&client,"llama","llama.cpp",preference.llama_port,exe("llama",&["llama-server"],&llama_candidates(&root))),
            probe(&client,"ollama","Ollama",preference.ollama_port,exe("ollama",&["ollama"],&ollama_candidates())),
            probe(&client,"lmstudio","LM Studio",preference.lmstudio_port,locate(&["lms"],&lm)),
            probe(&client,"compatible","Other OpenAI-compatible server",preference.compatible_port,None),
        ];
        Ok(Snapshot{preference,engines})
    }).await.map_err(|e|e.to_string())?
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test] fn rejects_unknown_engine_and_zero_port(){
        let mut p=Preference::default();p.engine="bogus".into();assert!(p.validate().is_err());
        p.engine="llama".into();p.llama_port=0;assert!(p.validate().is_err());
    }
    #[test] fn validates_model_list_shapes(){
        assert_eq!(names(&serde_json::json!({"models":[{"name":"qwen"}]}),true).unwrap(),vec!["qwen".to_string()]);
        assert_eq!(names(&serde_json::json!({"data":[]}),false).unwrap(),Vec::<String>::new());
        assert!(names(&serde_json::json!({"ok":true}),false).is_err());
    }
}
