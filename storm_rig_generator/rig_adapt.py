import math
import re
from contextlib import closing

import bpy
from bpy_extras import anim_utils

from .source_animation import (
    _TRANSFORMS, _set_channels, _snapshot, copy_for_generation, rest_for_generation, transfer_frames,
    visible_source,
)
from .rig_adapt_spine import copy_bone_props
from .physics import physics_generate
from .rig_fingers import build_fingers
from .rig_limbs import align_twists, configure_twists, create_stretch_bones, configure_stretch

mode = bpy.ops.object.mode_set

def _pose_bone_state_owner(pose_bone):
    """Selection and pose visibility moved from Bone to PoseBone in Blender 5.0."""
    return pose_bone if bpy.app.version >= (5, 0, 0) else pose_bone.bone

def set_pose_bone_selected(pose_bone, selected):
    _pose_bone_state_owner(pose_bone).select = selected

def is_pose_bone_selected(pose_bone):
    return _pose_bone_state_owner(pose_bone).select

def set_pose_bone_hidden(pose_bone, hidden):
    _pose_bone_state_owner(pose_bone).hide = hidden


def _show_generation_bones(obj):
    """Let the chain operators select bones on a temporary armature copy."""
    for collection in obj.data.collections_all:
        collection.is_solo = False
        collection.is_visible = True
    for bone in obj.pose.bones:
        set_pose_bone_hidden(bone, False)
        bone.bone.hide_select = False


def isolate(context: bpy.types.Context, object):
    [obj.select_set(False) for obj in bpy.data.objects]
    object.select_set(True)
    context.view_layer.objects.active = object

def stretch_driver(driver, legs = False, side = "L"):
    driver.type = 'SCRIPTED'
    driver.expression = "1 if stretch != 0 else 0"
    var = driver.variables.new()
    var.name = "stretch"
    var.type = "SINGLE_PROP"
    var.targets[0].id_type = "OBJECT"
    var.targets[0].id = bpy.data.objects[bpy.context.scene.byanon_active_storm_rig.name]
    if legs:
        var.targets[0].data_path = f'pose.bones["thigh_parent.{side}"]["IK_Stretch"]'
    else:
        var.targets[0].data_path = f'pose.bones["upperarm_parent.{side}"]["IK_Stretch"]'
def set_parents():
    bone_names = []
    bpy.ops.object.mode_set(mode='POSE')
    for i in bpy.context.active_object.data.bones:
        if bpy.app.version[0] < 4:
            if i.layers[0]:
                bone_names.append(i.name)
        else:
            if i in bpy.context.active_object.data.collections_all["underlying"].bones_recursive:
                bone_names.append(i.name)
    bpy.ops.object.mode_set(mode='EDIT')
    unparented = []
    for i in bone_names:
        if i.startswith("r "):
            parent_bone = "CR_"+i.removeprefix("r ").removesuffix(".001") + ".R"
        elif i.startswith("l "):
            parent_bone = "CR_"+i.removeprefix("l ").removesuffix(".001") + ".L"
        else:
            parent_bone = "CR_"+i.removesuffix(".001")
        if bpy.context.active_object.data.edit_bones.get(parent_bone):
            bpy.context.active_object.data.edit_bones[i].parent = bpy.context.active_object.data.edit_bones[parent_bone]
        else:
            unparented.append(i)
    for i in unparented:
        bpy.context.active_object.data.edit_bones[i].parent = None
        if "r " in i:
            parent_bone = "DEF-"+i.removeprefix("r ").removesuffix(".001") + ".R"
            if bool(bpy.context.active_object.data.edit_bones.get(parent_bone)) == False:
                parent_bone = "DEF-"+i.removesuffix(".001")
        elif "l " in i:
            parent_bone = "DEF-"+i.removeprefix("l ").removesuffix(".001") + ".L"
            if bool(bpy.context.active_object.data.edit_bones.get(parent_bone)) == False:
                parent_bone = "DEF-"+i.removesuffix(".001")
        elif i == "trall":
            parent_bone = "root"
        elif i.endswith("t0"):
            parent_bone = "pelvis"
        else:
            parent_bone = "DEF-"+i.removesuffix(".001")
        if bpy.context.active_object.data.edit_bones.get(parent_bone):
            bpy.context.active_object.data.edit_bones[i].parent = bpy.context.active_object.data.edit_bones[parent_bone]        
        
        # con = bpy.context.active_object.pose.bones[i].constraints.new('COPY_SCALE')
        # con.name = "Copy Scale Parent"
        # con.target = bpy.context.active_object
        # con.subtarget = parent_bone
    bpy.ops.object.mode_set(mode='POSE')
_CONTROL_NAMES = frozenset({
    "hand_ik.L", "clavicle.L", "upperarm_ik.L", "thigh_ik.L", "foot_ik.L", "toe0_ik.L",
    "hand_ik.R", "clavicle.R", "upperarm_ik.R", "thigh_ik.R", "foot_ik.R", "toe0_ik.R",
    "head", "neck", "torso", "chest",
})
_TRANSFER_EXCLUDED = frozenset({"STORM", "DEF", "ORG", "MCH"})
_BONEMERGE_TYPES = {
    "BONEMERGE-ATTACH-SCALE": "COPY_SCALE",
    "BONEMERGE-ATTACH-LOC": "COPY_LOCATION",
    "BONEMERGE-ATTACH-ROT": "COPY_ROTATION",
}


def _remove_bonemerge(bone):
    for constraint in tuple(bone.constraints):
        if "BONEMERGE" in constraint.name:
            bone.constraints.remove(constraint)


def _exclude_from_transfer(bone):
    if bpy.app.version[0] < 4:
        return any(bone.layers[index] for index in (0, 29, 30, 31))
    return any(col.name in _TRANSFER_EXCLUDED for col in bone.collections)


def bonemerge(i, obj, **kwargs):
    """Attach matching pose bones, reusing the original three named constraints."""
    only_first = kwargs.get("only_1_layer", False)
    only_controls = kwargs.get("only_in_list", False)
    targets = obj.pose.bones
    for bone in i.pose.bones:
        name = bone.name
        if not targets.get(name):
            print("NOT FOUND:", name)
            continue
        if only_first:
            if bpy.app.version[0] < 4:
                if not bone.bone.layers[0]:
                    continue
            elif "STORM" not in bone.bone.collections:
                continue
        elif only_controls and name not in _CONTROL_NAMES:
            continue

        for key in _BONEMERGE_TYPES:
            _set_bonemerge_constraint(bone, obj, key, bone.constraints.get(key))


def _set_bonemerge_constraint(bone, target, name, constraint=None):
    if constraint is None:
        constraint = bone.constraints.new(_BONEMERGE_TYPES[name])
        constraint.name = name
    constraint.target = target
    constraint.subtarget = bone.name
    return constraint


def _reparent_generated_bones(rig):
    """Keep parent assignment order, including tweak before extra overrides.

    EditBone lookup by name can scan a linked list. This index is valid only
    during this pass, which never adds, removes or renames an edit bone.
    """
    edits = {bone.name: bone for bone in rig.data.edit_bones}
    underlying = []
    org_twists = []
    disconnect = []
    originals = []
    for bone in rig.data.bones:
        name = bone.name
        if "underlying" in bone.collections:
            underlying.append(name)
        elif " bone" in name:
            if "ORG" in name:
                org_twists.append((name, bone.parent.name))
            elif "DEF" not in name:
                edits[name].parent = edits.get(name.replace("!", "ORG-"))
        if "MCH" not in name:
            disconnect.append(name)
        if name.startswith("ORG-"):
            originals.append(name)

    for name, parent in org_twists:
        edits[name].parent = edits.get("DEF-" + parent.removeprefix("ORG-!").removeprefix("ORG-"))
    for prefix, suffix in (("", "_tweak"), ("!", "")):
        for name in underlying:
            left = prefix + name.removeprefix("l ") + suffix + ".L"
            right = prefix + name.removeprefix("r ") + suffix + ".R"
            parent = edits.get(left) or edits.get(right)
            if parent:
                edits[name].parent = parent
    for name in disconnect:
        print("bone_to_remove_connect: ", name)
        edits[name].use_connect = False
    for name in originals:
        constraints = rig.pose.bones[name].constraints
        copy = constraints.get("Copy Transforms")
        if copy and copy.subtarget == name.replace("ORG-", "!"):
            constraints.remove(copy)


