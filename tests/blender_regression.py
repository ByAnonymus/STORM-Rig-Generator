"""Run with Blender --background --factory-startup --python-exit-code 1 --python ... -- <source root> <snapshot.json>."""
import json
from pathlib import Path
import sys
from time import perf_counter

import addon_utils
import bpy

assert bpy.app.background and not bpy.data.filepath, "Use a fresh background process"
args = sys.argv[sys.argv.index("--") + 1:]
if "--face-motion" in args and "--face" not in args:
    args.append("--face")
sys.path.insert(0, str(Path(args[0]).resolve()))
import storm_rig_generator as storm


# Only the external importer interface and CloudRig metadata are simulated.
# The fixture already uses stripped names. Rigify itself runs normally.
class ImportSettings(bpy.types.PropertyGroup):
    collections: bpy.props.StringProperty()
    armatures: bpy.props.StringProperty()
    component_type: bpy.props.StringProperty()


class OBJECT_OT_remove_char_code(bpy.types.Operator):
    bl_idname = "object.remove_char_code"
    bl_label = "Already stripped"

    def execute(self, context):
        return {"FINISHED"}


def fixture(sleeves):
    data = bpy.data.armatures.new("1Demo" if "--storm1" in args else "Demo")
    source = bpy.data.objects.new(data.name, data)
    bpy.context.collection.objects.link(source)
    bpy.context.view_layer.objects.active = source
    source.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    edits = data.edit_bones

    def add(name, parent, x, y, z):
        b = edits.new(name)
        b.head = x, y, z
        b.tail = x, y, z + 0.01
        if parent:
            b.parent = edits[parent]
        return name

    add("trall", None, 0, 0, 0)
    add("demo_t0", "trall", 0, 0, 0.8)
    add("pelvis", "demo_t0", 0, 0, 1)
    add("spine", "pelvis", 0, 0.01, 1.2)
    add("spine1", "spine", 0, 0, 1.4)
    add("neck", "spine1", 0, 0, 1.6)
    add("head", "neck", 0, -0.01, 1.7)
    for side, sign in (("l ", 1), ("r ", -1)):
        add(side+"clavicle", "spine1", sign*0.03, 0, 1.52)
        add(side+"upperarm", side+"clavicle", sign*0.19, 0, 1.53)
        add(side+"forearm", side+"upperarm", sign*0.49, 0.04, 1.49)
        add(side+"hand", side+"forearm", sign*0.78, 0, 1.49)
        add(side+"thigh", "pelvis", sign*0.11, 0, 1)
        add(side+"calf", side+"thigh", sign*0.11, -0.04, 0.55)
        add(side+"foot", side+"calf", sign*0.11, 0, 0.11)
        add(side+"toe0", side+"foot", sign*0.13, -0.13, 0.04)
        for i in range(5):
            parent = side+"hand"
            for j, suffix in enumerate(("", "1", "2")):
                parent = add(f"{side}finger{i}{suffix}", parent, sign*(0.86+j*0.04),
                             (i-2)*0.02, 1.49-0.002*j*j)
        for part in (["arm", "sleeve", "foot"] if sleeves else ["arm", "foot"]):
            for i in range(1, 6 if part == "foot" else 7):
                parent = "calf" if part == "foot" else "forearm"
                add(f"{side}{part} bone0{i}", side+parent, sign*(0.3+i*0.03), 0.02, 1.42)
    if "--face" in args:
        labels = ["head1", "face01", "face02", "face03", "nose", "jaw", "upper teeth",
                  "lower teeth", "kuti_up", "kuti_down", "lip_c00", "lip_c10",
                  "tongue01", "tongue02", "tongue03", "tongue04"]
        if "--storm1" in args:
            labels.remove("lip_c00")
            labels.remove("lip_c10")
            labels.extend(f"lip{i:02}" for i in range(1, 17))
        for i, name in enumerate(labels):
            add(name, "head", 0, -0.08, 1.83 - i * 0.006)
        for side, sign in (("l", 1), ("r", -1)):
            for part, count in (("lip", 7), ("eye", 11), ("mayu", 6)):
                if "--storm1" in args and part == "lip":
                    continue
                for i in range(1, count+1):
                    add(f"{part}_{side}{i:02}", "head", sign*(0.02+i*0.002), -0.1, 1.8+i*0.001)
            for part in ("eye", "eyeup", "eyedown"):
                add(f"{part}_{side}", "head", sign*0.03, -0.1, 1.8)

    bpy.ops.object.mode_set(mode="OBJECT")
    if "--root-visibility" in args or "--hidden-root" in args:
        # XFBIN playback drives viewport visibility from the root that the
        # adapter removes from the metarig just before making the spine.
        source.pose.bones["trall"]["opacity"] = 0.0 if "--hidden-root" in args else 1.0
        driver = source.driver_add("hide_viewport").driver
        opacity = driver.variables.new()
        opacity.name = "opacity"
        opacity.type = "SINGLE_PROP"
        opacity.targets[0].id = source
        opacity.targets[0].data_path = 'pose.bones["trall"]["opacity"]'
        driver.expression = "(abs(opacity) < 0.5)"
        bpy.context.view_layer.update()
        assert source.visible_get() == ("--hidden-root" not in args)
    if "--hidden-controls" in args:
        for name in ("pelvis", "spine1"):
            storm.rig_adapt.set_pose_bone_hidden(source.pose.bones[name], True)
        data.bones["spine"].hide_select = True
    if "--solo-collection" in args:
        visible = data.collections.new("Visible import bones")
        hidden = data.collections.new("Hidden import bones")
        for bone in data.bones:
            (hidden if bone.name in {"pelvis", "spine", "spine1", "neck", "head"} else visible).assign(bone)
        visible.is_solo = True
        hidden.is_visible = False
    if "--face" in args:
        for side in ("l", "r"):
            name = "demo_t0 eye_" + side
            mesh = bpy.data.meshes.new(name)
            mesh.from_pydata([(0, 0, 0)], [], [])
            eye = bpy.data.objects.new(name, mesh)
            bpy.context.collection.objects.link(eye)
            mat = bpy.data.materials.new(name)
            mat.use_nodes = True
            mesh.materials.append(mat)
            for i in (0, 1):
                node = mat.node_tree.nodes.new("ShaderNodeMath")
                node.name = f"uvOffset{i}"
    bpy.context.scene.byanon_active_storm_armature = data
    bpy.context.scene.byanon_face_toggle = "--face" in args
    return source


