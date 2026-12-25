# The lock screen's animations at the screen's full resolution, drawn by the graphics card: what a style without
# characters (Modern) shows. The same scenes as ocean.py, aurora.py and space.py, whose cells scaled up look blurred.
# ui.py takes those instead if anything here fails (no GL, a shader that won't compile): never a lock without a picture.
#
#   Shaded(name, width, height, rgb)   name: one of SCENES; .ripple(kind, now), .frame(now) -> a Gdk.Texture
#
# moon.png is the near side made from NASA's CGI Moon Kit (svs.gsfc.nasa.gov/4720, public domain): red its brightness,
# green and blue its slopes. GL is called through libepoxy, which GTK itself uses, so there's nothing to install. Each scene is a function
# `vec3 scene(vec2 p)`, p in px from the top left; S is 1 on a screen 768 px high. The scenes are black and white,
# the theme's colours only as light; the stars alone have a hint of them (hue()), and a wrong password its red.
import ctypes as C
import math
import os

import numpy as np
from gi.repository import Gdk

from ocean import FOCAL, HORIZON, MOON_ARC, MOON_ORBIT, MOON_R, MOON_START
from space import BlackHole

COLOURS = dict(blue="#7aa2f7", violet="#bb9af7", cyan="#7dcfff", white="#c0caf5", alert="#f7768e", green="#9ece6a",
               teal="#73daca", night="#1a1b26", deep="#24283b", line="#3b4261", accent="#6b8fe0")

LIB = """
uniform vec2 R, seed, moon;
uniform float T, S, push, red, go, speed, moonlight;
uniform vec3 moonto;
uniform vec4 ev[8];     // what was typed: its age, its kind (0 a key, 1 a wrong password, 2 by itself), two random numbers
uniform int evs;
uniform sampler2D picture;
uniform vec3 blue, violet, cyan, white, rose, green, teal, night, deep, line, accent;       // in black and white
uniform vec3 star_blue, star_violet, star_cyan, star_white, star_rose, star_teal, alert;    // in colour
const float PI = 3.14159265;

float h1(vec2 p) { vec3 q = fract(vec3(p.xyx) * .1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
vec3 h3(vec2 p) { vec3 q = fract(vec3(p.xyx) * vec3(.1031, .1030, .0973)); q += dot(q, q.yxz + 33.33);
                  return fract((q.xxy + q.yzz) * q.zyx); }
float noise(vec2 p) { vec2 i = floor(p), f = fract(p); f = f * f * (3. - 2. * f);
  return mix(mix(h1(i), h1(i + vec2(1, 0)), f.x), mix(h1(i + vec2(0, 1)), h1(i + vec2(1, 1)), f.x), f.y); }
float fbm(vec2 p, int n) { float v = 0., a = .5; for (int i = 0; i < n; i++) {
  v += a * noise(p); p = mat2(1.6, 1.2, -1.2, 1.6) * p + 3.1; a *= .5; } return v; }
vec2 turn(vec2 p, float a) { float c = cos(a), s = sin(a); return vec2(c * p.x - s * p.y, s * p.x + c * p.y); }
// a star's own colour: white with a hint of it
vec3 hue(float h) { return mix(vec3(.92), h < .22 ? star_white : h < .42 ? star_cyan : h < .60 ? star_blue : h < .78 ? star_violet : h < .92 ? star_rose : star_teal, .32); }

// one star at most in each cell: size px, the bright ones with a glow and four thin rays
vec3 layer(vec2 p, float cell, float amount, float size, float light, float rays_) {
  vec2 id = floor(p / cell); vec3 h = h3(id + seed); vec3 k = h3(id + seed + 71.7);
  if (h.x > amount) return vec3(0);
  vec2 d = p - (id + .25 + .5 * h.yz) * cell;
  float r = length(d), b = light * (.35 + .65 * k.x * k.x) * (.68 + .32 * sin(T * (.5 + 1.8 * k.y) + 40. * k.z));
  size *= .75 + .5 * k.y;
  vec3 c = hue(k.z);
  float core = exp(-r * r / (size * size)), glow = 0.;
  if (rays_ > 0.) {
    float edge = smoothstep(.25 * cell, .08 * cell, r);
    glow = (.22 * exp(-r / (size * 1.7)) + .05 * exp(-r / (size * 5.))) * edge;
    float l = size * 3. * rays_;
    glow += edge * .16 * (exp(-abs(d.x) / l - d.y * d.y / (size * size * .12)) + exp(-abs(d.y) / l - d.x * d.x / (size * size * .12)));
  }
  return b * (mix(c, vec3(1), rays_ > 0. ? .45 : .12) * core * 1.35 + c * glow * 1.25);
}
vec3 stars(vec2 p) {
  return layer(p, 15. * S, .40, .66 * S, .32, 0.) + layer(p + 311., 41. * S, .45, .90 * S, .64, 0.)
       + layer(p + 97., 125. * S, .34, 1.1 * S, .85, .5) + layer(p + 533., 340. * S, .36, 1.45 * S, .90, 1.);
}
// the moon, from NASA's maps (moon.png): q across its disc, -1..1, y up; its light only, the dark side is none
vec3 luna(vec2 q, float size, vec3 sun, float lean) {
  float d2 = dot(q, q); if (d2 >= 1.) return vec3(0);
  q = turn(q, lean); sun.xy = turn(sun.xy, lean);
  vec3 g = textureLod(picture, q * vec2(1, -1) / 1.01 * .5 + .5, max(log2(180. / size), 0.)).rgb;
  float z = sqrt(1. - d2); vec3 n = vec3(q, z), relief = normalize(n + vec3(-(g.yz - .5) * 1.5, 0) * smoothstep(0., .35, z));
  float m0 = max(dot(relief, sun), 0.) * smoothstep(-.02, .10, dot(n, sun));
  return vec3(pow(g.r, 1.55) * 1.55 * m0 / (m0 + z * .8 + .12));       // dust scatters: as bright at the edge as in the middle
}
// far clouds, dim: a band of them across the sky
vec3 haze(vec2 p, float lean) {
  vec2 q = turn((p - .5 * R) / R.y, lean);
  float f = fbm(q * vec2(1.7, 2.6) + seed * .01 + T * .004, 5), g = fbm(q * 3.4 + 9. + seed * .02, 4);
  float band = exp(-pow((q.y + .25 * (f - .5)) * 2.3, 2.));
  vec3 c = mix(blue, violet, smoothstep(.3, .65, g)); c = mix(c, rose, smoothstep(.5, .75, f) * .6);
  return c * band * smoothstep(.28, .85, f) * .15 + (blue * .6 + violet * .4) * .010;
}
"""

