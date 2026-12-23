# Character creator

Open **Create → Characters → Character creator** in AI3D Studio. The first template is a transit attendant for Earth's forward base. The bundled character works offline with WebGL 2. No project, downloaded AI model, reference image or Blender installation is needed to edit it.

![Transit attendant in the Studio character creator](images/character-creator.png)

## Make a crew member

1. Drag on the preview to orbit and scroll to zoom. Switch between **Face** and **Full body**. Clear **Idle** to pause movement while editing.
2. Adjust the eight face sliders or choose **Randomize face**. Each slider blends between two shapes, with zero at the template's original shape. Choose a skin tone, uniform colour and optional communications headset.
3. Enter a name and choose **Save as new** before leaving. **Reset** restores the template. Choose an existing preset and press **Load** to edit a copy. Presets live in the current browser or Studio profile's local storage. They do not sync to projects or other machines. Clearing that storage removes them.
4. Choose **Export GLB**. Studio asks for a new file and refuses to overwrite an existing one. In a browser, export uses a download. The file includes the chosen colours, face weights, visible accessories and an eight-second idle loop. Pausing the preview keeps the loop in the file.

This first version uses a fixed body and suit, with rigid head and torso pivots for conversation. It has no walking skeleton, lip sync or interchangeable clothing system. Export creates a standalone model. Assigning it to a SpaceNova NPC is a separate game integration step. The [image-based character pipeline](CHARACTERS.md) remains available.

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

The head uses the [MakeHuman](https://static.makehumancommunity.org/about/license.html) base mesh and shape target data distributed with [MPFB 2.0.18](https://extensions.blender.org/add-ons/mpfb/). These data are CC0. The Blender build script reads the data directly from the archive and builds the uniform, headset, accessories and idle motion procedurally. Studio ships the resulting GLB. It does not execute or bundle the add-on code.

To rebuild the template with Blender 4.3.2, run these commands from the repository root. The script checks the archive's SHA-256 before reading it. Rebuilding replaces the bundled starter file.

```sh
curl -fL 'https://extensions.blender.org/download/sha256:c075b3e9b94b8e5556a5f03f4653602d02ea306de08126e8f55ed6dee28a2dad/add-on-mpfb-v2.0.18.zip' -o /tmp/ai3dmpfb.zip
blender -b --factory-startup --python-exit-code 1 -P tools/characters/build_transit.py -- \
  /tmp/ai3dmpfb.zip "$PWD/apps/studio/src/characters/transit.glb"
```

Keep the `Face` and `Comms` nodes, named materials and paired morph targets in sync with `appearance.ts`. Only the head and chest rotations should be animated. Keyframing facial weights in the idle clip would reset the chosen face during playback. The starter has 19,340 triangles including the headset.