def snapshot(obj):
    def target(ref):
        return getattr(ref, "name", None)

    result = {}
    for pb in obj.pose.bones:
        b = pb.bone
        result[b.name] = dict(
            parent=target(b.parent), connected=b.use_connect, deform=b.use_deform,
            collections=sorted(c.name for c in b.collections),
            rest=[round(x, 6) for row in b.matrix_local for x in row],
            length=round(b.length, 6), inherit=b.inherit_scale,
            shape=target(pb.custom_shape), shape_scale=list(pb.custom_shape_scale_xyz),
            visible=not storm.rig_adapt._pose_bone_state_owner(pb).hide,
            selected=storm.rig_adapt.is_pose_bone_selected(pb),
            shape_offset=list(pb.custom_shape_translation),
            locks=[*pb.lock_location, *pb.lock_rotation, pb.lock_rotation_w, *pb.lock_scale],
            constraints=[
                [c.name, c.type, target(getattr(c, "target", None)),
                 *[getattr(c, attr, None) for attr in (
                     "subtarget", "influence", "owner_space", "target_space",
                     "pole_subtarget", "pole_angle", "chain_count", "use_stretch",
                     "use_x", "use_y", "use_z", "mix_mode", "track_axis", "up_axis")],
                 [[t.subtarget, getattr(t, "weight", None)] for t in getattr(c, "targets", ())]]
                for c in pb.constraints],
        )
    drivers = []
    for owner in (obj, obj.data):
        if owner.animation_data:
            for curve in owner.animation_data.drivers:
                d = curve.driver
                drivers.append([owner.bl_rna.identifier, curve.data_path, curve.array_index,
                                d.type, d.expression,
                                [[v.name, v.type, target(t.id), t.data_path, t.bone_target,
                                  t.transform_type, t.transform_space]
                                 for v in d.variables for t in v.targets]])
    return dict(bones=result, drivers=sorted(drivers), mode=obj.mode,
                collections={c.name: c.is_visible for c in obj.data.collections_all},
                active=target(obj.data.bones.active))


