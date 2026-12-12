//! Native multi-material EQGT v2 / EQGZ / PFS compiler for Studio.
//! Wire layouts follow the existing Python native.py and lighting.py writers.
//! The output is a static preview archive, not an authoritative collision map.
use flate2::{write::ZlibEncoder,read::ZlibDecoder,Compression};
use std::{collections::{BTreeMap,BTreeSet},io::{Read,Write}};
const LIMIT:usize=128*1024*1024;
const DIRECTORY_CRC:u32=0x61580AC9;

fn put(out:&mut Vec<u8>,n:u32){out.extend_from_slice(&n.to_le_bytes());}
fn get(raw:&[u8],pos:usize)->Result<u32,String>{
    Ok(u32::from_le_bytes(raw.get(pos..pos.checked_add(4).ok_or("Integer overflow.")?).ok_or("Truncated integer.")?.try_into().unwrap()))
}
fn take<'a>(raw:&'a [u8],pos:&mut usize,n:usize)->Result<&'a [u8],String>{
    let end=pos.checked_add(n).ok_or("Packet length overflow.")?;
    let v=raw.get(*pos..end).ok_or("Truncated EQG source packet.")?;*pos=end;Ok(v)
}
fn word(raw:&[u8],pos:&mut usize)->Result<u32,String>{Ok(u32::from_le_bytes(take(raw,pos,4)?.try_into().unwrap()))}
fn string(out:&mut Vec<u8>,s:&str)->u32{let offset=out.len() as u32;out.extend_from_slice(s.as_bytes());out.push(0);offset}
pub fn valid_zone(zone:&str)->bool{
    !zone.is_empty()&&zone.len()<=32&&zone.as_bytes()[0].is_ascii_lowercase()&&zone.bytes().all(|b|b.is_ascii_lowercase()||b.is_ascii_digit()||b==b'_')
}
fn crc(name:&str)->u32{
    let mut value=0u32;
    for b in name.bytes().chain(std::iter::once(0)){
        value^=(b as u32)<<24;
        for _ in 0..8{value=(value<<1)^if value&0x80000000!=0{0x04c11db7}else{0};}
    }
    value
}
fn png(raw:&[u8])->Result<(),String>{
    if raw.len()<33||raw.len()>8*1024*1024||!raw.starts_with(b"\x89PNG\r\n\x1a\n")||&raw[12..16]!=b"IHDR"{return Err("Invalid EQG diffuse PNG.".into());}
    let w=u32::from_be_bytes(raw[16..20].try_into().unwrap());let h=u32::from_be_bytes(raw[20..24].try_into().unwrap());
    if w==0||h==0||w>1024||h>1024{return Err("EQG diffuse dimensions exceed limit.".into());}
    image::load_from_memory_with_format(raw,image::ImageFormat::Png).map_err(|e|format!("Diffuse PNG decode: {e}"))?;
    Ok(())
}
fn zone_payload(zone:&str)->Vec<u8>{
    let mut strings=Vec::new();let model=string(&mut strings,&format!("{zone}.ter"));let name=string(&mut strings,zone);
    let mut out=b"EQGZ".to_vec();
    for n in [1,strings.len() as u32,1,1,0,0]{put(&mut out,n);}
    out.extend(strings);put(&mut out,model);put(&mut out,0);put(&mut out,name);
    for _ in 0..6{put(&mut out,0);}put(&mut out,1f32.to_bits());out
}

