#!/usr/bin/env python3
"""Procedural picture: a tiny flour-dusted kitchen robot proudly holding a
hilariously lopsided sourdough loaf. Pure stdlib, deterministic, no network.
Renders at 2x supersampling with scanline primitives, box-downscales to
1024x1024 and writes a PNG (default /output/entry.png)."""
import math
import os
import struct
import sys
import zlib

SS = 2
W = 1024
CW = W * SS

# palette
OUTLINE = (89, 51, 31)
TEAL = (87, 184, 173)
TEAL_D = (47, 127, 120)
TEAL_L = (140, 216, 205)
CREAM = (255, 244, 220)
ORANGE = (240, 138, 60)
ORANGE_D = (205, 105, 38)
PINK = (246, 160, 140)
DARK = (43, 32, 28)
WHITE = (255, 250, 240)
WOOD = (156, 98, 54)
WOOD_D = (122, 72, 38)


_BLEND_TABLES = {}


def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


class Canvas:
    def __init__(self):
        self.buf = bytearray(CW * CW * 3)

    def _row(self, y, x0, x1, color, alpha=1.0):
        if y < 0 or y >= CW:
            return
        x0 = max(0, x0)
        x1 = min(CW - 1, x1)
        if x1 < x0:
            return
        i = (y * CW + x0) * 3
        n = x1 - x0 + 1
        if alpha >= 0.999:
            self.buf[i:i + n * 3] = bytes(color) * n
        else:
            key = (color, alpha)
            tables = _BLEND_TABLES.get(key)
            if tables is None:
                ia = 1.0 - alpha
                tables = tuple(
                    bytes(int(c * alpha + v * ia) for v in range(256))
                    for c in color)
                _BLEND_TABLES[key] = tables
            seg = bytes(self.buf[i:i + n * 3])
            self.buf[i:i + n * 3:3] = seg[0::3].translate(tables[0])
            self.buf[i + 1:i + n * 3:3] = seg[1::3].translate(tables[1])
            self.buf[i + 2:i + n * 3:3] = seg[2::3].translate(tables[2])

    def vgrad(self, y0, y1, top, bottom):
        for yy in range(int(y0 * SS), int(y1 * SS)):
            t = (yy / SS - y0) / max(1.0, (y1 - y0))
            self._row(yy, 0, CW - 1, lerp(top, bottom, min(1.0, max(0.0, t))))

    def ellipse(self, cx, cy, rx, ry, color, alpha=1.0, grad=None):
        y0 = int((cy - ry) * SS)
        y1 = int((cy + ry) * SS)
        for yy in range(y0, y1 + 1):
            fy = (yy / SS - cy) / ry
            if abs(fy) > 1.0:
                continue
            dx = rx * math.sqrt(1.0 - fy * fy)
            c = color
            if grad:
                c = lerp(grad[0], grad[1], (fy + 1.0) / 2.0)
            self._row(yy, int((cx - dx) * SS), int((cx + dx) * SS), c, alpha)

    def circle(self, cx, cy, r, color, alpha=1.0, grad=None):
        self.ellipse(cx, cy, r, r, color, alpha, grad)

    def rrect(self, x0, y0, x1, y1, r, color, alpha=1.0, grad=None):
        for yy in range(int(y0 * SS), int(y1 * SS) + 1):
            fy = yy / SS
            inset = 0.0
            if fy < y0 + r:
                d = (y0 + r - fy) / r
                inset = r - r * math.sqrt(max(0.0, 1.0 - d * d))
            elif fy > y1 - r:
                d = (fy - (y1 - r)) / r
                inset = r - r * math.sqrt(max(0.0, 1.0 - d * d))
            c = color
            if grad:
                c = lerp(grad[0], grad[1], (fy - y0) / (y1 - y0))
            self._row(yy, int((x0 + inset) * SS), int((x1 - inset) * SS), c, alpha)

    def poly(self, pts, color, alpha=1.0, grad=None):
        ys = [p[1] for p in pts]
        y0, y1 = min(ys), max(ys)
        n = len(pts)
        for yy in range(int(y0 * SS), int(y1 * SS) + 1):
            fy = yy / SS + 0.25 / SS
            xs = []
            for i in range(n):
                ax, ay = pts[i]
                bx, by = pts[(i + 1) % n]
                if (ay <= fy < by) or (by <= fy < ay):
                    xs.append(ax + (fy - ay) * (bx - ax) / (by - ay))
            xs.sort()
            c = color
            if grad:
                t = (fy - grad[2]) / max(1.0, grad[3] - grad[2])
                c = lerp(grad[0], grad[1], min(1.0, max(0.0, t)))
            for i in range(0, len(xs) - 1, 2):
                self._row(yy, int(xs[i] * SS), int(xs[i + 1] * SS), c, alpha)

    def capsule(self, p, q, w, color, alpha=1.0):
        r = w / 2.0
        x0 = int((min(p[0], q[0]) - r) * SS)
        x1 = int((max(p[0], q[0]) + r) * SS)
        y0 = int((min(p[1], q[1]) - r) * SS)
        y1 = int((max(p[1], q[1]) + r) * SS)
        dx, dy = q[0] - p[0], q[1] - p[1]
        l2 = dx * dx + dy * dy or 1.0
        r2 = r * r
        for yy in range(y0, y1 + 1):
            fy = yy / SS
            # tight x window: centreline points within r of this row, plus r
            if abs(dy) > 1e-9:
                ta = (fy - r - p[1]) / dy
                tb = (fy + r - p[1]) / dy
                lo, hi = min(ta, tb), max(ta, tb)
                lo = 0.0 if lo < 0 else (1.0 if lo > 1 else lo)
                hi = 0.0 if hi < 0 else (1.0 if hi > 1 else hi)
                xa, xb = p[0] + lo * dx, p[0] + hi * dx
                rx0 = int((min(xa, xb) - r) * SS)
                rx1 = int((max(xa, xb) + r) * SS)
            else:
                rx0, rx1 = x0, x1
            run = None
            for xx in range(max(x0, rx0), min(x1, rx1) + 1):
                fx = xx / SS
                t = ((fx - p[0]) * dx + (fy - p[1]) * dy) / l2
                t = 0.0 if t < 0 else (1.0 if t > 1 else t)
                ex = p[0] + t * dx - fx
                ey = p[1] + t * dy - fy
                if ex * ex + ey * ey <= r2:
                    if run is None:
                        run = xx
                    last = xx
                elif run is not None:
                    self._row(yy, run, last, color, alpha)
                    run = None
            if run is not None:
                self._row(yy, run, last, color, alpha)

    def stroke(self, pts, w, color, alpha=1.0):
        for i in range(len(pts) - 1):
            self.capsule(pts[i], pts[i + 1], w, color, alpha)
        for p in pts[:: max(1, len(pts) // 24)]:
            self.circle(p[0], p[1], w / 2.0, color, alpha)

    def arc(self, cx, cy, rx, ry, a0, a1, w, color, alpha=1.0):
        pts = []
        steps = 28
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
        self.stroke(pts, w, color, alpha)

    def bezier(self, p0, p1, p2, p3, w, color, alpha=1.0):
        pts = []
        for i in range(33):
            t = i / 32.0
            u = 1 - t
            pts.append((
                u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
                u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1],
            ))
        self.stroke(pts, w, color, alpha)


def smooth(pts, per=10):
    """Closed Catmull-Rom through pts."""
    out = []
    n = len(pts)
    for i in range(n):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
        for j in range(per):
            t = j / per
            t2, t3 = t * t, t * t * t
            out.append(tuple(
                0.5 * ((2 * p1[k]) + (-p0[k] + p2[k]) * t
                       + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t2
                       + (-p0[k] + 3 * p1[k] - 3 * p2[k] + p3[k]) * t3)
                for k in (0, 1)))
    return out


def scaled(pts, cx, cy, f):
    return [(cx + (x - cx) * f, cy + (y - cy) * f) for x, y in pts]


def sparkle(cv, cx, cy, r, color=(255, 196, 64), alpha=0.95):
    pts = []
    for i in range(8):
        a = math.pi / 4 * i - math.pi / 2
        rad = r if i % 2 == 0 else r * 0.32
        pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
    cv.poly(pts, color, alpha)


def draw(cv):
    # ---- kitchen backdrop -------------------------------------------------
    cv.vgrad(0, 820, (249, 227, 184), (240, 178, 116))
    cv.vgrad(820, 1024, (176, 106, 59), (138, 79, 42))
    # faint wall tiles
    for gx in range(0, 1025, 128):
        cv.capsule((gx, 0), (gx, 820), 3, (255, 240, 210), 0.10)
    for gy in range(64, 820, 128):
        cv.capsule((0, gy), (1024, gy), 3, (255, 240, 210), 0.10)
    # floor planks
    for i, gy in enumerate(range(860, 1024, 42)):
        cv.capsule((0, gy), (1024, gy), 4, (110, 60, 30), 0.45)
    for gx in (180, 520, 860):
        cv.capsule((gx, 820), (gx - 60, 1024), 4, (110, 60, 30), 0.35)
    cv.capsule((0, 820), (1024, 820), 6, (120, 66, 34), 0.6)

    # arched window, left, warm daylight
    win = [(78, 400), (78, 190), (110, 110), (185, 78), (260, 110), (292, 190), (292, 400)]
    cv.poly(scaled(smooth(win, 8), 185, 240, 1.07), (169, 113, 75))
    cv.poly(smooth(win, 8), (255, 243, 196), grad=((255, 248, 214), (255, 214, 140), 78, 400))
    cv.circle(225, 165, 42, (255, 205, 92))
    cv.circle(225, 165, 58, (255, 220, 130), 0.35)
    cv.capsule((185, 86), (185, 400), 10, (169, 113, 75))
    cv.capsule((80, 252), (290, 252), 10, (169, 113, 75))
    # light spill
    cv.poly([(292, 400), (700, 900), (430, 940), (120, 470)], (255, 232, 170), 0.11)

    # shelf with jars, right, muted
    cv.rrect(792, 512, 986, 530, 6, WOOD_D, 0.55)
    for jx, jh, jc in ((822, 74, (196, 120, 84)), (884, 96, (140, 170, 150)), (946, 64, (210, 160, 90))):
        cv.rrect(jx - 24, 512 - jh, jx + 24, 512, 10, jc, 0.5)
        cv.rrect(jx - 18, 512 - jh - 14, jx + 18, 512 - jh + 4, 6, WOOD_D, 0.5)
    # hanging pan
    cv.capsule((905, 600), (905, 648), 8, (90, 90, 100), 0.45)
    cv.circle(905, 688, 44, (105, 108, 118), 0.48)
    cv.circle(905, 688, 34, (140, 144, 154), 0.48)

    # soft glow behind hero
    for gr in range(470, 240, -30):
        cv.ellipse(500, 520, gr, gr, (255, 240, 205), 0.045)

    # floor shadow + flour spill
    cv.ellipse(475, 925, 300, 42, (90, 45, 20), 0.35)
    cv.ellipse(475, 918, 240, 32, (90, 45, 20), 0.30)
    cv.ellipse(250, 940, 130, 24, WHITE, 0.55)
    cv.ellipse(700, 952, 110, 20, WHITE, 0.45)
    cv.ellipse(480, 962, 170, 22, WHITE, 0.40)

    # flour sack, lower left
    sack = smooth([(96, 946), (88, 852), (116, 806), (176, 792), (228, 814), (240, 946)], 8)
    cv.poly(scaled(sack, 164, 880, 1.05), OUTLINE)
    cv.poly(sack, (222, 196, 158), grad=((235, 214, 178), (205, 175, 132), 792, 946))
    cv.ellipse(164, 806, 58, 20, WHITE)
    cv.ellipse(150, 798, 34, 14, (255, 255, 250))
    cv.capsule((164, 916), (164, 852), 6, (176, 138, 92))
    for wy in (862, 880, 898):
        cv.ellipse(148, wy, 13, 7, (196, 156, 100))
        cv.ellipse(180, wy, 13, 7, (196, 156, 100))
    cv.ellipse(164, 848, 9, 15, (196, 156, 100))
    # rolling pin, lower right
    cv.capsule((726, 924), (892, 892), 38, OUTLINE)
    cv.capsule((726, 924), (892, 892), 30, (214, 164, 106))
    cv.capsule((694, 930), (730, 923), 16, WOOD_D)
    cv.capsule((886, 893), (922, 886), 16, WOOD_D)
    cv.ellipse(808, 900, 62, 10, WHITE, 0.45)

    # ---- arms (behind head/body, emerging upward) --------------------------
    for p, e, q in (((378, 742), (252, 578), (298, 388)),
                    ((548, 742), (668, 566), (726, 378))):
        for a, b in ((p, e), (e, q)):
            cv.capsule(a, b, 46, OUTLINE)
            cv.capsule(a, b, 36, TEAL)
        cv.circle(e[0], e[1], 24, OUTLINE)
        cv.circle(e[0], e[1], 19, TEAL_D)
        cv.circle(e[0], e[1], 10, TEAL_L)
        for a, b in ((p, e), (e, q)):
            for t in (0.35, 0.7):
                cx = a[0] + (b[0] - a[0]) * t
                cy = a[1] + (b[1] - a[1]) * t
                cv.circle(cx, cy, 18, TEAL_D, 0.5)
                cv.circle(cx, cy, 11, TEAL)
    cv.capsule((272, 560), (292, 450), 9, TEAL_L, 0.7)
    cv.capsule((640, 560), (700, 450), 9, TEAL_L, 0.7)

    # ---- legs + shoes ------------------------------------------------------
    cv.capsule((415, 850), (398, 902), 34, OUTLINE)
    cv.capsule((415, 850), (398, 902), 25, TEAL_D)
    cv.capsule((512, 850), (540, 898), 34, OUTLINE)
    cv.capsule((512, 850), (540, 898), 25, TEAL_D)
    for cx, cy, rx in ((392, 912, 56), (552, 906, 56)):
        cv.ellipse(cx, cy, rx + 5, 27, OUTLINE)
        cv.ellipse(cx, cy - 3, rx, 24, ORANGE, grad=((250, 162, 84), ORANGE_D))
        cv.ellipse(cx - 16, cy - 14, 22, 8, (255, 205, 150), 0.8)

    # ---- body + apron ------------------------------------------------------
    body = smooth([(378, 706), (542, 706), (572, 788), (566, 866), (354, 866), (348, 788)], 8)
    cv.poly(scaled(body, 460, 786, 1.045), OUTLINE)
    cv.poly(body, TEAL, grad=(TEAL_L, TEAL_D, 706, 866))
    apron = smooth([(402, 716), (518, 716), (540, 800), (536, 858), (384, 858), (380, 800)], 8)
    cv.poly(scaled(apron, 460, 790, 1.03), (196, 168, 128))
    cv.poly(apron, (255, 248, 234), grad=((255, 252, 242), (240, 226, 198), 716, 858))
    cv.capsule((402, 716), (428, 688), 14, (255, 248, 234))
    cv.capsule((518, 716), (492, 688), 14, (255, 248, 234))
    # pocket + heart
    cv.rrect(412, 782, 508, 852, 16, (205, 182, 140))
    cv.rrect(418, 788, 502, 846, 13, (246, 234, 208))
    heart = []
    for i in range(41):
        t = 2 * math.pi * i / 40
        hx = 16 * math.sin(t) ** 3
        hy = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        heart.append((460 + hx * 1.15, 818 - hy * 1.15))
    cv.poly(heart, (238, 110, 96))
    # flour handprint on apron
    cv.ellipse(408, 762, 17, 20, WHITE, 0.75)
    for fx, fy in ((388, 738), (402, 730), (417, 731), (430, 740)):
        cv.ellipse(fx, fy, 6, 12, WHITE, 0.75)
    cv.ellipse(516, 756, 26, 16, WHITE, 0.5)

    # neck
    cv.rrect(432, 672, 488, 716, 10, TEAL_D)
    cv.capsule((434, 690), (486, 690), 6, (35, 95, 90))
    cv.capsule((434, 704), (486, 704), 6, (35, 95, 90))

    # ---- head --------------------------------------------------------------
    # ear knobs
    for cx in (296, 624):
        cv.circle(cx, 602, 34, OUTLINE)
        cv.circle(cx, 602, 28, ORANGE, grad=((250, 162, 84), ORANGE_D))
        cv.circle(cx, 602, 12, (255, 214, 160))
    cv.rrect(292, 448, 628, 728, 118, OUTLINE)
    cv.rrect(298, 454, 622, 722, 112, TEAL, grad=(TEAL_L, (64, 158, 148)))
    # face panel
    cv.ellipse(460, 592, 142, 116, (222, 200, 164))
    cv.ellipse(460, 588, 138, 112, CREAM, grad=((255, 250, 236), (252, 232, 200)))
    # panel screws
    for sx, sy in ((330, 492), (590, 492), (330, 692), (590, 692)):
        cv.circle(sx, sy, 7, TEAL_D)
        cv.circle(sx - 2, sy - 2, 2.5, TEAL_L)
    # head shine
    cv.ellipse(378, 492, 62, 24, WHITE, 0.35)
    # flour dust on head
    cv.ellipse(548, 478, 52, 20, WHITE, 0.65)
    cv.ellipse(580, 500, 30, 14, WHITE, 0.55)
    cv.ellipse(340, 520, 26, 13, WHITE, 0.5)

    # antenna with a proud orange ball, poking out right of the head
    cv.capsule((598, 512), (662, 472), 13, OUTLINE)
    cv.capsule((598, 512), (662, 472), 8, TEAL_D)
    cv.circle(674, 464, 22, OUTLINE)
    cv.circle(674, 464, 17, ORANGE, grad=((250, 176, 96), ORANGE_D))
    cv.circle(667, 456, 5.5, WHITE, 0.9)
    # mini chef hat slipping off the left side of the head
    for cx, cy, r in ((254, 452, 46), (312, 424, 55), (368, 448, 42)):
        cv.circle(cx, cy, r + 5, OUTLINE)
    for cx, cy, r in ((254, 452, 46), (312, 424, 55), (368, 448, 42)):
        cv.circle(cx, cy, r, WHITE, grad=((255, 255, 252), (230, 216, 194)))
    cv.arc(312, 438, 34, 30, 0.15 * math.pi, 0.8 * math.pi, 5, (222, 206, 182))
    cv.poly([(224, 500), (394, 462), (402, 504), (232, 542)], OUTLINE)
    cv.poly([(230, 496), (390, 459), (397, 499), (237, 536)], (255, 252, 244),
            grad=((255, 255, 252), (234, 222, 198), 459, 536))
    for px in (272, 312, 352):
        cv.capsule((px, 486 - (px - 272) // 5), (px + 4, 522 - (px - 272) // 5),
                   5, (222, 206, 182))
    cv.ellipse(292, 436, 30, 11, WHITE, 0.7)

    # ---- face: earnest, proud, looking up at the loaf ----------------------
    # raised brows
    cv.arc(402, 540, 40, 26, 1.12 * math.pi, 1.88 * math.pi, 11, OUTLINE)
    cv.arc(518, 540, 40, 26, 1.12 * math.pi, 1.88 * math.pi, 11, OUTLINE)
    # big eyes, gaze up-right
    for cx in (402, 518):
        cv.ellipse(cx, 580, 37, 47, OUTLINE)
        cv.ellipse(cx, 580, 33, 43, (52, 38, 34))
        cv.ellipse(cx + 7, 566, 24, 32, (74, 52, 44))
        cv.circle(cx + 13, 556, 11, WHITE)
        cv.circle(cx - 8, 592, 5.5, WHITE, 0.9)
    # nose
    cv.ellipse(460, 618, 13, 9, ORANGE)
    cv.ellipse(456, 615, 5, 3.5, (255, 205, 150))
    # rosy cheeks + flour smudge
    cv.ellipse(348, 642, 34, 20, PINK, 0.75)
    cv.ellipse(572, 642, 34, 20, PINK, 0.75)
    cv.ellipse(356, 626, 30, 13, WHITE, 0.7)
    cv.ellipse(560, 618, 20, 10, WHITE, 0.6)
    # open proud smile
    mouth = smooth([(408, 646), (512, 646), (498, 692), (460, 706), (422, 692)], 8)
    cv.poly(scaled(mouth, 460, 672, 1.08), OUTLINE)
    cv.poly(mouth, (122, 52, 44))
    cv.ellipse(460, 694, 30, 14, (240, 128, 128))
    cv.poly([(424, 648), (496, 648), (491, 661), (429, 661)], WHITE)  # teeth
    # one sweat drop of effort, flying off left of the hat
    drop = smooth([(186, 540), (202, 572), (195, 596), (176, 596), (169, 572)], 8)
    cv.poly(scaled(drop, 186, 572, 1.12), (70, 140, 180))
    cv.poly(drop, (140, 205, 240))
    cv.ellipse(181, 580, 4.5, 9, WHITE, 0.85)

    # ---- the lopsided loaf on its board ------------------------------------
    # board / tray
    cv.ellipse(528, 378, 332, 46, OUTLINE)
    cv.ellipse(528, 372, 326, 42, WOOD, grad=((186, 128, 76), WOOD_D))
    cv.ellipse(528, 364, 300, 32, (206, 150, 92))
    cv.ellipse(528, 362, 262, 24, WHITE, 0.35)  # flour on board

    loaf_pts = [
        (266, 364), (242, 322), (250, 268), (300, 224), (384, 202),
        (466, 208), (544, 172), (610, 100), (694, 58), (786, 82),
        (834, 164), (826, 262), (776, 344), (654, 370), (452, 374),
        (336, 372),
    ]
    loaf = smooth(loaf_pts, 12)
    cv.poly(scaled(loaf, 536, 250, 1.035), (110, 58, 23))
    cv.poly(loaf, (214, 138, 62), grad=((238, 170, 82), (164, 88, 34), 56, 374))
    # crust shading patches
    cv.ellipse(720, 150, 92, 78, (250, 192, 104), 0.38)
    cv.ellipse(360, 282, 88, 44, (246, 184, 96), 0.36)
    # crust seam along the base, like a boule's bottom edge
    cv.bezier((272, 336), (440, 362), (640, 362), (792, 322), 7,
              (146, 74, 28), 0.5)
    cv.ellipse(760, 300, 58, 40, (146, 74, 28), 0.45)
    cv.ellipse(300, 332, 52, 26, (146, 74, 28), 0.4)
    cv.ellipse(560, 300, 90, 42, (186, 108, 44), 0.45)
    # scoring slashes (pale, opened) up the tower + one on the low mound
    for p, c1, c2, q, w in (
            ((626, 176), (668, 138), (700, 122), (730, 112), 20),
            ((650, 248), (700, 212), (736, 196), (766, 188), 22),
            ((668, 316), (716, 284), (750, 270), (778, 264), 20),
            ((306, 288), (344, 264), (372, 254), (398, 250), 17)):
        cv.bezier(p, c1, c2, q, w + 9, (150, 82, 32))
        cv.bezier(p, c1, c2, q, w, (247, 220, 171))
        cv.bezier((p[0] + 8, p[1] - 3), (c1[0], c1[1] - 4),
                  (c2[0], c2[1] - 4), (q[0] - 10, q[1] - 3), w * 0.42,
                  (255, 238, 200))
    # flour dusting on top
    for fx, fy, frx, fry, fa in (
            (664, 86, 46, 15, 0.6), (724, 78, 34, 12, 0.55),
            (612, 132, 30, 11, 0.45), (330, 244, 42, 13, 0.55),
            (392, 236, 28, 10, 0.45), (486, 226, 26, 9, 0.4),
            (800, 158, 20, 26, 0.35), (560, 196, 22, 9, 0.35)):
        cv.ellipse(fx, fy, frx, fry, WHITE, fa)

    # mitten hands gripping the board rim
    for cx, cy in ((298, 394), (726, 386)):
        cv.ellipse(cx, cy, 40, 34, OUTLINE)
        cv.ellipse(cx, cy - 3, 35, 29, ORANGE, grad=((250, 162, 84), ORANGE_D))
        for fx in (-18, 0, 18):
            cv.arc(cx + fx, cy - 16, 11, 14, 1.05 * math.pi, 1.95 * math.pi, 6, ORANGE_D)
        cv.ellipse(cx - 10, cy - 16, 14, 7, (255, 205, 150), 0.8)
        cv.ellipse(cx + 8, cy + 8, 18, 10, WHITE, 0.55)  # floury hands

    # steam curls + sparkles: fresh, proud presentation
    cv.bezier((352, 196), (322, 156), (386, 128), (356, 84), 13, WHITE, 0.55)
    cv.bezier((470, 196), (444, 160), (500, 140), (478, 104), 11, WHITE, 0.45)
    sparkle(cv, 892, 108, 36)
    sparkle(cv, 880, 300, 24)
    sparkle(cv, 150, 330, 20)
    sparkle(cv, 806, 44, 20)
    # floating flour motes (deterministic LCG)
    seed = 1234567
    for _ in range(90):
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        mx = 120 + seed % 800
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        my = 60 + seed % 760
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        mr = 2 + seed % 5
        cv.circle(mx, my, mr, WHITE, 0.5)


def downscale(cv):
    buf = cv.buf
    out = bytearray(W * W * 3)
    stride = CW * 3
    for y in range(W):
        r0 = (2 * y) * stride
        r1 = r0 + stride
        o = y * W * 3
        for x in range(W):
            i = r0 + x * 6
            j = r1 + x * 6
            out[o] = (buf[i] + buf[i + 3] + buf[j] + buf[j + 3]) >> 2
            out[o + 1] = (buf[i + 1] + buf[i + 4] + buf[j + 1] + buf[j + 4]) >> 2
            out[o + 2] = (buf[i + 2] + buf[i + 5] + buf[j + 2] + buf[j + 5]) >> 2
            o += 3
    return out


def write_png(path, rgb):
    raw = bytearray()
    row = W * 3
    for y in range(W):
        raw.append(0)
        raw += rgb[y * row:(y + 1) * row]

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", W, W, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(png)


def main(argv):
    out = argv[1] if len(argv) > 1 else "/output/entry.png"
    cv = Canvas()
    draw(cv)
    write_png(out, downscale(cv))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