MAIN = """
out vec4 o;
void main() {
  vec3 c = max(scene(gl_FragCoord.xy), 0.);
  float m = max(c.r, max(c.g, c.b));
  c = mix(c, alert * m, min(red * 1.2, 1.) * .9);
  if (m > 1.) c = mix(c / m, vec3(1), min((m - 1.) * .45, .85));       // too bright: towards white, its hue last to go
  c += (h1(gl_FragCoord.xy + fract(T)) - .5) / 200.;                  // no bands in the dark
  o = vec4(c, 1);
}
"""

FULL = "void main() { gl_Position = vec4(gl_VertexID == 1 ? 3. : -1., gl_VertexID == 2 ? 3. : -1., 0, 1); }"

SCENES = {}

SCENES["nebula"] = """
vec3 scene(vec2 g) {
  vec2 p = (g - .5 * R) / R.y * 2.1 + seed * .03; float t = T * .6;
  vec2 q = vec2(fbm(p + t * .03, 5), fbm(p + vec2(5.2, 1.3) - t * .025, 5));
  vec2 w = vec2(fbm(p + 1.6 * q + vec2(1.7, 9.2) + t * .04, 5), fbm(p + 1.6 * q + vec2(8.3, 2.8) - t * .03, 5));
  float f = fbm(p * 1.15 + 1.9 * w, 7);
  vec3 c = mix(violet * .16, violet * .70, clamp(f * f * 2.3, 0., 1.));
  c = mix(c, blue * .72, smoothstep(.35, .95, length(q)) * .85);
  c = mix(c, rose * .95, smoothstep(.46, .74, w.x) * .75);
  c = mix(c, cyan * .80, smoothstep(.50, .78, w.y) * .55);
  float thick = smoothstep(.24, .86, f);
  c *= thick; c *= .10 + 1.15 * smoothstep(.06, .55, c.g);       // deep blacks between the clouds
  c += mix(cyan, white, .5) * pow(smoothstep(.55, .92, f), 3.) * .30;          // the thickest glows
  float away = length(g - .5 * R), wave = 0.;
  for (int i = 0; i < evs; i++) if (ev[i].x < 1.4)
    wave += exp(-pow((away - 900. * S * ev[i].x) / (90. * S), 2.)) * (1. - ev[i].x / 1.4);
  c *= 1. + .10 * push + .9 * wave;
  c *= 1. - .42 * length((g - .5 * R) / R);
  return c * .85 + stars(g) * (1. - .45 * thick) * (1. + wave);
}"""

# web-lock's Starfield Warp (src/screens/builtin/canvas.ts), by its own numbers: the sky, then its stars over it
SCENES["warp"] = """
vec3 scene(vec2 g) {
  // each of its frames lays 35% of the sky and a faint glow over the last one: what that settles at
  float mid = clamp(1. - length(g - .5 * R) / (max(R.x, R.y) * .6), 0., 1.), a = .06 * mid;
  vec3 c = (vec3(2, 3, 10) * .35 * (1. - a) + vec3(60, 80, 170) * a) / (1. - .65 * (1. - a));
  c = max(c - vec3(1.4, 2.2, 5.) * smoothstep(1., .3, mid) - vec3(0, 0, 3), 0.);      // a canvas rounds down each time
  return c / 255. * (1. + .3 * push);
}"""

