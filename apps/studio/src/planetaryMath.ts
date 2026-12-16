// Canonical geographic XYZ mapped to Three.js X,Z,-Y; no renderer dependency.
export const faces=["px","nx","py","ny","pz","nz"] as const;
export type Face=typeof faces[number];
export type Vec=[number,number,number];
export const radius=6371000;
const deg=Math.PI/180;
export function dot(a:Vec,b:Vec){return a[0]*b[0]+a[1]*b[1]+a[2]*b[2];}
export function unit(a:Vec):Vec{const n=Math.hypot(...a);return [a[0]/n,a[1]/n,a[2]/n];}
export function direction(face:Face,u:number,v:number):Vec{
  const xyz:Record<Face,Vec>={px:[1,u,v],nx:[-1,-u,v],py:[-u,1,v],ny:[u,-1,v],pz:[-v,u,1],nz:[v,u,-1]};
  const [x,y,z]=xyz[face];return unit([x,z,-y]);
}
export function angles(p:Vec){
  const [x,y,z]=unit(p);
  return {lat:Math.atan2(y,Math.hypot(x,z))/deg,lon:Math.hypot(x,z)<1e-12?0:((Math.atan2(-z,x)/deg+540)%360)-180};
}
export function geographic(lat:number,lon:number):Vec{
  if(!Number.isFinite(lat)||!Number.isFinite(lon)||lat< -90||lat>90||lon< -180||lon>180)throw Error("Latitude must be −90…90 and longitude −180…180.");
  const a=lat*deg,b=lon*deg;return unit([Math.cos(a)*Math.cos(b),Math.sin(a),-Math.cos(a)*Math.sin(b)]);
}
export function address(p:Vec,n:number):{face:Face;x:number;y:number}{
  const [x,z,negativeY]=p,y=-negativeY,m=Math.max(Math.abs(x),Math.abs(y),Math.abs(z));
  if(!Number.isFinite(m)||m===0||!Number.isInteger(n)||n<1)throw Error("Invalid geographic address.");
  let face:Face,u:number,v:number;
  if(Math.abs(x)===m){face=x>=0?"px":"nx";u=x>=0?y/m:-y/m;v=z/m;}
  else if(Math.abs(y)===m){face=y>=0?"py":"ny";u=y>=0?-x/m:x/m;v=z/m;}
  else{face=z>=0?"pz":"nz";u=y/m;v=z>=0?-x/m:x/m;}
  const cell=(t:number)=>Math.min(n-1,Math.max(0,Math.floor((t+1)*n/2)));
  return {face,x:cell(u),y:cell(v)};
}
export function zoneDirection(face:Face,n:number,x:number,y:number,u:number,v:number):Vec{
  return direction(face,2*(x+u)/n-1,2*(y+v)/n-1);
}
export function localFrame(center:Vec){
  const up=unit(center),{lon}=angles(up),l=lon*deg;
  const east:Vec=[-Math.sin(l),0,-Math.cos(l)];
  const south:Vec=[east[1]*up[2]-east[2]*up[1],east[2]*up[0]-east[0]*up[2],east[0]*up[1]-east[1]*up[0]];
  return {up,east,south};
}
// Spherical reference approximation, metres, east/up/south, centered on
// selected zone. EGM2008 heights are used as radial offsets, not ellipsoid heights.
export function localPoint(p:Vec,height:number,center:Vec):Vec{
  const frame=localFrame(center),r=radius+height;
  return [dot(p,frame.east)*r,dot(p,frame.up)*r-radius,dot(p,frame.south)*r];
}
export function lodForDistance(distance:number,maxLevel:number,current:number){
  // Hysteresis prevents repeated level swapping near zoom thresholds.
  const thresholds=[4.6,2.75,1.65];
  let level=Math.min(current,maxLevel,3);
  while(level<Math.min(maxLevel,3)&&distance<thresholds[level]*0.9)level++;
  while(level>0&&distance>thresholds[level-1]*1.1)level--;
  return level;
}

// Navigate across the four shared edges of a cube-sphere tile. A tiny
// outward sample crosses the seam without rounding back to the old face.
// These are face-relative row/column directions, not compass bearings.
export type TileAddress={face:Face;x:number;y:number};
export type TileEdge="left"|"right"|"up"|"down";
export function adjacentTile(a:TileAddress,n:number,edge:TileEdge):TileAddress{
  if(!faces.includes(a.face)||!Number.isInteger(n)||n<1||
     !Number.isInteger(a.x)||!Number.isInteger(a.y)||a.x<0||a.y<0||a.x>=n||a.y>=n)
    throw Error("Invalid tile address.");
  const offsets:Record<TileEdge,[number,number]>={left:[-1,0],right:[1,0],up:[0,-1],down:[0,1]};
  const offset=offsets[edge];if(!offset)throw Error("Invalid tile edge.");
  const [dx,dy]=offset,x=a.x+dx,y=a.y+dy;
  if(x>=0&&x<n&&y>=0&&y<n)return {face:a.face,x,y};
  const epsilon=1e-5;
  return address(zoneDirection(a.face,n,a.x,a.y,dx<0?-epsilon:dx>0?1+epsilon:.5,
    dy<0?-epsilon:dy>0?1+epsilon:.5),n);
}
