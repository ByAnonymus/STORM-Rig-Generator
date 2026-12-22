# Working on STORM Rig Generator

Start with `storm_rig_generator/__init__.py` to see what Blender registers. The active path is Rigify. The similarly named CloudRig adapter and standalone bake module are separate files, outside this registration path. Optional physics still calls CloudRig through the main adapter. Keep the manifest ID and operator IDs stable so saved scenes and scripts continue to work.

## What runs when you click an operator

| Entry point | Code to edit | Output or side effect |
| --- | --- | --- |
| STORM Rig Manager | `Panels.py` | Scene armature pointers, face toggle and extra layer name. The physics property exists but is hidden in this panel. |
| STORM Rig Adapter | `rig_adapt.py` → `STORM_Adapt_Operator` | Calls the external character-code remover, sets the source display and STORM membership, builds a working copy and calls the generator. Animated inputs transfer automatically. Static inputs attach to the generated rig. |
| Metarig generation | `STORM_Rig_Generator` and `rigify_operators.py` | Marks chains, sets Rigify types and collections, merges the underlying skeleton, then runs Rigify. Exact selection and order matter to the chain operators. |
| Twist and stretch | `rig_limbs.py` | Aligns arms, optional sleeves and feet. Replaces copied transforms with weighted rotations and tracks. Adds the four distance probes and eight stretch drivers. |
| Finger controls | `rig_fingers.py` | Builds two IK chains per finger plus a pole, visual guide and stretch helper. Returns in Edit mode for root pivot creation. |
| Face generation | `face.py` → `FaceGenerator` | Converts STORM 1 names, builds brow, lip, jaw and eye controls, loads `blender/geo_node.blend`, and links material attributes. |
| Bonemerger | `rig_adapt.py` → `bonemerge` | Adds scale, location and rotation constraints in that order, or retargets the named constraints already on a bone. |
| Animation transfer | `STORM_Rig_Transfer` | Sets FK controls, uses `_INT` to retarget source motion, visually bakes eligible controls onto the generated rig, and attaches the source to it. |
| Unbonemerge | `STORM_Rig_Unbonemerger` | Manually removes constraints containing `BONEMERGE` on the active armature. |
| Bake eyes | `face.py` → `BakeEyes` | Reads evaluated eye attributes and writes XFBIN material keys. Uses the existing action slot, selection and frame-jump behavior. |

## Adapting an animated source

Use **STORM Rig Adapter** with the original STORM armature selected in the panel. It detects an assigned action on that object or an enabled, unmuted NLA strip. A drivers-only AnimData block or a manually posed skeleton without an action still takes the ordinary attachment path. Exit NLA Tweak Mode first, because Blender controls the action binding while a strip is being edited.

1. The adapter leaves the action bound while the importer removes character codes so Blender can update bone paths. It then looks up the source again by its normalized name.
2. `source_animation.rest_for_generation` records the original action and its slot when available, NLA and auto-key settings, frame and subframe, object transforms (including deltas), and pose channels by bone name. It disables NLA and auto-key, detaches the action, and clears transforms before the first copy. Keep source drivers and strips intact. Only temporary copies discard suspended NLA tracks.
3. The context manager restores the original channels, action and slot, then evaluates the original frame. This also runs on exceptions and cancellation. Restoration covers the source motion, not every Blender object created by a failed generation.
4. For animated inputs, activate the generated rig in Object mode and call `byanon.storm_rig_transfer`. The operator temporarily disconnects any source-to-rig Bonemerger attachment to avoid a dependency cycle during sampling. It then bakes, discards the intermediate, attaches the source to the rig and enters Pose Mode on the rig.
5. For static inputs, `_attach_static` retains the original Bonemerger behavior and finishes in Pose mode.

The automatic path uses the armature **object**, which owns Blender pose animation. Armature-data actions, drivers alone, mesh actions and material-only clips do not trigger it.

XFBIN playback can drive `hide_viewport` from the `trall` bone's opacity. The generator deletes `trall` on the metarig immediately before Make Spine, which can hide the whole copy and empty Blender's pose selection. `copy_for_generation` removes that visibility driver on the two working copies. `visible_source` temporarily suspends it on the source during generation and baking and restores the original visibility and selection lock on exit. Other drivers and constraints keep evaluating.

## How the transfer bakes

`source_animation.transfer_frames` uses the active action slot's curve range and the scene-time extents of playing NLA strips. It honors a manual action range and includes fractional clip boundaries. A manual transfer with no usable action or strip range uses the scene range.

