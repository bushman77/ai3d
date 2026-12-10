//! Cross-platform, read-only hardware inventory. No inference or GPU allocation.
use serde::Serialize;
use tauri::Manager;
use serde_json::Value;
use std::{fs, io::Read, path::Path, process::{Command, Stdio}, thread, time::{Duration, Instant}};

#[derive(Debug, Default, Serialize)]
pub struct Gpu {
    id: String,
    vendor: String,
    vendor_id: u32,
    device_id: u32,
    name: String,
    driver: Option<String>,
    dedicated_bytes: Option<u64>,
    free_dedicated_bytes: Option<u64>,
    shared_bytes: Option<u64>,
    source: String,
}
#[derive(Debug, Serialize)]
struct Drive {
    id: String,
    manufacturer: Option<String>,
    model: Option<String>,
    transport: Option<String>,
    capacity_bytes: Option<u64>,
    source: &'static str,
}
#[derive(Debug, Serialize)]
struct Volume {
    name: String,
    mount: String,
    filesystem: String,
    total_bytes: u64,
    available_bytes: u64,
    storage_hint: Option<String>,
}
#[derive(Debug, Serialize)]
struct SwapDevice {path:String, kind:&'static str, allocated_bytes:u64, used_bytes:u64}
#[cfg(target_os="linux")]
fn parse_linux_swaps(text:&str)->Result<Vec<SwapDevice>,String>{
    let mut devices=Vec::new();
    for row in text.lines().skip(1){
        let parts:Vec<_>=row.split_whitespace().collect();
        if parts.len()!=5{return Err("Invalid /proc/swaps row".into());}
        let allocated=parts[2].parse::<u64>().map_err(|e|e.to_string())?.saturating_mul(1024);
        let used=parts[3].parse::<u64>().map_err(|e|e.to_string())?.saturating_mul(1024).min(allocated);
        let path=parts[0];
        let kind=if Path::new(path).file_name().and_then(|p|p.to_str()).is_some_and(|p|p.starts_with("zram")){"compressed RAM (ZRAM)"}else{"non-ZRAM swap"};
        devices.push(SwapDevice{path:path.into(),kind,allocated_bytes:allocated,used_bytes:used});
    }
    Ok(devices)
}
#[derive(Debug, Serialize)]
struct PageFile {
    path: String,
    allocated_bytes: u64,
    used_bytes: u64,
}
#[derive(Debug, Serialize)]
struct Probe {
    name: &'static str,
    status: &'static str,
    evidence: String,
}
#[derive(Debug, Serialize)]
pub struct Hardware {
    schema: &'static str,
    captured_at_unix_ms: u64,
    os: String,
    architecture: &'static str,
    cpu: Option<String>,
    physical_cores: Option<usize>,
    logical_cores: usize,
    total_ram_bytes: u64,
    available_ram_bytes: u64,
    swap_bytes: u64,
    free_swap_bytes: u64,
    page_files: Option<Vec<PageFile>>,
    swap_devices: Option<Vec<SwapDevice>>,
    gpus: Vec<Gpu>,
    drives: Vec<Drive>,
    volumes: Vec<Volume>,
    probes: Vec<Probe>,
    warnings: Vec<String>,
}

fn vendor_name(id: u32) -> String {
    match id {
        0x10de => "NVIDIA", 0x1002 | 0x1022 => "AMD", 0x8086 => "Intel",
        0x1414 => "Microsoft", 0x1af4 => "Virtio", 0x15ad => "VMware", _ => "Unknown",
    }.into()
}
fn nonempty(s: &str) -> Option<String> {
    let v = s.trim();
    if v.is_empty() || v.eq_ignore_ascii_case("unknown") || v == "[N/A]" { None }
    else { Some(v.to_string()) }
}
fn hex(s: &str) -> Option<u32> {
    u32::from_str_radix(s.trim().trim_start_matches("0x").trim_start_matches("0X"),16).ok()
}
fn number(value: &Value) -> Option<u64> {
    value.as_u64().or_else(|| value.as_str()?.trim().parse().ok())
}
fn field(value: &Value, name: &str) -> Option<String> {
    nonempty(value.get(name)?.as_str()?)
}
fn positive(n: u64) -> Option<u64> { (n > 0).then_some(n) }

// Fixed program/arguments only. Bound duration and retained output; drain excess
// output to avoid filling the child pipe. No shell interpolation of user input.
pub(crate) fn run(program: &str, args: &[&str], seconds: u64) -> Result<String, String> {
    run_capture(program,args,seconds,&[],None).map(|(out,_)|out)
}
pub(crate) fn run_capture(program:&str,args:&[&str],seconds:u64,variables:&[(String,String)],directory:Option<&Path>)->Result<(String,String),String>{
    let mut cmd=Command::new(program);
    cmd.args(args).envs(variables.iter().map(|(k,v)|(k,v)))
        .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped());
    if let Some(dir)=directory{cmd.current_dir(dir);}
    #[cfg(windows)]{
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x08000000);
    }
    let mut child=cmd.spawn().map_err(|e|format!("{program}: {e}"))?;
    let stdout=child.stdout.take().ok_or("Missing probe stdout")?;
    let stderr=child.stderr.take().ok_or("Missing probe stderr")?;
    // Drain both pipes concurrently. A child can otherwise block on a full
    // stderr pipe while Studio is waiting for stdout.
    fn reader<R:Read+Send+'static>(mut stream:R,limit:usize)->std::sync::mpsc::Receiver<Result<(Vec<u8>,bool),std::io::Error>>{
        let (tx,rx)=std::sync::mpsc::sync_channel(1);
        thread::spawn(move||{
            let result=(||{
                let mut kept=Vec::new();let mut buf=[0u8;8192];let mut truncated=false;
                loop{
                    let n=stream.read(&mut buf)?;
                    if n==0{break;}
                    let remaining=limit.saturating_sub(kept.len());
                    kept.extend_from_slice(&buf[..n.min(remaining)]);
                    truncated|=n>remaining;
                }
                Ok((kept,truncated))
            })();
            let _=tx.send(result);
        });
        rx
    }
    let out=reader(stdout,4*1024*1024);
    let err=reader(stderr,64*1024);
    let start=Instant::now();
    let budget=Duration::from_secs(seconds);
    let status=loop{
        match child.try_wait(){
            Ok(Some(status))=>break status,
            Ok(None) if start.elapsed()<budget=>thread::sleep(Duration::from_millis(40)),
            _=>{let _=child.kill();let _=child.wait();return Err(format!("{program}: timed out or wait failed"));}
        }
    };
    // Keep the deadline even when a descendant retains an inherited pipe.
    let receive=|rx:std::sync::mpsc::Receiver<Result<(Vec<u8>,bool),std::io::Error>>|{
        rx.recv_timeout(budget.saturating_sub(start.elapsed())).map_err(|_|format!("{program}: output collection timed out"))?
            .map_err(|e|e.to_string())
    };
    let (out,overflow)=receive(out)?;
    let (err,truncated)=receive(err)?;
    let output=String::from_utf8_lossy(&out).into_owned();
    let mut diagnostic=String::from_utf8_lossy(&err).trim().to_owned();
    if truncated{diagnostic.push_str("\n[stderr truncated]");}
    if !status.success(){
        let evidence=if diagnostic.is_empty(){output.trim()}else{&diagnostic};
        let evidence:String=evidence.chars().filter(|c|!c.is_control()||*c=='\n'||*c=='\t').take(4000).collect();
        return Err(if evidence.is_empty(){format!("{program}: exit {status}")}else{format!("{program}: exit {status}\n{evidence}")});
    }
    if overflow{return Err("Probe stdout exceeds 4 MiB".into());}
    Ok((output,diagnostic))
}
fn mib(s: &str) -> Option<u64> { s.trim().parse::<u64>().ok()?.checked_mul(1024*1024) }
fn pci(s: &str) -> Option<String> {
    let mut parts=s.trim().split(':');
    let domain=hex(parts.next()?)?; let bus=hex(parts.next()?)?;
    let (slot,function)=parts.next()?.split_once('.')?;
    if parts.next().is_some() { return None; }
    Some(format!("{domain:04x}:{bus:02x}:{:02x}.{:x}",hex(slot)?,hex(function)?))
}
fn nvidia(gpus: &mut [Gpu], probes: &mut Vec<Probe>) {
    let query = "--query-gpu=pci.bus_id,pci.device_id,name,driver_version,memory.total,memory.free";
    match run("nvidia-smi", &[query, "--format=csv,noheader,nounits"], 8) {
        Ok(output) => {
            let mut matched=0;
            for line in output.lines() {
                let c:Vec<_>=line.split(',').map(str::trim).collect();
                if c.len()!=6 { continue; }
                let dev=hex(c[1]).map(|v| v>>16);
                let indices:Vec<_>=gpus.iter().enumerate().filter(|(_,g)| {
                    if g.vendor_id!=0x10de { return false; }
                    #[cfg(target_os="linux")] { pci(c[0]).as_deref()==Some(g.id.as_str()) }
                    #[cfg(not(target_os="linux"))] { dev==Some(g.device_id) }
                }).map(|(i,_)|i).collect();
                // On Windows a device-ID match alone is ambiguous for identical cards.
                // Do not attach one card's live memory to another.
                if indices.len()!=1 { continue; }
                let g=&mut gpus[indices[0]];
                g.name=c[2].into(); g.driver=nonempty(c[3]);
                g.dedicated_bytes=mib(c[4]).filter(|v|*v>0).or(g.dedicated_bytes);
                g.free_dedicated_bytes=mib(c[5]); g.source.push_str(" + nvidia-smi");
                matched+=1;
                let _=dev;
            }
            probes.push(Probe{name:"NVIDIA driver / NVML",status:"Responded",
                evidence:format!("{matched} matched adapter(s); CUDA inference is not tested")});
        }
        Err(e)=>probes.push(Probe{name:"NVIDIA driver / NVML",status:"Not verified",evidence:e}),
    }
}

