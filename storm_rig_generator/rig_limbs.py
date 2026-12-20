"""Post-process Rigify limbs. Keep edit-bone references inside one Edit session."""


def align_twists(edits, arm_groups):
    """Align both generated controls and ORGs before Fix Merged Armature."""
    def align_group(group, indices, target):
        for i in indices:
            for side in ("L", "R"):
                reference = edits[f"ORG-!{target}.{side}"]
                name = f"!{group} bone{i:02}.{side}"
                edits["ORG-" + name].align_orientation(reference)
                edits[name].align_orientation(reference)

    for group in arm_groups:
        align_group(group, range(2, 7), "hand")
    align_group("foot", range(1, 3), "calf")
    align_group("foot", range(3, 6), "foot")

def configure_twists(rig, arm_groups):
    """The first arm bone is free. The last three foot twists only copy Z."""
    pose = rig.pose.bones
    for side in ("L", "R"):
        constraints = pose[f"ORG-!arm bone01.{side}"].constraints
        constraints.remove(constraints["Copy Transforms"])

    for group in (*arm_groups, "foot"):
        if group == "foot":
            first, proximal, distal = 1, "calf", "foot"
        else:
            first, proximal, distal = 2, "forearm", "hand"
        for offset, weight in enumerate((0.5, 0.75, 0.25, 0.5, 0.75)):
            target = proximal if offset < 2 else distal
            for side in ("L", "R"):
                name = f"ORG-!{group} bone{first + offset:02}.{side}"
                constraints = pose[name].constraints
                constraints.remove(constraints["Copy Transforms"])
                rotation = constraints.new("COPY_ROTATION")
                rotation.target = rig
                rotation.subtarget = f"ORG-!{target}.{side}"
                if target == "foot":
                    rotation.use_x = rotation.use_y = False
                rotation.influence = weight
                if target != "foot":
                    track = constraints.new("DAMPED_TRACK")
                    track.target = rig
                    track.subtarget = f"DEF-!{target}.{side}"


# Preserve creation and driver order. Each tuple defines one IK chain.
_CHAINS = (("thigh", "calf", "foot"), ("upperarm", "forearm", "hand"))


def create_stretch_bones(edits):
    """Create all four distance probes before rebuilding the pose once."""
    for start, _, end in _CHAINS:
        for side in ("L", "R"):
            probe = edits.new(f"IK-STR-{start}.{side}")
            probe.head = edits[f"{start}_ik.{side}"].head
            probe.tail = edits[f"{end}_ik.{side}"].head
            probe.parent = edits[f"MCH-{start}_parent.{side}"]


def configure_stretch(rig):
    """Drive both IK variants from the world Y scale of the matching probe."""
    mch = rig.data.collections_all["MCH"]
    pose = rig.pose.bones
    for start, joint, _ in _CHAINS:
        for side in ("L", "R"):
            name = f"IK-STR-{start}.{side}"
            mch.assign(rig.data.bones[name])
            stretch = pose[name].constraints.new("STRETCH_TO")
            stretch.target = rig
            stretch.subtarget = f"MCH-{start}_ik_target.{side}"
            constraints = pose[f"MCH-{joint}_ik.{side}"].constraints
            for key in ("IK", "IK.001"):
                driver = constraints[key].driver_add("use_stretch").driver
                driver.type = "SCRIPTED"
                driver.expression = "distance>1.001"
                var = driver.variables.new()
                var.name = "distance"
                var.type = "TRANSFORMS"
                target = var.targets[0]
                target.id = rig
                target.bone_target = name
                target.transform_type = "SCALE_Y"
                target.transform_space = "WORLD_SPACE"
