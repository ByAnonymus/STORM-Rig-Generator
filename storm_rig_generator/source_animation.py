"""Temporarily suspend motion on the imported STORM object during rig generation."""

from contextlib import contextmanager
from math import ceil, floor


# Snapshot channels individually. Matrix decomposition can change Euler winding,
# quaternion signs and negative scales, especially on partially keyed bones.
_TRANSFORMS = {
    "location": (0, 0, 0),
    "rotation_euler": (0, 0, 0),
    "rotation_quaternion": (1, 0, 0, 0),
    "rotation_axis_angle": (0, 0, 1, 0),
    "scale": (1, 1, 1),
}
_OBJECT_TRANSFORMS = {
    **_TRANSFORMS,
    "delta_location": (0, 0, 0),
    "delta_rotation_euler": (0, 0, 0),
    "delta_rotation_quaternion": (1, 0, 0, 0),
    "delta_scale": (1, 1, 1),
}


def has_motion(source):
    """An AnimData block alone may contain only drivers or muted tracks."""
    anim = source.animation_data
    if not anim:
        return False
    if anim.action is not None:
        return True
    return anim.use_nla and any(
        not track.mute and any(not strip.mute for strip in track.strips)
        for track in anim.nla_tracks
    )


def transfer_frames(source, scene):
    """Sample the source's action slot and playing NLA strips in scene time."""
    anim = source.animation_data
    spans = []
    solo = False
    if anim and anim.use_nla:
        tracks = anim.nla_tracks
        solo = any(track.is_solo for track in tracks)
        spans.extend(
            (strip.frame_start, strip.frame_end)
            for track in tracks if not track.mute and (track.is_solo or not solo)
            for strip in track.strips if not strip.mute
        )
    if anim and anim.action and not solo:
        action = anim.action
        if action.use_frame_range or not hasattr(anim, "action_slot"):
            spans.append(action.frame_range)
        elif anim.action_slot:
            for layer in action.layers:
                for strip in layer.strips:
                    bag = strip.channelbag(anim.action_slot)
                    if bag:
                        spans.extend(curve.range() for curve in bag.fcurves if not curve.mute)

    if not spans:
        spans.append((scene.frame_start, scene.frame_end))
    start = min(span[0] for span in spans)
    end = max(span[1] for span in spans)
    # Include fractional clip boundaries as well as the frames between them.
    boundaries = {value for span in spans for value in span if value % 1}
    return sorted(boundaries.union(range(ceil(start), floor(end) + 1)))


def _snapshot(owner, channels):
    return {key: tuple(getattr(owner, key)) for key in channels}


def _set_channels(owner, channels):
    for key, value in channels.items():
        setattr(owner, key, value)


@contextmanager
def visible_source(context, source):
    """Keep the original evaluable while editing or sampling playback frames."""
    layer = context.view_layer
    hidden = source.hide_get(view_layer=layer)
    disabled = source.hide_viewport
    locked = source.hide_select
    anim = source.animation_data
    driver = anim.drivers.find("hide_viewport") if anim else None
    if not (hidden or disabled or locked or driver):
        yield
        return

    was_muted = driver.mute if driver else None
    try:
        if driver:
            driver.mute = True
        source.hide_viewport = False
        source.hide_select = False
        if hidden:
            source.hide_set(False, view_layer=layer)
        layer.update()
        yield
    finally:
        if hidden:
            source.hide_set(True, view_layer=layer)
        source.hide_select = locked
        source.hide_viewport = disabled
        if driver:
            driver.mute = was_muted
        layer.update()


@contextmanager
def rest_for_generation(context, source):
    """Keep the original action alive and restore it even on cancellation.

    Call after the importer normalizes names so Blender can update F-curve
    paths while the action is still assigned. Never clear source AnimData.
    """
    if not has_motion(source):
        yield False
        return

    scene = context.scene
    anim = source.animation_data
    action = anim.action
    slot = getattr(anim, "action_slot", None)  # Blender 4.4+
    use_nla = anim.use_nla
    auto_key = scene.tool_settings.use_keyframe_insert_auto
    frame, subframe = scene.frame_current, scene.frame_subframe
    placement = _snapshot(source, _OBJECT_TRANSFORMS)
    pose = {bone.name: _snapshot(bone, _TRANSFORMS) for bone in source.pose.bones}
    try:
        scene.tool_settings.use_keyframe_insert_auto = False
        anim.use_nla = False
        if action is not None:
            anim.action = None
        _set_channels(source, _OBJECT_TRANSFORMS)
        for bone in source.pose.bones:
            _set_channels(bone, _TRANSFORMS)
        context.view_layer.update()
        yield True
    finally:
        # Re-fetch pose bones by name after the adapter's Edit mode round trip.
        try:
            _set_channels(source, placement)
            for name, channels in pose.items():
                bone = source.pose.bones.get(name)
                if bone is not None:
                    _set_channels(bone, channels)
        finally:
            scene.tool_settings.use_keyframe_insert_auto = auto_key
            anim.use_nla = use_nla
            if action is not None:
                anim.action = action
                if hasattr(anim, "action_slot"):
                    anim.action_slot = slot
            # Re-evaluate the keys now, even if the timeline hasn't moved.
            scene.frame_set(frame, subframe=subframe)


def copy_for_generation(source):
    """Keep temporary armatures editable while the generator rebuilds the skeleton."""
    duplicate = source.copy()
    anim = duplicate.animation_data
    # XFBIN can drive visibility from trall's opacity. Removing trall from
    # the working copy would then hide the entire object before Make Spine.
    if anim and anim.drivers.find("hide_viewport"):
        duplicate.driver_remove("hide_viewport")
    duplicate.hide_viewport = False
    duplicate.hide_select = False
    if anim and not anim.use_nla and anim.action is None:
        for track in list(anim.nla_tracks):
            anim.nla_tracks.remove(track)
    return duplicate