#[cfg(target_os="linux")]
fn linux_gpus(warnings:&mut Vec<String>)->Vec<Gpu>{
    let path=Path::new("/sys/bus/pci/devices");
    let names=run("lspci",&["-Dnn"],5).unwrap_or_default();
    let mut out=Vec::new();
    let entries=match fs::read_dir(path) { Ok(v)=>v,Err(e)=>{warnings.push(format!("PCI inventory: {e}"));return out;} };
    for entry in entries.flatten(){
        let p=entry.path();
        let read=|key:&str| fs::read_to_string(p.join(key)).ok().map(|s|s.trim().to_string());
        let class=read("class").and_then(|s|hex(&s)).unwrap_or(0);
        if class>>16!=0x03 {continue;}
        let id=entry.file_name().to_string_lossy().into_owned();
        let ven=read("vendor").and_then(|s|hex(&s)).unwrap_or(0);
        let dev=read("device").and_then(|s|hex(&s)).unwrap_or(0);
        let name=names.lines().find_map(|l| {
            let (addr,rest)=l.split_once(' ')?;
            if addr!=id{return None;}
            let (_,description)=rest.split_once(": ")?;
            nonempty(description)
        }).unwrap_or_else(||format!("{} PCI device {:04x}",vendor_name(ven),dev));
        let driver=fs::read_link(p.join("driver")).ok()
            .and_then(|p|p.file_name().map(|s|s.to_string_lossy().into_owned()))
            .map(|module|{
                let version=fs::read_to_string(format!("/sys/module/{module}/version")).ok()
                    .and_then(|s|nonempty(&s));
                version.map(|v|format!("{module} {v}")).unwrap_or(module)
            });
        let total=read("mem_info_vram_total").and_then(|s|s.parse::<u64>().ok()).and_then(positive);
        let used=read("mem_info_vram_used").and_then(|s|s.parse::<u64>().ok());
        // On AMD APUs sysfs may describe a reserved VRAM region, not a discrete card.
        out.push(Gpu{id,vendor:vendor_name(ven),vendor_id:ven,device_id:dev,name,driver,
            dedicated_bytes:total,free_dedicated_bytes:total.zip(used).map(|(t,u)|t.saturating_sub(u)),
            shared_bytes:None,source:"Linux PCI sysfs (VRAM region if reported)".into()});
    }
    out.sort_by(|a,b|a.id.cmp(&b.id));out
}
// lsblk reports zram and legacy RAM disks as TYPE=disk. They are volatile
// memory, not model storage. Keep actual virtual-machine disks and USB drives.
#[cfg(any(target_os="linux",test))]
fn ram_block_device(name:&str)->bool{
    let name=name.rsplit('/').next().unwrap_or(name);
    ["zram","ram"].iter().any(|prefix|name.strip_prefix(*prefix)
        .is_some_and(|suffix|!suffix.is_empty() && suffix.bytes().all(|b|b.is_ascii_digit())))
}
#[cfg(target_os="linux")]
fn linux_drives(warnings:&mut Vec<String>)->Vec<Drive>{
    let result=run("lsblk",&["--json","--bytes","--nodeps","--output","NAME,PATH,TYPE,VENDOR,MODEL,SIZE,TRAN"],5)
        .and_then(|s|serde_json::from_str::<Value>(&s).map_err(|e|e.to_string()));
    let value=match result{Ok(v)=>v,Err(e)=>{warnings.push(format!("Block-device inventory: {e}"));return vec![];}};
    value["blockdevices"].as_array().into_iter().flatten()
        .filter(|d|d["type"].as_str()==Some("disk"))
        .filter(|d|!["name","path"].iter().any(|key|
            d[*key].as_str().is_some_and(ram_block_device)))
        .map(|d|Drive{id:field(d,"path").or_else(||field(d,"name")).unwrap_or_default(),
            manufacturer:field(d,"vendor"),model:field(d,"model"),transport:field(d,"tran"),
            capacity_bytes:number(&d["size"]),source:"lsblk block device"}).collect()
}
#[cfg(windows)]
fn powershell(script:&str)->Result<Value,String>{
    let root=std::env::var_os("SystemRoot").ok_or("SystemRoot unavailable")?;
    let exe=Path::new(&root).join("System32/WindowsPowerShell/v1.0/powershell.exe");
    let text=run(&exe.to_string_lossy(),&["-NoLogo","-NoProfile","-NonInteractive","-Command",script],20)?;
    serde_json::from_str(text.trim_start_matches('\u{feff}').trim()).map_err(|e|e.to_string())
}
#[cfg(windows)]
fn windows_gpus(warnings:&mut Vec<String>)->Vec<Gpu>{
    use windows::Win32::Graphics::Dxgi::{CreateDXGIFactory1, IDXGIFactory1, DXGI_ERROR_NOT_FOUND};
    let mut out=Vec::new();
    let factory:IDXGIFactory1=match unsafe{CreateDXGIFactory1()} {
        Ok(f)=>f,Err(e)=>{warnings.push(format!("DXGI factory: {e}"));return out;}
    };
    for i in 0..64 {
        let adapter=match unsafe{factory.EnumAdapters1(i)} {
            Ok(a)=>a,Err(e) if e.code()==DXGI_ERROR_NOT_FOUND=>break,
            Err(e)=>{warnings.push(format!("DXGI adapter {i}: {e}"));break;}
        };
        let d=match unsafe{adapter.GetDesc1()} {Ok(d)=>d,Err(e)=>{warnings.push(format!("DXGI description: {e}"));continue;}};
        if d.Flags & 2 != 0 {continue;} // DXGI_ADAPTER_FLAG_SOFTWARE
        let end=d.Description.iter().position(|&c|c==0).unwrap_or(d.Description.len());
        out.push(Gpu{id:format!("dxgi:{:08x}:{:08x}",d.AdapterLuid.HighPart as u32,d.AdapterLuid.LowPart),
            vendor:vendor_name(d.VendorId),vendor_id:d.VendorId,device_id:d.DeviceId,
            name:String::from_utf16_lossy(&d.Description[..end]),driver:None,
            dedicated_bytes:positive(d.DedicatedVideoMemory as u64),
            shared_bytes:positive(d.SharedSystemMemory as u64),
            free_dedicated_bytes:None,source:"Windows DXGI adapter description".into()});
    }
    // Driver evidence only: Win32_VideoController.AdapterRAM is 32-bit, so never use it.
    let script=r#"$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; ConvertTo-Json -InputObject @(Get-CimInstance Win32_VideoController | Select-Object PNPDeviceID,DriverVersion) -Compress"#;
    match powershell(script){
        Ok(v)=>for g in &mut out{
            let key=format!("VEN_{:04X}&DEV_{:04X}",g.vendor_id,g.device_id);
            let matches:Vec<_>=v.as_array().into_iter().flatten().filter(|x|
                field(x,"PNPDeviceID").is_some_and(|s|s.to_ascii_uppercase().contains(&key))).collect();
            if matches.len()==1 {g.driver=field(matches[0],"DriverVersion");}
        },
        Err(e)=>warnings.push(format!("Windows driver inventory: {e}")),
    }
    out
}
#[cfg(windows)]
fn windows_drives(warnings:&mut Vec<String>)->Vec<Drive>{
    let modern=r#"$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; ConvertTo-Json -InputObject @(Get-Disk | Sort-Object Number | ForEach-Object { [pscustomobject]@{Number=$_.Number; FriendlyName=$_.FriendlyName; Manufacturer=$_.Manufacturer; BusType=[string]$_.BusType; Size=$_.Size} }) -Compress"#;
    match powershell(modern){
        Ok(v) if v.as_array().is_some_and(|rows|!rows.is_empty()&&rows.iter().all(|d|number(&d["Number"]).is_some()))=>{
            return v.as_array().unwrap().iter().map(|d|Drive{
                id:format!(r"\\.\PHYSICALDRIVE{}",number(&d["Number"]).unwrap()),
                manufacturer:field(d,"Manufacturer"),model:field(d,"FriendlyName"),
                transport:field(d,"BusType"),capacity_bytes:number(&d["Size"]),
                source:"Windows Get-Disk (reported storage bus)"}).collect();
        }
        Ok(_)=>warnings.push("Get-Disk returned no usable disk rows; using legacy CIM interface labels.".into()),
        Err(e)=>warnings.push(format!("Get-Disk unavailable; using legacy CIM interface labels: {e}")),
    }
    let script=r#"$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; ConvertTo-Json -InputObject @(Get-CimInstance Win32_DiskDrive | Select-Object DeviceID,Manufacturer,Model,InterfaceType,Size) -Compress"#;
    match powershell(script){
        Ok(v)=>v.as_array().into_iter().flatten().map(|d|Drive{
            id:field(d,"DeviceID").unwrap_or_default(),manufacturer:field(d,"Manufacturer"),
            model:field(d,"Model"),transport:field(d,"InterfaceType"),capacity_bytes:number(&d["Size"]),
            source:"Windows CIM disk device (interface type may be generic)"}).collect(),
        Err(e)=>{warnings.push(format!("Windows disk inventory: {e}"));vec![]}
    }
}
// Never infer cloud backing from a drive letter alone.
fn storage_hint(name:&str,filesystem:&str)->Option<String>{
    let label=name.to_ascii_lowercase();
    let fs=filesystem.to_ascii_lowercase();
    if label.contains("google drive")||label.contains("googledrive")||fs.contains("drivefs")||fs.contains("google drive"){
        Some("Possible Google Drive / cloud-backed volume".into())
    }else if fs.starts_with("fuse.rclone")||fs.starts_with("fuse.gdrive"){
        Some("Possible cloud-backed volume".into())
    }else if ["cifs","smbfs","nfs","nfs4","sshfs","fuse.sshfs"].contains(&fs.as_str()){
        Some("Network filesystem".into())
    }else{None}
}
#[cfg(windows)]
fn windows_volume_hints()->std::collections::BTreeMap<String,String>{
    let script=r#"$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; ConvertTo-Json -InputObject @(Get-CimInstance Win32_LogicalDisk | Select-Object DeviceID,VolumeName,FileSystem,DriveType,ProviderName) -Compress"#;
    let mut result=std::collections::BTreeMap::new();
    if let Ok(v)=powershell(script){
        for row in v.as_array().into_iter().flatten(){
            if let Some(id)=field(row,"DeviceID"){
                let name=field(row,"VolumeName").unwrap_or_default();
                let provider=field(row,"ProviderName").unwrap_or_default();
                let fs=field(row,"FileSystem").unwrap_or_default();
                if let Some(hint)=storage_hint(&format!("{name} {provider}"),&fs)
                    .or_else(||(number(&row["DriveType"])==Some(4)).then(||"Network / mapped volume".into())){
                    result.insert(id.to_ascii_uppercase(),hint);
                }
            }
        }
    }
    result
}
#[cfg(any(windows,test))]
fn parse_page_files(value:&Value)->Result<Vec<PageFile>,String>{
    let rows=value.as_array().ok_or("Expected page file list")?;
    let mut files=Vec::new();
    let mut names=std::collections::BTreeSet::new();
    for row in rows{
        let path=field(row,"Name").ok_or("Missing page file name")?;
        if !names.insert(path.to_ascii_lowercase()){return Err("Duplicate page file entry".into());}
        let allocated=number(&row["AllocatedBaseSize"]).and_then(|v|v.checked_mul(1024*1024)).ok_or("Invalid allocated page file size")?;
        let used=number(&row["CurrentUsage"]).and_then(|v|v.checked_mul(1024*1024)).ok_or("Invalid page file usage")?;
        if used>allocated{return Err("Page file usage exceeds allocation".into());}
        files.push(PageFile{path,allocated_bytes:allocated,used_bytes:used});
    }
    page_file_totals(&files).ok_or("Page file total overflow")?;
    Ok(files)
}
#[cfg(any(windows,test))]
fn page_file_totals(files:&[PageFile])->Option<(u64,u64)>{
    files.iter().try_fold((0u64,0u64),|(allocated,used),f|Some((
        allocated.checked_add(f.allocated_bytes)?,
        used.checked_add(f.used_bytes)?)))
}
#[cfg(windows)]
fn windows_page_files(warnings:&mut Vec<String>)->Option<Vec<PageFile>>{
    let script=r#"$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; ConvertTo-Json -InputObject @(Get-CimInstance Win32_PageFileUsage | Select-Object Name,AllocatedBaseSize,CurrentUsage) -Compress"#;
    match powershell(script).and_then(|v|parse_page_files(&v)){
        Ok(files)=>Some(files),
        Err(e)=>{warnings.push(format!("Windows page file usage unavailable: {e}"));None}
    }
}
pub fn snapshot()->Hardware{
    let mut system=sysinfo::System::new();
    system.refresh_memory();system.refresh_cpu_all();
    let mut warnings=Vec::new();
    #[cfg(target_os="linux")] let (mut gpus,drives)=(linux_gpus(&mut warnings),linux_drives(&mut warnings));
    #[cfg(windows)] let (mut gpus,drives)=(windows_gpus(&mut warnings),windows_drives(&mut warnings));
    #[cfg(not(any(target_os="linux",windows)))] let (mut gpus,drives)=(Vec::<Gpu>::new(),Vec::<Drive>::new());
    #[cfg(windows)] let page_files=windows_page_files(&mut warnings);
    #[cfg(not(windows))] let page_files:Option<Vec<PageFile>>=None;
    #[cfg(windows)] let (swap_bytes,free_swap_bytes)=page_files.as_deref().and_then(page_file_totals)
        .map(|(allocated,used)|(allocated,allocated-used))
        .unwrap_or((system.total_swap(),system.free_swap()));
    #[cfg(not(windows))] let (swap_bytes,free_swap_bytes)=(system.total_swap(),system.free_swap());
    #[cfg(target_os="linux")]
    let swap_devices=match fs::read_to_string("/proc/swaps").map_err(|e|e.to_string()).and_then(|s|parse_linux_swaps(&s)){
        Ok(v)=>Some(v),Err(e)=>{warnings.push(format!("Swap devices unavailable: {e}"));None}
    };
    #[cfg(not(target_os="linux"))] let swap_devices:Option<Vec<SwapDevice>>=None;
    let mut probes=Vec::new();
    if gpus.iter().any(|g|g.vendor_id==0x10de){nvidia(&mut gpus,&mut probes);}
    for (name,evidence) in [
        ("CUDA","Requires a compatible CUDA runtime and an actual device allocation test"),
        ("ROCm / HIP","Requires supported device, runtime and an actual allocation test"),
        ("Vulkan","Requires a compute device enumeration and execution test"),
        ("SYCL","Requires a compatible runtime and device test"),
        ("CPU inference","Requires a compatible inference executable"),
    ] {
        if name=="CUDA"&&!gpus.is_empty()&&gpus.iter().all(|g|g.vendor_id!=0&&g.vendor_id!=0x10de){
            probes.push(Probe{name,status:"No NVIDIA GPU detected",evidence:"No NVIDIA adapter in the current hardware inventory; CUDA execution not tested.".into()});
        }else{probes.push(Probe{name,status:"Not tested",evidence:evidence.into()});}
    }
    let disks=sysinfo::Disks::new_with_refreshed_list();
    #[cfg(windows)] let hints=windows_volume_hints();
    let volumes=disks.list().iter().map(|d|{
        let name=d.name().to_string_lossy().into_owned();
        let mount=d.mount_point().to_string_lossy().into_owned();
        let filesystem=d.file_system().to_string_lossy().into_owned();
        #[allow(unused_mut)] let mut hint=storage_hint(&name,&filesystem);
        #[cfg(windows)]{
            if let Some(saved)=hints.get(&mount.trim_end_matches(['\\','/']).to_ascii_uppercase()){hint=Some(saved.clone());}
        }
        Volume{name,mount,filesystem,total_bytes:d.total_space(),available_bytes:d.available_space(),storage_hint:hint}
    }).collect();
    if gpus.is_empty(){warnings.push("No hardware graphics adapter was identified. This does not prove that the system has no GPU.".into());}
    Hardware{schema:"ai3d.hardware.v1",captured_at_unix_ms:std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_millis().min(u64::MAX as u128) as u64,os:sysinfo::System::long_os_version().unwrap_or_else(||std::env::consts::OS.into()),
        architecture:std::env::consts::ARCH,cpu:system.cpus().first().and_then(|c|nonempty(c.brand())),
        physical_cores:system.physical_core_count(),logical_cores:system.cpus().len(),total_ram_bytes:system.total_memory(),available_ram_bytes:system.available_memory(),
        swap_bytes,free_swap_bytes,page_files,swap_devices,gpus,drives,volumes,probes,warnings}
}
// Machine-local cache; not part of a project or repository. Only fresh probes
// may replace it. Consumers must distinguish a saved snapshot from live data.
static SNAPSHOT_LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());
fn cache_path(app:&tauri::AppHandle)->Result<std::path::PathBuf,String>{
    Ok(app.path().app_config_dir().map_err(|e|e.to_string())?.join("hardware.json"))
}
fn save_snapshot(path:&Path, hardware:&Hardware)->Result<(),String>{
    let parent=path.parent().ok_or("Missing hardware cache directory")?;
    fs::create_dir_all(parent).map_err(|e|e.to_string())?;
    let data=serde_json::to_vec_pretty(hardware).map_err(|e|e.to_string())?;
    let tmp=path.with_extension("json.tmp");
    fs::write(&tmp,data).map_err(|e|e.to_string())?;
    if let Err(e)=fs::rename(&tmp,path){
        let _=fs::remove_file(&tmp);
        return Err(e.to_string());
    }
    Ok(())
}
fn read_snapshot(path:&Path)->Result<Option<Value>,String>{
    let file=match fs::File::open(path){
        Ok(f)=>f,
        Err(e) if e.kind()==std::io::ErrorKind::NotFound=>return Ok(None),
        Err(e)=>return Err(e.to_string()),
    };
    let mut bytes=Vec::new();
    file.take(4*1024*1024+1).read_to_end(&mut bytes).map_err(|e|e.to_string())?;
    if bytes.len()>4*1024*1024{return Err("Hardware cache exceeds 4 MiB".into());}
    let value:Value=serde_json::from_slice(&bytes).map_err(|e|e.to_string())?;
    if value["schema"].as_str()!=Some("ai3d.hardware.v1")
        || value["captured_at_unix_ms"].as_u64().is_none()
        || !["gpus","drives","volumes","probes","warnings"].iter().all(|k|value[*k].is_array())
        || !["total_ram_bytes","available_ram_bytes","swap_bytes","free_swap_bytes","logical_cores"].iter().all(|k|value[*k].as_u64().is_some())
        || !["os","architecture"].iter().all(|k|value[*k].is_string()){
        return Err("Unrecognized hardware cache; refresh hardware to regenerate it.".into());
    }
    Ok(Some(value))
}
#[tauri::command]
pub fn hardware_cached(app:tauri::AppHandle)->Result<Option<Value>,String>{
    read_snapshot(&cache_path(&app)?)
}
#[tauri::command]
pub async fn hardware_snapshot(app:tauri::AppHandle)->Result<Hardware,String>{
    tauri::async_runtime::spawn_blocking(move || {
        let _guard=SNAPSHOT_LOCK.lock().map_err(|_|"Hardware snapshot lock failed")?;
        let mut hardware=snapshot();
        let persisted=cache_path(&app).and_then(|path|save_snapshot(&path,&hardware));
        if let Err(e)=persisted {
            hardware.warnings.push(format!("Hardware detected, but profile could not be saved: {e}"));
        }
        Ok(hardware)
    }).await.map_err(|e|e.to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn probe_preserves_failure_stderr_and_success_stdout(){
        #[cfg(windows)] let program=std::env::var("ComSpec").unwrap_or_else(|_|r"C:\Windows\System32\cmd.exe".into());
        #[cfg(not(windows))] let program="/bin/sh".to_owned();
        #[cfg(windows)] let fail=["/D","/C","echo missing-toolchain 1>&2 & exit /b 1"];
        #[cfg(not(windows))] let fail=["-c","printf 'missing-toolchain' >&2; exit 1"];
        let error=run(&program,&fail,5).unwrap_err();
        assert!(error.contains("missing-toolchain"),"{error}");
        #[cfg(windows)] let ok=["/D","/C","echo version-1 & echo warning 1>&2"];
        #[cfg(not(windows))] let ok=["-c","printf 'version-1'; printf 'warning' >&2"];
        let (stdout,stderr)=run_capture(&program,&ok,5,&[],None).unwrap();
        assert_eq!(stdout.trim(),"version-1");
        assert_eq!(stderr.trim(),"warning");
    }
    #[test] fn vendor_and_pci_identity(){
        assert_eq!(vendor_name(0x10de),"NVIDIA");
        assert_eq!(vendor_name(0x1002),"AMD");
        assert_eq!(vendor_name(0x8086),"Intel");
        assert_eq!(pci("00000000:01:00.0"),Some("0000:01:00.0".into()));
        assert_eq!(pci("invalid"),None);
    }
    #[test] fn saved_hardware_cache_roundtrip(){
        let dir=std::env::temp_dir().join(format!("ai3d-hardware-test-{}-{}",std::process::id(),
            std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()));
        let path=dir.join("hardware.json");
        assert!(read_snapshot(&path).unwrap().is_none());
        let mut h=Hardware{schema:"ai3d.hardware.v1",captured_at_unix_ms:1234,os:"Test OS".into(),
            architecture:"x86_64",cpu:None,physical_cores:Some(2),logical_cores:4,total_ram_bytes:16*1024*1024*1024,
            available_ram_bytes:10*1024*1024*1024,swap_bytes:0,free_swap_bytes:0,page_files:None,swap_devices:None,
            gpus:vec![],drives:vec![],volumes:vec![],probes:vec![],warnings:vec![]};
        save_snapshot(&path,&h).unwrap();
        assert_eq!(read_snapshot(&path).unwrap().unwrap()["captured_at_unix_ms"],serde_json::json!(1234));
        h.captured_at_unix_ms=2345;
        save_snapshot(&path,&h).unwrap();
        assert_eq!(read_snapshot(&path).unwrap().unwrap()["captured_at_unix_ms"],serde_json::json!(2345));
        fs::write(&path,b"{}").unwrap();
        assert!(read_snapshot(&path).is_err());
        fs::remove_dir_all(dir).unwrap();
    }
    #[cfg(target_os="linux")]
    #[test] fn linux_swap_distinguishes_zram(){
        let devices=parse_linux_swaps("Filename Type Size Used Priority\n/dev/zram0 partition 100 20 1000\n/dev/dm-0 partition 50 10 -1\n").unwrap();
        assert_eq!(devices[0].kind,"compressed RAM (ZRAM)");
        assert_eq!(devices[1].kind,"non-ZRAM swap");
        assert_eq!(devices[1].allocated_bytes-devices[1].used_bytes,40*1024);
    }
    #[test] fn aggregates_multiple_page_files(){
        let rows=serde_json::json!([
            {"Name":r"C:\pagefile.sys","AllocatedBaseSize":4096,"CurrentUsage":89},
            {"Name":r"H:\pagefile.sys","AllocatedBaseSize":32768,"CurrentUsage":58}
        ]);
        let files=parse_page_files(&rows).unwrap();
        let (allocated,used)=page_file_totals(&files).unwrap();
        assert_eq!(allocated,36*1024*1024*1024u64);
        assert_eq!(used,147*1024*1024);
        assert_eq!(allocated-used,36717*1024*1024u64);
        assert_eq!(page_file_totals(&parse_page_files(&serde_json::json!([])).unwrap()),Some((0,0)));
        assert!(parse_page_files(&serde_json::json!([{"Name":"bad","AllocatedBaseSize":1,"CurrentUsage":2}])).is_err());
        assert!(parse_page_files(&serde_json::json!([{"Name":"bad","AllocatedBaseSize":1}])).is_err());
        assert!(parse_page_files(&serde_json::json!([rows[0].clone(),rows[0].clone()])).is_err());
    }
    #[test] fn volume_hints_require_evidence(){
        assert!(storage_hint("Google Drive","FAT32").unwrap().contains("Google Drive"));
        assert!(storage_hint("Local disk","fuse.rclone").is_some());
        assert!(storage_hint("G:","NTFS").is_none());
        assert!(storage_hint("share","cifs").is_some());
    }
    #[test] fn ram_disks_are_not_storage_drives(){
        for name in ["zram0","/dev/zram12","ram0","/dev/ram15"] {
            assert!(ram_block_device(name),"{name}");
        }
        for name in ["nvme0n1","/dev/sda","vda","mmcblk0","ram","zram-backup"] {
            assert!(!ram_block_device(name),"{name}");
        }
    }
    #[test] fn memory_units_and_unknown(){
        assert_eq!(mib("6144"),Some(6*1024*1024*1024));
        assert_eq!(mib("[N/A]"),None);
        assert_eq!(number(&serde_json::json!("1099511627776")),Some(1099511627776));
        assert_eq!(positive(0),None);
    }
}
