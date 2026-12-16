import {test} from "node:test";
import assert from "node:assert/strict";
import {planetaryEditorMarkup} from "../src/planetaryMenus.ts";
const markup=planetaryEditorMarkup();
test("seven independent disclosure popovers start closed and have matching triggers",()=>{
  for(const name of ["world","view","layers","zone","export","sources","info"]){
    assert.ok(markup.includes('aria-expanded="false" aria-controls="planet-menu-'+name+'"'));
    assert.ok(markup.includes('id="planet-menu-'+name+'" hidden'));
  }
  assert.equal((markup.match(/class="planet-menu-trigger"/g)||[]).length,7);
});
test("one copy of each operational control is retained",()=>{
  const controls=["planet-open","planet-back","planet-view","planet-sites","planet-settlement","planet-perspective","planet-wire","planet-fit","planet-focus-settlement","planet-retry","planet-layer-terrain","planet-layer-buildings","planet-layer-trees","planet-register-draft","planet-face","planet-x","planet-y","planet-lat","planet-lon","planet-go","planet-locate","planet-warning-link","planet-draft-status","planet-status-full","planet-region-warnings","planet-export-format","planet-export-scope","planet-export-save","planet-source-status","planet-source-import"];
  const classes=[...markup.matchAll(/class="([^"]+)"/g)].flatMap(m=>m[1].split(/\s+/));
  for(const name of controls)assert.equal(classes.filter(c=>c===name).length,1,name);
});
test("the viewport and status strip remain outside the menu popovers",()=>{
  assert.ok(markup.includes('</nav><div class="editor-viewport"></div><div class="planet-statusbar">'));
  assert.ok(markup.includes('class="planet-access-indicator"'));
  assert.ok(markup.includes('Local authoring status only; live server status is not checked.'));
  assert.ok(markup.includes('Release validation and publishing are not available yet.'));
});

test("EQG is selectable without claiming publication",()=>{assert.ok(markup.includes('value="eqg">EQG'));assert.ok(!markup.includes('value="eqg" disabled'));});

test("terrain drafting and adjacent navigation controls are available",()=>{
  for(const edge of ["left","right","up","down"])assert.ok(markup.includes('data-tile-edge="'+edge+'"'));
  for(const name of ["planet-terrain-drafts","planet-register-tile","planet-tile-status"])assert.ok(markup.includes(name));
});
