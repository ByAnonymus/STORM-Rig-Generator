import bpy, math, os
from .rig_adapt import mode, set_pose_bone_selected

path = os.path.dirname(os.path.realpath(__file__))


def _start_duplicate(edits, name):
    """Select one pose bone's edit counterpart and duplicate with Blender defaults."""
    bpy.ops.pose.select_all(action="DESELECT")
    mode(mode="EDIT")
    source = edits[name]
    source.select = source.select_head = source.select_tail = True
    bpy.ops.armature.duplicate_move()


def _eye_offsets(edits, side):
    """Duplicate the eyelid and its offset in one edit session per side."""
    suffix = side.lower()
    lid = f"!eyeup_{suffix}"
    _start_duplicate(edits, lid)
    offset = edits[lid + ".001"]
    offset.name = f"!OFFSET_eye_{side}"
    for prefix in ("!eyeup", "!eyedown", "!eye"):
        edits[f"{prefix}_{suffix}"].parent = offset

    x3 = edits[f"!eye_03.{side}"].head.x
    x4 = edits[f"!eye_04.{side}"].head.x
    y = edits[f"!eye_01.{side}"].head.y
    offset.head.x = x3 + (x4 - x3) * 0.5
    offset.tail.x = offset.head.x
    offset.tail.z = offset.head.z
    offset.tail.y = y - 0.01
    offset.head.y = y - 0.015

    bpy.ops.armature.duplicate_move()
    brow = edits[f"!OFFSET_eye_{side}.001"]
    brow.name = f"mayu_parent.{side}"
    for i in range(1, 7):
        edits[f"!mayu_{i:02}.{side}"].parent = brow
    a = edits[f"!mayu_03.{side}"].head
    b = edits[f"!mayu_04.{side}"].head
    brow.head.z = brow.tail.z = a.z - (a.z - b.z) * 0.5
    brow.head.x = brow.tail.x = a.x - (a.x - b.x) * 0.5
    brow.head.y = a.y
    brow.tail.y = brow.head.y + 0.005
    mode(mode="POSE")


def _lip_controls(edits, side):
    base = f"!lip_04.{side}"
    _start_duplicate(edits, base)
    bpy.ops.armature.duplicate_move()
    for index, position in enumerate(("TOP", "UNDER"), start=1):
        # Some armatures use the next numbered lip instead of a .00x suffix.
        control = edits.get(f"{base}.{index:03}") or edits[f"!lip_08.{side}"]
        control.tail.z += 0.01
        control.tail.y = control.head.y
        if position == "UNDER":
            control.parent = edits["!kuti_down"]
        control.name = f"LIP_CTRL_{position}_{side}"
    for i in (4, 3, 2, 1, 5, 6, 7):
        edits[f"!lip_{i:02}.{side}"].parent = None
    mode(mode="POSE")


def _connect_face_controls(rig):
    """Restore the Rigify links after face symmetry has finalized the names."""
    # These intermediate controls remain in Extras even on a generated face.
    extras = {"!head1", "!face01", "!face02", "!face03", "!eye_l", "!eye_r"}
    count = 0
    for output in rig.pose.bones:
        # Body cleanup removes Copy Transforms constraints on ORG bones.
        # Facial outputs still inherit from those bones after symmetry.
        original = output.parent
        if "STORM" not in output.bone.collections or not original or not original.name.startswith("ORG-"):
            continue
        name = "!" + original.name.removeprefix("ORG-")
        if name == "!eye_None.R" and output.name == "eye_r11":
            # Existing STORM 1 rigs used the literal 'None' for this index.
            name = "!eye_11.R"
        control = rig.pose.bones.get(name)
        if not control or ("Face" not in control.bone.collections and name not in extras):
            continue
        if any(c.type == "COPY_TRANSFORMS" for c in original.constraints):
            continue
        link = original.constraints.new("COPY_TRANSFORMS")
        link.target = rig
        link.subtarget = name
        count += 1
    return count