`STORM_Rig_Transfer` uses Blender's visual pose baker for location, rotation and scale. Eligible controls are outside STORM, DEF, ORG and MCH and have no existing pose constraints or transform drivers. The operator leaves skipped controls under their regular rig evaluation during sampling so their children bake relative to the same parents they use after cleanup. Existing rig constraints and drivers remain in place.

Each successful transfer assigns a new action on the rig and keeps any previous local rig action in the file with a fake user. The source keeps its original action and NLA. The timeline frame, subframe and auto-key setting are restored. A bake failure removes the new intermediate and restores the target's previous action and attachments. Rerunning the operator also recognizes and cleans up a live `_INT` transfer from an earlier version when it connects the selected source and rig.

## Where to make common changes

- **New limb variant.** Edit the metarig setup in `STORM_Rig_Generator.execute` and the matching `bfl_byanon_OT_make*` operator. Update transfer parenting and the test fixture together. The original and controller names use different conventions, for example `l forearm` and `forearm_fk.L`.
- **Twist falloff.** The five weights live together in `configure_twists`. Arms and sleeves start at 02 and feet start at 01. Only the three distal foot bones copy Z without a damped track. Orientation and constraint targets differ for the proximal arm bones.
- **Stretch.** Change the chain tuples and the driver threshold together in `rig_limbs.py`. Both `IK` and `IK.001` use world-space Y scale and the exact expression `distance>1.001`.
- **Fingers.** Change geometry in `_create_finger` and constraint wiring in `_configure_finger`. Thumb zero skips the small joint offset. Blender computes the NORMAL orientation from the active bone. Replacing the extrusion with a world-axis offset changes the pole location.
- **Face variants.** Start with `storm1_eyes` and `storm1_lips` in `fix_symmetry`. After symmetry, `_connect_face_controls` restores Copy Transforms on the ORG parents of STORM facial outputs. Repair Face Controls runs the same function on existing rigs. The eye mesh prefix comes from the parent of the source pelvis. The eye node groups, controller objects and shader inputs must keep matching names.
- **Physics.** `physics.py` extracts chains and the generator joins CloudRig output. Check the hidden `byanon_physics_toggle` on a disposable scene with CloudRig installed. The default path skips chain metadata scans.

## Performance and behavior checks

1. Keep edit-bone indexes local to a single stable Edit session. An EditBone reference can become invalid across a mode switch, join or removal. Rebuild the name index after renaming. The underlying collection snapshot is safe because that pass renames only non-members.
2. Batch geometry before pose work. Finger creation uses one edit pass, one pose pass and a return to Edit for the root. The shared copy helper avoids starting Edit mode again for each bone. Preserve the order of parent assignments, especially tweak parents followed by extras.
3. Keep the driver path assignments in `_strip_driver_markers`, including unchanged paths. Skipping those assignments changed pole visibility and IK influence during transfer in Blender 5.3.1. Driver paths remove `!` while the Rigify UI script must preserve `!=`.
4. Transfer adds temporary constraints only to eligible controls. Ordinary Bonemerger still attaches the full set of matching bones.
5. Selection and hiding live on PoseBone in Blender 5 and Bone on older versions. Use the helpers in `rig_adapt.py`. Do not replace visibility-aware selection operators with unconditional selects without testing both visible and hidden bones.
6. The adapter clears bone hiding, selection locks and collection solo settings on its temporary armature copies before selecting chains. The source retains those settings. `--hidden-controls` and `--solo-collection` in `tests/blender_regression.py` cover both cases, and can be combined with `--animated`.
7. Run the same fixture with `--root-visibility` or `--hidden-root` to test an XFBIN-style visibility driver that starts with the source visible or hidden. Both check the source driver and the visibility of the generated rig.

## Recorded timings

Blender 5.3.1 on Windows, three runs per version per fixture, alternating the order. These are medians in seconds, excluding startup and snapshot collection. The baseline was the working tree at `32bdccf` including the two local `rigiall_props_byanon` edits. All recorded fields matched across 18 runs. Transfer timings here cover the earlier live-transfer pipeline, before the visual bake was added.

| Synthetic fixture | Adapter before → after | Speedup | Transfer before → after | Speedup |
| --- | --- | --- | --- | --- |
| Body, 639 bones | 2.199 → 1.116 | 1.97× | 0.750 → 0.201 | 3.74× |
| Face and sleeves, 983 bones | 5.098 → 2.910 | 1.75× | 1.484 → 0.340 | 4.37× |
| STORM 1 face and sleeves, 985 bones | 5.302 → 3.030 | 1.75× | 1.513 → 0.358 | 4.23× |