fn entries(packet:&[u8],zone:&str)->Result<BTreeMap<String,Vec<u8>>,String>{
    if !valid_zone(zone){return Err("EQG zone name must start with a lowercase letter and contain only a-z, 0-9, underscore (max 32 characters).".into());}
    if packet.len()>LIMIT||!packet.starts_with(b"A3EQ"){return Err("Invalid EQG source packet.".into());}
    let mut pos=4;
    let version=word(packet,&mut pos)?;let nm=word(packet,&mut pos)?;let nv=word(packet,&mut pos)?;let nt=word(packet,&mut pos)?;
    if version!=1||nm==0||nm>512||nv==0||nv>4_000_000||nt==0||nt>2_000_000{return Err("Invalid EQG source counts.".into());}
    let mut strings=Vec::new();let mut mats=Vec::new();let mut named=BTreeMap::new();
    let diffuse=string(&mut strings,"e_TextureDiffuse0");
    let shaders=[string(&mut strings,"Opaque_MaxCB1.fx"),string(&mut strings,"Chroma_MaxC1.fx"),string(&mut strings,"Alpha_MaxC1.fx")];
    let mut texture_names:BTreeMap<[u8;32],u32>=BTreeMap::new();
    use sha2::{Digest,Sha256};
    for i in 0..nm{
        let kind=word(packet,&mut pos)? as usize;let len=word(packet,&mut pos)? as usize;
        if kind>=shaders.len(){return Err("Invalid EQG material class.".into());}
        let raw=take(packet,&mut pos,len)?;png(raw)?;
        let hash:[u8;32]=Sha256::digest(raw).into();
        let texture=if let Some(offset)=texture_names.get(&hash){*offset}else{
            let filename=format!("tex_{i:04}.png");let offset=string(&mut strings,&filename);
            named.insert(filename,raw.to_vec());texture_names.insert(hash,offset);offset
        };
        let name=string(&mut strings,&format!("mat_{i:04}"));
        for n in [i,name,shaders[kind],1,diffuse,2,texture]{put(&mut mats,n);}
    }
    let vertices=take(packet,&mut pos,nv as usize*32)?;
    let triangles=take(packet,&mut pos,nt as usize*20)?;
    if pos!=packet.len(){return Err("Unexpected EQG packet trailing data.".into());}
    for v in vertices.chunks_exact(4){
        let f=f32::from_le_bytes(v.try_into().unwrap());if !f.is_finite()||f.abs()>1e9{return Err("Invalid EQG vertex value.".into());}
    }
    for t in triangles.chunks_exact(20){
        let a=get(t,0)?;let b=get(t,4)?;let c=get(t,8)?;let mat=get(t,12)?;let flags=get(t,16)?;
        if a>=nv||b>=nv||c>=nv||mat>=nm||!matches!(flags,65536|65537){return Err("Invalid EQG triangle reference or flags.".into());}
    }
    let mut terrain=b"EQGT".to_vec();
    for n in [2,strings.len() as u32,nm,nv,nt]{put(&mut terrain,n);}
    terrain.extend(strings);terrain.extend(mats);terrain.extend_from_slice(vertices);terrain.extend_from_slice(triangles);
    named.insert(format!("{zone}.ter"),terrain);named.insert(format!("{zone}.zon"),zone_payload(zone));
    Ok(named)
}

fn pack(named:&BTreeMap<String,Vec<u8>>)->Result<Vec<u8>,String>{
    let mut dir=Vec::new();put(&mut dir,named.len() as u32);
    for name in named.keys(){put(&mut dir,name.len() as u32+1);dir.extend_from_slice(name.as_bytes());dir.push(0);}
    let mut out=vec![0;12];let mut index=Vec::new();let mut seen=BTreeSet::new();
    for (key,raw) in named.iter().map(|(name,raw)|(crc(name),raw.as_slice())).chain(std::iter::once((DIRECTORY_CRC,dir.as_slice()))){
        if raw.is_empty()||!seen.insert(key){return Err("Empty entry or PFS filename CRC collision.".into());}
        index.push((key,out.len() as u32,raw.len() as u32));
        for block in raw.chunks(8192){
            let mut encoder=ZlibEncoder::new(Vec::new(),Compression::default());encoder.write_all(block).map_err(|e|e.to_string())?;
            let compressed=encoder.finish().map_err(|e|e.to_string())?;
            put(&mut out,compressed.len() as u32);put(&mut out,block.len() as u32);out.extend(compressed);
            if out.len()>LIMIT*2{return Err("Compressed EQG exceeds budget.".into());}
        }
    }
    let offset=out.len() as u32;put(&mut out,index.len() as u32);
    index.sort_unstable_by_key(|e|e.0);
    for (key,start,size) in index{for n in [key,start,size]{put(&mut out,n);}}
    out[..4].copy_from_slice(&offset.to_le_bytes());out[4..8].copy_from_slice(b"PFS ");out[8..12].copy_from_slice(&0x20000u32.to_le_bytes());
    Ok(out)
}

