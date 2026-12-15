// Central navigation registry. New editors belong to a category, not the sidebar.
export const groups = [
  {id:"Home",icon:"⌂",children:[]},
  {id:"Projects",icon:"▤",children:[]},
  {id:"Create",icon:"◇",children:[
    {id:"Characters",icon:"♙",detail:"Character references, models and rigging"},
    {id:"Spacecraft",icon:"◇",detail:"Spacecraft design and components"},
    {id:"Industrial Equipment",icon:"⚙",detail:"Equipment, props and interactive objects"},
    {id:"Architecture",icon:"▥",detail:"Buildings and modular kits"},
    {id:"Stations",icon:"⊙",detail:"Station structures and interiors"},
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
export type Page=GroupId|ChildId;
export function groupFor(page:Page):GroupId {
  return groups.find(g=>g.id===page||g.children.some(c=>c.id===page))?.id??"Home";
}
