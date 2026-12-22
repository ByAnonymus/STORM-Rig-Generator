"""Exercise the full control → rig → source → skinned mesh path in Blender."""

import bpy
from mathutils import Vector


def check_face_motion(source, rig):
    storm1 = source["is_storm1"]
    cases = {
        "!face01_CTRL": "face01",
        "!face02_CTRL": "face02",
        "!face03_CTRL": "face03",
        "mayu_parent.L": "mayu_l03",
        "!mayu_01.R": "mayu_r01",
        "!OFFSET_eye_R": "eyeup_r",
        "!eye_01.L": "eye_l01",
        "!eye_01.R": "eye_r04" if storm1 else "eye_r01",
        "!eye_11.R": "eye_r11",
        "!eyedown_l": "eyedown_l",
        "LIP_CTRL_TOP_L": "lip08" if storm1 else "lip_l04",
        "LIP_CTRL_UNDER_R": "lip16" if storm1 else "lip_r07",
        "!lip_c00": "lip01" if storm1 else "lip_c00",
        "!lip_01.R": "lip03" if storm1 else "lip_r01",
        "JAW_TARGET": "kuti_down",
        "!jaw": "jaw",
        "!nose": "nose",
        "!tongue01": "tongue01",
        "!upper teeth": "upper teeth",
    }
    mesh = bpy.data.meshes.new("Face motion test")
    # Offset from each pivot so rotations (particularly the jaw) move a vertex.
    mesh.from_pydata([source.data.bones[name].head_local + Vector((0.01, -0.02, 0.01))
                      for name in cases.values()], [], [])
    skin = bpy.data.objects.new(mesh.name, mesh)
    bpy.context.collection.objects.link(skin)
    for i, name in enumerate(cases.values()):
        skin.vertex_groups.new(name=name).add([i], 1.0, "REPLACE")
    skin.modifiers.new("Skin", "ARMATURE").object = source

    def positions():
        bpy.context.view_layer.update()
        obj = skin.evaluated_get(bpy.context.evaluated_depsgraph_get())
        return {name: v.co.copy() for name, v in zip(cases.values(), obj.data.vertices)}

    def test_pose(name):
        control = rig.pose.bones[name]
        before = positions()
        saved = control.location.copy()
        control.location += Vector((0.012, 0, 0.012))
        after = positions()
        control.location = saved
        output = cases[name]
        assert (after[output] - before[output]).length > 0.0001, (name, output)
        if name == "mayu_parent.L":
            assert (after["mayu_r01"] - before["mayu_r01"]).length < 0.00001

    for control in cases:
        test_pose(control)

    # Simulate an older rig with a missing connection. Preserve any baked action.
    original = rig.pose.bones["ORG-mayu_03.L"]
    link = next(c for c in original.constraints if c.type == "COPY_TRANSFORMS")
    original.constraints.remove(link)
    action = rig.animation_data.action
    assert bpy.context.active_object == rig
    for _ in range(2):
        assert bpy.ops.byanon.repair_face_controls() == {"FINISHED"}
        assert rig.animation_data.action == action
        assert len([c for c in original.constraints if c.type == "COPY_TRANSFORMS"]) == 1
    test_pose("mayu_parent.L")
    bpy.data.objects.remove(skin, do_unlink=True)
    bpy.data.meshes.remove(mesh)
    bpy.context.view_layer.update()
    print("PASS face deformation and repair", len(cases), "controls")
