"""Blender checks for adapting an already animated source. See DEVELOPMENT.md."""

import bpy


def check_root_visibility(source):
    root = source.pose.bones["trall"]
    if "opacity" not in root:
        return
    curve = source.animation_data.drivers.find("hide_viewport")
    assert curve and not curve.mute and curve.driver.is_valid
    assert curve.driver.variables[0].targets[0].id == source
    assert source.visible_get() == bool(root["opacity"])
    rig = bpy.data.objects[bpy.context.scene.byanon_active_storm_rig.name]
    assert rig.visible_get() and not rig.animation_data.drivers.find("hide_viewport")
    # Reveal the source through its original driver before reading evaluated
    # pose matrices or using operators that require an active source.
    if not source.visible_get():
        root["opacity"] = 1.0
        source.update_tag()
        bpy.context.view_layer.update()
        assert source.visible_get()


def verify_finalized(source, rig, original_action=None):
    context = bpy.context
    assert context.active_object == rig and rig.mode == "POSE"
    assert not any(obj.name.startswith(rig.name + "_INT") for obj in bpy.data.objects)
    assert not any(data.name.startswith(rig.name + "_INT") for data in bpy.data.armatures)
    assert not any("BONEMERGE" in c.name for b in rig.pose.bones for c in b.constraints)
    assert source.pose.bones["l forearm"].constraints["BONEMERGE-ATTACH-ROT"].target == rig
    anim = rig.animation_data
    assert anim.action and anim.action != original_action
    if hasattr(anim, "action_slot"):
        curves = anim.action.layers[0].strips[0].channelbag(anim.action_slot).fcurves
    else:
        curves = anim.action.fcurves
    paths = {curve.data_path for curve in curves}
    assert any(path.startswith('pose.bones["forearm_fk.L"].rotation') for path in paths)
    assert not any(path.startswith(('pose.bones["DEF-', 'pose.bones["ORG-', 'pose.bones["MCH-'))
                   for path in paths)
    return paths


def add_motion(source, nla):
    # A second slot makes it possible to catch accidental rebinding to slot 1.
    action = bpy.data.actions.new("STORM Motion")
    anim = source.animation_data_create()
    anim.action = action
    if hasattr(anim, "action_slot"):
        other_slot = action.slots.new("OBJECT", "Another character")
        other = bpy.data.objects.new("Another character", None)
        other.animation_data_create().action = action
        other.animation_data.action_slot = other_slot
        other.keyframe_insert("location", frame=100)
        bpy.data.objects.remove(other)
        anim.action_slot = action.slots.new("OBJECT", "STORM character")

    for frame, value in ((1, 0.0), (9, 0.15)):
        for name in ("l forearm", "r calf", "l finger11", "head"):
            joint = source.pose.bones[name]
            joint.rotation_mode = "XYZ"
            joint.rotation_euler.x = value
            joint.keyframe_insert(data_path="rotation_euler", frame=frame)
        source.location.x = value
        source.keyframe_insert(data_path="location", frame=frame)
        pelvis = source.pose.bones["pelvis"]
        pelvis.location.y = value / 10
        pelvis.keyframe_insert(data_path="location", frame=frame)
    source.pose.bones["neck"].rotation_mode = "AXIS_ANGLE"
    source.pose.bones["neck"].rotation_axis_angle = (0.08, 1, 0, 0)
    source.pose.bones["r hand"].rotation_quaternion = (0.98, 0.01, 0, 0.02)
    source.pose.bones["l hand"].scale = (1.01, 1.02, 1.03)
    source.delta_location.z = 0.025
    if nla:
        slot = getattr(anim, "action_slot", None)
        anim.action = None
        strip = anim.nla_tracks.new().strips.new("Clip", 3, action)
        if slot:
            strip.action_slot = slot
        # Blender may initialize the range using the empty first slot.
        strip.action_frame_end = 9
        strip.action_frame_start = 1
        strip.frame_start = 3.5
        strip.frame_end = 11.5

    bpy.context.scene.frame_set(5, subframe=0.25)
    return action


def channels(source):
    return [tuple(source.location), tuple(source.delta_location),
            tuple(source.pose.bones["l forearm"].rotation_euler),
            tuple(source.pose.bones["neck"].rotation_axis_angle),
            tuple(source.pose.bones["r hand"].rotation_quaternion),
            tuple(source.pose.bones["l hand"].scale),
            tuple(source.pose.bones["pelvis"].location)]


