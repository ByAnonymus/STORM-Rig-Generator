"""Run paired Blender processes and compare generated rig snapshots."""
import argparse
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
CASES = {
    "body": [],
    "face": ["--face", "--sleeves"],
    "storm1": ["--face", "--sleeves", "--storm1"],
}


def run(blender, root, out, flags):
    command = [blender, "--background", "--factory-startup", "--python-exit-code", "1",
               "--python", str(HERE / "blender_regression.py"), "--", str(root),
               str(out), *flags]
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf8", errors="replace", timeout=180)
    times = dict(re.findall(r"^(ADAPTER|TRANSFER) ([0-9.]+)s", result.stdout, re.M))
    expected = {"ADAPTER"} if "--static-only" in flags else {"ADAPTER", "TRANSFER"}
    if result.returncode or ("--animated" not in flags and times.keys() != expected) or not out.exists():
        print(result.stdout)
        raise RuntimeError(f"Blender failed for {root}")
    return json.loads(out.read_text(encoding="utf8")), {k: float(v) for k, v in times.items()}


def matching_motion(before, after):
    if before.keys() != after.keys():
        return False
    for frame, pose in before.items():
        if pose.keys() != after[frame].keys():
            return False
        for bone, matrix in pose.items():
            if any(abs(a - b) > 0.002 for a, b in zip(matrix, after[frame][bone], strict=True)):
                return False
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, help="Unmodified checkout with storm_rig_generator/")
    parser.add_argument("--candidate", type=Path, default=HERE.parent)
    parser.add_argument("--blender", default="blender")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--case", choices=CASES)
    parser.add_argument("--animated", action="store_true",
                        help="Compare manual transfer on the baseline with automatic transfer")
    parser.add_argument("--nla", action="store_true", help="Use an NLA strip for the animated test")
    parser.add_argument("--static-only", action="store_true", help="Compare static rig generation only")
    args = parser.parse_args()
    roots = {"before": args.baseline.resolve(), "after": args.candidate.resolve()}
    if args.nla:
        args.animated = True
    if args.animated and args.static_only:
        parser.error("Choose animated transfer or static generation")
    if args.runs < 1 or roots["before"] == roots["after"]:
        parser.error("Use two distinct source roots and at least one run.")
    for name, flags in CASES.items():
        if args.case and name != args.case:
            continue
        samples = {label: [] for label in roots}
        reference = None
        with tempfile.TemporaryDirectory() as temp:
            for i in range(args.runs):
                # Alternate order to reduce warm-cache bias.
                for label in (list(roots) if i % 2 == 0 else list(reversed(roots))):
                    out = Path(temp) / f"{i}-{label}.json"
                    options = list(flags)
                    if args.static_only:
                        options.append("--static-only")
                    if args.animated:
                        options.append("--animated")
                        if args.nla:
                            options.append("--nla")
                        if label == "before":
                            options.append("--manual")
                    state, timing = run(args.blender, roots[label], out, options)
                    print(name, i+1, label, timing, flush=True)
                    motion = state.pop("motion") if args.animated else None
                    if reference is None:
                        reference = state, motion
                    if reference[0] != state or (args.animated and not matching_motion(reference[1], motion)):
                        raise AssertionError(f"{name} snapshot changed. Run blender_regression.py "
                                             "for each root and diff the JSON files.")
                    samples[label].append(timing)
        if args.animated:
            print(f"PASS {name} manual and automatic motion agree within 0.002 per matrix component", flush=True)
            continue
        for stage in (("ADAPTER",) if args.static_only else ("ADAPTER", "TRANSFER")):
            before, after = (median(item[stage] for item in samples[label]) for label in roots)
            print(f"PASS {name} {stage}: {before:.4f}s -> {after:.4f}s ({before/after:.2f}x)",
                  flush=True)


if __name__ == "__main__":
    main()