# each star two triangles from its tail to its head, placed by the card itself: it comes nearer as `go` grows
WARP_V = """
out vec2 at; flat out vec3 tone; flat out vec2 shape; flat out vec4 trail;
void main() {
  float id = float(gl_VertexID / 6); int k = gl_VertexID % 6;
  vec2 corner = vec2(k == 1 || k == 2 || k == 4 ? 1. : 0., k == 2 || k == 4 || k == 5 ? 1. : -1.);
  float z0 = h1(vec2(id, 3.7) + seed) * 1000. - go, z = max(mod(z0, 1000.), 1.), lap = mod(floor(z0 / 1000.), 977.);
  vec3 h = h3(vec2(id, lap) + seed);
  vec2 s = (h.xy * 2. - 1.) * R;
  float near = 1. - z / 1000., a = min(near * 1.4, 1.), wide = max(.4, near * 2.4) * S;
  float back = min(z + speed * .15, 1000.);         // where it was when its trail began: 9 frames ago
  vec2 head = .5 * R + s * 160. / z, tail = .5 * R + s * 160. / back;
  vec2 way = head - tail; float len = length(way); way = len > 1e-3 ? way / len : vec2(1, 0);
  float pad = wide * .5 + 1.;
  vec2 g = mix(tail - way * pad, head + way * pad, corner.x) + vec2(-way.y, way.x) * corner.y * pad;
  at = vec2(mix(-pad, len + pad, corner.x), corner.y * pad); shape = vec2(len, wide); trail = vec4(160. / back, 160. / z, z, speed);
  // hsl(190 to 260, 80%, 75 to 95%): white with a breath of blue
  float light = .75 + .20 * a, c = (1. - abs(2. * light - 1.)) * .8, hue_ = (190. + 70. * h.z) / 60.;
  vec3 full = clamp(vec3(abs(hue_ - 3.) - 1., 2. - abs(hue_ - 2.), 2. - abs(hue_ - 4.)), 0., 1.);
  tone = mix(light - .5 * c + c * full, alert, min(red * 1.2, 1.) * .9) * a;
  gl_Position = vec4(g / R * 2. - 1., 0, 1);
}"""
WARP_F = """
in vec2 at; flat in vec3 tone; flat in vec2 shape; flat in vec4 trail; out vec4 o;
void main() {
  float along = clamp(at.x, 0., shape.x), d = length(vec2(at.x - along, at.y));
  float cover = clamp(shape.y * .5 + .5 - d, 0., 1.) * min(shape.y, 1.);        // a crisp line with round ends
  float was = 160. / mix(trail.x, trail.y, shape.x < .01 ? 1. : along / shape.x);
  o = vec4(tone * cover * min(pow(.65, max(was - trail.z, 0.) / trail.w * 60. - 1.), 1.), 0);  // the last frame's line whole, each one before at 65%
}"""

SCENES["blackhole"] = """
const float SEEN = 1.4137, DISK = 21.;
vec3 disk(float r, float phi, float side, float up) {
  if (r < 6. || r > DISK) return vec3(0);
  float ci = cos(SEEN), si = sin(SEEN);
  float a = atan(sin(phi) * up * ci - cos(phi) * si, sin(phi) * side);
  // the side coming towards us is brighter and bluer; light climbing out of the hole loses some
  float shift = sqrt(1. - 3. / r) / (1. + pow(r, -.5) * si * cos(a) * .8);
  float light = smoothstep(6., 7.4, r) * smoothstep(DISK, 10., r) * pow(8. / r, 1.3) * shift * shift * shift * 1.5;
  float gas = 0., fine = fwidth(r);
  for (int h = 0; h < 2; h++) {             // the swirls wind up, so each set of them fades out for a fresh one
    float age = T / 24. + float(h) * .5, b = a + 11.4 * pow(r, -1.5) * (fract(age) - .5) * 24. , n = mod(floor(age), 13.) * 17. + float(h) * 90.;
    vec2 e = vec2(cos(b), sin(b));
    float k = noise(vec2(r * 1.5 + n + 2. * e.x, 3.2 * e.y + 40.)) * .45
            + mix(noise(vec2(r * 4.5 + 4. * e.x, 5. * e.y + n + 60.)), .5, smoothstep(.1, .45, fine)) * .33
            + mix(noise(vec2(r * 12. + 7. * e.x, 9. * e.y + n + 20.)), .5, smoothstep(.04, .18, fine)) * .22;
    gas += k * (1. - abs(2. * fract(age) - 1.));
  }
  float hot = clamp((shift - .5) * 1.0 + (9. - r) * .07, 0., 1.);
  vec3 c = mix(rose, violet, smoothstep(0., .25, hot)); c = mix(c, blue, smoothstep(.2, .55, hot)); c = mix(c, mix(cyan, white, .5), smoothstep(.5, 1., hot));
  return c * light * (.03 + .80 * smoothstep(.25, .78, gas) * (1. + .55 * push));
}
float far(float b, float phi) {
  return 1. / max(texture(picture, vec2((phi / (3. * PI) * 640. + .5) / 640., ((b - .05) / 41.95 * 419. + .5) / 420.)).r, 1e-4); }
vec3 scene(vec2 g) {
  float m = R.y * .0225; vec2 mid = vec2(R.x * .80, R.y * .43);
  vec2 q = turn((g - mid) / m * vec2(1, -1), -.24); float b = max(length(q), 1e-3), up = q.y / b, side = q.x / b;
  vec3 c = vec3(0);
  if (b > 5.2) {      // the sky behind, bent round the hole: near it stars are drawn out into arcs
    float from = b - 56. / b;
    vec2 s = mid + turn((g - mid) / b * from, T * .004);
    c = (stars(s) + haze(s, .5)) * smoothstep(5.2, 8., b);
  }
  float phi = atan(cos(SEEN), -sin(SEEN) * up);
  if (b < 41.) {
    if (b > 5.25) c += disk(far(b, phi + PI), phi + PI, side, up) * .9;
    if (b > .3) c += disk(far(b, phi), phi, side, up);
  }
  float px = .75 / m;
  c += mix(blue, white, .6) * (exp(-pow((b - 5.32) / max(.10, px), 2.)) * .62 + .07 * exp(-abs(b - 5.32) * 1.6)) * (1. + .4 * push);
  c += mix(violet, blue, .5) * .05 * exp(-max(b - 5.2, 0.) / 8.) * step(5.2, b) * (1. + push);
  return c;
}"""

