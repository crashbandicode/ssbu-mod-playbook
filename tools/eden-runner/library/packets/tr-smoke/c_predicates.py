"""Exact native row-C predicates shared by Eden and console witness adapters."""
import math
import struct

L11 = ((-59.422000885009766, 24.118999481201172),
       (-24.788999557495117, 24.118999481201172))
RADIUS = 4.0
SURFACE_TOLERANCE = 0.001


def f32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def residual(actual, expected, *, direction=1):
    """Report a harmless open/neutral residual against the observed boundary."""
    def ordered_steps(value):
        bits, = struct.unpack("<I", struct.pack("<f", value))
        magnitude = bits & 0x7fffffff
        return -magnitude if bits >> 31 else magnitude

    difference = actual - expected
    steps = abs(ordered_steps(actual) - ordered_steps(expected))
    return {"actual": actual, "expected": expected, "difference": difference,
            "f32_steps": steps,
            "accepted": direction * difference >= 0 and (abs(difference) <= .00001 or steps <= 5)}


def surface_residual(actual, expected):
    """Compare geometry in world units against the expected surface."""
    difference = actual - expected
    return {"actual": actual, "expected": expected, "difference": difference,
            "limit": SURFACE_TOLERANCE, "accepted": abs(difference) <= SURFACE_TOLERANCE}


def identity(point):
    return [f32(axis) for axis in point]


def exact_l11(point):
    x, y = identity(point)
    return L11[0][0] < x < L11[1][0] and y == L11[0][1]


def offset_l11(point, signed_units):
    x, y = identity(point)
    return L11[0][0] < x < L11[1][0] and y == f32(L11[0][1] + signed_units)


def crosses_l11(before, after, direction):
    a, b = map(identity, (before, after))
    left, y = L11[0]
    right, _ = L11[1]
    return (direction in (-1, 1) and left < a[0] < right and left < b[0] < right
            and direction * (a[1] - y) < 0 < direction * (b[1] - y))


def overlaps_l11_tip(point):
    x, y = identity(point)
    left, tip_y = L11[0]
    return x < left and 0 < math.hypot(x - left, y - tip_y) < RADIUS


def assert_placements(cases, labels):
    actual = [case.get("name") for case in cases]
    if actual != list(labels) or not all(case.get("coordinate_count_checks_pass") is True
                                        for case in cases):
        raise RuntimeError(f"Incomplete placement group: expected {labels}, observed {actual}")


def surviving(counts, saved, expected):
    return list(counts) == [len(expected)] * 4 and list(map(identity, saved)) == list(map(identity, expected))