def _strip_bone_markers(bones):
    # Live lookup matters here: a previous rename can claim the same name.
    for bone in bones:
        if "!" in bone.name:
            name = bone.name.replace("!", "")
            if not bones.get(name) and "Extras" not in bone.collections:
                bone.name = name


def _strip_driver_markers(rig):
    """Reassign even unchanged paths to refresh Rigify drivers after renames."""
    for owner in (rig, rig.data):
        if not owner.animation_data:
            continue
        for curve in owner.animation_data.drivers:
            for variable in curve.driver.variables:
                for target in variable.targets:
                    target.data_path = target.data_path.replace("!", "")
            curve.data_path = curve.data_path.replace("!", "")


class STORM_Adapt_Operator(bpy.types.Operator):
    bl_idname = "byanon.storm_rig_adapter"
    bl_label = "STORM Rig Adapter"
    bl_description = "Generate a STORM rig and automatically transfer existing source animation"
    bl_options = {"UNDO"}

    def execute(self, context):
        scene = context.scene
        source = bpy.data.objects[scene.byanon_active_storm_armature.name]
        if source.animation_data and source.animation_data.use_tweak_mode:
            self.report({"ERROR"}, "Exit NLA Tweak Mode before generating the rig.")
            return {"CANCELLED"}

        scene.col_prop.collections = source.users_collection[0].name
        scene.col_prop.armatures = scene.byanon_active_storm_armature.name
        context.view_layer.objects.active = source
        source["is_storm1"] = source.name.startswith("1")
        # Keep the action assigned during any importer-driven bone renames.
        bpy.ops.object.remove_char_code()
        source = bpy.data.objects[scene.byanon_active_storm_armature.name]
        with rest_for_generation(context, source) as animated, visible_source(context, source):
            if "FINISHED" not in self._generate(context, source):
                return {"CANCELLED"}

        if animated:
            # The transfer operator attaches the source after baking.
            mode(mode="OBJECT")
            rig = bpy.data.objects[scene.byanon_active_storm_rig.name]
            context.view_layer.objects.active = rig
            rig.select_set(True)
            return bpy.ops.byanon.storm_rig_transfer()

        return self._attach_static(context, source)

    def _generate(self, context, source):
        source.select_set(True)
        context.view_layer.objects.active = source
        bpy.ops.object.mode_set(mode="POSE")
        for bone in source.pose.bones:
            set_pose_bone_selected(bone, True)
        bpy.ops.transform.bbone_resize(value=(.01, .01, .01))
        for bone in source.pose.bones:
            set_pose_bone_selected(bone, False)
        mode(mode="EDIT")
        for bone in source.data.edit_bones:
            bone.length = 0.001
        mode(mode="OBJECT")

        context.view_layer.objects.active = None
        if bpy.app.version[0] > 3:
            armature = source.data
            if armature.collections_all.get("STORM") is None:
                armature.collections.new("STORM")
            for bone in source.pose.bones:
                armature.collections_all["STORM"].assign(bone)
        for obj in context.view_layer.objects:
            obj.select_set(False)  # Deselect each object
        new_object = copy_for_generation(source)
        new_object.name = context.scene.byanon_active_storm_armature.name + "_RIG"
        context.collection.objects.link(new_object)
        new_armature = new_object.data.id_data.copy()
        new_armature.name = new_object.name
        new_object.data = new_armature
        new_armature.display_type = 'OCTAHEDRAL'
        try:
            _show_generation_bones(new_object)
            new_object.select_set(True)
            context.view_layer.objects.active = new_object
            bpy.ops.object.mode_set(mode='EDIT', toggle=False)
            return bpy.ops.byanon.storm_rig_generator()
        finally:
            if context.object == new_object and new_object.mode != 'OBJECT' and mode.poll():
                mode(mode='OBJECT')
            bpy.data.objects.remove(new_object)
            bpy.data.armatures.remove(new_armature)

    def _attach_static(self, context, source):
        """Keep the existing attachment and final Pose mode for static imports."""
        new_object = source.copy()
        context.collection.objects.link(new_object)
        new_armature = new_object.data.copy()
        new_object.data = new_armature
        bpy.data.armatures.remove(new_armature)
        result = bpy.ops.byanon.storm_rig_bonemerge()
        bpy.ops.object.mode_set(mode="EDIT", toggle=False)
        bpy.ops.object.mode_set(mode="POSE", toggle=False)
        return result


