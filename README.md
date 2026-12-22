# STORM Rig Generator

### Simplifies the creation of a Rigify rig for a STORM armature to one click

**STORM Rig Adapter** automatically transfers an existing action or playing NLA strip. It builds the rig at rest, restores the source animation, and bakes eligible controls into an action on the generated rig. It removes the temporary armature, attaches the original STORM armature to the generated rig, and leaves the rig active in Pose Mode. **Animation transfer** runs the same bake on a rig you've already generated. For a static source, the adapter generates and attaches the rig directly.

## Install or update in Blender

1. Open **Edit → Preferences → Get Extensions → Repositories** and choose **Add Remote Repository**.
2. Paste the repository URL below and add it.
3. Search for **STORM Rig Generator** and click **Install**. For an existing installation from this repository, refresh the extension list and click **Update**.

```text
https://raw.githubusercontent.com/ByAnonymus/STORM-Rig-Generator/main/storm_rig_generator/index.json
```

For **Install from Disk**, download the `storm_rig_generator_*.zip` asset from the [latest release](https://github.com/ByAnonymus/STORM-Rig-Generator/releases/latest).

Enable **Rigify** and **HydraTools** before running the adapter. **Bake Eyes** also uses the Blender XFBIN Importer.

## Repair an existing face rig

If the controls move but the face stays still, select the generated Rigify rig in Object Mode or Pose Mode. In the 3D Viewport sidebar, open **STORM Rig Manager → Repair Face Controls**. This restores missing facial constraints without rebuilding the rig or rebaking its action. New face rigs get these connections automatically in 2.1.1.

For the code map, performance notes, regression tests and local builds, see [DEVELOPMENT.md](DEVELOPMENT.md).

Based on [Rigi-All](https://github.com/hisprofile/rigi-all) by HisAnimations.