SCENES["planet"] = """
const vec3 SUN = vec3(-.622, .501, .602);
const float FLAT = .27;
vec3 ball(vec3 c, vec2 g, vec2 mid, float size) {
  vec2 q = (g - mid) / size * vec2(1, -1); float d = length(q); if (d > 1.2) return c;
  return mix(c, luna(q, size, SUN, .4) * 1.1 + .004, smoothstep(1. + 1. / size, 1. - 1. / size, d));
}
vec4 rings(vec2 q, out float r) {     // their light, how much they cover
  vec2 k = vec2(q.x, q.y / FLAT); r = length(k);
  if (r < 1.25 || r > 2.4) return vec4(0);
  float fw = fwidth(r), a = atan(k.y, k.x) - T * .5 * pow(r, -1.5);
  float band = noise(vec2(r * 14., 7.5)) * .45 + mix(noise(vec2(r * 48., 3.5)), .5, smoothstep(.008, .03, fw)) * .35
             + mix(noise(vec2(r * 150., 9.5)), .5, smoothstep(.003, .010, fw)) * .20;
  float v = smoothstep(1.32, 1.38, r) * smoothstep(2.28, 2.22, r) * (.16 + 1.1 * smoothstep(.22, .75, band));
  v *= 1. - .93 * exp(-pow((r - 1.95) / max(.022, fw), 2.));                            // the dark line in Saturn's
  float grain = .86 + .28 * noise(vec2(r * 20., 60. + 9. * cos(a))) * noise(vec2(r * 9., 90. + 9. * sin(a))) * 2.;
  vec3 tone = mix(violet, white, .45 + .4 * band); tone = mix(tone, rose, smoothstep(1.95, 2.3, r) * .55); tone = mix(tone, cyan, smoothstep(1.62, 1.35, r) * .45);
  float away = k.x * SUN.x + k.y * .75, across = abs(k.x * .75 - k.y * SUN.x);         // the planet's shadow on them
  float dark = q.y > 0. && away < 0. ? smoothstep(1.06, .92, across) : 0.;
  return vec4(tone * v * grain * .62 * (1. - .94 * dark) * (1. + .15 * push), min(v * 1.15, .92));
}
vec3 scene(vec2 g) {
  float P = R.y * .205; vec2 mid = vec2(R.x * .815, R.y * .40);
  vec2 q = turn((g - mid) / P * vec2(1, -1), -.33); float d = length(q), e = 1. / P, r;
  vec3 c = stars(g) + haze(g, -.45);
  vec4 ring = rings(q, r);
  float body = smoothstep(1. + e, 1. - e, d);
  // its moon goes behind for half of the way
  float a = 2. * PI * T / 95. + 2.2; vec2 m = turn(vec2(2.75 * cos(a), 1.04 * sin(a)), .33); m = mid + m * vec2(1, -1) * P;
  if (sin(a) > 0.) c = ball(c, g, m, P * .12);
  if (q.y > 0.) c = c * (1. - ring.a) + ring.rgb;
  if (d < 1. + e) {
    float z = sqrt(max(1. - min(d * d, 1.), 0.)), tip = asin(FLAT);
    float lat = q.y * cos(tip) + z * sin(tip), lon = atan(q.x, z * cos(tip) - q.y * sin(tip)) + 2. * PI * T / 70.;
    vec2 w = vec2(cos(lon), sin(lon));
    float curl = fbm(vec2(w.x * 2.4 + lat * 9. + 20., w.y * 2.4 + 30.), 4) - .5;     // the bands' edges waver a little
    float l = lat + curl * .035, band = noise(vec2(l * 7. + 50., 9.)) * .6 + noise(vec2(l * 19. + 20., 3.)) * .28 + noise(vec2(l * 46. + 70., 5.)) * .12;
    float streak = fbm(vec2(l * 38. + 40., w.x * 1.2 + 9.) + w.y, 4) - .5;
    float k = clamp(.5 + (band - .5) * .75 + streak * .16 - .28 * smoothstep(.7, 1.3, abs(lat)), 0., 1.);
    vec3 s = white * mix(.34, .80, k);
    float sun = dot(vec3(q, z), SUN), day = smoothstep(-.10, .95, sun);
    // the rings' shadow on it, a thin dark line
    float shade = 1. - .45 * exp(-pow((lat - .20 + .10 * q.x) / .045, 2.)) * day;
    s = s * day * shade * .92;
    s += cyan * pow(1. - z, 3.2) * smoothstep(-.25, .6, dot(q, SUN.xy)) * .12;
    c = mix(c, s, body);
  }
  c += mix(cyan, blue, .4) * exp(-max(d - 1., 0.) * 14.) * (1. - body) * .07 * smoothstep(-.6, 1., dot(q, SUN.xy)) * (1. + .8 * push);
  if (q.y <= 0.) c = c * (1. - ring.a) + ring.rgb;
  if (sin(a) <= 0.) c = ball(c, g, m, P * .12);
  for (int i = 0; i < evs; i++) {           // shooting stars
    float k = ev[i].x / 1.1; if (k >= 1.) continue;
    float way = .32 + .28 * ev[i].w, len = (.32 + .28 * ev[i].z) * R.x;
    vec2 from = vec2(mix(-.1, .75, ev[i].z), mix(-.05, .42, fract(ev[i].w * 7.3))) * R, u = vec2(cos(way), sin(way));
    vec2 v = g - from - u * len * max(k - .24, 0.); float l = len * (k - max(k - .24, 0.));
    float t = clamp(dot(v, u), 0., l), dist = length(v - u * t) / S, f = t / max(l, 1.);
    vec3 tone = ev[i].y == 1. ? alert : mix(hue(ev[i].z * .8 + .2), white, .25);
    c += (mix(tone, vec3(1), .6 * f) * exp(-dist * dist / 1.6) * f * f * 1.6 + tone * .35 * exp(-dist / 4.) * f * f) * pow(sin(PI * k), .6);
  }
  return c;
}"""