class STORM_Rig_Generator(bpy.types.Operator):
    bl_idname = "byanon.storm_rig_generator"
    bl_label = ""
    bl_description = ""
    bl_options = {"UNDO"}

    # @classmethod
    def execute(self, context):
        # 0.276
        obj = context.active_object
        edit_bones = context.active_object.data.edit_bones
        pose_bones = context.active_object.pose.bones
        bones = context.active_object.data.bones
        bpy.ops.object.mode_set(mode="EDIT")
        for bone in edit_bones:
            if bone.select_head or bone.select_tail or bone.select:
                bone.select = False
                bone.select_head = False
                bone.select_tail = False
        
        edit_bones["l thigh"].parent = edit_bones["pelvis"]
        edit_bones["r thigh"].parent = edit_bones["pelvis"]
        edit_bones["l clavicle"].parent = edit_bones["spine1"]
        edit_bones["r clavicle"].parent = edit_bones["spine1"]

        
        bpy.ops.bfl_byanon.init()

        bpy.ops.object.mode_set(mode="POSE")
        context.scene.rigiall_props_byanon.fix_symmetry = False

        ###############################
        # FIX SYMMETRY
        ###############################

        for bone in pose_bones:
            if bone.name.startswith("l "):
                bone.name = bone.name.removeprefix("l ") + ".L"
            elif bone.name.startswith("r "):
                bone.name = bone.name.removeprefix("r ") + ".R"

        ###############################
        # ARMS
        ###############################

        set_pose_bone_selected(pose_bones["upperarm.L"], True)
        set_pose_bone_selected(pose_bones["forearm.L"], True)
        set_pose_bone_selected(pose_bones["hand.L"], True)
        bpy.ops.bfl_byanon.makearm(isLeft=True)
        bpy.ops.bfl_byanon.adjustroll(roll=90)


        set_pose_bone_selected(pose_bones["upperarm.L"], False)
        set_pose_bone_selected(pose_bones["forearm.L"], False)
        set_pose_bone_selected(pose_bones["hand.L"], False)

        set_pose_bone_selected(pose_bones["upperarm.R"], True)
        set_pose_bone_selected(pose_bones["forearm.R"], True)
        set_pose_bone_selected(pose_bones["hand.R"], True)
        bpy.ops.bfl_byanon.makearm(isLeft=False)
        bpy.ops.bfl_byanon.adjustroll(roll=-90)

        set_pose_bone_selected(pose_bones["upperarm.R"], False)
        set_pose_bone_selected(pose_bones["forearm.R"], False)
        set_pose_bone_selected(pose_bones["hand.R"], False)

        bpy.ops.object.mode_set(mode="EDIT")

        edit_bones["hand.L"].align_orientation(edit_bones["forearm.L"])
        edit_bones["hand.L"].length = edit_bones["forearm.L"].length/4

        edit_bones["hand.R"].align_orientation(edit_bones["forearm.R"])
        edit_bones["hand.R"].length = edit_bones["forearm.R"].length/4

        bpy.ops.object.mode_set(mode="POSE")

        ###############################
        # FINGERS
        ###############################
        bpy.context.scene.rigiall_props_byanon.ik_fingers = True
        for i in range(5):
            for j in range(3):
                name = f"finger{i}"
                if j != 0:
                    name+=str(j)
                set_pose_bone_selected(pose_bones[f"{name}.L"], True)

        bpy.ops.bfl_byanon.makefingers(isLeft=True)
        bpy.ops.bfl_byanon.adjustroll(roll=180)

        bpy.ops.object.mode_set(mode="EDIT")
        for i in range(5):
            edit_bones[f"finger{i}2.L"].align_orientation(edit_bones[f"finger{i}1.L"])
            edit_bones[f"finger{i}2.L"].length = 0.9 * edit_bones[f"finger{i}1.L"].length

        bpy.ops.object.mode_set(mode="POSE")

        for bone in pose_bones:
            if is_pose_bone_selected(bone):
                set_pose_bone_selected(bone, False)
        for i in range(5):
            for j in range(3):
                name = f"finger{i}"
                if j != 0:
                    name+=str(j)
                set_pose_bone_selected(pose_bones[f"{name}.R"], True)

        bpy.ops.bfl_byanon.makefingers(isLeft=False)
        bpy.ops.object.mode_set(mode="EDIT")
        for i in range(5):
            edit_bones[f"finger{i}2.R"].align_orientation(edit_bones[f"finger{i}1.R"])
            edit_bones[f"finger{i}2.R"].length = 0.9 * edit_bones[f"finger{i}1.R"].length

        bpy.ops.object.mode_set(mode="POSE")

        for bone in pose_bones:
            if is_pose_bone_selected(bone):
                set_pose_bone_selected(bone, False)

        ###############################
        # LEGS
        ###############################

        set_pose_bone_selected(pose_bones["thigh.L"], True)
        set_pose_bone_selected(pose_bones["calf.L"], True)
        set_pose_bone_selected(pose_bones["foot.L"], True)
        set_pose_bone_selected(pose_bones["toe0.L"], True)

        bpy.ops.bfl_byanon.makeleg(isLeft=True)

        bpy.ops.object.mode_set(mode="EDIT")

        edit_bones["toe0.L"].align_orientation(edit_bones["foot.L"])
        edit_bones["toe0.L"].tail.x = edit_bones["toe0.L"].head.x
        edit_bones["toe0.L"].tail.z = edit_bones["toe0.L"].head.z
        edit_bones["toe0.L"].length = edit_bones["foot.L"].length/2
        
        bpy.ops.armature.calculate_roll(type='POS_Z')

        bpy.ops.object.mode_set(mode="POSE")

        bpy.ops.bfl_byanon.adjustroll(roll=90)

        bpy.ops.object.mode_set(mode="EDIT")

        # length = (edit_bones["foot.L"].head.x-edit_bones["thigh.L"].head.x)**2+(edit_bones["foot.L"].head.z-edit_bones["thigh.L"].head.z)**2

        new_bone = edit_bones.new("Bone")
        new_bone.head = edit_bones["thigh.L"].head
        new_bone.tail = edit_bones["calf.L"].tail
        l = new_bone.length

        new_bone.head = edit_bones["foot.L"].head
        new_bone.tail = edit_bones["foot.L"].tail
        new_bone.tail.y = new_bone.head.y

        new_bone.length *= 1.4
        l += new_bone.length

        d = edit_bones["foot.L"].length/2.25

        ang = math.atan((new_bone.head.x-new_bone.tail.x)/(new_bone.head.z-new_bone.tail.z))

        edit_bones["heel.L"].head.x = new_bone.tail.x - d * math.cos(ang)
        edit_bones["heel.L"].tail.x = new_bone.tail.x + d * math.cos(ang)

        edit_bones["heel.L"].head.z = new_bone.tail.z + d * math.sin(ang)
        edit_bones["heel.L"].tail.z = new_bone.tail.z - d * math.sin(ang)

        edit_bones["heel.L"].head.y = edit_bones["foot.L"].length/2
        edit_bones["heel.L"].tail.y = edit_bones["foot.L"].length/2

        edit_bones.remove(new_bone)
        
        for bone in edit_bones:
            if bone.select_head or bone.select_tail or bone.select:
                bone.select = False
                bone.select_head = False
                bone.select_tail = False

        edit_bones["heel.L"].select = True
        bpy.ops.armature.calculate_roll(type='GLOBAL_POS_X')
        edit_bones["heel.L"].select = False
        # edit_bones["thigh.L"].roll = math.radians(-10)

        # edit_bones["calf.L"].align_orientation(edit_bones["thigh.L"])
        bpy.ops.object.mode_set(mode="POSE")


        set_pose_bone_selected(pose_bones["thigh.R"], True)
        set_pose_bone_selected(pose_bones["calf.R"], True)
        set_pose_bone_selected(pose_bones["foot.R"], True)
        set_pose_bone_selected(pose_bones["toe0.R"], True)

        bpy.ops.bfl_byanon.makeleg(isLeft=False)

        bpy.ops.object.mode_set(mode="EDIT")

        edit_bones["toe0.R"].align_orientation(edit_bones["foot.R"])
        edit_bones["toe0.R"].tail.x = edit_bones["toe0.R"].head.x
        edit_bones["toe0.R"].tail.z = edit_bones["toe0.R"].head.z
        edit_bones["toe0.R"].length = edit_bones["foot.R"].length/2
        
        # bpy.ops.armature.calculate_roll(type='POS_Z')

        # length = (edit_bones["foot.R"].head.x-edit_bones["thigh.R"].head.x)**2+(edit_bones["foot.R"].head.z-edit_bones["thigh.R"].head.z)**2

        new_bone = edit_bones.new("Bone")
        new_bone.head = edit_bones["thigh.R"].head
        new_bone.tail = edit_bones["calf.R"].tail
        l = new_bone.length

        new_bone.head = edit_bones["foot.R"].head
        new_bone.tail = edit_bones["foot.R"].tail
        new_bone.tail.y = new_bone.head.y

        new_bone.length *= 1.4
        l += new_bone.length

        d = edit_bones["foot.R"].length/2.25

        ang = math.atan((new_bone.head.x-new_bone.tail.x)/(new_bone.head.z-new_bone.tail.z))

        edit_bones["heel.R"].tail.x = new_bone.tail.x - d * math.cos(ang)
        edit_bones["heel.R"].head.x = new_bone.tail.x + d * math.cos(ang)

        edit_bones["heel.R"].tail.z = new_bone.tail.z + d * math.sin(ang)
        edit_bones["heel.R"].head.z = new_bone.tail.z - d * math.sin(ang)

        edit_bones["heel.R"].head.y = edit_bones["foot.R"].length/2
        edit_bones["heel.R"].tail.y = edit_bones["foot.R"].length/2

        edit_bones.remove(new_bone)
        
        for bone in edit_bones:
            if bone.select_head or bone.select_tail or bone.select:
                bone.select = False
                bone.select_head = False
                bone.select_tail = False

        edit_bones["heel.R"].select = True
        bpy.ops.armature.calculate_roll(type='GLOBAL_POS_X')
        edit_bones["heel.R"].select = False
        edit_bones["thigh.R"].roll = math.radians(10)

        edit_bones["calf.R"].align_orientation(edit_bones["thigh.R"])


        ###############################
        # SPINE
        ###############################

        parent = bones["pelvis"].parent
        edit_bones[parent.name].head = edit_bones["pelvis"].tail

        parent_name = parent.name
        # print(parent_name)
        edit_bones.remove(edit_bones["trall"])
  

        bpy.ops.object.mode_set(mode="POSE")
        set_pose_bone_selected(pose_bones["pelvis"], True)
        set_pose_bone_selected(pose_bones["spine"], True)
        set_pose_bone_selected(pose_bones["spine1"], True)

        bpy.ops.bfl_byanon.makespine()
        bpy.ops.object.mode_set(mode="EDIT")

        edit_bones["spine1"].align_orientation(edit_bones["spine"])
        edit_bones["spine1"].tail = edit_bones["neck"].head
        bpy.ops.armature.calculate_roll(type='GLOBAL_POS_Z')
        edit_bones["spine"].select = False
        edit_bones["spine1"].select = False
        

        bpy.ops.object.mode_set(mode="POSE")

        # if context.scene.byanon_spine_toggle:
            # bpy.ops.bfl_byanon.adjustroll(roll=90)

        ###############################
        # NECK/HEAD
        ###############################
        bpy.ops.object.mode_set(mode="EDIT")
        
        for bone in edit_bones:
            if bone.select_head or bone.select_tail or bone.select:
                bone.select = False
                bone.select_head = False
                bone.select_tail = False

        bpy.ops.object.mode_set(mode="POSE")

        set_pose_bone_selected(pose_bones["neck"], True)
        set_pose_bone_selected(pose_bones["head"], True)
        bpy.ops.bfl_byanon.makeneck()

        bpy.ops.object.mode_set(mode="EDIT")
        if bones.get("face01"):
            edit_bones["head"].tail = edit_bones["face01"].head
        else:
            edit_bones["head"].align_orientation(edit_bones["neck"])
            edit_bones["head"].length = edit_bones["neck"].length/2


        bpy.ops.object.mode_set(mode="POSE")
        set_pose_bone_selected(pose_bones["neck"], False)
        set_pose_bone_selected(pose_bones["head"], False)
        
        set_pose_bone_selected(pose_bones["clavicle.L"], True)
        bones.active = bones["clavicle.L"]
        bpy.ops.bfl_byanon.makeshoulder(isLeft=True)
        bones.active = None
        set_pose_bone_selected(pose_bones["clavicle.L"], False)

        bpy.ops.object.mode_set(mode="EDIT")
        edit_bones["clavicle.L"].tail = edit_bones["upperarm.L"].head

        bpy.ops.object.mode_set(mode="POSE")
        
        set_pose_bone_selected(pose_bones["clavicle.R"], True)
        bones.active = bones["clavicle.R"]
        bpy.ops.bfl_byanon.makeshoulder(isLeft=False)

        bones.active = None
        set_pose_bone_selected(pose_bones["clavicle.R"], False)


        bpy.ops.object.mode_set(mode="EDIT")
        edit_bones["clavicle.R"].tail = edit_bones["upperarm.R"].head

        bpy.ops.object.mode_set(mode="POSE")
        if context.scene.byanon_physics_toggle:
            physics_generate()
        bpy.ops.bfl_byanon.extras()
        for bone in pose_bones:
            bone.rigify_parameters.super_copy_widget_type = "cube"
        # return {"FINISHED"}

        bpy.ops.object.mode_set(mode="EDIT")
        edit_bones["finger0.L"].select = True
        edit_bones["finger0.L"].select_head = True
        edit_bones["finger0.L"].select_tail = True
        edit_bones.active = edit_bones["finger0.L"]

        bpy.ops.armature.calculate_roll(type='NEG_X')

        edit_bones["finger01.L"].select = True
        edit_bones["finger01.L"].select_head = True
        edit_bones["finger01.L"].select_tail = True
        edit_bones["finger02.L"].select = True
        edit_bones["finger02.L"].select_head = True
        edit_bones["finger02.L"].select_tail = True
        bpy.ops.armature.calculate_roll(type='ACTIVE')

        for bone in edit_bones:
            if bone.select_head or bone.select_tail or bone.select:
                bone.select = False
                bone.select_head = False
                bone.select_tail = False

        edit_bones["finger11.L"].select_head = True
        edit_bones["finger21.L"].select_head = True
        edit_bones["finger31.L"].select_head = True
        edit_bones["finger41.L"].select_head = True
        edit_bones["finger11.L"].select_tail = True
        edit_bones["finger21.L"].select_tail = True
        edit_bones["finger31.L"].select_tail = True
        edit_bones["finger41.L"].select_tail = True
        edit_bones["finger11.L"].select = True
        edit_bones["finger21.L"].select = True
        edit_bones["finger31.L"].select = True
        edit_bones["finger41.L"].select = True
        bpy.ops.transform.translate(value=(0, 0, -0.000001), orient_type='NORMAL')

        for bone in bones:
            if bone.name.endswith(".L") and "underlying" not in bone.collections and not bone.get("physics_bone"):
                edit_bones[bone.name].select = True
                edit_bones[bone.name].select_head = True
                edit_bones[bone.name].select_tail = True
        
        for bone in bones:
            if bone.get('extra') and not bone.get('physics_bone'):
                edit_bones[bone.name].length *= 5
        bpy.ops.armature.symmetrize(direction='NEGATIVE_X')

        for bone in edit_bones:
            bone.select_head = False
            bone.select_tail = False
            bone.select = False
        bpy.ops.object.mode_set(mode="POSE")
        set_pose_bone_selected(pose_bones["upperarm.R"], True)
        set_pose_bone_selected(pose_bones["forearm.R"], True)
        set_pose_bone_selected(pose_bones["hand.R"], True)
        bpy.ops.bfl_byanon.makearm(isLeft=False)

        set_pose_bone_selected(pose_bones["upperarm.R"], False)
        set_pose_bone_selected(pose_bones["forearm.R"], False)
        set_pose_bone_selected(pose_bones["hand.R"], False)

        set_pose_bone_selected(pose_bones["thigh.R"], True)
        set_pose_bone_selected(pose_bones["calf.R"], True)
        set_pose_bone_selected(pose_bones["foot.R"], True)
        set_pose_bone_selected(pose_bones["toe0.R"], True)
        bpy.ops.bfl_byanon.makeleg(isLeft=False)

        for bone in pose_bones:
            set_pose_bone_selected(bone, False)
        set_pose_bone_selected(pose_bones["clavicle.R"], True)
        bones.active = bones["clavicle.R"]
        bpy.ops.bfl_byanon.makeshoulder(isLeft=False)
        bones.active = None
        set_pose_bone_selected(pose_bones["clavicle.R"], False)
        new_obj = copy_for_generation(bpy.data.objects[context.scene.byanon_active_storm_armature.name])
        new_armature = new_obj.data.copy()
        new_obj.data = new_armature
        _show_generation_bones(new_obj)
        context.scene.rigiall_props_byanon.parasite = new_obj
        context.scene.rigiall_props_byanon.host = context.active_object
        context.scene.collection.objects.link(new_obj)
        for bone in bones:
            if bone.name.endswith(".L"):
                bone.name = "l "+bone.name.removesuffix(".L")
            elif bone.name.endswith(".R"):
                bone.name = "r "+bone.name.removesuffix(".R")
        bpy.ops.bfl_byanon.merge()
        # Only non-members get renamed, so this snapshot stays valid.
        underlying = {b.name for b in bones.id_data.collections_all["underlying"].bones}
        for bone in bones:
            if bone.name not in underlying:
                if bone.name.startswith("l "):
                    bone.name = bone.name.removeprefix("l ")+".L"
                elif bone.name.startswith("!l "):
                    bone.name = "!" +bone.name.removeprefix("!l ")+".L"
                elif bone.name.startswith("r "):
                    bone.name = bone.name.removeprefix("r ")+".R"
                elif bone.name.startswith("!r "):
                    bone.name = "!" +bone.name.removeprefix("!r ")+".R"
        bpy.ops.pose.rigify_generate()
        mode(mode="EDIT")
        edit_bones = context.active_object.data.edit_bones
        pose_bones = context.active_object.pose.bones
        bones = context.active_object.data.bones

        edit_bones["MCH-!upperarm_tweak.L"].parent = edit_bones["ORG-!upperarm.L"]
        edit_bones["MCH-!upperarm_tweak.R"].parent = edit_bones["ORG-!upperarm.R"]
        edit_bones["MCH-!thigh_tweak.L"].parent = edit_bones["ORG-!thigh.L"]
        edit_bones["MCH-!thigh_tweak.R"].parent = edit_bones["ORG-!thigh.R"]

        arm_groups = ("arm", "sleeve") if bones.get("ORG-!sleeve bone01.L") else ("arm",)
        align_twists(edit_bones, arm_groups)
        bpy.ops.bfl_byanon.tweakarmature()
        mode(mode="POSE")
        obj_rigify = context.active_object
        configure_twists(obj_rigify, arm_groups)
        mode(mode="OBJECT")
        context.active_object.select_set(False)
        context.view_layer.objects.active = obj
        context.active_object.select_set(True)
        # mode(mode="OBJECT")

        # bpy.context.scene.rigiall_props_byanon.ik_fingers = True
        if context.scene.byanon_physics_toggle:
            for cr_object in context.view_layer.objects:
                if "_CR." in cr_object.name and not cr_object.name.startswith("RIG"):
                    context.view_layer.objects.active = cr_object
                    context.active_object.select_set(True)
                    bpy.ops.pose.cloudrig_generate()
                    mode(mode="OBJECT")

                    for i in bpy.data.collections[cr_object.name+"-widgets"].objects:
                        bpy.data.collections[cr_object.name+"-widgets"].objects.unlink(i)
                        # bpy.context.scene.collection.objects.unlink(i)
                    bpy.data.collections.remove(bpy.data.collections[cr_object.name+"-widgets"])
                    bpy.data.armatures.remove(cr_object.data)
                    # bpy.data.objects.remove(cr_object)

            # mode(mode="OBJECT")
            context.active_object.select_set(False)
            for cr_object in context.view_layer.objects:
                if "_CR." in cr_object.name and cr_object.name.startswith("RIG"):
                    if cr_object.name.endswith(".001"):
                        context.view_layer.objects.active = cr_object
                    cr_object.select_set(True)
            bpy.ops.object.join()
            cr_object = context.view_layer.objects.active
            mode(mode="EDIT")
            for bone in cr_object.data.edit_bones:
                if "root" in bone.name:
                    cr_object.data.edit_bones.remove(bone)
            
        for i in context.view_layer.objects:
            i.select_set(False)
        context.view_layer.objects.active = obj_rigify
        context.active_object.select_set(True)
        mode(mode="POSE")
        # return {"FINISHED"}
        pose_bones["!thigh_ik.L"].lock_ik_z = True
        pose_bones["!thigh_ik.R"].lock_ik_z = True


        bpy.ops.object.mode_set(mode="EDIT")
        _strip_bone_markers(bones)
        length = edit_bones["foot_ik.L"].length
        edit_bones["foot_ik.L"].tail.x =  edit_bones["foot_ik.L"].head.x
        edit_bones["foot_ik.L"].length = length

        length = edit_bones["foot_ik.R"].length
        edit_bones["foot_ik.R"].tail.x =  edit_bones["foot_ik.R"].head.x
        edit_bones["foot_ik.R"].length = length
        
        # return {"FINISHED"}
        edit_bones["foot_heel_ik.L"].roll = -ang
        edit_bones["foot_ik.L"].roll = -ang
        edit_bones["foot_fk.L"].roll = -ang

        edit_bones["foot_spin_ik.L"].roll = -ang
        edit_bones["toe0_ik.L"].roll = ang
        edit_bones["toe0_fk.L"].roll = ang

        edit_bones["DEF-foot.L"].roll = -ang
        edit_bones["ORG-foot.L"].roll = -ang
        edit_bones["MCH-foot_ik.parent.L"].roll = -ang
        edit_bones["MCH-thigh_ik_target.L"].roll = -ang
        edit_bones["MCH-foot_roll.L"].roll = -ang
        edit_bones["MCH-foot_fk.L"].roll = -ang
        edit_bones["MCH-foot_tweak.L"].roll = -ang
        edit_bones["DEF-toe0.L"].roll = ang
        edit_bones["ORG-toe0.L"].roll = ang
        edit_bones["MCH-toe0_fk.L"].roll = ang
        edit_bones["foot_spin_ik.L"].roll = -ang
        edit_bones["MCH-heel_roll1.L"].roll = -ang
        edit_bones["foot_tweak.L"].roll = -ang

        edit_bones["foot_heel_ik.R"].roll = ang
        edit_bones["foot_ik.R"].roll = ang
        edit_bones["foot_fk.R"].roll = ang

        edit_bones["foot_spin_ik.R"].roll = ang
        edit_bones["toe0_ik.R"].roll = -ang
        edit_bones["toe0_fk.R"].roll = -ang

        edit_bones["DEF-foot.R"].roll = ang
        edit_bones["ORG-foot.R"].roll = ang
        edit_bones["MCH-foot_ik.parent.R"].roll = ang
        edit_bones["MCH-thigh_ik_target.R"].roll = ang
        edit_bones["MCH-foot_roll.R"].roll = ang
        edit_bones["MCH-foot_fk.R"].roll = ang
        edit_bones["MCH-foot_tweak.R"].roll = ang
        edit_bones["DEF-toe0.R"].roll = -ang
        edit_bones["ORG-toe0.R"].roll = -ang
        edit_bones["MCH-toe0_fk.R"].roll = -ang
        edit_bones["foot_spin_ik.R"].roll = ang
        edit_bones["MCH-heel_roll1.R"].roll = ang
        edit_bones["foot_tweak.R"].roll = ang

        create_stretch_bones(edit_bones)
        mode(mode="POSE")
        configure_stretch(obj_rigify)
        mode(mode="EDIT")

        _reparent_generated_bones(obj_rigify)
        mode(mode="POSE")
        for bone in pose_bones:
            bone.lock_scale = (False, False, False)
            bone.lock_location = (False, False, False)
        pose_bones["MCH-calf_ik.L"].lock_ik_y = False
        pose_bones["MCH-calf_ik.R"].lock_ik_y = False

        pose_bones["MCH-forearm_ik.L"].lock_ik_y = False
        pose_bones["MCH-forearm_ik.R"].lock_ik_y = False
        # if not context.scene.byanon_spine_toggle:
        pose_bones["MCH-pivot"].constraints["Copy Transforms"].influence = 0.0
        bones.id_data.name = bones.id_data.name.removesuffix("_RIG")
        context.active_object.name = bones.id_data.name
        context.scene.byanon_active_storm_rig = bones.id_data

        bpy.data.objects[context.scene.byanon_active_storm_rig.name]["is_storm1"] = bpy.data.objects[context.scene.byanon_active_storm_armature.name]["is_storm1"]
        
        _strip_driver_markers(obj_rigify)

        text_block = obj.data.rigify_rig_ui

        if text_block:
            script = text_block.as_string()

            # Remove every '!' that is NOT followed by '='
            new_script = re.sub(r'!(?!=)', '', script)

            # Apply the modified content
            text_block.from_string(new_script)
            temp = context.area.type
            context.area.type = "TEXT_EDITOR"
            bpy.context.space_data.text = text_block
            bpy.ops.text.run_script()
            context.area.type = temp
            
            print(f"âœ… Removed '!' symbols (except '!=') from '{obj.data.rigify_rig_ui}'.")
        else:
            print(f"âš ï¸ Text block '{obj.data.rigify_rig_ui}' not found.")


        build_fingers(context)

        copy_bone_props("root_parent", edit_bones["root"],set_as_parent = True)
        edit_bones["root"].name = "root_dupe"
        edit_bones["root_parent"].name = "root"
        copy_bone_props("root_pivot", edit_bones["root_dupe"], parent="root")
        edit_bones["root_pivot"].length /=10
        copy_bone_props("MCH-root_pivot", edit_bones["root_pivot"], parent="root_pivot")
        edit_bones["root_dupe"].parent = edit_bones["MCH-root_pivot"]

        mode(mode='POSE')
        set_pose_bone_hidden(pose_bones["root_dupe"], True)
        set_pose_bone_hidden(pose_bones["MCH-root_pivot"], True)
        con =pose_bones["MCH-root_pivot"].constraints.new('COPY_LOCATION')
        con.target = context.active_object
        con.subtarget = "root_pivot"
        con.target_space = 'LOCAL'
        con.owner_space = 'LOCAL'
        con.invert_x = True
        con.invert_y = True
        con.invert_z = True

        pose_bones["root_pivot"].custom_shape = bpy.data.objects.get(f"WGT-{context.active_object.name}_RIG_!hand_ik_pivot.L")
        pose_bones["root"].custom_shape = pose_bones["root_dupe"].custom_shape
        context.active_object.data.collections_all["Root"].assign(bones["root"])
        context.active_object.data.collections_all["Root"].assign(bones["root_pivot"])

        # edit_bones["MCH-toe0_ik_parent.L"].parent = edit_bones["MCH-foot_tweak.L"]
        # edit_bones["MCH-toe0_ik_parent.L"].use_connect = False

        # edit_bones["MCH-toe0_ik_parent.R"].parent = edit_bones["MCH-foot_tweak.R"]
        # edit_bones["MCH-toe0_ik_parent.R"].use_connect = False

        mode(mode="OBJECT")
        if context.scene.byanon_physics_toggle:
            for i in cr_object.data.bones:
                if "STR" not in i.name and "PSX" not in i.name:
                    i.name ="CR_"+i.name
            context.view_layer.objects.active = obj_rigify
            cr_object.select_set(True)
            bpy.ops.object.join()
        _strip_bone_markers(bones)
        for i in obj_rigify.children:
            i.modifiers["Armature"].object = obj_rigify
        mode(mode="POSE")
        if context.scene.byanon_physics_toggle:
            root_parents = {}
            physics_bones = []
            lst_start = []
            for bone in pose_bones:
                if bone.get("physics_bone") and bone.name.startswith("!"):
                    physics_bones.append(bone.name)
                if bone.get("parent") and "ORG" not in bone.name and bone.name.startswith("CR_"):
                    root_parents["CR_ROOT-" + bone.name.removeprefix("CR_")] = "ORG-" + bone["parent"]
            mode(mode='EDIT')
            for bone, parent in root_parents.items():
                print(bone, parent)
                edit_bones[bone].parent = edit_bones[parent]

            for bone in physics_bones:
                print("error bone: ",bone)
                copy_bone_props(bone+"_parent", edit_bones[bone], set_as_parent = True, parent = edit_bones[bone].parent.name)
                
            mode(mode='POSE')
            for bone in physics_bones:
                obj_rigify.data.collections_all["ORG"].assign(bones[bone+"_parent"])
            for bone in pose_bones:
                if bone.name.startswith("!"):
                    if bone.get("physics_chain_start"):
                        lst_start.append(bone.name)
            print("lst_start: ", lst_start)
            chain_starts = set(lst_start)
            for bone in physics_bones:
                parent_bone = pose_bones[bone+"_parent"]
                const = parent_bone.constraints.new("COPY_TRANSFORMS")
                const.target = obj_rigify
                subtarget = bone.removeprefix("!")
                const.subtarget = f"CR_DEF-{subtarget}"
                drv = const.driver_add("influence").driver
                drv.type = 'AVERAGE'
                var = drv.variables.new()
                var.targets[0].id = context.active_object
                if bone in chain_starts:
                    var.targets[0].data_path = f"pose.bones[\"{bone}\"][\"physics\"]"
                else:
                    for b in pose_bones[bone].parent_recursive:
                        print(f"b.parent ({bone}): ",b)
                        if "!"+b.name.removeprefix("ORG-") in chain_starts:
                            print("b.name: ",b)
                            pose_bones["!"+b.name.removeprefix("ORG-")]["physics"] = 1.0
                            var.targets[0].data_path = f"pose.bones[\"{'!'+b.name.removeprefix('ORG-')}\"][\"physics\"]"
                            break
            mode(mode='OBJECT')
            for cobj in obj_rigify.children:
                isolate(context,cobj)
                mode(mode='EDIT')
                bpy.ops.mesh.select_all(action='SELECT')
                bpy.ops.transform.translate(value=(-0, -0.005, -0), orient_type='LOCAL')
                bpy.ops.mesh.select_all(action='DESELECT')
                cobj.hide_viewport = True
                cobj.hide_render = True

                mode(mode='OBJECT')
            isolate(context,obj_rigify)
            for bone in bones:
                if "Deform Bones" in bone.collections:
                    obj_rigify.data.collections_all["DEF"].assign(bone)
                elif "Original Bones" in bone.collections:
                    obj_rigify.data.collections_all["ORG"].assign(bone)
                elif "Mechanism Bones" in bone.collections:
                    obj_rigify.data.collections_all["MCH"].assign(bone)
            def remove_collection(collection_name):
                if collection_name in obj_rigify.data.collections_all:
                    collection = obj_rigify.data.collections_all[collection_name]
                    obj_rigify.data.collections.remove(collection)
            remove_collection("Deform Bones")
            remove_collection("Deform Bones")
            remove_collection("Original Bones")
            remove_collection("Mechanism Bones")
            if "FK Controls" in obj_rigify.data.collections_all:
                obj_rigify.data.collections_all["FK Controls"].name = "FK Controls (DO NOT USE)"
            if "FK Controls (DO NOT USE)" in obj_rigify.data.collections_all:
                obj_rigify.data.collections_all["FK Controls (DO NOT USE)"].is_visible = False
            if "FK Secondary" in obj_rigify.data.collections_all:
                obj_rigify.data.collections_all["FK Secondary"].name = "FK Controls"
            if "Stretch Controls" in obj_rigify.data.collections_all:
                obj_rigify.data.collections_all["Stretch Controls"].is_visible = False


            mode(mode='POSE')
            for bone in pose_bones:
                if "Extras" in bone.bone.collections and bone.get("physics_bone"):
                    bone.custom_shape_scale_xyz[0] *= 0.25
                    bone.custom_shape_scale_xyz[1] *= 0.25
                    bone.custom_shape_scale_xyz[2] *= 0.25
                elif "FK-PSX" in bone.name:
                    bone.custom_shape_scale_xyz[0] *= 5
                    bone.custom_shape_scale_xyz[1] *= 5
                    bone.custom_shape_scale_xyz[2] *= 5
        mode(mode="EDIT")
        edit_bones[context.scene.byanon_active_storm_armature.bones[1].name].parent = edit_bones["pelvis"]
        mode(mode="POSE")
        if context.scene.byanon_face_toggle:
            bpy.ops.byanon.face_rig_generator()
        return {"FINISHED"}

