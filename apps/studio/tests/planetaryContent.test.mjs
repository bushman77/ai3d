import {test} from "node:test";
import assert from "node:assert/strict";
import {groupContentZones,zoneKey,zoneLabel} from "../src/planetaryContent.ts";
import {address,geographic} from "../src/planetaryMath.ts";
const resolve=(lat,lon,n)=>address(geographic(lat,lon),n);
const site=(id,name,latitude,longitude)=>({id,name,latitude,longitude,building_count:6,source:"fixture",digest:"0123456789abcdef"});
test("empty catalogue has no populated tiles",()=>assert.deepEqual(groupContentZones([],5,resolve),[]));
test("sites on the same tile are grouped, distinct tiles listed once",()=>{
  const a=site("gateway","Continental Gateway",45,-110);
  const b=site("annex","Annex",45.00001,-110.00001);
  const c=site("other","Other",0,0);
  const groups=groupContentZones([a,b,c],5,resolve);
  assert.equal(groups.length,2);
  const gateway=groups.find(z=>z.key==="earth/pz/L5/0/21");
  assert.ok(gateway);
  assert.deepEqual(gateway.sites.map(s=>s.id),["annex","gateway"]);
  assert.equal(zoneLabel(gateway),"Annex, Continental Gateway — earth/pz/L5/0/21");
  assert.equal(zoneKey(groups[1],5),groups[1].key);
});
test("invalid level and duplicate identifiers are rejected",()=>{
  const a=site("gateway","Continental Gateway",45,-110);
  assert.throws(()=>groupContentZones([a,a],5,resolve));
  assert.throws(()=>groupContentZones([a],11,resolve));
});