SCENES["aurora"] = """
uniform float ground[6];
float up_; 
float curtains(vec2 p) {        // p at 768 px high; up_: how high in its curtain, 0..1
  float total = 0.; up_ = 0.;
  for (int i = 0; i < 3; i++) {
    float f = float(i), foot = i == 0 ? .26 : i == 1 ? .39 : .33, tall = i == 0 ? 170. : i == 1 ? 120. : 210., ph = f * 2.1, s = T * (1. + .3 * f);
    float x = p.x + 40. * (fbm(vec2(p.x * .004 + f * 9., s * .05), 3) - .5);
    float base = 768. * (foot + .05 * sin(x * .0035 + s * .05 + ph) + .025 * sin(x * .009 - s * .09 + 2. * ph) + .035 * (fbm(vec2(x * .008, s * .06 + f * 5.), 3) - .5));
    float fold = pow(.5 + .5 * sin(x * .006 - s * .12 + ph), 1.5);
    float rays_ = .25 + .9 * pow(fbm(vec2(x * .040 + 2. * sin(x * .017 + s * .25 + ph), s * .10 + f * 3.), 4), 1.6) * 2.;
    float above = base - p.y, shape = above >= 0. ? exp(-above / tall) * (1. - .55 * exp(-above / 26.)) : exp(-pow(above / 20., 2.)) * .45;
    float k = (i == 0 ? .8 : i == 1 ? 1.1 : .45) * fold * rays_ * shape * (1. + .45 * push);
    total += k; up_ += k * clamp(above / (tall * 2.), 0., 1.);
  }
  up_ /= max(total, 1e-5); return total;
}
vec3 lights(float u) { return u < .3 ? mix(teal, green, u / .3) : u < .6 ? mix(green, blue, (u - .3) / .3) : mix(blue, mix(violet, rose, .35), (u - .6) / .4); }
vec3 above(vec2 p) {
  float x = p.x, y = p.y, k = curtains(p);
  float rough = fbm(vec2(x * .018, 3.) + seed * .01, 5) - .5;
  float far = 768. * (.67 - .20 * pow(1. - abs(sin(x * .0042 + ground[0])), 2.) - .08 * pow(1. - abs(sin(x * .011 + ground[1])), 2.) - .13 * rough);
  float near = min(768. * (.725 - .035 * sin(x * .0062 + ground[3]) - .015 * sin(x * .019 + ground[4]) - .035 * (fbm(vec2(x * .05, 8.), 4) - .5)), 768. * .795);
  vec3 c = mix(night * .15, line * .50, pow(clamp(y / (768. * .72), 0., 1.), 1.6)) + stars(p * S) * (1. - min(k * 1.4, .85));
  c += lights(up_) * k * .50;
  float a = smoothstep(-.8, .8, y - far);
  if (a > 0.) {
    curtains(vec2(x, far - 40.)); float lit = curtains(vec2(x, far - 40.)); vec3 glow = lights(up_);
    float down = clamp((y - far) / 90., 0., 1.), rock = fbm(vec2(x * .035 + (y - far) * .03, y * .045), 5);
    c = mix(c, mix(line * .48, night * .40, down) * (.45 + 1.1 * rock) + glow * min(lit, 1.2) * .28 * (1. - .8 * down) * smoothstep(.38, .68, rock), a);
  }
  return mix(c, night * .32, smoothstep(-.8, .8, y - near));
}
vec3 scene(vec2 g) {
  vec2 p = g / S; float shore = 768. * .80;
  if (p.y < shore) return above(p);
  float near = (p.y - shore) / (768. - shore), y = p.y - shore, ring = 0., hurt = 0.;
  for (int i = 0; i < evs; i++) {
    float age = ev[i].x, life = ev[i].y == 1. ? 4. : 3.; if (age > life) continue;
    float d = length((p - vec2(.5 * R.x / S, shore + 85.)) * vec2(1, 3.2)) - 95. * age;
    float env = exp(-pow(d / 24., 2.)) * pow(1. - age / life, 2.) * (ev[i].y == 1. ? 2. : 1.);
    ring += env * cos(d * .27); if (ev[i].y == 1.) hurt = max(hurt, env);
  }
  float w = noise(vec2(p.x * .02 / (.3 + near), y * .35 / (.25 + near) - T * .9)) - .5, w2 = noise(vec2(p.x * .06, y * .9 - T * 1.6)) - .5;
  vec3 c = above(vec2(p.x + (w * 16. + w2 * 5.) * (.25 + near) + 10. * ring, shore - y * 3.6 - (w * 26. + w2 * 8.) * near - 14. * ring));
  c = c * mix(.85, .70, near) + mix(blue, teal, .4) * .16 * abs(ring) + night * .06;
  return mix(c, alert * .7, clamp(hurt * .45, 0., 1.)) + teal * .10 * exp(-y / 2.5);
}"""