class RepairFaceControls(bpy.types.Operator):
    bl_idname = "byanon.repair_face_controls"
    bl_label = "Repair Face Controls"
    bl_description = "Reconnect missing facial constraints on the active STORM rig without regenerating it"
    bl_options = {"UNDO"}

    @classmethod
    def poll(cls, context):
        rig = context.active_object
        return (rig is not None and rig.type == "ARMATURE" and rig.is_editable
                and rig.mode in {"OBJECT", "POSE"}
                and "Face" in rig.data.collections_all and "STORM" in rig.data.collections_all
                and "!face01_CTRL" in rig.pose.bones and "JAW_TARGET" in rig.pose.bones)

    def execute(self, context):
        count = _connect_face_controls(context.active_object)
        context.view_layer.update()
        self.report({"INFO"}, f"Restored {count} missing face control links")
        return {"FINISHED"}


class FaceGenerator(bpy.types.Operator):
    bl_idname = "byanon.face_rig_generator"
    bl_label = "My Class Name"
    bl_description = "Description that shows in blender tooltips"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return True

    def execute(self, context):
        arm = context.active_object
        self.fix_symmetry(arm)
        _connect_face_controls(arm)
        return {"FINISHED"}

    def fix_symmetry(self, arm):
        bones = arm.data.bones
        edit_bones = arm.data.edit_bones
        pose_bones = arm.pose.bones
        storm1_eyes = {"04":"01","09":"06", "01":"07","02":"08","03":"09","10":"10", "08":"05", "07":"04", "06":"03", "05":"02"} #eyes
        storm1_lips = {
                "!lip01": "!lip_c00",
                "!lip02": "!lip_l01",
                "!lip03": "!lip_r01",
                "!lip04": "!lip_l02",
                "!lip05": "!lip_r02",
                "!lip06": "!lip_l03",
                "!lip07": "!lip_r03",
                "!lip08": "!lip_l04",
                "!lip09": "!lip_r04",
                "!lip10": "!lip_c10",
                "!lip11": "!lip_l05",
                "!lip12": "!lip_r05",
                "!lip13": "!lip_l06",
                "!lip14": "!lip_r06",
                "!lip15": "!lip_l07",
                "!lip16": "!lip_r07",} #lips
        col = arm.data.collections_all["Face"]
        arm.data.collections_all["ORG"].is_visible = True

        is_storm1 = bpy.data.objects[bpy.context.scene.byanon_active_storm_rig.name]["is_storm1"]
        if is_storm1:
            for bone in bones:
                if bone.name in storm1_lips:
                    bone.name = storm1_lips[bone.name]
                elif bone.name.startswith("ORG-"):
                    lip = storm1_lips.get("!" + bone.name.removeprefix("ORG-"))
                    if lip:
                        bone.name = "ORG-" + lip.removeprefix("!")
        for bone in bones:
            name = bone.name
            if not name.startswith(("!", "ORG-")):
                continue
            if name[-3] == "l" and name[-2:].isdigit():
                bone.name = name[:-3] + name[-2:] + ".L"
                set_pose_bone_selected(pose_bones[bone.name], True)
            elif name.endswith("_l"):
                set_pose_bone_selected(pose_bones[name], True)
            elif name[-3] == "r" and name[-2:].isdigit():
                index = name[-2:]
                if is_storm1 and "eye" in name:
                    index = storm1_eyes.get(index, index)
                bone.name = name[:-3] + index + ".R"
        mode(mode="EDIT")
        bpy.ops.armature.symmetrize(direction='NEGATIVE_X')
        mode(mode="POSE")

        for side in ("L", "R"):
            _eye_offsets(edit_bones, side)

        for side in ("L", "R"):
            _lip_controls(edit_bones, side)
            for i, weight in ((4, 0.75), (3, 0.5), (2, 0.25), (1, 0.1)):
                self.add_face_constraint(f"!lip_{i:02}.{side}", weight, f"LIP_CTRL_TOP_{side}")
            for i, weight in ((7, 0.5), (6, 0.25), (5, 0.1)):
                self.add_face_constraint(f"!lip_{i:02}.{side}", weight, f"LIP_CTRL_UNDER_{side}", "!kuti_down")

        # JAW
        bpy.ops.pose.select_all(action="DESELECT")
        mode(mode="EDIT")
        edit_bones["!head1"].select = True
        edit_bones["!head1"].select_head = True
        edit_bones["!head1"].select_tail = True
        bpy.ops.armature.duplicate_move()
        edit_bones["!head1.001"].name = "JAW_TARGET"
        edit_bones["JAW_TARGET"].parent = edit_bones["!kuti_down"].parent
        mode(mode="POSE")
        bpy.ops.pose.select_all(action="DESELECT")
        mode(mode="EDIT")
        edit_bones["!kuti_down"].select = True
        edit_bones["!kuti_down"].select_head = True
        edit_bones["!kuti_down"].select_tail = True
        bpy.ops.armature.duplicate_move()

        edit_bones["!kuti_down.001"].name = "JAW_CTRL"
        edit_bones["!kuti_down"].parent = edit_bones["JAW_CTRL"]

        edit_bones["JAW_TARGET"].head.z = edit_bones["!lip_c00"].head.z - (edit_bones["!nose"].head.z -edit_bones["!lip_c00"].head.z)
        edit_bones["JAW_TARGET"].head.y = edit_bones["!lip_03.L"].head.y
        edit_bones["JAW_TARGET"].tail.z = edit_bones["JAW_TARGET"].head.z
        edit_bones["JAW_TARGET"].tail.y = edit_bones["JAW_TARGET"].head.y + 0.01

        edit_bones["JAW_CTRL"].tail.y = edit_bones["JAW_TARGET"].head.y
        edit_bones["JAW_CTRL"].tail.z = edit_bones["JAW_TARGET"].head.z
        edit_bones["JAW_CTRL"].tail.x = edit_bones["JAW_TARGET"].head.x
        edit_bones["JAW_CTRL"].roll = edit_bones["JAW_TARGET"].roll

        mode(mode="POSE")
        constraint = pose_bones["JAW_CTRL"].constraints.new("DAMPED_TRACK")
        constraint.target = pose_bones["JAW_TARGET"].id_data
        constraint.subtarget = "JAW_TARGET"
        constraint = pose_bones["JAW_CTRL"].constraints.new("COPY_ROTATION")
        constraint.target = pose_bones["JAW_TARGET"].id_data
        constraint.subtarget = "JAW_TARGET"
        constraint.use_x = False
        constraint.use_y = True
        constraint.use_z = False
        constraint.invert_y = True
        constraint.target_space = "LOCAL"
        constraint.owner_space = "LOCAL"

        # FACE BONES
        bpy.ops.pose.select_all(action="DESELECT")
        mode(mode="EDIT")
        edit_bones["!face01"].parent = edit_bones["!face02"].parent
        edit_bones["!face03"].parent = edit_bones["!face02"].parent

        edit_bones["!face01"].select = True
        edit_bones["!face01"].select_head = True
        edit_bones["!face01"].select_tail = True
        edit_bones["!face02"].select = True
        edit_bones["!face02"].select_head = True
        edit_bones["!face02"].select_tail = True
        edit_bones["!face03"].select = True
        edit_bones["!face03"].select_head = True
        edit_bones["!face03"].select_tail = True
        bpy.ops.armature.duplicate_move()
        edit_bones["!face01.001"].name = "!face01_CTRL"
        edit_bones["!face02.001"].name = "!face02_CTRL"
        edit_bones["!face03.001"].name = "!face03_CTRL"

        edit_bones["!face01"].parent = edit_bones["!face01_CTRL"]
        edit_bones["!face02"].parent = edit_bones["!face02_CTRL"]
        edit_bones["!face03"].parent = edit_bones["!face03_CTRL"]

        edit_bones["!face01_CTRL"].tail.y = edit_bones["!face01_CTRL"].head.y + (edit_bones["!face01_CTRL"].head.y - edit_bones["!OFFSET_eye_L"].head.y) * 0.5

        edit_bones["!face02_CTRL"].tail.y = edit_bones["!face02_CTRL"].head.y + (edit_bones["!face02_CTRL"].head.y - edit_bones["!OFFSET_eye_L"].head.y) * 0.5

        edit_bones["!face03_CTRL"].tail.y = edit_bones["!face03_CTRL"].head.y + (edit_bones["!face03_CTRL"].head.y - edit_bones["!OFFSET_eye_L"].head.y) * 0.5

        mode(mode="POSE")
        pose_bones["!face01_CTRL"].custom_shape_scale_xyz = [4,4,1.5]
        pose_bones["!face01_CTRL"].custom_shape_translation[2] = 0.035
        pose_bones["!face02_CTRL"].custom_shape_scale_xyz = [4,4,1.5]
        pose_bones["!face03_CTRL"].custom_shape_scale_xyz = [4,4,1.5]
        pose_bones["!face03_CTRL"].custom_shape_translation[2] = -0.035

        # EYE CONTROL
        source = bpy.data.objects[bpy.context.scene.byanon_active_storm_armature.name]
        prefix = source.pose.bones["pelvis"].parent.name
        rig = bpy.data.objects[bpy.context.scene.byanon_active_storm_rig.name]
        for side in ("L", "R"):
            offset = f"!OFFSET_eye_{side}"
            _start_duplicate(edit_bones, offset)
            control = edit_bones[offset + ".001"]
            control.name = f"EYE_CTRL_{side}"
            control.head.y -= 0.07
            control.tail.y -= 0.07
            control.length *= 5
            mode(mode="POSE")

        _start_duplicate(edit_bones, "EYE_CTRL_R")
        parent = edit_bones["EYE_CTRL_R.001"]
        parent.name = "EYE_CTRL_PARENT"
        edit_bones["EYE_CTRL_R"].parent = parent
        edit_bones["EYE_CTRL_L"].parent = parent
        parent.head.x += (edit_bones["EYE_CTRL_L"].head.x - parent.head.x) * 0.5
        parent.tail.x = parent.head.x
        parent.length *= 4.5
        mode(mode="OBJECT")

        # The imported UV drivers belong to the node trees. Access them directly
        # without changing active mesh or editing the armature a second time.
        for suffix in ("r", "l"):
            eye = bpy.data.objects[f"{prefix} eye_{suffix}"]
            tree = eye.material_slots[0].material.node_tree
            for i in range(1, 5):
                tree.driver_remove(f'nodes["uvOffset0"].inputs[{i}].default_value')
        bpy.context.view_layer.objects.active = rig
        mode(mode="POSE")

        # FACE COLLECTION
        for i in range(1, 10):
            self.add_to_col_exclusive(bones[f"!eye_0{i}.L"], col)
            self.add_to_col_exclusive(bones[f"!eye_0{i}.R"], col)
        for i in range(10, 12):
            self.add_to_col_exclusive(bones[f"!eye_{i}.L"], col)
            self.add_to_col_exclusive(bones[f"!eye_{i}.R"], col)
        for side in ["L", "R"]:
            self.add_to_col_exclusive(bones[f"!OFFSET_eye_{side}"], col)
            self.add_to_col_exclusive(bones[f"EYE_CTRL_{side}"], col)
            for i in range(1, 8):
                self.add_to_col_exclusive(bones[f"!lip_0{i}.{side}"], col)
            self.add_to_col_exclusive(bones[f"LIP_CTRL_TOP_{side}"], col)
            self.add_to_col_exclusive(bones[f"LIP_CTRL_UNDER_{side}"], col)
            for i in range(1,7):
                self.add_to_col_exclusive(bones[f"!mayu_0{i}.{side}"], col)
            self.add_to_col_exclusive(bones[f"mayu_parent.{side}"],col)
        for i in range(1,5):
            self.add_to_col_exclusive(bones[f"!tongue0{i}"], col)

        self.add_to_col_exclusive(bones[f"!lip_c00"], col)
        self.add_to_col_exclusive(bones[f"!lip_c10"], col)
        self.add_to_col_exclusive(bones[f"JAW_TARGET"], col)
        self.add_to_col_exclusive(bones[f"EYE_CTRL_PARENT"], col)
        self.add_to_col_exclusive(bones["!face01_CTRL"], col)
        self.add_to_col_exclusive(bones["!face02_CTRL"], col)
        self.add_to_col_exclusive(bones["!face03_CTRL"], col)

        self.add_to_col_exclusive(bones["!nose"], col)
        self.add_to_col_exclusive(bones["!jaw"], col)
        self.add_to_col_exclusive(bones["!upper teeth"], col)
        self.add_to_col_exclusive(bones["!lower teeth"], col)
        self.add_to_col_exclusive(bones["!kuti_up"], col)
        self.add_to_col_exclusive(bones["!kuti_down"], col)

        self.add_to_col_exclusive(bones["!eyedown_l"], col)
        self.add_to_col_exclusive(bones["!eyeup_l"], col)
        self.add_to_col_exclusive(bones["!eyedown_r"], col)
        self.add_to_col_exclusive(bones["!eyeup_r"], col)

        self.add_to_col_exclusive(bones["JAW_CTRL"], arm.data.collections_all["ORG"])

        pose_bones["LIP_CTRL_TOP_L"].custom_shape_translation[1] = 0.001
        pose_bones["LIP_CTRL_UNDER_L"].custom_shape_translation[1] = -0.001
        pose_bones["LIP_CTRL_TOP_R"].custom_shape_translation[1] = 0.001
        pose_bones["LIP_CTRL_UNDER_R"].custom_shape_translation[1] = -0.001

        pose_bones["EYE_CTRL_PARENT"].custom_shape_scale_xyz[1] = 0.4
        pose_bones["EYE_CTRL_PARENT"].custom_shape_scale_xyz[2] = 0.4

        pose_bones["EYE_CTRL_R"].custom_shape = pose_bones["neck.001"].custom_shape
        pose_bones["EYE_CTRL_L"].custom_shape = pose_bones["neck.001"].custom_shape

        pose_bones["!OFFSET_eye_L"].custom_shape = pose_bones["neck.001"].custom_shape
        pose_bones["!OFFSET_eye_R"].custom_shape = pose_bones["neck.001"].custom_shape

        pose_bones["EYE_CTRL_R"].custom_shape_translation[1] = -0.01
        pose_bones["EYE_CTRL_L"].custom_shape_translation[1] = -0.01

        pose_bones["!OFFSET_eye_L"].custom_shape_scale_xyz[0] = 6
        pose_bones["!OFFSET_eye_R"].custom_shape_scale_xyz[0] = 6
        pose_bones["!OFFSET_eye_L"].custom_shape_scale_xyz[2] = 6
        pose_bones["!OFFSET_eye_R"].custom_shape_scale_xyz[2] = 6

        pose_bones["mayu_parent.L"].custom_shape_scale_xyz[0] = 12
        pose_bones["mayu_parent.L"].custom_shape_scale_xyz[1] = 2
        pose_bones["mayu_parent.L"].custom_shape_scale_xyz[2] = 2
        pose_bones["mayu_parent.L"].custom_shape_rotation_euler[1] = math.radians(-10)

        with bpy.data.libraries.load(f"{path}/blender/geo_node.blend") as (data_from, data_to):
            data_to.node_groups = data_from.node_groups
        bpy.context.scene.collection.objects.link(bpy.data.objects["EYE_CTRL_R"])
        bpy.context.scene.collection.objects.link(bpy.data.objects["EYE_CTRL_L"])
        obj_l = bpy.data.objects["EYE_CTRL_L"]
        obj_r = bpy.data.objects["EYE_CTRL_R"]

        obj_l.name += "_" + bpy.context.scene.byanon_active_storm_rig.name
        obj_r.name += "_" + bpy.context.scene.byanon_active_storm_rig.name

        for side, obj in (("L", obj_l), ("R", obj_r)):
            obj.constraints["COPY_PARENT"].target = rig
            obj.constraints["COPY_PARENT"].subtarget = "EYE_CTRL_PARENT"
            obj.constraints[f"COPY_{side}"].target = rig
            obj.constraints[f"COPY_{side}"].subtarget = f"EYE_CTRL_{side}"

        for side in ("L", "R"):
            eye = bpy.data.objects[f"{prefix} eye_{side.lower()}"]
            bpy.context.view_layer.objects.active = eye
            mod = eye.modifiers.new(name="GEO NODE", type="NODES")
            mod.node_group = bpy.data.node_groups[f"EYE_{side}"]
            tree = eye.material_slots[0].material.node_tree
            for index, attribute in enumerate(("eye_empty_x", "eye_empty_y"), start=1):
                node = tree.nodes.new("ShaderNodeAttribute")
                node.name = node.attribute_name = attribute
                for uv in ("uvOffset0", "uvOffset1"):
                    if uv in tree.nodes:
                        tree.links.new(node.outputs["Vector"], tree.nodes[uv].inputs[index])

        bpy.context.view_layer.objects.active = rig
        mode(mode="POSE")
        arm.data.collections_all["ORG"].is_visible = False

    def add_to_col_exclusive(self,bone,col):
        for collection in tuple(bone.collections):
            collection.unassign(bone)
        col.assign(bone)

    def add_face_constraint(self, bone_name, inf, subtarget1="LIP_CTRL_TOP_L", subtarget2="!kuti_up"):
        pose_bones = bpy.context.active_object.pose.bones
        constraint = pose_bones[bone_name].constraints.new("ARMATURE")
        constraint.targets.new()
        constraint.targets[0].target = pose_bones["!OFFSET_eye_L"].id_data
        constraint.targets[0].subtarget = subtarget1
        constraint.targets[0].weight = inf
        constraint.targets.new()
        constraint.targets[1].target = pose_bones["!OFFSET_eye_L"].id_data
        constraint.targets[1].subtarget = subtarget2
        constraint.targets[1].weight = 1-inf


