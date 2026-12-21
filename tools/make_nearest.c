/* Builds the lookup table in src/slidetag/_nearest.py (run tools/make_nearest.sh after changing the palette).
 *
 * The RGB cube is split into 64x64x64 cells, 4 units wide. A cell gets the position of a palette colour if that
 * colour is the nearest one (in Lab space) for EVERY point in the cell, and 6 if that cannot be proven. The proof
 * uses interval bounds, not samples: "p is closer than q" is a linear condition in L, a, b, and L, a, b are bounded
 * from the monotone steps of the conversion. Cells that fail are split into halves a few times before giving up.
 * dither() does the full calculation for cells marked 6, so its output does not change. */
#include <math.h>
#include <stdio.h>

static const double PAL[6][3] = {{35, 25, 40}, {210, 218, 220}, {230, 220, 20}, {170, 60, 40}, {70, 80, 160}, {60, 130, 80}};
static double lab[6][3];

static double lin(double c) { c /= 255; return c <= 0.04045 ? c / 12.92 : pow((c + 0.055) / 1.055, 2.4); }
static double f(double t) { return t > 0.008856 ? pow(t, 1.0 / 3) : 7.787 * t + 16.0 / 116; }

static void xyz(const double c[3], double o[3]) {
    double r = lin(c[0]), g = lin(c[1]), b = lin(c[2]);
    o[0] = f((r * 0.4124 + g * 0.3576 + b * 0.1805) / 0.95047);
    o[1] = f(r * 0.2126 + g * 0.7152 + b * 0.0722);
    o[2] = f((r * 0.0193 + g * 0.1192 + b * 0.9505) / 1.08883);
}

static int certain(const double lo[3], const double hi[3], int depth) {
    double a[3], b[3], mid[3], m[3];
    xyz(lo, a); xyz(hi, b);
    for (int i = 0; i < 3; i++) mid[i] = (lo[i] + hi[i]) / 2;
    xyz(mid, m);
    double L = 116 * m[1] - 16, A = 500 * (m[0] - m[1]), B = 200 * (m[1] - m[2]), bd = 1e18;
    int p = 0;
    for (int i = 0; i < 6; i++) {
        double d = pow(L - lab[i][0], 2) + pow(A - lab[i][1], 2) + pow(B - lab[i][2], 2);
        if (d < bd) { bd = d; p = i; }
    }
    int ok = 1;
    for (int q = 0; q < 6 && ok; q++) {
        if (q == p) continue;
        /* |v-q|^2 - |v-p|^2 = 2 v.(p-q) + |q|^2 - |p|^2, written in terms of fx, fy, fz */
        double dl = lab[p][0] - lab[q][0], da = lab[p][1] - lab[q][1], db = lab[p][2] - lab[q][2];
        double k[3] = {500 * da, 116 * dl - 500 * da + 200 * db, -200 * db}, s = -16 * dl;
        for (int i = 0; i < 3; i++) s += k[i] * (k[i] > 0 ? a[i] : b[i]);
        s *= 2;
        for (int i = 0; i < 3; i++) s += lab[q][i] * lab[q][i] - lab[p][i] * lab[p][i];
        if (s < 1e-6) ok = 0;                       /* margin far above floating-point rounding */
    }
    if (ok) return p;
    if (!depth) return 6;
    int all = -1;
    for (int o = 0; o < 8; o++) {
        double l2[3], h2[3];
        for (int i = 0; i < 3; i++) { l2[i] = o >> i & 1 ? mid[i] : lo[i]; h2[i] = o >> i & 1 ? hi[i] : mid[i]; }
        int r = certain(l2, h2, depth - 1);
        if (r == 6 || (all >= 0 && r != all)) return 6;
        all = r;
    }
    return all;
}

int main(void) {
    for (int i = 0; i < 6; i++) {
        double v[3];
        xyz(PAL[i], v);
        lab[i][0] = 116 * v[1] - 16; lab[i][1] = 500 * (v[0] - v[1]); lab[i][2] = 200 * (v[1] - v[2]);
    }
    for (int r = 0; r < 64; r++) for (int g = 0; g < 64; g++) for (int b = 0; b < 64; b++) {
        double lo[3] = {r * 4, g * 4, b * 4}, hi[3] = {r * 4 + 4, g * 4 + 4, b * 4 + 4};
        putchar(certain(lo, hi, 4));
    }
    return 0;
}
