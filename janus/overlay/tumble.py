"""Random tumbling for the cube.

The cube spins around an axis that slowly wanders: every few seconds a new random
axis and speed are picked, and the actual spin eases toward it. The result turns in
every direction with no snapping and no repeating loop.
"""

import math
import random

Matrix = list[list[float]]


def axis_angle(axis: list[float], angle: float) -> Matrix:
    x, y, z = axis
    c, s = math.cos(angle), math.sin(angle)
    t = 1 - c
    return [
        [t * x * x + c, t * x * y - s * z, t * x * z + s * y],
        [t * x * y + s * z, t * y * y + c, t * y * z - s * x],
        [t * x * z - s * y, t * y * z + s * x, t * z * z + c],
    ]


def mul(a: Matrix, b: Matrix) -> Matrix:
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _norm(v: list[float]) -> list[float]:
    n = math.sqrt(sum(c * c for c in v)) or 1.0
    return [c / n for c in v]


def orthonormalize(m: Matrix) -> Matrix:
    """Undo floating-point drift so the cube never skews."""
    a = _norm(m[0])
    d = sum(x * y for x, y in zip(a, m[1]))
    b = _norm([m[1][i] - d * a[i] for i in range(3)])
    c = [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
    return [a, b, c]


def random_axis() -> list[float]:
    # Uniform direction on the sphere.
    z = random.uniform(-1, 1)
    t = random.uniform(0, 2 * math.pi)
    r = math.sqrt(1 - z * z)
    return [r * math.cos(t), r * math.sin(t), z]


class Tumble:
    def __init__(self) -> None:
        # Start tilted so three faces show.
        self.orient = mul(axis_angle([1, 0, 0], -0.52), axis_angle([0, 0, 1], 0.2))
        self.omega = [c * 0.6 for c in random_axis()]  # current spin (axis * speed)
        self._pick()
        self._ticks = 0

    def _pick(self) -> None:
        self.target = [c * random.uniform(0.6, 1.5) for c in random_axis()]
        self.retarget_in = random.uniform(2.5, 6.0)

    def step(self, dt: float, speed: float, steady: bool = False) -> Matrix:
        """Advance by dt seconds; `speed` scales the spin (0 freezes the cube).

        steady=True (Claude is working): keep turning around the current axis at an
        even pace instead of wandering. When it ends, random tumbling resumes."""
        if steady:
            mag = math.sqrt(sum(w * w for w in self.omega)) or 1.0
            self.target = [w / mag * 1.1 for w in self.omega]
            self.retarget_in = random.uniform(1.0, 2.5)  # wander again soon after work stops
        else:
            self.retarget_in -= dt
            if self.retarget_in <= 0:
                self._pick()
        ease = 1 - math.exp(-dt * 0.7)
        self.omega = [w + (t - w) * ease for w, t in zip(self.omega, self.target)]
        mag = math.sqrt(sum(w * w for w in self.omega))
        angle = mag * speed * dt
        if angle > 1e-6:
            self.orient = mul(axis_angle([w / mag for w in self.omega], angle), self.orient)
        self._ticks += 1
        if self._ticks % 60 == 0:
            self.orient = orthonormalize(self.orient)
        return self.orient
