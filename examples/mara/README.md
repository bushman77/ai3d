# Mara Venn

- `prompt.txt`: the full design brief (Qwen text-to-image prompt).
- Approved front image: `approved_references/mara_body_front_approved.png`.

```bash
cd ~/ai3d
python3 -m ai3d generate --name mara_v1 \
  --image approved_references/mara_body_front_approved.png --stop-after views
# check outputs/mara_v1/01_view_*.png, then:
python3 -m ai3d generate --name mara_v1 \
  --image approved_references/mara_body_front_approved.png --resume
```

The approved image shows Mara in the jumpsuit without belt or tools. Add
equipment later as separate props attached to bones (for example the
`mixamorig:Hips` bone for a belt), not as part of the body mesh.

## Pose

The first approved reference was a full T-pose, which lifts the trapezius and
deltoids: that elevation is then built into the mesh, and no amount of rigging
brings it back down, so she reads as permanently shrugged once an idle pulls
her arms to her sides. The prompt now states the arm angle explicitly and
rejects a T-pose outright. Approve a reference whose arms hang well below
shoulder height; bind the character near the pose it will actually stand in.