SCENES["ocean"] = """
const float EYE = 2.;
float water(vec2 p, float foot) {       // the sea's height at a point (m): crests from noise, finer and finer, drifting
  float v = 0., a = .30, k = .16; vec2 q = p * vec2(.75, 1.25) + seed;
  for (int i = 0; i < 7; i++) {
    float show = exp(-pow(foot * k * 2.4, 2.)); if (show < .01) break;
    vec2 w = q * k;
    vec2 a1 = w + vec2(.3, 1.) * T * .42 * sqrt(k), a2 = turn(w, .9) - vec2(.6, .8) * T * .36 * sqrt(k);
    float n = 1. - abs(2. * noise(a1) - 1.), m = 1. - abs(2. * noise(a2 + 11.) - 1.);
    v += a * show * (n * n + m * m - .6) * .5;
    a *= .50; k *= 1.95; q = turn(q, .55);
  }
  return v;
}
vec3 sea(float v) { v = clamp(v, 0., 1.) * 4.;
  vec3 low = mix(deep, blue, .22) * .42, mid = mix(line, blue, .45) * .70;       // blue in a grey theme too
  return v < 1. ? mix(low, mid, v) : v < 2. ? mix(mid, accent, v - 1.) : v < 3. ? mix(accent, cyan, v - 2.) : mix(cyan, mix(white, vec3(1), .4), v - 3.); }
vec3 scene(vec2 g) {
  float hy = R.y * HORIZON, F = FOCAL * S; vec2 m = moon - g; float r = length(m) / (MOON * S), y = g.y - hy;
  vec3 sky_ = mix(night * .10, line * .42, pow(clamp(g.y / hy, 0., 1.), 3.));
  float glow = (.045 * exp(-r * r * .9) + .050 * exp(-r * .75)) * moonlight;
  if (y < 0.) {
    vec3 c = sky_ + stars(g) * smoothstep(1.02, 2.6, r) * smoothstep(0., .22 * hy, -y) + white * glow;
    // air in front of the moon is as bright as beside it, so its dark side melts into the sky
    c += luna(-m / (MOON * S) * vec2(1, -1), MOON * S, normalize(vec3(-.62, .22, .62)), .35) * smoothstep(1., 1. - 1.5 / (MOON * S), r) * 1.45;
    return c;
  }
  float dy = max(y, .6), Z = EYE * F / dy, X = (g.x - .5 * R.x) * Z / F, foot = max(Z / F, Z * Z / (EYE * F));
  vec2 h = vec2(0), at = vec2(X, Z); vec3 v = normalize(vec3(-X, EYE, -Z));
  float e = max(foot * .6, .012);
  h = vec2(water(at + vec2(e, 0), foot) - water(at - vec2(e, 0), foot), water(at + vec2(0, e), foot) - water(at - vec2(0, e), foot)) / (2. * e);
  float hurt = 0.;
  for (int i = 0; i < evs; i++) {
    bool bad = ev[i].y == 1.; float life = bad ? 4.5 : 3.5; if (ev[i].x > life) continue;
    vec2 d = at - vec2(0, EYE * F / (R.y * (.84 - HORIZON))); float l = length(d) + 1e-4, f = l - 2.6 * ev[i].x;
    float env = exp(-pow(f / 1.3, 2.)) * pow(1. - ev[i].x / life, 2.);
    h += d / l * (bad ? .22 : .10) * env * 4.83 * cos(f * 4.83); if (bad) hurt = max(hurt, env);
  }
  vec3 N = normalize(vec3(-h.x, 1, -h.y)), H = normalize(moonto + v);
  float fres = .02 + .98 * pow(1. - clamp(dot(N, v), 0., 1.), 5.), nh = clamp(dot(N, H), 0., 1.);
  float glint = pow(nh, 420.) * 1.5 + pow(nh, 60.) * .16, tilt = dot(N, moonto) - moonto.y;
  float path = exp(-pow((g.x - moon.x) / (R.x * (.10 + .22 * dy / (R.y - hy))), 2.));
  float s = .10 + (.75 * tilt * (.45 + .55 * path) + glint * (.35 + .65 * path)) * moonlight + .30 * fres, mist = pow(clamp(1. - dy / (R.y * .05), 0., 1.), 2.);
  vec3 c = mix(sea(s) * sea(s) * .72, sky_ + white * glow, mist * .85);
  return mix(c, alert * (.12 + 1.3 * max(c.r, max(c.g, c.b))), clamp(hurt * 1.4, 0., 1.));      // red light on the waves
}""".replace("HORIZON", f"{HORIZON:.4f}").replace("FOCAL", f"{FOCAL:.1f}").replace("MOON", f"{MOON_R:.1f}")

# ---- GL, as much of it as this needs ----

_lib = None


def gl(name, *args, res=None, kinds=()):
    """Call gl<name>. kinds: the arguments' ctypes (ints when left out)."""
    global _lib
    if _lib is None:
        _lib = C.CDLL("libepoxy.so.0")
    f = C.CFUNCTYPE(res, *(kinds or [C.c_int] * len(args)))(C.c_void_p.in_dll(_lib, "epoxy_gl" + name).value)
    return f(*args)