class BakeEyes(bpy.types.Operator):
    bl_idname = "byanon.bake_eyes"
    bl_label = "bake eyes"
    bl_description = "Description that shows in blender tooltips"
    bl_options = {"REGISTER", "UNDO"}
    bake_rig: bpy.props.BoolProperty(
        name="Bake the entire rig? (makes sure we have animation data on the armature)",
        default=False
    )
    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        i = 0
        _l = False
        _r = False
        mode(mode="OBJECT")
        bpy.ops.object.select_all(action="DESELECT")
        bpy.data.objects[context.scene.byanon_active_storm_armature.name].select_set(True)
        context.view_layer.objects.active = bpy.data.objects[context.scene.byanon_active_storm_armature.name]
        mode(mode="POSE")
        if self.bake_rig:
            bpy.ops.nla.bake(frame_start=context.scene.frame_start, frame_end=context.scene.frame_end, bake_types={'POSE'},use_current_action=True, only_selected=False)
        context.scene.xfbin_scene.active_action = context.active_object.animation_data.action
        mode(mode="OBJECT")
        bpy.ops.object.select_all(action="DESELECT")
        bpy.data.objects[context.scene.byanon_active_storm_rig.name].select_set(True)
        context.view_layer.objects.active = bpy.data.objects[context.scene.byanon_active_storm_rig.name]
        mode(mode="POSE")
        pose_bones = bpy.context.active_object.pose.bones
        # lst = []
        for mat in context.scene.xfbin_scene.xfbin_materials:
            if mat.material.name.endswith(bpy.data.objects[bpy.data.objects[context.scene.byanon_active_storm_armature.name].pose.bones["pelvis"].parent.name+" eye_l"].material_slots[0].material.name) or mat.material.name.endswith(bpy.data.objects[bpy.data.objects[context.scene.byanon_active_storm_armature.name].pose.bones["pelvis"].parent.name+" eye_r"].material_slots[0].material.name):
                # for frame in range(context.scene.frame_start,context.scene.frame_end+1):
                context.scene.frame_set(context.scene.frame_start)
                # context.view_layer.update()
                if mat.material.name.endswith("_l"):
                    obj_name = bpy.data.objects[context.scene.byanon_active_storm_armature.name].pose.bones["pelvis"].parent.name+" eye_l"
                else:
                    obj_name = bpy.data.objects[context.scene.byanon_active_storm_armature.name].pose.bones["pelvis"].parent.name+" eye_r"

                def material_bullshit(obj_name):
                    context.view_layer.objects.active = bpy.data.objects[obj_name]
                    obj = bpy.context.object.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
                    mat.uvOffset0[0] = obj.attributes['eye_empty_x'].data[0].value
                    mat.uvOffset0[1] =  obj.attributes['eye_empty_y'].data[0].value
                    mat.uvOffset1[0] = obj.attributes['eye_empty_x'].data[0].value
                    mat.uvOffset1[1] = obj.attributes['eye_empty_y'].data[0].value
                    mat.uvScale0[0] = bpy.data.objects[obj_name].material_slots[0].material.node_tree.nodes[f"uvOffset0"].inputs[3].default_value
                    mat.uvScale0[1] = bpy.data.objects[obj_name].material_slots[0].material.node_tree.nodes[f"uvOffset0"].inputs[4].default_value
                    mat.uvScale1[0] = bpy.data.objects[obj_name].material_slots[0].material.node_tree.nodes[f"uvOffset0"].inputs[3].default_value
                    mat.uvScale1[1] = bpy.data.objects[obj_name].material_slots[0].material.node_tree.nodes[f"uvOffset0"].inputs[4].default_value
                    mat.blendRate[0] =  bpy.data.objects[obj_name].material_slots[0].material.xfbin_material_data.blendRate[0]
                    mat.blendRate[1] =  bpy.data.objects[obj_name].material_slots[0].material.xfbin_material_data.blendRate[1]
                    mat.alpha =  bpy.data.objects[obj_name].material_slots[0].material.xfbin_material_data.alpha
                    mat.glare =  bpy.data.objects[obj_name].material_slots[0].material.xfbin_material_data.glare
                    bpy.ops.xfbin_scene.add_keyframe(category='MATERIAL', material_index=i, slot_name="")
                    context.view_layer.objects.active = bpy.data.objects[context.scene.byanon_active_storm_rig.name]
                material_bullshit(obj_name)
                mode(mode='POSE')
                bpy.ops.pose.select_all(action="DESELECT")
                set_pose_bone_selected(pose_bones["EYE_CTRL_PARENT"], True)
                last_frame = context.scene.frame_current
                bpy.ops.screen.keyframe_jump(next=True)
                while context.scene.frame_current != last_frame:
                    material_bullshit(obj_name)
                    last_frame = context.scene.frame_current
                    bpy.ops.screen.keyframe_jump(next=True)
                if mat.material.name.endswith("_l"):
                    bpy.ops.pose.select_all(action="DESELECT")
                    set_pose_bone_selected(pose_bones["EYE_CTRL_L"], True)
                    last_frame = context.scene.frame_current
                    bpy.ops.screen.keyframe_jump(next=True)
                    while context.scene.frame_current != last_frame:
                        material_bullshit(obj_name)
                        last_frame = context.scene.frame_current
                        bpy.ops.screen.keyframe_jump(next=True)
                else:
                    bpy.ops.pose.select_all(action="DESELECT")
                    set_pose_bone_selected(pose_bones["EYE_CTRL_PARENT"], True)
                    last_frame = context.scene.frame_current
                    bpy.ops.screen.keyframe_jump(next=True)
                    while context.scene.frame_current != last_frame:
                        material_bullshit(obj_name)
                        last_frame = context.scene.frame_current
                        bpy.ops.screen.keyframe_jump(next=True)
                if mat.material.name.endswith("_l"):
                    _l = True
                else:
                    _r = True
                print("_l = ", _l, " _r = ","r")
            i+=1
        if _l == False or _r == False:
            self.add_materials(context, _l, _r, i)
        return {"FINISHED"}
    def add_materials(self, context, _l, _r, i):
        slot_name = bpy.data.objects[context.scene.byanon_active_storm_armature.name].animation_data.action_slot.name_display
        if len(context.scene.xfbin_scene.xfbin_materials) == i and _l == False:
            bpy.ops.xfbin_scene_mat.add()
            i+=1
            mat = context.scene.xfbin_scene.xfbin_materials[i-1]
            mat.material = bpy.data.objects[bpy.data.objects[context.scene.byanon_active_storm_armature.name].pose.bones["pelvis"].parent.name+" eye_l"].material_slots[0].material
            mat.name = slot_name+"::"+mat.material.name

            bpy.data.objects[bpy.data.objects[context.scene.byanon_active_storm_armature.name].pose.bones["pelvis"].parent.name+" eye_l"].material_slots[0].material.node_tree.nodes["SceneUVoffset0"].attribute_name = f"xfbin_scene.xfbin_materials[\"{mat.name}\"].uvOffset0"
            bpy.data.objects[bpy.data.objects[context.scene.byanon_active_storm_armature.name].pose.bones["pelvis"].parent.name+" eye_l"].material_slots[0].material.node_tree.nodes["SceneUVscale0"].attribute_name = f"xfbin_scene.xfbin_materials[\"{mat.name}\"].uvScale0"
            bpy.data.objects[bpy.data.objects[context.scene.byanon_active_storm_armature.name].pose.bones["pelvis"].parent.name+" eye_l"].material_slots[0].material.node_tree.nodes["SceneUVoffset1"].attribute_name = f"xfbin_scene.xfbin_materials[\"{mat.name}\"].uvOffset1"
            bpy.data.objects[bpy.data.objects[context.scene.byanon_active_storm_armature.name].pose.bones["pelvis"].parent.name+" eye_l"].material_slots[0].material.node_tree.nodes["SceneUVscale1"].attribute_name = f"xfbin_scene.xfbin_materials[\"{mat.name}\"].uvScale1"
            bpy.data.objects[bpy.data.objects[context.scene.byanon_active_storm_armature.name].pose.bones["pelvis"].parent.name+" eye_l"].material_slots[0].material.node_tree.nodes["SceneBlendRate"].attribute_name = f"xfbin_scene.xfbin_materials[\"{mat.name}\"].blendRate"
        if len(context.scene.xfbin_scene.xfbin_materials) == i and _r == False:
            bpy.ops.xfbin_scene_mat.add()
            i+=1
            mat = context.scene.xfbin_scene.xfbin_materials[i-1]
            mat.material = bpy.data.objects[bpy.data.objects[context.scene.byanon_active_storm_armature.name].pose.bones["pelvis"].parent.name+" eye_r"].material_slots[0].material
            mat.name = slot_name+"::"+mat.material.name

            bpy.data.objects[bpy.data.objects[context.scene.byanon_active_storm_armature.name].pose.bones["pelvis"].parent.name+" eye_r"].material_slots[0].material.node_tree.nodes["SceneUVoffset0"].attribute_name = f"xfbin_scene.xfbin_materials[\"{mat.name}\"].uvOffset0"
            bpy.data.objects[bpy.data.objects[context.scene.byanon_active_storm_armature.name].pose.bones["pelvis"].parent.name+" eye_r"].material_slots[0].material.node_tree.nodes["SceneUVscale0"].attribute_name = f"xfbin_scene.xfbin_materials[\"{mat.name}\"].uvScale0"
            bpy.data.objects[bpy.data.objects[context.scene.byanon_active_storm_armature.name].pose.bones["pelvis"].parent.name+" eye_r"].material_slots[0].material.node_tree.nodes["SceneUVoffset1"].attribute_name = f"xfbin_scene.xfbin_materials[\"{mat.name}\"].uvOffset1"
            bpy.data.objects[bpy.data.objects[context.scene.byanon_active_storm_armature.name].pose.bones["pelvis"].parent.name+" eye_r"].material_slots[0].material.node_tree.nodes["SceneUVscale1"].attribute_name = f"xfbin_scene.xfbin_materials[\"{mat.name}\"].uvScale1"
            bpy.data.objects[bpy.data.objects[context.scene.byanon_active_storm_armature.name].pose.bones["pelvis"].parent.name+" eye_r"].material_slots[0].material.node_tree.nodes["SceneBlendRate"].attribute_name = f"xfbin_scene.xfbin_materials[\"{mat.name}\"].blendRate"

        self.execute(context)
        return {"FINISHED"}

classes = [FaceGenerator, RepairFaceControls, BakeEyes]
def register():
    for i in classes:
        bpy.utils.register_class(i)
def unregister():
    for i in classes:
        bpy.utils.unregister_class(i)
