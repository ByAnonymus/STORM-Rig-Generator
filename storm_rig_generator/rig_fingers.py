"""Build the two IK chains per finger, then wire them to Rigify controls."""

import math

import bpy

from .rig_adapt_spine import copy_bone_props


def _clear_selection(edits):
    # Hidden bones are not covered by bpy.ops.armature.select_all.
    for bone in edits:
        if bone.select_head or bone.select_tail or bone.select:
            bone.select_head = bone.select_tail = bone.select = False


def _extrude(edits, name, offset):
    # Blender computes NORMAL from the active bone, including its roll.
    edits[name].select_tail = True
    edits.active = edits[name]
    bpy.ops.armature.extrude_move(
        ARMATURE_OT_extrude={"forked": False},
        TRANSFORM_OT_translate={"value": offset, "orient_type": "NORMAL"},
    )


def _create_finger(rig, finger, side):
    edits = rig.data.edit_bones
    org = rig.data.collections_all["ORG"]
    base = f"ORG-{finger}.{side}"
    pole = f"{finger}_ik_pole.{side}"
    visual = "VIS_" + pole
    stretch = f"{finger}_STR.{side}"
    control = f"{finger}_ik.{side}"
    hand = f"ORG-hand.{side}"

    org.is_visible = True
    _extrude(edits, base, (0, 0, -0.05))
    edits[base].select_tail = False
    _extrude(edits, base + ".001", (0, 0.025, 0))
    edits[base + ".002"].name = pole
    edits[base + ".001"].name = visual
    edits[visual].hide_select = True
    edits[pole].use_connect = False
    edits[visual].use_connect = False
    org.is_visible = False

    track = f"IK2-DT-{finger}2.{side}"
    rotation = f"IK2-ROT-{finger}2.{side}"
    copy_bone_props(track, edits[control], parent=control)
    copy_bone_props(stretch, edits[f"{finger}_master.{side}"], parent=hand)
    copy_bone_props(rotation, edits[control], parent=track)
    for chain in ("IK1", "IK2"):
        root = f"{chain}_{finger}"
        copy_bone_props(f"{root}.{side}", edits[base], parent=hand)
        copy_bone_props(f"{root}1.{side}", edits[f"ORG-{finger}1.{side}"], parent=f"{root}.{side}")
        tip_parent = f"{root}1.{side}" if chain == "IK1" else rotation
        copy_bone_props(f"{root}2.{side}", edits[f"ORG-{finger}2.{side}"], parent=tip_parent)

    _clear_selection(edits)
    edits[stretch].tail = edits[f"{finger}2.{side}"].tail
    mid = edits[f"IK2_{finger}1.{side}"]
    tip = edits[f"IK1_{finger}2.{side}"]
    mid.select_head = tip.select_head = True
    if finger != "finger0":
        bpy.ops.transform.translate(value=(0, 0, -0.00009), orient_type="NORMAL")
    mid.select_head = tip.select_head = False
    edits[pole].parent = edits[stretch]
    edits[pole].inherit_scale = "NONE"


def _add_ik(rig, owner, target, pole, length):
    ik = rig.pose.bones[owner].constraints.new("IK")
    ik.target = rig
    ik.subtarget = target
    ik.pole_target = rig
    ik.pole_subtarget = pole
    ik.pole_angle = -math.radians(90)
    ik.chain_count = length
    ik.use_stretch = False


