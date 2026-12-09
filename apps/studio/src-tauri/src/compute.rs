//! Isolated, read-only compute runtime initialization and device enumeration.
//! No compiler, model, kernel dispatch or GPU allocation is required.
use serde::Serialize;
use std::{env,ffi::{c_char,CStr},path::PathBuf};
use crate::{hardware::run,locate};
#[derive(Serialize)]
pub struct Report{backend:&'static str,status:String,devices:Vec<String>,evidence:String}
fn report(backend:&'static str,status:&str,devices:Vec<String>,evidence:String)->Report{
    Report{backend,status:status.into(),devices,evidence}
}
fn enumerated(backend:&'static str,devices:Vec<String>,evidence:String)->Report{
    report(backend,if devices.is_empty(){"Initialized; no devices"}else{"Devices enumerated"},devices,evidence)
}
fn vulkan()->Result<Report,String>{
    use ash::vk;
    unsafe{
        let entry=ash::Entry::load().map_err(|e|format!("Vulkan loader: {e}"))?;
        let version=entry.try_enumerate_instance_version().map_err(|e|format!("{e:?}"))?.unwrap_or(vk::API_VERSION_1_0);
        let info=vk::ApplicationInfo::default().api_version(vk::API_VERSION_1_0);
        let create=vk::InstanceCreateInfo::default().application_info(&info);
        let instance=entry.create_instance(&create,None).map_err(|e|format!("Create Vulkan instance: {e:?}"))?;
        let result=instance.enumerate_physical_devices().map(|devices|devices.into_iter().take(64).map(|d|{
            let p=instance.get_physical_device_properties(d);
            let name=CStr::from_ptr(p.device_name.as_ptr()).to_string_lossy();
            format!("{name} ({:?})",p.device_type)
        }).collect::<Vec<_>>());
        instance.destroy_instance(None);
        let devices=result.map_err(|e|format!("Vulkan enumeration: {e:?}"))?;
        Ok(enumerated("Vulkan",devices,format!("Loader API {}.{}.{}; instance created, physical devices enumerated (may include software adapters). No logical device or compute kernel tested.",vk::api_version_major(version),vk::api_version_minor(version),vk::api_version_patch(version))))
    }
}
fn candidates(hip:bool)->Vec<PathBuf>{
    let mut paths=vec![];
    #[cfg(windows)]{
        let system=env::var_os("SystemRoot").map(PathBuf::from).unwrap_or_else(||PathBuf::from(r"C:\Windows")).join("System32");
        if hip{
            for name in ["amdhip64_7.dll","amdhip64_6.dll","amdhip64.dll"]{
                if let Some(base)=env::var_os("HIP_PATH"){paths.push(PathBuf::from(base).join("bin").join(name));}
                paths.push(system.join(name));
                if let Some(base)=env::var_os("ProgramFiles"){
                    if let Ok(dirs)=std::fs::read_dir(PathBuf::from(base).join("AMD/ROCm")){
                        for d in dirs.take(64).flatten(){paths.push(d.path().join("bin").join(name));}
                    }
                }
            }
        }else{paths.push(system.join("nvcuda.dll"));}
    }
    #[cfg(not(windows))]{
        if hip{
            if let Some(base)=env::var_os("ROCM_PATH"){paths.push(PathBuf::from(base).join("lib/libamdhip64.so"));}
            paths.push(PathBuf::from("/opt/rocm/lib/libamdhip64.so"));
            paths.extend(["libamdhip64.so.7","libamdhip64.so.6","libamdhip64.so"].map(PathBuf::from));
        }else{paths.push(PathBuf::from("libcuda.so.1"));}
    }
    paths
}
fn gpu_api(hip:bool)->Result<Report,String>{
    let backend=if hip{"HIP"}else{"CUDA"};
    let mut errors=vec![];
    for path in candidates(hip){
        let lib=match unsafe{libloading::Library::new(&path)}{
            Ok(lib)=>lib,Err(e)=>{errors.push(format!("{}: {e}",path.display()));continue;}
        };
        unsafe{
            type Init=unsafe extern "system" fn(u32)->i32;
            type Count=unsafe extern "system" fn(*mut i32)->i32;
            type Name=unsafe extern "system" fn(*mut c_char,i32,i32)->i32;
            type Get=unsafe extern "system" fn(*mut i32,i32)->i32;
            let init=lib.get::<Init>(if hip{b"hipInit\0"}else{b"cuInit\0"}).map_err(|e|e.to_string())?;
            let count=lib.get::<Count>(if hip{b"hipGetDeviceCount\0"}else{b"cuDeviceGetCount\0"}).map_err(|e|e.to_string())?;
            let name=lib.get::<Name>(if hip{b"hipDeviceGetName\0"}else{b"cuDeviceGetName\0"}).map_err(|e|e.to_string())?;
            let code=init(0);
            if code!=0{return Ok(report(backend,"Runtime loaded; initialization failed",vec![],format!("{}: initialization returned {code}",path.display())));}
            let mut n=0;
            let code=count(&mut n);
            if code!=0{return Ok(report(backend,"Runtime loaded; enumeration failed",vec![],format!("{}: device count returned {code}",path.display())));}
            let mut devices=vec![];
            for i in 0..n.clamp(0,64){
                let mut device=i;
                if !hip{
                    let get=lib.get::<Get>(b"cuDeviceGet\0").map_err(|e|e.to_string())?;
                    if get(&mut device,i)!=0{devices.push(format!("Device {i} (handle unavailable)"));continue;}
                }
                let mut buf=[0 as c_char;256];
                let code=name(buf.as_mut_ptr(),buf.len() as i32,device);
                buf[255]=0;
                devices.push(if code==0{CStr::from_ptr(buf.as_ptr()).to_string_lossy().into_owned()}else{format!("Device {i} (name query returned {code})")});
            }
            return Ok(enumerated(backend,devices,format!("Loaded {}, initialized runtime and enumerated {n} device(s). No inference kernel tested.",path.display())));
        }
    }
    Ok(report(backend,"Runtime not loaded",vec![],errors.into_iter().take(4).collect::<Vec<_>>().join("; ")))
}
fn sycl()->Report{
    match locate(&["sycl-ls"],&[]){
        None=>report("SYCL","Not tested",vec![],"sycl-ls not detected; no Intel compiler is required just to use an existing runtime.".into()),
        Some(path)=>match run(&path,&[],8){
            Ok(output)=>{
                let rows:Vec<String>=output.lines().map(str::trim).filter(|l|l.starts_with('[')&&l.contains(']')).take(64).map(str::to_owned).collect();
                if rows.is_empty(){report("SYCL","Utility responded; devices unverified",rows,output.chars().take(1200).collect())}
                else{enumerated("SYCL",rows,"sycl-ls device list; no inference kernel tested.".into())}
            }
            Err(e)=>report("SYCL","Utility failed",vec![],e),
        }
    }
}
pub fn child_main(){
    let id=env::args().nth(2).unwrap_or_default();
    let (backend,result)=match id.as_str(){
        "vulkan"=>("Vulkan",vulkan()),
        "cuda"=>("CUDA",gpu_api(false)),
        "hip"=>("HIP",gpu_api(true)),
        _=>("Unknown",Err("Unsupported backend".into()))
    };
    let result=result.unwrap_or_else(|e|report(backend,"Probe failed",vec![],e));
    if let Ok(json)=serde_json::to_string(&result){println!("{json}");}
}
#[tauri::command]
pub async fn compute_snapshot(app:tauri::AppHandle)->Result<Vec<serde_json::Value>,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let exe=env::current_exe().map_err(|e|e.to_string())?;
        let exe=exe.to_str().ok_or("Invalid Studio executable path")?;
        let mut rows=vec![];
        for (id,label) in [("vulkan","Vulkan"),("cuda","CUDA"),("hip","HIP")]{
            // Driver libraries run in separate processes so a faulty runtime
            // cannot crash the main Studio window.
            let value=run(exe,&["--compute-probe",id],15).and_then(|s|{
                // Some drivers print diagnostics before our JSON record.
                let last=s.lines().rev().find(|l|l.starts_with('{')).ok_or("No runtime probe result")?;
                serde_json::from_str::<serde_json::Value>(last).map_err(|e|e.to_string())
            }).unwrap_or_else(|e|serde_json::json!({"backend":label,"status":"Probe failed","devices":[],"evidence":e}));
            rows.push(value);
        }
        rows.push(serde_json::to_value(sycl()).map_err(|e|e.to_string())?);
        // Probe the actual selected llama.cpp distribution independently of
        // the generic system runtime. Prebuilt DLLs can be package-local.
        let llama=(||->Result<Report,String>{
            let root=crate::checked_root(&crate::load_settings(app.clone())?.repository)?;
            let overrides=crate::dependencies::read_overrides(&app,&root)?;
            let path=if let Some(p)=overrides.get("llama"){
                std::path::Path::new(p).is_file().then(||p.clone())
            }else{locate(&["llama-server"],&crate::dependencies::llama_candidates(&root))};
            let Some(path)=path else{return Ok(report("llama.cpp package","Not tested",vec![],"No llama-server executable detected.".into()));};
            let output=run(&path,&["--list-devices"],15)?;
            let mut after=false;
            let mut devices=vec![];
            for line in output.lines(){
                let line=line.trim();
                if line.starts_with("Available devices:"){after=true;continue;}
                if after&&!line.is_empty()&&devices.len()<64{devices.push(line.chars().take(512).collect());}
            }
            Ok(report("llama.cpp package",if devices.is_empty(){"Utility responded; devices unverified"}else{"Devices enumerated"},devices,
                format!("Executable: {path}. --list-devices output (stdout): {}",output.chars().take(1600).collect::<String>())))
        })().unwrap_or_else(|e|report("llama.cpp package","Probe failed",vec![],e));
        rows.push(serde_json::to_value(llama).map_err(|e|e.to_string())?);
        rows.push(serde_json::json!({"backend":"CPU","status":"Available","devices":[],"evidence":"Native Studio process runs on this CPU; inference instruction-set compatibility not tested."}));
        Ok(rows)
    }).await.map_err(|e|e.to_string())?
}
