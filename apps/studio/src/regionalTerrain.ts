// SpaceNova's fixed Continental Gateway local terrain contract.
// Input is the original 323 x 323 signed little-endian decimetre grid,
// relative to the source datum. X east, Z south, Y up, metres.
export const DEM_SIDE=323,DEM_HALF=8050,DEM_STEP=50,HALF=8000,GRID_STEP=10;
export function sampleDem(view:DataView,x:number,z:number){
  const gx=Math.max(0,Math.min(DEM_SIDE-1,(x+DEM_HALF)/DEM_STEP));
  const gz=Math.max(0,Math.min(DEM_SIDE-1,(z+DEM_HALF)/DEM_STEP));
  const i=Math.min(DEM_SIDE-2,Math.floor(gx)),j=Math.min(DEM_SIDE-2,Math.floor(gz)),u=gx-i,v=gz-j;
  const value=(i:number,j:number)=>view.getInt16((j*DEM_SIDE+i)*2,true)/10;
  const a=value(i,j),b=value(i+1,j),c=value(i,j+1),d=value(i+1,j+1);
  return u+v<=1?a+u*(b-a)+v*(c-a):d+(1-u)*(c-d)+(1-v)*(b-d);
}
export function terrainVertex(view:DataView,x:number,z:number){
  const t=Math.max(0,Math.min(1,(Math.max(Math.abs(x),Math.abs(z))-70)/530));
  return t===0?0:sampleDem(view,x,z)*t*t*(3-2*t);
}
export function terrainHeight(view:DataView,x:number,z:number){
  const x0=Math.floor(x/GRID_STEP)*GRID_STEP,z0=Math.floor(z/GRID_STEP)*GRID_STEP;
  const u=(x-x0)/GRID_STEP,v=(z-z0)/GRID_STEP;
  const a=terrainVertex(view,x0,z0),b=terrainVertex(view,x0+GRID_STEP,z0),c=terrainVertex(view,x0,z0+GRID_STEP),d=terrainVertex(view,x0+GRID_STEP,z0+GRID_STEP);
  return u+v<=1?a+u*(b-a)+v*(c-a):d+(1-u)*(c-d)+(1-v)*(b-d);
}
function hash(a:number,b:number,salt:number){
  let h=Math.imul(a+1,0x9e3779b1)^Math.imul(b+1,0x85ebca6b)^salt;
  h=Math.imul(h^(h>>>16),0x7feb352d);h=Math.imul(h^(h>>>15),0x846ca68b);
  return ((h^(h>>>16))>>>0)/4294967296;
}
export type Tree={id:string;x:number;z:number;h:number;type:"pine"|"fir";size:number;yaw:number;width:number};
export function regionalTrees(view:DataView,cells:Uint8Array,datum:number,tiles=3,cap=12000):Tree[]{
  if(cells.length!==640000)throw Error("Invalid regional land cover.");
  if(!Number.isInteger(tiles)||tiles<0||tiles>7||!Number.isInteger(cap)||cap<0||cap>12000)throw Error("Invalid tree budget.");
  const result:Tree[]=[];
  for(let tj=-tiles;tj<=tiles;tj++)for(let ti=-tiles;ti<=tiles;ti++){
    for(let j=0;j<20;j++)for(let i=0;i<20;i++){
      const a=ti*20+i,b=tj*20+j,x=ti*500-250+i*25+3+19*hash(a,b,11),z=tj*500-250+j*25+3+19*hash(a,b,29);
      if(Math.max(Math.abs(x),Math.abs(z))<120)continue;
      if(cells[Math.floor((z+8000)/20)*800+Math.floor((x+8000)/20)]!==10||hash(a,b,41)>.85)continue;
      const h=terrainHeight(view,x,z),dx=(terrainHeight(view,x+10,z)-terrainHeight(view,x-10,z))/20,dz=(terrainHeight(view,x,z+10)-terrainHeight(view,x,z-10))/20;
      if(Math.hypot(dx,dz)>.65)continue;
      result.push({id:a+":"+b,x,z,h,type:hash(a,b,73)<(h+datum<2400?.7:.35)?"pine":"fir",size:12+hash(a,b,91)*12,yaw:hash(a,b,113)*Math.PI*2,width:.85+hash(a,b,131)*.3});
    }
  }
  return result.sort((a,b)=>Math.hypot(a.x,a.z)-Math.hypot(b.x,b.z)||a.id.localeCompare(b.id)).slice(0,cap);
}