def _configure_finger(rig, finger, side, driver_object):
    bones = rig.data.bones
    pose = rig.pose.bones
    org = rig.data.collections_all["ORG"]
    fingers = rig.data.collections_all["Fingers"]
    pole = f"{finger}_ik_pole.{side}"
    visual = "VIS_" + pole
    stretch = f"{finger}_STR.{side}"
    control = f"{finger}_ik.{side}"
    track = f"IK2-DT-{finger}2.{side}"
    rotation = f"IK2-ROT-{finger}2.{side}"
    org.assign(bones[track])
    org.assign(bones[rotation])
    for chain in ("IK1", "IK2"):
        for suffix in ("", "1", "2"):
            org.assign(bones[f"{chain}_{finger}{suffix}.{side}"])
    org.assign(bones[stretch])
    for name in ((visual, pole) if side == "L" else (pole, visual)):
        org.unassign(bones[name])
    fingers.assign(bones[pole])
    fingers.assign(bones[visual])
    pose[pole].custom_shape = bpy.data.objects.get(f"WGT-{rig.name}_RIG_!thigh_ik_target.{side}")
    pose[pole].custom_shape_scale_xyz = (0.5, 0.5, 0.5)
    pose[visual].custom_shape = bpy.data.objects.get(f"WGT-{rig.name}_RIG_VIS_!thigh_ik_pole.{side}")

    # IK1 solves the whole digit. IK2 follows the tip with a local rotation offset.
    _add_ik(rig, f"IK1_{finger}2.{side}", control, pole, 3)
    aim = pose[track].constraints.new("TRACK_TO")
    aim.target = rig
    aim.subtarget = f"IK1_{finger}2.{side}"
    aim.track_axis = "TRACK_NEGATIVE_Y"
    aim.use_target_z = True
    aim.up_axis = "UP_Z"
    rotate = pose[rotation].constraints.new("COPY_ROTATION")
    rotate.target = rig
    rotate.subtarget = control
    rotate.mix_mode = "BEFORE"
    rotate.target_space = rotate.owner_space = "LOCAL"
    _add_ik(rig, f"IK2_{finger}1.{side}", f"IK2_{finger}2.{side}", pole, 2)

    for owner, target in ((stretch, control), (visual, pole)):
        constraints = pose[owner].constraints
        follow = constraints.new("STRETCH_TO")
        follow.target = rig
        follow.subtarget = target
        follow.use_bulge_min = follow.use_bulge_max = True
        if owner == stretch:
            limit = constraints.new("LIMIT_SCALE")
            limit.use_max_y = True
            limit.max_y = 1.0
            limit.use_transform_limit = True

    for suffix in ("", "1", "2"):
        joint = f"{finger}{suffix}.{side}"
        copy = pose["ORG-" + joint].constraints.new("COPY_TRANSFORMS")
        copy.target = rig
        copy.subtarget = "IK2_" + joint
        driver = copy.driver_add("influence").driver
        driver.type = "SCRIPTED"
        driver.expression = "ik"
        var = driver.variables.new()
        var.name = "ik"
        var.type = "SINGLE_PROP"
        var.targets[0].id_type = "OBJECT"
        var.targets[0].id = driver_object
        var.targets[0].data_path = f'pose.bones["{control}"]["FK_IK"]'
    tip = pose[f"ORG-{finger}2.{side}"].constraints
    tip.remove(tip["FingerIK"])


def build_fingers(context):
    """Enter in Pose mode, return in Edit mode for root pivot creation."""
    rig = context.active_object
    digits = [(f"finger{i}", side) for side in ("L", "R") for i in range(5)]
    for finger, side in digits:
        control = rig.pose.bones[f"{finger}_ik.{side}"]
        control.lock_rotation_w = False
        control.lock_rotation = (False, False, False)
        parent = rig.pose.bones[f"MCH-{finger}_ik.parent.{side}"]
        parent.constraints["SWITCH_PARENT"].targets[0].subtarget = f"MCH-upperarm_ik_target.{side}"

    bpy.ops.object.mode_set(mode="EDIT")
    _clear_selection(rig.data.edit_bones)
    for finger, side in digits:
        _create_finger(rig, finger, side)

    bpy.ops.object.mode_set(mode="POSE")
    driver_object = bpy.data.objects[context.scene.byanon_active_storm_rig.name]
    for finger, side in digits:
        _configure_finger(rig, finger, side, driver_object)
    bpy.ops.object.mode_set(mode="EDIT")