def sample_motion(rig):
    """Sample final visual transforms after the source motion reaches the controls."""
    bpy.ops.object.mode_set(mode="OBJECT")
    result = {}
    for frame in (1, 5, 9):
        bpy.context.scene.frame_set(frame)
        result[frame] = {pb.name: [round(x, 5) for row in pb.matrix for x in row]
                         for pb in rig.pose.bones}
    return result


assert addon_utils.enable("rigify", default_set=True)
bpy.utils.register_class(ImportSettings)
bpy.utils.register_class(OBJECT_OT_remove_char_code)
bpy.types.Scene.col_prop = bpy.props.PointerProperty(type=ImportSettings)
bpy.types.PoseBone.cloudrig_component = bpy.props.PointerProperty(type=ImportSettings)
storm.register()
source = fixture("--sleeves" in args)
area = next(a for a in bpy.context.screen.areas if a.type == "VIEW_3D")
region = next(r for r in area.regions if r.type == "WINDOW")
with bpy.context.temp_override(area=area, region=region):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from animated_source import check_root_visibility, run, verify_finalized
    from face_motion import check_face_motion
    if "--animated" in args:
        state = run(storm, source, "--nla" in args, "--manual" in args, snapshot, sample_motion,
                    edges="--transfer-edges" in args)
        if "--face-motion" in args:
            check_face_motion(source, bpy.data.objects[bpy.context.scene.byanon_active_storm_rig.name])
    else:
        start = perf_counter()
        assert bpy.ops.byanon.storm_rig_adapter() == {"FINISHED"}
        print(f"ADAPTER {perf_counter()-start:.4f}s")
        check_root_visibility(source)
        rig = bpy.data.objects[bpy.context.scene.byanon_active_storm_rig.name]
        assert "root_pivot" in rig.pose.bones and "finger4_ik_pole.R" in rig.pose.bones
        state = dict(rig=snapshot(rig), source=snapshot(source))
        if "--face" in args:
            if "--face-motion" in args:
                check_face_motion(source, rig)
            assert "EYE_CTRL_PARENT" in rig.pose.bones
            for side in ("l", "r"):
                eye = bpy.data.objects["demo_t0 eye_" + side]
                assert eye.modifiers["GEO NODE"].node_group.name == "EYE_" + side.upper()
                assert eye.data.materials[0].node_tree.nodes["eye_empty_x"].attribute_name == "eye_empty_x"
        assert bpy.ops.byanon.storm_rig_bonemerge() == {"FINISHED"}
        assert state["source"] == snapshot(source)
        bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.select_all(action="DESELECT")
        bpy.context.view_layer.objects.active = source
        source.select_set(True)
        assert bpy.ops.byanon.storm_rig_unbonemerger() == {"FINISHED"}
        assert not any("BONEMERGE" in c.name for b in source.pose.bones for c in b.constraints)
        for frame, value in ((1, 0.0), (9, 0.15)):
            for name in ("l forearm", "r calf", "l finger11", "head"):
                joint = source.pose.bones[name]
                joint.rotation_mode = "XYZ"
                joint.rotation_euler.x = value
                joint.keyframe_insert(data_path="rotation_euler", frame=frame)
        source.select_set(False)
        bpy.context.view_layer.objects.active = rig
        rig.select_set(True)
        start = perf_counter()
        if "--static-only" not in args:
            assert bpy.ops.byanon.storm_rig_transfer() == {"FINISHED"}
            print(f"TRANSFER {perf_counter()-start:.4f}s")
            verify_finalized(source, rig, source.animation_data.action)
            state["transferred"] = snapshot(rig)
            state["motion"] = sample_motion(rig)
            assert state["motion"][1] != state["motion"][9], "No motion reached the rig"
    if "--hidden-controls" in args:
        assert all(storm.rig_adapt._pose_bone_state_owner(source.pose.bones[name]).hide
                   for name in ("pelvis", "spine1"))
        assert source.data.bones["spine"].hide_select
    if "--solo-collection" in args:
        assert source.data.collections["Visible import bones"].is_solo
        assert not source.data.collections["Hidden import bones"].is_visible
Path(args[1]).write_text(json.dumps(state, sort_keys=True, indent=2), encoding="utf8")
storm.unregister()
print("PASS", len(rig.pose.bones) if "--animated" not in args else len(state["transferred"]["bones"]), "bones")
