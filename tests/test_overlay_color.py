"""Run: python tests/test_overlay_color.py [BASELINE_OVERLAY.py]. No audio or windows."""
import importlib.util
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if len(sys.argv) > 1:
    spec = importlib.util.spec_from_file_location("overlay", sys.argv[1])
    overlay = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(overlay)
else:
    import overlay


def fresh(color="#e63c3c"):
    clock = [0.0]
    ov = overlay.Overlay(lambda: None, 2.0, window=False)
    ov.clock = lambda: clock[0]
    ov.animate_colors = True
    ov.configure({"color": color, "color_busy": "#ff7a1a", "haze": True})
    return ov, clock


def tick(ov, clock, stamp, state=None):
    if state is not None:
        ov.post(state)
    clock[0] = stamp
    ov.tick()
    return ov._live_color(ov.state)


for recording_color in ("#e63c3c", "#24c875", "#283adf"):
    ov, clock = fresh(recording_color)
    for stamp in (0, .08, .16, .24):
        tick(ov, clock, stamp, "arming" if stamp == 0 else None)
    before = ov.last.copy()
    orange = ov._live_color("arming")
    first = tick(ov, clock, .30, "recording")
    assert first == orange, ("State switch snapped colour", orange, first)
    assert np.array_equal(np.asarray(before), np.asarray(ov.last)), "First frame snapped the glow"
    colours = [first]
    for n in range(1, 8):
        colours.append(tick(ov, clock, .30 + n * .04))
    steps = np.abs(np.diff(np.asarray(colours, dtype=int), axis=0))
    assert steps.max() < 60 and len(set(colours)) >= 6, (colours, steps)
    assert colours[-1] == ov._target_color("recording")

    # Rapid reversal starts from the currently displayed intermediate shade.
    current = tick(ov, clock, .62, "arming")
    assert current == colours[-1]
    halfway = tick(ov, clock, .74)
    assert halfway != current
    assert tick(ov, clock, .74, "recording") == halfway
    intermediate = tick(ov, clock, .82)
    assert tick(ov, clock, .82, "busy") == intermediate

    # Cancelling a partly completed transition freezes that actual colour while
    # opacity falls, rather than flashing either endpoint during dismissal.
    shade = tick(ov, clock, .90)
    assert tick(ov, clock, .90, "idle") == shade
    for stamp in (.94, 1.02, 1.10, 1.22, 1.38):
        assert tick(ov, clock, stamp) == shade
    tick(ov, clock, 1.60)
    assert ov.level == 0
    assert tick(ov, clock, 1.70, "arming") == orange
    ov.close()
print("red/green/blue: continuous switch, intermediate frames, reversals and frozen exit passed")

# Re-entering the same target during its dismissal cannot resume an old clock
# and jump ahead. It starts a new blend from the shade frozen on screen.
ov, clock = fresh()
for stamp in (0, .10, .20, .30):
    tick(ov, clock, stamp, "arming" if stamp == 0 else None)
tick(ov, clock, .30, "recording")
shade = tick(ov, clock, .42)
assert tick(ov, clock, .42, "idle") == shade
assert tick(ov, clock, .50) == shade
assert tick(ov, clock, .50, "recording") == shade
assert tick(ov, clock, .54) != shade
ov.close()

# Repeated interrupted blends must not retain a window-sized haze image for
# every intermediate colour. Stable frames keep the existing reuse path.
ov, clock = fresh()
for stamp in (0, .10, .20, .30):
    tick(ov, clock, stamp, "arming" if stamp == 0 else None)
stamp = .30
for n in range(40):
    stamp += .03
    tick(ov, clock, stamp, ("recording", "busy", "arming")[n % 3])
    stamp += .03
    tick(ov, clock, stamp)
assert sum(isinstance(k, tuple) and k[0] == "haze" for k in ov._cache) <= 2
ov.close()


# Timing is measured in seconds rather than number of frames.
def at_midpoint(step):
    ov, clock = fresh()
    for stamp in (0, .10, .20, .30):
        tick(ov, clock, stamp, "arming" if stamp == 0 else None)
    tick(ov, clock, .30, "busy")
    stamp = .30 + step
    while stamp < .42 - 1e-8:
        tick(ov, clock, stamp)
        stamp += step
    colour = tick(ov, clock, .42)
    ov.close()
    return colour


assert at_midpoint(.04) == at_midpoint(1 / 60)

# Changing a palette mid-take also retargets from the current colour.
ov, clock = fresh()
for stamp in (0, .10, .20, .30):
    tick(ov, clock, stamp, "recording" if stamp == 0 else None)
old = ov._live_color("recording")
ov.configure({"color": "#283adf", "color_busy": "#ff7a1a", "haze": True})
assert tick(ov, clock, .30) == old
assert tick(ov, clock, .58) == ov._target_color("recording")

# Windows animation preference is read, including after its setting-change
# message. The zero-animation path still reaches the correct logical state.
real_spi = overlay.user32.SystemParametersInfoW
try:
    def disabled(action, size, value, flags):
        assert action == 0x1042
        value._obj.value = False
        return 1
    overlay.user32.SystemParametersInfoW = disabled
    ov._window_proc(None, 0x001A, 0, 0)
    assert not ov.animate_colors
    assert tick(ov, clock, .60, "arming") == ov.colors["arming"]
    assert tick(ov, clock, .61, "recording") == ov._target_color("recording")
finally:
    overlay.user32.SystemParametersInfoW = real_spi
    ov.close()
print("frame-rate independence, palette changes and native no-animation path passed")