## Reproduce the comparison

Use a clean **second directory** for the baseline, containing the original `storm_rig_generator` package and any local changes you want to preserve. Run from the candidate repository root in PowerShell. The benchmark uses a separate factory-startup Blender process for each case and version. It does not open your current scene.

```powershell
$blender = 'C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe'
$python = Join-Path (Split-Path $blender) '5.3\python\bin\python.exe'
& $python tests/compare.py 'D:\path\to\baseline' --blender $blender --runs 3 --static-only
```

The runner uses only the Python standard library. You can run it with Blender's bundled Python if Python is missing from PATH. Choose `--case body`, `--case face` or `--case storm1` for one fixture. The last two include sleeves. Each comparison checks the snapshot against the first baseline run, then reports median wall time inside the adapter and transfer operators.

For animated input, compare manual transfer to the single-click adapter using two source roots that both include the finalized bake. The runner compares rig structure exactly and allows up to 0.002 per component in the sampled pose matrices.

```powershell
& $python tests/compare.py 'D:\path\to\baseline' --blender $blender --animated
& $python tests/compare.py 'D:\path\to\baseline' --blender $blender --nla --case body
```

`tests/animated_source.py` checks automatic and manual transfer against the same input, including a second action slot, fractional NLA boundaries, object motion, unkeyed offsets and visual pose samples after `_INT` cleanup. It tests source motion recovery on a generation exception. The edge case covers skipped constraints and drivers, a rig with an existing action, cleanup of an older intermediate, and retry after a bake failure.

```powershell
& $blender -b --factory-startup --python-exit-code 1 --python tests/blender_regression.py -- . "$env:TEMP\storm-transfer.json" --animated --manual --transfer-edges
```

Use `--face-motion` to pose 19 controls and check the evaluated vertices of a mesh weighted to the source armature. The test also removes a brow link, repairs it twice and verifies that the control works again with a single constraint.

```powershell
& $blender -b --factory-startup --python-exit-code 1 --python tests/blender_regression.py -- . "$env:TEMP\storm-face.json" --face-motion --static-only
& $blender -b --factory-startup --python-exit-code 1 --python tests/blender_regression.py -- . "$env:TEMP\storm1-face.json" --face-motion --storm1 --animated
```

To inspect a mismatch, run these commands from the candidate root. Drop `--face --sleeves` for the body case, or add `--storm1` for the older naming scheme.

```powershell
& $blender -b --factory-startup --python-exit-code 1 --python tests/blender_regression.py -- 'D:\path\to\baseline' "$env:TEMP\storm-before.json" --face --sleeves --static-only
& $blender -b --factory-startup --python-exit-code 1 --python tests/blender_regression.py -- . "$env:TEMP\storm-after.json" --face --sleeves --static-only
git diff --no-index "$env:TEMP\storm-before.json" "$env:TEMP\storm-after.json"
```

The fixtures run Blender and Rigify, supply already stripped names and stand in for external importer settings and CloudRig metadata. They compare bone names, parents, rest matrices and lengths (six decimal places), collection membership, visibility, selection, locks, widget settings, constraint order and key parameters, driver paths and variables. After repeated bonemerge and cleanup they transfer keyed source motion and sample all pose matrices on frames 1, 5 and 9 (five decimal places). They check the face node groups and eye attributes when enabled.

The baseline can emit warnings during temporary Rigify renames, including invalid driver paths. Inspect the final evaluated motion as well as the log. Matching snapshots establish equality for the recorded fields on these fixtures. They cannot establish compatibility for every imported character or Blender release.

Before publishing, try a copy of an imported character in the target Blender version. Check the panel, rig UI, pole switches, stretch, root pivot and deformed mesh. For face rigs check lip controls, eye UVs and Bake Eyes with the actual XFBIN add-on. For physics check chain generation and attachment with CloudRig. Transfer a clip and compare rig and mesh playback with the source. Save and reopen the test scene to check drivers, widgets and the baked action.

## Build the local extension

```powershell
& $blender -b --factory-startup --command extension build --source-dir storm_rig_generator --output-filepath "$env:TEMP\STORM-Rig-Generator.zip"
& $blender -b --factory-startup --command extension validate "$env:TEMP\STORM-Rig-Generator.zip"
```

Install the ZIP from disk in Blender Preferences. A local build keeps the manifest version. The remote index and release hashes belong to the published build. Update them only when releasing a new version.
