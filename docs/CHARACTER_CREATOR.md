# Character creator

[Character generation](CHARACTERS.md) · [Inspection and repair](CHARACTER_QA.md)

Open **Create → Characters → Character creator** in AI3D Studio. The first template is a transit attendant for Earth's forward base. The bundled character works offline with WebGL 2. No project, downloaded AI model, reference image or Blender installation is needed to edit it.

![Transit attendant in the Studio character creator](images/character-creator.png)

## Make a crew member

1. Drag on the preview to orbit and scroll to zoom. Switch between **Face** and **Full body**. The **Pose** selector chooses *Rest pose (bind pose)* or any clip the file carries; rest puts every node back to its bind transform rather than freezing the character mid-animation. A line under the preview names the file on screen and what is playing.
2. Use **Body** to adjust head size, shoulders, chest, waist and hips, arms, torso and leg length. The original head size was 100%. The new default is about 114%. Uniform colour and headset controls are here too.
3. **Eyes** zooms in on both eyes. Change eye width, lid opening, corner tilt, spacing and lid crease. Choose an iris colour and adjust the brows and hair. **Face** contains the eight original sliders and skin tones. **Randomize face** includes eye shapes and brows.
4. **Reset section** restores only the active tab. **Reset all** restores the starter. Before leaving, use **Save as new** to save an editable preset. Old presets retain face, skin, uniform and headset choices and start with the new default proportions. Presets stay in this browser or Studio profile and are lost if its local storage is cleared.
5. **Export GLB** writes a separate character with its chosen colours, visible accessories, proportions and idle loop. Studio asks for a new file and refuses to overwrite an existing one. Browsers download the file.

The transit attendant uses head and torso pivots for conversation. Walking, interchangeable clothing and lip sync are outside this template. Assigning an exported model to a SpaceNova NPC remains a separate step.

## Reuse a generated SpaceNova character

Click **Open GLB** and select an original rigged character from the SpaceNova checkout. Look in `apps/spacenova_web/priv/static/images/game/station/` for `tarek_sol.glb`, `juno_rook.glb`, `mara_venn.glb`, `sera_vale.glb` or `ilya_quill.glb`. AI3D's [image-based character pipeline](CHARACTERS.md) also produces `07_rigged.glb`. Files must be self-contained, at most 5 MiB and use the supported AI3D joint names with an idle clip.

![A SpaceNova station character in AI3D](images/station-character.png)

Adjust head size, shoulder width, neck length, torso length, arm length and hand size. **Reset** restores the imported proportions. **Export GLB** saves a variant with the adjustments applied to the rest pose and animation tracks. Studio regenerates the GLB, so node names may be normalized and textures re-encoded. Keep your original source for future edits.

The five station models have a single painted material and no facial morph targets. Their eyes cannot be edited separately. **Back to transit attendant** restores the current starter edits. Station edits are temporary until exported and are separate from starter presets.

## Development and checks

See the [Studio setup guide](../apps/studio/README.md#linux-development) for native prerequisites. From the repository root, run the following commands to test the editor.

```sh
cd apps/studio
npm install
npm run build
node --test tests/characterCreator.test.mjs
cargo test --manifest-path src-tauri/Cargo.toml character_export
npm run tauri -- dev
```

For browser-only editing, use `npm run dev` in the same folder and open the local Vite URL. To check export, set chin width to +100 and nose width to −100, choose freight orange and remove the headset. Save, reset, load and export. Reopen the GLB in a viewer and play the idle clip. The face should retain both changes throughout playback.

## Template source and rebuild

The head and hands use the [MakeHuman](https://static.makehumancommunity.org/about/license.html) base mesh and shape target data distributed with [MPFB 2.0.18](https://extensions.blender.org/add-ons/mpfb/). These data are CC0. The Blender build script reads the data directly from the archive and builds the uniform, headset, accessories and idle motion procedurally. Studio ships the resulting GLB. It does not execute or bundle the add-on code.

To rebuild the template with Blender 4.3.2, run these commands from the repository root. The script checks the archive's SHA-256 before reading it. Rebuilding replaces the bundled starter file.

```sh
curl -fL 'https://extensions.blender.org/download/sha256:c075b3e9b94b8e5556a5f03f4653602d02ea306de08126e8f55ed6dee28a2dad/add-on-mpfb-v2.0.18.zip' -o /tmp/ai3dmpfb.zip
blender -b --factory-startup --python-exit-code 1 -P tools/characters/build_transit.py -- \
  /tmp/ai3dmpfb.zip "$PWD/apps/studio/src/characters/transit.glb"
```

Keep the `Face` and `Comms` nodes, named materials and paired morph targets in sync with `appearance.ts`. Only the head and chest rotations should be animated in the starter. Keyframing facial weights in the idle clip would reset the chosen face during playback. The starter has 19,342 triangles including the headset.
