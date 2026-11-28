# Gesture clips

Drop Mixamo `.fbx` animations here and the rig stage merges each one into the
character as an extra clip, named after the file. `brush_shoulder.fbx` becomes
a clip called `brush_shoulder`. SunRacer then plays them over the idle at
random intervals.

Nothing here is required: with no files, or no folder, the rig stage says so
and carries on with the idle alone.

## Getting them

At [mixamo.com](https://www.mixamo.com) (free Adobe account), pick an
animation and use **Download → FBX Binary (.fbx), Without Skin, 30 fps**, with
**In Place** ticked where it is offered. Without Skin keeps the file to the
motion alone. The skeleton this pipeline builds uses Mixamo's own bone names,
so the clips land without any retargeting work.

Useful ones for a station attendant: `Brushing Shoulder`, `Looking Around`,
`Weight Shift`, `Checking Watch`, a standing `Idle` variant, `Head Nod Yes`.

Rename each file to the clip name you want before dropping it in.

## Replacing the generated idle

The idle ai3d builds only rotates spine, neck and head: the arms never leave
the rest pose, so the character stands like a mannequin between gestures.
Name a real standing idle `idle.fbx` here and it is used instead, and the
generated one is not built at all. Mixamo's `Standing Idle 02 Looking` or any
plain `Idle` works. The rig stage prints which it used.

## What the merge does and does not do

- **Rotation only.** Mixamo authors at its own proportions, and copied
  translation would slide an attendant off the spot the server gave it or sink
  it through the floor.
- **Reproduces the clip's pose, not its rotation.** Mixamo rests in a T-pose
  and this rig rests with its arms down, so a clip of someone standing holds a
  large "arms down" rotation. Adding that rotation to a rig whose arms are
  already down swings them behind the back and across the body. Each bone is
  instead put where the clip puts it, and because a clip's frames are ordinary
  standing poses rather than the T-pose, that lands close to this rig's idle.
- **Only the arm chain takes the clip's angles.** An A-pose and a T-pose
  differ at the shoulder joint, so the upper arm, forearm and hand are put
  where the clip puts them, keeping only this rig's own roll about each bone.
  Every other bone -- clavicle, spine, neck, legs -- rests the same way under
  either convention, so it keeps the angle ai3d built it with and takes only
  the clip's movement. Swinging the clavicle to the clip's rest angle instead
  slings the shoulders low and reads as a slouch.
- **Drops bones this skeleton lacks.** The rig ends at the hand, so Mixamo's
  finger curves are skipped. Hand-detail gestures will not read; whole-body
  ones will.

## Licensing

The `.fbx` files are deliberately not committed (see `.gitignore`). Mixamo
content is free to use in your projects under Adobe's terms, but
redistributing the source animation files in a public repository is a
different question from using them. Keep them local unless you have checked
that.