def new(what):
    n = C.c_uint()
    gl(f"Gen{what}", 1, C.byref(n), kinds=(C.c_int, C.c_void_p))
    return n.value


def program(vertex, fragment, es):
    head = "#version 300 es\nprecision highp float;\nprecision highp int;\nprecision highp sampler2D;\n" if es else "#version 330\n"
    p = gl("CreateProgram", res=C.c_uint)
    for kind, text in ((0x8B31, vertex), (0x8B30, fragment)):
        s = gl("CreateShader", kind, res=C.c_uint)
        src = C.c_char_p((head + text).encode())
        gl("ShaderSource", s, 1, C.byref(src), None, kinds=(C.c_uint, C.c_int, C.c_void_p, C.c_void_p))
        gl("CompileShader", s)
        check(s, "Shader", 0x8B81)
        gl("AttachShader", p, s)
        gl("DeleteShader", s)
    gl("LinkProgram", p)
    check(p, "Program", 0x8B82)
    return p


def check(what, kind, status):
    ok, log = C.c_int(), C.create_string_buffer(4000)
    gl(f"Get{kind}iv", what, status, C.byref(ok), kinds=(C.c_uint, C.c_uint, C.c_void_p))
    if not ok.value:
        gl(f"Get{kind}InfoLog", what, 4000, None, log, kinds=(C.c_uint, C.c_int, C.c_void_p, C.c_void_p))
        raise RuntimeError(log.value.decode(errors="replace"))


