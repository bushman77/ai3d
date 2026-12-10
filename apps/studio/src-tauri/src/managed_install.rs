//! Allowlisted portable runtime installer. No shell, global PATH changes or elevation.
use serde::{Deserialize,Serialize};
use serde_json::Value;
use sha2::{Digest,Sha256};
use std::{fs,io::{self,Read,Write},path::{Path,PathBuf},time::Duration};
const MAX_ARCHIVE:u64=100*1024*1024;
const MAX_BINARY:u64=128*1024*1024;

#[derive(Clone,Debug,PartialEq,Eq,Serialize,Deserialize)]
pub(super) struct Plan{
    pub id:String,pub tag:String,pub asset:String,pub url:String,pub bytes:u64,
    pub sha256:String,pub directory:String,
}
fn spec(id:&str,tag:&str)->Result<(&'static str,String,&'static str),String>{
    if !tag.starts_with('v')||tag.len()>64||!tag.bytes().all(|c|c.is_ascii_alphanumeric()||b".-_".contains(&c)){
        return Err("Unexpected upstream release tag".into());
    }
    let os=std::env::consts::OS;let arch=std::env::consts::ARCH;
    if !["linux","windows"].contains(&os)||!["x86_64","aarch64"].contains(&arch){return Err("No managed installer for this platform".into());}
    let cpu=if arch=="x86_64"{"amd64"}else{"arm64"};
    match id{
        "git-lfs"=>Ok(("git-lfs/git-lfs",format!("git-lfs-{os}-{cpu}-{tag}.{}",if os=="windows"{"zip"}else{"tar.gz"}),if os=="windows"{"git-lfs.exe"}else{"git-lfs"})),
        "ninja"=>Ok(("ninja-build/ninja",match (os,arch){("windows","x86_64")=>"ninja-win.zip",("windows",_)=>"ninja-winarm64.zip",("linux","x86_64")=>"ninja-linux.zip",_=>"ninja-linux-aarch64.zip"}.into(),if os=="windows"{"ninja.exe"}else{"ninja"})),
        _=>Err("No managed installer recipe for this dependency".into())
    }
}
fn client(seconds:u64)->Result<reqwest::blocking::Client,String>{
    reqwest::blocking::Client::builder().user_agent("AI3D-Studio")
        .connect_timeout(Duration::from_secs(15)).timeout(Duration::from_secs(seconds))
        .redirect(reqwest::redirect::Policy::custom(|attempt|{
            if attempt.previous().len()>=5{return attempt.error("Too many redirects");}
            let u=attempt.url();
            if u.scheme()=="https"&&u.username().is_empty()&&u.password().is_none()&&u.port_or_known_default()==Some(443)
                &&matches!(u.host_str(),Some("github.com"|"api.github.com"|"release-assets.githubusercontent.com"|"objects.githubusercontent.com")){
                attempt.follow()
            }else{attempt.error("Unexpected release redirect")}
        })).build().map_err(|e|e.to_string())
}
fn parse_plan(id:&str,base:&Path,data:&Value)->Result<Plan,String>{
    if data["draft"].as_bool()!=Some(false)||data["prerelease"].as_bool()!=Some(false){return Err("Expected a stable published release".into());}
    let tag=data["tag_name"].as_str().ok_or("Release tag missing")?;
    let (repo,asset,_)=spec(id,tag)?;
    let url=format!("https://github.com/{repo}/releases/download/{tag}/{asset}");
    let rows=data["assets"].as_array().ok_or("Release assets missing")?;
    let mut matches=rows.iter().filter(|a|a["name"].as_str()==Some(asset.as_str()));
    let row=matches.next().ok_or("No official archive for this platform")?;
    if matches.next().is_some()||row["browser_download_url"].as_str()!=Some(url.as_str()){return Err("Unexpected release asset URL or duplicate asset".into());}
    let bytes=row["size"].as_u64().filter(|n|*n>0&&*n<=MAX_ARCHIVE).ok_or("Invalid or oversized archive")?;
    let sha256=row["digest"].as_str().and_then(|s|s.strip_prefix("sha256:"))
        .filter(|s|s.len()==64&&s.bytes().all(|c|c.is_ascii_hexdigit()))
        .ok_or("Publisher SHA-256 digest unavailable; refusing unverified installation")?.to_ascii_lowercase();
    let directory=base.join(format!("ai3d-{id}-{tag}")).to_str().ok_or("Installation path is not valid UTF-8")?.to_owned();
    Ok(Plan{id:id.into(),tag:tag.into(),asset,url,bytes,sha256,directory})
}
pub(super) fn plan(id:&str,base:&Path)->Result<Plan,String>{
    let (repo,_,_)=spec(id,"v0")?;
    let response=client(30)?.get(format!("https://api.github.com/repos/{repo}/releases/latest"))
        .header("Accept","application/vnd.github+json").send().and_then(|r|r.error_for_status()).map_err(|e|e.to_string())?;
    let mut bytes=Vec::new();response.take(4*1024*1024+1).read_to_end(&mut bytes).map_err(|e|e.to_string())?;
    if bytes.len()>4*1024*1024{return Err("Release metadata exceeds 4 MiB".into());}
    let data:Value=serde_json::from_slice(&bytes).map_err(|e|e.to_string())?;
    parse_plan(id,base,&data)
}
fn copy_binary(mut input:impl Read,dest:&Path,size:u64)->Result<(),String>{
    if size==0||size>MAX_BINARY{return Err("Invalid executable size in archive".into());}
    let mut out=fs::OpenOptions::new().write(true).create_new(true).open(dest).map_err(|e|e.to_string())?;
    let written=io::copy(&mut input.by_ref().take(size+1),&mut out).map_err(|e|e.to_string())?;
    if written!=size{return Err("Archive executable size mismatch".into());}
    out.flush().map_err(|e|e.to_string())?;
    #[cfg(unix)]{
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(dest,fs::Permissions::from_mode(0o755)).map_err(|e|e.to_string())?;
    }
    Ok(())
}
fn unpack(archive:&Path,asset:&str,name:&str,dest:&Path)->Result<(),String>{
    let file=fs::File::open(archive).map_err(|e|e.to_string())?;
    let mut found=false;
    if asset.ends_with(".zip"){
        let mut zip=zip::ZipArchive::new(file).map_err(|e|e.to_string())?;
        if zip.len()>4096{return Err("Archive contains too many entries".into());}
        for i in 0..zip.len(){
            let entry=zip.by_index(i).map_err(|e|e.to_string())?;
            let matched=entry.enclosed_name().as_deref().and_then(Path::file_name).and_then(|n|n.to_str())==Some(name);
            if !matched{continue;}
            if found||!entry.is_file()||entry.unix_mode().is_some_and(|mode|mode&0o170000!=0&&mode&0o170000!=0o100000){return Err("Unexpected or duplicate executable in ZIP".into());}
            let size=entry.size();copy_binary(entry,dest,size)?;found=true;
        }
    }else if asset.ends_with(".tar.gz"){
        // Limit decompressed stream as well as downloaded archive and binary.
        let mut tar=tar::Archive::new(flate2::read::GzDecoder::new(file).take(MAX_BINARY*2));
        for (i,entry) in tar.entries().map_err(|e|e.to_string())?.enumerate(){
            if i>=4096{return Err("Archive contains too many entries".into());}
            let entry=entry.map_err(|e|e.to_string())?;
            let matched=entry.path().map_err(|e|e.to_string())?.file_name().and_then(|n|n.to_str())==Some(name);
            if !matched{continue;}
            if found||!entry.header().entry_type().is_file(){return Err("Unexpected or duplicate executable in TAR".into());}
            let size=entry.size();copy_binary(entry,dest,size)?;found=true;
        }
    }else{return Err("Unsupported archive format".into());}
    if !found{return Err("Expected executable not present in official archive".into());}
    Ok(())
}
pub(super) fn install(plan:&Plan)->Result<(PathBuf,String),String>{
    let (_,_,name)=spec(&plan.id,&plan.tag)?;
    let target=PathBuf::from(&plan.directory);
    let base=target.parent().ok_or("Missing installation parent")?;
    fs::create_dir_all(base).map_err(|e|e.to_string())?;
    if target.exists(){return Err(format!("Managed version directory already exists: {}. Locate its executable or choose another destination.",target.display()));}
    let staging=tempfile::Builder::new().prefix(".ai3d-install-").tempdir_in(base).map_err(|e|e.to_string())?;
    let archive=staging.path().join("download");
    let mut response=client(180)?.get(&plan.url).send().and_then(|r|r.error_for_status()).map_err(|e|e.to_string())?;
    let mut out=fs::File::create(&archive).map_err(|e|e.to_string())?;
    let mut hash=Sha256::new();let mut total=0u64;let mut buffer=[0u8;65536];
    loop{
        let n=response.read(&mut buffer).map_err(|e|e.to_string())?;
        if n==0{break;}
        total+=n as u64;
        if total>plan.bytes||total>MAX_ARCHIVE{return Err("Download exceeds confirmed size".into());}
        hash.update(&buffer[..n]);out.write_all(&buffer[..n]).map_err(|e|e.to_string())?;
    }
    out.sync_all().map_err(|e|e.to_string())?;drop(out);
    if total!=plan.bytes||format!("{:x}",hash.finalize())!=plan.sha256{return Err("Release size or SHA-256 mismatch; nothing installed".into());}
    let payload=staging.path().join("payload");fs::create_dir(&payload).map_err(|e|e.to_string())?;
    let exe=payload.join(name);unpack(&archive,&plan.asset,name,&exe)?;
    let args=if plan.id=="git-lfs"{["version"]}else{["--version"]};
    let (stdout,stderr)=crate::hardware::run_capture(exe.to_str().ok_or("Invalid executable path")?,&args,10,&[],Some(&payload))?;
    let version=if stdout.trim().is_empty(){stderr}else{stdout};
    let version=version.lines().map(str::trim).find(|l|if plan.id=="git-lfs"{l.starts_with("git-lfs/")}else{l.starts_with(|c:char|c.is_ascii_digit())}).ok_or("Installed executable did not report expected version")?.to_owned();
    if target.exists(){return Err("Installation directory appeared during download; refusing overwrite".into());}
    fs::write(payload.join("ai3d-install.json"),serde_json::to_vec_pretty(plan).map_err(|e|e.to_string())?).map_err(|e|e.to_string())?;
    fs::rename(&payload,&target).map_err(|e|e.to_string())?;
    Ok((target.join(name),version))
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test] fn rejects_untrusted_or_unverified_release(){
        if spec("git-lfs","v1.2.3").is_err(){return;}
        let (repo,asset,_)=spec("git-lfs","v1.2.3").unwrap();
        let url=format!("https://github.com/{repo}/releases/download/v1.2.3/{asset}");
        let mut data=serde_json::json!({"draft":false,"prerelease":false,"tag_name":"v1.2.3","assets":[{"name":asset,"browser_download_url":url,"size":10,"digest":format!("sha256:{}","a".repeat(64))}]});
        let root=std::env::temp_dir();assert!(parse_plan("git-lfs",&root,&data).is_ok());
        data["assets"][0]["digest"]=Value::Null;assert!(parse_plan("git-lfs",&root,&data).is_err());
        data["assets"][0]["digest"]=serde_json::json!(format!("sha256:{}","a".repeat(64)));
        data["assets"][0]["browser_download_url"]=serde_json::json!("https://example.com/bad.zip");
        assert!(parse_plan("git-lfs",&root,&data).is_err());
        assert!(spec("python","v1").is_err());assert!(spec("ninja","v../escape").is_err());
    }
    #[test] fn bounded_binary_copy_refuses_overwrite_and_size_mismatch(){
        let dir=tempfile::tempdir().unwrap();let path=dir.path().join("binary");
        assert!(copy_binary(&b"abc"[..],&path,3).is_ok());
        assert!(copy_binary(&b"xyz"[..],&path,3).is_err());
        assert_eq!(fs::read(&path).unwrap(),b"abc");
        assert!(copy_binary(&b"abc"[..],&dir.path().join("bad"),2).is_err());
    }
}