class STORM_Rig_Bonemerger(bpy.types.Operator):
    bl_idname = "byanon.storm_rig_bonemerge"
    bl_label = "Bonemerger"
    bl_description = "Attach the STORM armature to the generated Rigify rig"
    bl_options = {"UNDO"}

    def execute(self, context):
        mode(mode="OBJECT")
        context.scene.col_prop.collections = bpy.data.objects[context.scene.byanon_active_storm_armature.name].users_collection[0].name
        context.scene.col_prop.armatures = context.scene.byanon_active_storm_armature.name
        bpy.ops.object.remove_char_code()
        i = bpy.data.objects[context.scene.byanon_active_storm_armature.name]
        obj = bpy.data.objects[context.scene.byanon_active_storm_rig.name]
        mode(mode="POSE")
        bonemerge(i, obj)

        return {"FINISHED"}
    
class STORM_Rig_Transfer(bpy.types.Operator):
    bl_idname = "byanon.storm_rig_transfer"
    bl_label = "Animation transfer"
    bl_description = "Bake STORM animation onto the Rigify rig and attach the source armature"
    bl_options = {"UNDO"}

    def execute(self, context):
        scene = context.scene
        source_data = scene.byanon_active_storm_armature
        rig_data = scene.byanon_active_storm_rig
        source = bpy.data.objects.get(source_data.name) if source_data else None
        rig = bpy.data.objects.get(rig_data.name) if rig_data else None
        if (not source or not rig or source == rig or source.data != source_data or rig.data != rig_data
                or not source.users_collection):
            self.report({"ERROR"}, "Choose a STORM armature and its generated rig.")
            return {"CANCELLED"}
        if not rig.visible_get(view_layer=context.view_layer):
            self.report({"ERROR"}, "Make the generated rig visible in the current view layer.")
            return {"CANCELLED"}
        if any(obj.animation_data and obj.animation_data.use_tweak_mode for obj in (source, rig)):
            self.report({"ERROR"}, "Exit NLA Tweak Mode before transferring animation.")
            return {"CANCELLED"}

        previous_mode = context.object.mode if context.object else 'OBJECT'
        if previous_mode != 'OBJECT':
            mode(mode='OBJECT')
        scene.col_prop.collections = source.users_collection[0].name
        scene.col_prop.armatures = source.name
        bpy.ops.object.remove_char_code()
        source = bpy.data.objects[scene.byanon_active_storm_armature.name]
        try:
            with visible_source(context, source):
                count = self._transfer(context, source, rig)
        except (RuntimeError, KeyError) as exc:
            if previous_mode != 'OBJECT' and context.object:
                mode(mode=previous_mode)
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}

        self.report({"INFO"}, f"Baked animation on {count} controls")
        return {"FINISHED"}

    def _transfer(self, context, source, rig):
        scene = context.scene
        frames = transfer_frames(source, scene)
        frame, subframe = scene.frame_current, scene.frame_subframe
        previous_active = context.view_layer.objects.active
        previous_selection = tuple(context.selected_objects)
        auto_key = scene.tool_settings.use_keyframe_insert_auto
        anim = rig.animation_data_create()
        previous_action = anim.action
        previous_slot = getattr(anim, "action_slot", None)
        previous_blend = anim.action_blend_type
        previous_influence = anim.action_influence
        limb_controls = ("thigh_parent.L", "thigh_parent.R", "upperarm_parent.L", "upperarm_parent.R")
        fk_settings = {"IK_FK": 1.0, "IK_Stretch": 0, "pole_vector": True}
        previous_fk = {name: {key: rig.pose.bones[name][key] for key in fk_settings}
                       for name in limb_controls}
        selected = {bone.name: is_pose_bone_selected(bone) for bone in rig.pose.bones}
        legacy = self._legacy_intermediates(source, rig)
        legacy_links = [(bone, con, con.target) for bone in rig.pose.bones for con in bone.constraints
                        if con.name in _BONEMERGE_TYPES and con.target in legacy]
        reverse_links = [con for bone in source.pose.bones for con in bone.constraints
                         if con.name in _BONEMERGE_TYPES and con.target == rig]
        ignored = {con for _, con, _ in legacy_links}
        driver_paths = {curve.data_path for curve in anim.drivers}
        eligible = [bone for bone in rig.pose.bones
                    if not _exclude_from_transfer(bone.bone)
                    and all(con in ignored for con in bone.constraints)
                    and not any(bone.path_from_id(channel) in driver_paths for channel in _TRANSFORMS)]
        if not eligible:
            raise RuntimeError("The rig has no eligible controls to bake.")

        previous_pose = {bone.name: _snapshot(bone, _TRANSFORMS) for bone in eligible}
        links = []
        intermediate = None
        baked = None
        success = False
        try:
            scene.tool_settings.use_keyframe_insert_auto = False
            # Removing the target dependency avoids a source → rig → source cycle.
            for con in reverse_links:
                con.target = None
            for _, con, _ in legacy_links:
                con.target = None
            anim.action = None
            for name in limb_controls:
                for key, value in fk_settings.items():
                    rig.pose.bones[name][key] = value

            intermediate = rig.copy()
            intermediate.name = rig.name + "_INT"
            intermediate.data = rig.data.copy()
            intermediate.data.name = intermediate.name
            self._prepare_intermediate(context, source, intermediate)
            mode(mode='OBJECT')

            # Keep skipped parents on their native rig constraints while sampling.
            # Visual keys are local to the parent's evaluated pose at each frame.
            for bone in eligible:
                for key in _BONEMERGE_TYPES:
                    links.append((bone, _set_bonemerge_constraint(bone, intermediate, key)))
            eligible_names = set(previous_pose)
            for bone in rig.pose.bones:
                set_pose_bone_selected(bone, bone.name in eligible_names)
            baked = bpy.data.actions.new(f"{rig.name} - STORM Transfer")
            self._bake(context, rig, baked, frames)
            anim.action_influence = 1.0
            success = True
        finally:
            if intermediate and intermediate.mode != 'OBJECT':
                mode(mode='OBJECT')
            for bone, con in links:
                bone.constraints.remove(con)
            for bone, con, target in legacy_links:
                if success:
                    bone.constraints.remove(con)
                else:
                    con.target = target
            for con in reverse_links:
                con.target = rig
            if success:
                for obj in legacy:
                    self._remove_intermediate(obj)
            if intermediate:
                self._remove_intermediate(intermediate)
            if not success:
                anim.action = previous_action
                if hasattr(anim, "action_slot"):
                    anim.action_slot = previous_slot
                anim.action_blend_type = previous_blend
                anim.action_influence = previous_influence
                if baked:
                    bpy.data.actions.remove(baked)
                for name, channels in previous_pose.items():
                    _set_channels(rig.pose.bones[name], channels)
                for name, settings in previous_fk.items():
                    for key, value in settings.items():
                        rig.pose.bones[name][key] = value
                bpy.ops.object.select_all(action='DESELECT')
                for obj in previous_selection:
                    obj.select_set(True)
                context.view_layer.objects.active = previous_active
            for bone in rig.pose.bones:
                set_pose_bone_selected(bone, selected[bone.name])
            scene.tool_settings.use_keyframe_insert_auto = auto_key
            scene.frame_set(frame, subframe=subframe)

        if previous_action and previous_action.library is None:
            previous_action.use_fake_user = True
        bonemerge(source, rig)
        bpy.ops.object.select_all(action='DESELECT')
        rig.select_set(True)
        context.view_layer.objects.active = rig
        mode(mode='POSE')
        context.view_layer.update()
        return len(eligible)

    @staticmethod
    def _bake(context, rig, action, frames):
        options = anim_utils.BakeOptions(
            only_selected=True, do_pose=True, do_object=False, do_visual_keying=True,
            do_constraint_clear=False, do_parents_clear=False, do_clean=False,
            do_location=True, do_rotation=True, do_scale=True, do_bbone=False, do_custom_props=False,
        )
        with closing(anim_utils.bake_action_iter(rig, action=action, bake_options=options)) as bake:
            bake.send(None)
            for frame in frames:
                whole = math.floor(frame)
                context.scene.frame_set(whole, subframe=frame - whole)
                context.view_layer.update()
                bake.send(frame)
            bake.send(None)

    @staticmethod
    def _legacy_intermediates(source, rig):
        candidates = {con.target for bone in rig.pose.bones for con in bone.constraints
                      if con.name in _BONEMERGE_TYPES and con.target and con.target != rig
                      and con.target.type == 'ARMATURE' and re.search(r"_INT(?:\.\d+)?$", con.target.name)}
        return {obj for obj in candidates if obj != source
                and any(con.name in _BONEMERGE_TYPES and con.target == source
                        for bone in obj.pose.bones for con in bone.constraints)}

    @staticmethod
    def _remove_intermediate(obj):
        armature = obj.data
        bpy.data.objects.remove(obj, do_unlink=True)
        if armature.users == int(armature.use_fake_user):
            bpy.data.armatures.remove(armature)

    @staticmethod
    def _prepare_intermediate(context, source, new_object):
        context.collection.objects.link(new_object)
        new_armature = new_object.data
        new_armature.display_type = 'OCTAHEDRAL'
        if new_object.animation_data:
            new_object.animation_data.use_nla = False
        bpy.ops.object.select_all(action='DESELECT')
        new_object.select_set(True)
        context.view_layer.objects.active = new_object
        bpy.ops.object.mode_set(mode='EDIT', toggle=False)
        new_armature.animation_data_clear()
        # No edits to bone names or membership until the transfer is complete.
        edit_bones = {b.name: b for b in new_armature.edit_bones}
        pose_bones = new_object.pose.bones
        bones = new_armature.bones

        for bone in pose_bones:
            _set_channels(bone, _TRANSFORMS)

        for bone in bones:
            if bpy.app.version[0] < 4:
                if bone.layers[0]:
                    edit_bones[bone.name].parent = None
            else:
                # bpy.ops.object.mode_set(mode='POSE', toggle=False)
                # if bone in bpy.context.active_object.data.collections["STORM"].bones_recursive:
                if "STORM" in edit_bones[bone.name].collections:
                    # bpy.ops.object.mode_set(mode='EDIT', toggle=False)
                    edit_bones[bone.name].parent = None
                    print(bone.name)

        for bone in pose_bones:
            constraint = bone.constraints.get("Copy Scale Parent")
            if constraint:
                bone.constraints.remove(constraint)

        for side, prefix in (("L", "l "), ("R", "r ")):
            for control, segment in (("ik", 2), ("ik_pole", 1)):
                for i in range(5):
                    edit_bones[f"finger{i}_{control}.{side}"].parent = edit_bones[f"{prefix}finger{i}{segment}"]

        edit_bones["hand_ik.L"].parent = edit_bones["l hand"]
        edit_bones["clavicle.L"].parent = edit_bones["l clavicle"]
        edit_bones["upperarm_fk.L"].parent = edit_bones["l upperarm"]
        edit_bones["forearm_fk.L"].parent = edit_bones["l forearm"]
        edit_bones["upperarm_ik_target.L"].parent = edit_bones["l forearm"]
        edit_bones["hand_fk.L"].parent = edit_bones["l hand"]

        edit_bones["thigh_fk.L"].parent = edit_bones["l thigh"]
        edit_bones["calf_fk.L"].use_connect = False
        edit_bones["calf_fk.L"].parent = edit_bones["l calf"]
        edit_bones["foot_fk.L"].parent = edit_bones["l foot"]
        edit_bones["toe0_fk.L"].parent = edit_bones["l toe0"]

        edit_bones["thigh_ik_target.L"].parent = edit_bones["l calf"]
        edit_bones["foot_ik.L"].parent = edit_bones["l foot"]
        edit_bones["toe0_ik.L"].parent = edit_bones["l toe0"]

        edit_bones["clavicle.R"].parent = edit_bones["r clavicle"]
        edit_bones["upperarm_fk.R"].parent = edit_bones["r upperarm"]
        edit_bones["forearm_fk.R"].parent = edit_bones["r forearm"]
        edit_bones["upperarm_ik_target.R"].parent = edit_bones["r forearm"]

        edit_bones["hand_fk.R"].parent = edit_bones["r hand"]
        edit_bones["hand_ik.R"].parent = edit_bones["r hand"]

        edit_bones["thigh_ik_target.R"].parent = edit_bones["r calf"]
        edit_bones["foot_ik.R"].parent = edit_bones["r foot"]
        edit_bones["toe0_ik.R"].parent = edit_bones["r toe0"]

        edit_bones["thigh_fk.R"].parent = edit_bones["r thigh"]
        edit_bones["calf_fk.R"].parent = edit_bones["r calf"]
        edit_bones["foot_fk.R"].parent = edit_bones["r foot"]
        edit_bones["toe0_fk.R"].parent = edit_bones["r toe0"]

        edit_bones["head.001"].parent = edit_bones["head"]
        edit_bones["neck.001"].parent = edit_bones["neck"]
        edit_bones["torso"].parent = edit_bones["pelvis"]   
        edit_bones["pelvis_fk"].parent = edit_bones["pelvis"]

        edit_bones["spine1_fk"].parent = edit_bones["spine1"]
        edit_bones["spine_fk"].parent = edit_bones["spine"]
        edit_bones["tweak_spine"].parent = edit_bones["spine"]

        # Resolve optional extras last. They may override an explicit mapping.
        for bone in bones:
            name = bone.name
            if "ORG" in name or "DEF" in name or "t0" in name:
                continue
            if "finger" not in name:
                if bpy.app.version[0] >= 4:
                    if "Extras" not in bone.collections:
                        continue
                elif not pose_bones[name].get("extra"):
                    continue
            if ".L" in name:
                parent = "l " + name.removesuffix(".L").removeprefix("!")
            elif ".R" in name:
                parent = "r " + name.removesuffix(".R").removeprefix("!")
            else:
                parent = name.removeprefix("!")
            if parent in edit_bones:
                edit_bones[name].parent = edit_bones[parent]

        bonemerge(new_object, source, only_1_layer=True)

class STORM_Rig_Unbonemerger(bpy.types.Operator):
    bl_idname = "byanon.storm_rig_unbonemerger"
    bl_label = "Unbonemerge"
    bl_description = "Remove Bonemerger constraints from the active armature"
    bl_options = {"UNDO"}

    @classmethod
    def poll(cls, context):
        return True

    def execute(self, context):
        for bone in bpy.context.active_object.pose.bones:
            _remove_bonemerge(bone)
        return {"FINISHED"}


classes = [STORM_Adapt_Operator, STORM_Rig_Generator, STORM_Rig_Bonemerger, STORM_Rig_Transfer, STORM_Rig_Unbonemerger]

def register():
    for i in classes:
        bpy.utils.register_class(i)
def unregister():
    for i in classes:
        bpy.utils.unregister_class(i)