// Independently walk the written directory and decompress each block, comparing
// each byte against the original named entries. No trust in writer offsets.
fn verify(raw:&[u8],named:&BTreeMap<String,Vec<u8>>)->Result<(),String>{
    if raw.get(4..8)!=Some(&b"PFS "[..])||get(raw,8)?!=0x20000{return Err("Invalid PFS header.".into());}
    let offset=get(raw,0)? as usize;let count=get(raw,offset)? as usize;
    if offset<12||count!=named.len()+1||offset.checked_add(4+count*12)!=Some(raw.len()){return Err("PFS directory mismatch.".into());}
    let mut dir=Vec::new();put(&mut dir,named.len() as u32);
    for name in named.keys(){put(&mut dir,name.len() as u32+1);dir.extend_from_slice(name.as_bytes());dir.push(0);}
    let mut expected:BTreeMap<u32,&[u8]>=named.iter().map(|(n,v)|(crc(n),v.as_slice())).collect();
    expected.insert(DIRECTORY_CRC,&dir);
    let mut ranges=Vec::new();
    for i in 0..count{
        let p=offset+4+i*12;let key=get(raw,p)?;let start=get(raw,p+4)? as usize;let len=get(raw,p+8)? as usize;
        let data=expected.remove(&key).ok_or("Unexpected PFS CRC.")?;
        if data.len()!=len||start<12||start>=offset{return Err("Invalid PFS entry.".into());}
        let mut cursor=start;let mut consumed=0;
        while consumed<len{
            let clen=get(raw,cursor)? as usize;let olen=get(raw,cursor+4)? as usize;cursor+=8;
            if clen==0||olen==0||olen>8192||olen>len-consumed||cursor.checked_add(clen).is_none_or(|end|end>offset){return Err("Invalid PFS block.".into());}
            let mut decoder=ZlibDecoder::new(&raw[cursor..cursor+clen]);let mut block=Vec::new();
            (&mut decoder).take((olen+1) as u64).read_to_end(&mut block).map_err(|e|e.to_string())?;
            if block.as_slice()!=&data[consumed..consumed+olen]||decoder.total_in()!=clen as u64{return Err("PFS round-trip mismatch.".into());}
            cursor+=clen;consumed+=olen;
        }
        ranges.push((start,cursor));
    }
    ranges.sort_unstable();
    if !expected.is_empty()||ranges.first().map(|r|r.0)!=Some(12)||ranges.last().map(|r|r.1)!=Some(offset)||ranges.windows(2).any(|w|w[0].1!=w[1].0){return Err("Invalid PFS entry ranges.".into());}
    Ok(())
}
pub fn compile(packet:&[u8],zone:&str)->Result<Vec<u8>,String>{
    let named=entries(packet,zone)?;let raw=pack(&named)?;verify(&raw,&named)?;Ok(raw)
}
#[cfg(test)]
mod tests{
    use super::*;
    use image::{DynamicImage,ImageFormat,RgbaImage};
    fn fixture()->Vec<u8>{
        let mut image=std::io::Cursor::new(Vec::new());
        DynamicImage::ImageRgba8(RgbaImage::from_pixel(2,2,image::Rgba([255,255,255,255]))).write_to(&mut image,ImageFormat::Png).unwrap();
        let png=image.into_inner();let mut packet=b"A3EQ".to_vec();
        for n in [1,2,3,2]{put(&mut packet,n);}
        for kind in [0,1]{put(&mut packet,kind);put(&mut packet,png.len() as u32);packet.extend_from_slice(&png);}
        for point in [[0f32,0.,0.],[1.,0.,0.],[0.,1.,0.]]{for f in [point[0],point[1],point[2],0.,0.,1.,0.,0.]{put(&mut packet,f.to_bits());}}
        for t in [[0,1,2,0,65536],[0,2,1,1,65537]]{for n in t{put(&mut packet,n);}}
        packet
    }
    #[test]
    fn planetary_eqg_multimaterial_roundtrip(){
        let packet=fixture();let named=entries(&packet,"gateway").unwrap();let ter=&named["gateway.ter"];
        assert_eq!(&ter[..4],b"EQGT");assert_eq!(get(ter,12).unwrap(),2);assert_eq!(get(ter,16).unwrap(),3);assert_eq!(get(ter,20).unwrap(),2);
        assert_eq!(named.len(),3); // identical diffuse PNGs deduplicated
        let arc=compile(&packet,"gateway").unwrap();verify(&arc,&named).unwrap();
        if let Some(path)=std::env::var_os("AI3D_EQG_TEST_FIXTURE"){std::fs::write(path,&arc).unwrap();}
        let mut corrupt=arc.clone();corrupt[4]=0;assert!(verify(&corrupt,&named).is_err());
        assert!(compile(&packet,"Bad Name").is_err());assert!(compile(&packet[..packet.len()-1],"gateway").is_err());
        let mut bad=packet.clone();let last=bad.len()-8;bad[last..last+4].copy_from_slice(&99u32.to_le_bytes());assert!(compile(&bad,"gateway").is_err());
    }
}
