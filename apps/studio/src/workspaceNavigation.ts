// Central navigation registry. New editors belong to a category, not the sidebar.
export const groups = [
  {id:"Home",icon:"⌂",children:[]},
  {id:"Projects",icon:"▤",children:[]},
  {id:"Create",icon:"◇",children:[
    {id:"Characters",icon:"♙",detail:"Character references, models and rigging"},
    {id:"Vehicles",icon:"◇",detail:"Spacecraft and future ground or air vehicles"},
    {id:"Industrial Equipment",icon:"⚙",detail:"Tools, machinery, wearable items and props"},
    {id:"Structures",icon:"▥",detail:"Buildings, stations and modular construction"},
    {id:"Worlds",icon:"◎",detail:"Terrain, environments and scene composition"}
  ]},
  {id:"Library",icon:"▦",children:[
    {id:"Asset library",icon:"▦",detail:"Browse, import and manage reusable assets"},
    {id:"Materials",icon:"▧",detail:"Material sources and surfaces"}
  ]},
  {id:"Export",icon:"⇧",children:[
    {id:"Exports",icon:"⇧",detail:"Browse existing exported content"},
    {id:"Publishing Sources",icon:"⇪",detail:"Configure optional publishing destinations"}
  ]},
  {id:"System",icon:"⚒",children:[
    {id:"Model Hub",icon:"◈",detail:"AI models and inference assignments"},
    {id:"Job manager",icon:"≡",detail:"Generation jobs and progress"},
    {id:"Settings",icon:"⚒",detail:"Workspace, hardware and application preferences"}
  ]}
] as const;
export type GroupId=typeof groups[number]["id"];
export type ChildId=typeof groups[number]["children"][number]["id"];
// Keep established editor routes and stored asset kinds intact. Categories
// organize the tools, not the serialized project or asset schemas.
export const designerGroups = [
  {id:"Vehicles",children:[
    {id:"Spacecraft",icon:"◇",detail:"Design and assemble spacecraft"}
  ]},
  {id:"Structures",children:[
    {id:"Architecture",icon:"▥",detail:"Buildings, bases and modular kits"},
    {id:"Stations",icon:"⊙",detail:"Station structures and interiors"}
  ]}
] as const;
export type EditorId=typeof designerGroups[number]["children"][number]["id"];
export type Page=GroupId|ChildId|EditorId;
export function parentFor(page:Page):Page {
  const nested=designerGroups.find(g=>g.children.some(c=>c.id===page));
  if(nested)return nested.id;
  return groups.find(g=>g.children.some(c=>c.id===page))?.id??page;
}
export function groupFor(page:Page):GroupId {
  const parent=parentFor(page);
  const root=parentFor(parent);
  return groups.find(g=>g.id===root)?.id??"Home";
}
export function pageLabel(page:string):string {
  if(page==="Industrial Equipment")return "Equipment";
  if(page==="Exports")return "Export center";
  return page;
}
export function pageTrail(page:Page):Page[] {
  const parent=parentFor(page);
  if(parent===page)return [page];
  return [...pageTrail(parent),page];
}