def run(storm, source, nla, manual, snapshot, sample_motion, edges=False):
    scene = bpy.context.scene
    ctx = bpy.context
    if manual:
        # Reference workflow on the previous release, starting from rest.
        assert bpy.ops.byanon.storm_rig_adapter() == {"FINISHED"}
        check_root_visibility(source)
        bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.select_all(action="DESELECT")
        ctx.view_layer.objects.active = source
        source.select_set(True)
        if not edges:
            assert bpy.ops.byanon.storm_rig_unbonemerger() == {"FINISHED"}

    action = add_motion(source, nla)
    anim = source.animation_data
    slot = getattr(anim, "action_slot", None)
    expected = channels(source)
    assert expected[0][0] > 0 and expected[2][0] > 0
    scene.tool_settings.use_keyframe_insert_auto = True

    def check_restored():
        assert source.animation_data == anim
        if nla:
            assert anim.action is None and anim.use_nla
            assert anim.nla_tracks[0].strips[0].action == action
        else:
            assert anim.action == action
            assert getattr(anim, "action_slot", None) == slot
        assert scene.frame_current == 5 and scene.frame_subframe == 0.25
        assert scene.tool_settings.use_keyframe_insert_auto
        assert channels(source) == expected, (channels(source), expected)

    transfer = storm.rig_adapt.STORM_Rig_Transfer
    bake = transfer._bake
    visual = {}
    controls = ("forearm_fk.L", "calf_fk.R", "torso", "head.001")

    def capture(context, rig, output, frames):
        expected_range = (3.5, 11.5) if nla else (1, 9)
        assert (frames[0], frames[-1]) == expected_range, frames
        for frame in ((4, 5, 11) if nla else (1, 5, 9)):
            scene.frame_set(frame)
            visual[frame] = {name: rig.pose.bones[name].matrix.copy() for name in controls}
        bake(context, rig, output, frames)

    transfer._bake = staticmethod(capture)
    if manual:
        source.select_set(False)
        rig = bpy.data.objects[scene.byanon_active_storm_rig.name]
        ctx.view_layer.objects.active = rig
        rig.select_set(True)
        if edges:
            constrained = rig.pose.bones["clavicle.L"]
            constraint = constrained.constraints.new("LIMIT_LOCATION")
            constraint.name = "User constraint"
            driven = rig.pose.bones["clavicle.R"]
            driver = driven.driver_add("location", 0)
            driver.driver.expression = "0.02"
            original = rig.pose.bones["root_pivot"]
            original.keyframe_insert("location", frame=3)
            previous_action = rig.animation_data.action
            legacy = bpy.data.objects.new(rig.name + "_INT", source.data.copy())
            legacy.data.name = legacy.name
            ctx.collection.objects.link(legacy)
            ctx.view_layer.update()
            add_link = storm.rig_adapt._set_bonemerge_constraint
            add_link(legacy.pose.bones["l forearm"], source, "BONEMERGE-ATTACH-ROT")
            add_link(rig.pose.bones["forearm_fk.L"], legacy, "BONEMERGE-ATTACH-ROT")
        assert bpy.ops.byanon.storm_rig_transfer() == {"FINISHED"}
    else:
        # Model a generation exception after detaching a single-user action.
        class ExpectedFailure(Exception):
            pass

        try:
            with storm.source_animation.rest_for_generation(ctx, source) as animated:
                assert animated and anim.action is None and not anim.use_nla
                assert not scene.tool_settings.use_keyframe_insert_auto
                assert source.matrix_basis.is_identity
                assert all(b.matrix_basis.is_identity for b in source.pose.bones)
                raise ExpectedFailure
        except ExpectedFailure:
            pass
        check_restored()
        assert bpy.ops.byanon.storm_rig_adapter() == {"FINISHED"}
        rig = bpy.data.objects[scene.byanon_active_storm_rig.name]

    paths = verify_finalized(source, rig, action)
    check_root_visibility(source)
    if edges:
        assert constrained.constraints.get("User constraint") == constraint
        assert driver in rig.animation_data.drivers[:]
        assert rig.animation_data.action != previous_action and previous_action.use_fake_user
        assert not any(path.startswith((driven.path_from_id(), constrained.path_from_id())) for path in paths)
    for frame, poses in visual.items():
        scene.frame_set(frame)
        for name, expected_matrix in poses.items():
            delta = rig.pose.bones[name].matrix - expected_matrix
            assert max(abs(value) for row in delta for value in row) < 0.002, (frame, name, delta)
        source_forearm = source.matrix_world @ source.pose.bones["l forearm"].matrix
        rig_forearm = rig.matrix_world @ rig.pose.bones["l forearm"].matrix
        assert (source_forearm.translation - rig_forearm.translation).length < 0.002
    scene.frame_set(5, subframe=0.25)
    check_restored()
    if edges:
        # Fail after the action is written, then run again from an attached source.
        baked = rig.animation_data.action
        action_count = len(bpy.data.actions)

        def fail_bake(*args):
            bake(*args)
            raise RuntimeError("Test bake failure")

        transfer._bake = staticmethod(fail_bake)
        try:
            bpy.ops.byanon.storm_rig_transfer()
        except RuntimeError as exc:
            assert "Test bake failure" in str(exc)
        else:
            raise AssertionError("Expected the transfer to fail")
        assert rig.animation_data.action == baked and len(bpy.data.actions) == action_count
        assert bpy.context.active_object == rig and rig.mode == "POSE"
        assert source.pose.bones["l forearm"].constraints["BONEMERGE-ATTACH-ROT"].target == rig
        assert not any(obj.name.startswith(rig.name + "_INT") for obj in bpy.data.objects)
        check_restored()
        transfer._bake = staticmethod(capture)
        assert bpy.ops.byanon.storm_rig_transfer() == {"FINISHED"}
        verify_finalized(source, rig, action)
    state = dict(transferred=snapshot(rig))
    state["motion"] = sample_motion(rig)
    assert state["motion"][1]["forearm_fk.L"] != state["motion"][9]["forearm_fk.L"]
    print("PASS animated source", "NLA" if nla else "active action", "manual" if manual else "automatic")
    return state