class Shaded:
    TURNS = 4       # textures in turn: GTK may still be showing the last ones
    context = None  # one for every scene, sharing its textures with GTK's; so are the textures they draw in
    size, frames, turn, vao = None, [], 0, 0

    def __init__(self, name, width, height, rgb):
        cls = Shaded
        if cls.context is None:
            context = Gdk.Display.get_default().create_gl_context()
            context.realize()
            cls.context = context
        self.context.make_current()
        self.name, self.w, self.h = name, width, height
        es = self.context.get_use_es()
        self.scene = program(FULL, LIB + SCENES[name] + MAIN, es)
        self.flying = program(LIB + WARP_V, WARP_F, es) if name == "warp" else 0
        if not cls.vao:
            cls.vao = new("VertexArrays")
        if cls.size != (width, height):
            cls.size, cls.frames = (width, height), []
        while len(cls.frames) < self.TURNS:
            t, f = self.texture(0x8058, width, height, 0x1908, 0x1401, None), new("Framebuffers")     # RGBA8
            gl("BindFramebuffer", 0x8D40, f)
            gl("FramebufferTexture2D", 0x8D40, 0x8CE0, 0x0DE1, t, 0)
            if gl("CheckFramebufferStatus", 0x8D40, res=C.c_uint) != 0x8CD5:
                raise RuntimeError("no framebuffer")
            cls.frames.append([t, f, None])
        self.picture = 0
        if name == "blackhole":
            table = 1 / np.maximum(BlackHole.trace()[0], 2)     # 1/r: smooth to read between two rays
            for ray in table:       # one that fell in stays in (the hole's edge), or it'd cross the disk on its way to "gone"
                if ray.max() > .4:
                    ray[int(ray.argmax()):] = .5
            self.picture = self.texture(0x822D, table.shape[1], table.shape[0], 0x1903, 0x1406, table.astype(np.float32).tobytes())  # R16F
        if name in ("ocean", "planet"):
            image = Gdk.Texture.new_from_filename(os.path.join(os.path.dirname(os.path.abspath(__file__)), "moon.png"))
            down = Gdk.TextureDownloader.new(image)
            down.set_format(Gdk.MemoryFormat.R8G8B8A8)
            data, stride = down.download_bytes()
            if stride != image.get_width() * 4:
                raise RuntimeError("the moon's rows are padded")
            self.picture = self.texture(0x8058, image.get_width(), image.get_height(), 0x1908, 0x1401, data.get_data())
            gl("GenerateMipmap", 0x0DE1)
            gl("TexParameteri", 0x0DE1, 0x2801, 0x2703)
        self.colours = {k: rgb(c) for k, c in COLOURS.items()}
        self.alert = self.colours.pop("alert")
        self.colours["rose"] = [v * .4 + a * .6 for v, a in zip(self.colours["violet"], self.alert)]
        self.rng = np.random.default_rng()
        self.seed = self.rng.uniform(1, 90, 2)
        self.ground = self.rng.uniform(0, 2 * math.pi, 6)
        self.events = []        # (when, kind: 0 a key, 1 a wrong password, 2 by itself, two random numbers)
        self.last, self.go, self.next = None, 0.0, 3.0

    @staticmethod
    def texture(inside, w, h, layout, kind, data):
        t = new("Textures")
        gl("BindTexture", 0x0DE1, t)
        gl("TexImage2D", 0x0DE1, 0, inside, w, h, 0, layout, kind, data,
           kinds=(C.c_uint, C.c_int, C.c_int, C.c_int, C.c_int, C.c_int, C.c_uint, C.c_uint, C.c_char_p))
        for key, value in ((0x2801, 0x2601), (0x2800, 0x2601), (0x2802, 0x812F), (0x2803, 0x812F)):    # linear, to the edge
            gl("TexParameteri", 0x0DE1, key, value)
        return t

    def close(self):
        """Another scene takes its place, in the same textures."""
        self.context.make_current()
        for p in (self.scene, self.flying):
            if p:
                gl("DeleteProgram", p)
        if self.picture:
            gl("DeleteTextures", 1, C.byref(C.c_uint(self.picture)), kinds=(C.c_int, C.c_void_p))

    def ripple(self, kind, now):
        self.events = self.events[-7:] + [(now, int(kind == "fail"), *self.rng.random(2))]

    def uniforms(self, p, now, push, red, speed):
        gl("UseProgram", p)

        def put(name, *v):
            at = gl("GetUniformLocation", p, name.encode(), kinds=(C.c_uint, C.c_char_p), res=C.c_int)
            if at >= 0:
                gl(f"Uniform{len(v)}f", at, *v, kinds=(C.c_int, *[C.c_float] * len(v)))
        put("R", self.w, self.h)
        put("S", self.h / 768)
        put("T", now)
        put("seed", *self.seed)
        put("push", push)
        put("red", red)
        put("go", self.go)
        put("speed", speed)
        for k, c in self.colours.items():
            put("star_" + k, *c)
            put(k, *([.2126 * c[0] + .7152 * c[1] + .0722 * c[2]] * 3))
        put("alert", *self.alert)
        for i, (t0, kind, a, b) in enumerate(self.events):
            put(f"ev[{i}]", now - t0, kind, a, b)
        for name, value in (("evs", len(self.events)), ("picture", 0)):
            at = gl("GetUniformLocation", p, name.encode(), kinds=(C.c_uint, C.c_char_p), res=C.c_int)
            if at >= 0:
                gl("Uniform1i", at, value)
        if self.name == "aurora":
            for i, v in enumerate(self.ground):
                put(f"ground[{i}]", v)
        if self.name == "ocean":        # as in ocean.py: the moon rises, arcs over and sets behind the sea
            phase, (x0, x1, high) = (MOON_START + now / MOON_ORBIT) % 1, MOON_ARC
            s, hy = self.h / 768, self.h * HORIZON
            low = hy + MOON_R * s
            x, y = (x0 + (x1 - x0) * phase) * self.w, low - (low - high * self.h) * math.sin(math.pi * phase)
            el, az = math.atan2(hy - y, FOCAL * s), math.atan2(x - self.w / 2, FOCAL * s)
            up = max(el, .005)
            put("moon", x, y)
            put("moonto", math.sin(az) * math.cos(up), math.sin(up), math.cos(az) * math.cos(up))
            put("moonlight", min(max((el + .01) / .05, 0), 1))

    def draw(self, now):
        """The picture at now seconds, in the next texture: (texture, its fence)."""
        dt = 0 if self.last is None else min(now - self.last, .1)       # the screens were off: no jump
        self.last = now
        if self.name == "planet" and now > self.next:
            self.events = self.events[-7:] + [(now, 2, *self.rng.random(2))]
            self.next = now + self.rng.uniform(4, 10)
        self.events = [e for e in self.events if now - e[0] < 4.5]
        typed = [e for e in self.events if e[1] != 2]
        push = min(sum(math.exp(-(now - e[0]) / .7) for e in typed), 3)
        red = max((max(1 - (now - e[0]) / 2, 0) ** 1.5 for e in typed if e[1]), default=0)
        if self.name == "ocean":
            red = 0         # its ripple is red, not the whole sea
        speed = (160 + 60 * math.sin(now * .2)) * (1 + 1.1 * push)
        self.go = (self.go + speed * dt) % 977000       # as WARP_V's laps: hours locked don't cost it precision

        frame = self.frames[Shaded.turn]
        Shaded.turn = (Shaded.turn + 1) % self.TURNS
        gl("BindFramebuffer", 0x8D40, frame[1])
        gl("Viewport", 0, 0, self.w, self.h)
        for off in (0x0BE2, 0x0C11, 0x0B71, 0x0B44):    # blend, scissor, depth, cull
            gl("Disable", off)
        gl("BindVertexArray", self.vao)
        gl("ActiveTexture", 0x84C0)
        gl("BindTexture", 0x0DE1, self.picture)
        self.uniforms(self.scene, now, push, red, speed)
        gl("DrawArrays", 4, 0, 3)
        if self.flying:
            gl("Enable", 0x0BE2)
            gl("BlendFunc", 1, 1)
            self.uniforms(self.flying, now, push, red, speed)
            gl("DrawArrays", 4, 0, 6 * round(min(900, self.w * self.h / (self.h / 768) ** 2 / 1400)))
            gl("Disable", 0x0BE2)
        gl("BindFramebuffer", 0x8D40, 0)
        if frame[2]:
            gl("DeleteSync", frame[2], kinds=(C.c_void_p,))
        frame[2] = gl("FenceSync", 0x9117, 0, res=C.c_void_p)
        gl("Flush")
        error = gl("GetError", res=C.c_uint)
        if error:
            raise RuntimeError(f"GL error {error:#x}")
        return frame

    def frame(self, now):
        self.context.make_current()
        texture, _fbo, fence = self.draw(now)
        b = Gdk.GLTextureBuilder()
        b.set_context(self.context)
        b.set_id(texture)
        b.set_width(self.w)
        b.set_height(self.h)
        b.set_format(Gdk.MemoryFormat.R8G8B8X8)
        b.set_sync(fence)
        return b.build(None, None)
