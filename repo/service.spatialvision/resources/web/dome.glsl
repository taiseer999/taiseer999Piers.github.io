#version 300 es
// The binaural view: the channels, which are no objects, and the bass, as light around the head. One text for both: the box
// draws with it over the film (lib/domesheet.py), and the web page (dome.js). The sphere's coordinates are those of lib/dome.py.
precision highp float; precision highp int;
uniform vec3 eye, right, up, fore; // the camera
uniform vec3 lens;      // where the middle of what it sees is in this picture (x, y from the top), and its focal length, in points
uniform float tall;     // the picture's height in points if its lines go from the bottom up, 0 if from the top down
uniform int part;       // 0: the table of the curtains; 1: what lies on the disc; 2: what stands around; 3: the light of channel `one`
uniform int look;       // 0: aurora, 1: horizon, 2: glow (dome.LOOKS)
uniform bool beyond;    // whether it is what is beyond the head, or before it
uniform int one, count;
uniform vec4 ways[16];  // of each channel: where on the sphere; how far round (radians), or how narrow its glow is: see dome.ways()
uniform vec4 tints[16]; // its colour, and how opaque it is
uniform float levels[16]; // dB
uniform bool ups;       // whether the film has some up high, be they silent: those lower then stay close to their circle
uniform vec4 loud[36];  // red, green, blue and opacity of a sound of -70 dB, -68, and so on up to 0
uniform vec4 lofts[36]; // the same of a sound up high, its colour alone (dome.tone())
uniform vec4 low;       // the bass, as tints
uniform float bass;     // dB
uniform float sway[5];  // dome.sway()
uniform highp sampler2D around; // that table: a column for each direction, a line for the ears' height, another for up high
uniform int wide;       // how many columns
out vec4 told;          // its colours are as light as it is opaque

uniform float loft;     // how high up the circle of those up high is, in radians: dome.loft()

const float PI = 3.14159265, HIGH = 0.3, TOP = 0.9; // dome.HIGH, dome.TOP
vec3 ray;

vec4 heard(float level) {
  float t = clamp((level + 70.0) / 2.0, 0.0, 34.999); int k = int(t);
  return mix(loud[k], loud[k + 1], t - float(k));
}
float strong(float level) { return clamp((level + 60.0) / 54.0, 0.0, 1.0); }
vec4 over(vec4 under, vec3 colour, float a) { a = clamp(a, 0.0, 1.0); return under * (1.0 - a) + vec4(colour, 1.0) * a; }
// The colour of a sound up high, a family of its own.
vec3 lofty(float level) {
  float t = clamp((level + 70.0) / 2.0, 0.0, 34.999); int k = int(t);
  return mix(lofts[k].rgb, lofts[k + 1].rgb, t - float(k));
}
bool above(int k) { return ways[k].z > TOP; } // right above the listener: on no circle
bool of(int k, bool high) { return ways[k].z >= HIGH == high && !above(k); }
float apart(float a, float b) { return abs(fract((a - b) / (2.0 * PI) + 0.5) - 0.5) * 2.0 * PI; }

// How loud it is in that direction, in two numbers, how thick the curtain's folds are there, and how high it reaches.
vec4 table() {
  bool high = gl_FragCoord.y > 1.0;
  float turn = gl_FragCoord.x / float(wide) * 2.0 * PI, level = 0.0;
  for (int k = 0; k < count; k++) if (of(k, high)) {
    float off = apart(turn, ways[k].w) / radians(high ? 20.0 : 17.0);
    level = max(level, max(0.0, levels[k] + 60.0) * exp(-off * off));
  }
  float folds = 0.62 + 0.38 * (0.5 + 0.5 * sin(turn * 37.0 + sway[0]) * sin(turn * 61.0 + sway[1]) + 0.35 * sin(turn * 113.0 + sway[2]));
  float reach = 0.80 + 0.20 * sin(turn * 19.0 + sway[3]) * sin(turn * 31.0 + sway[4]);
  float number = clamp(level / 60.0, 0.0, 1.0) * 255.0;
  return vec4(floor(number) / 255.0, fract(number), folds / 1.2, reach);
}

// Where it is seen on a level so high: its place there, how far out, and how much farther the next point is: by the ray alone,
// the same whichever way the picture is made. Nothing (false) where it does not meet it.
bool level_at(float high, out vec2 p, out float r, out float off) {
  float t = abs(ray.z) > 1.0e-4 ? (high - eye.z) / ray.z : -1.0;
  p = eye.xy + ray.xy * t; r = length(p);
  vec3 across = right / lens.z, down = up / lens.z;
  vec2 px = (across.xy * ray.z - ray.xy * across.z) * (high - eye.z) / (ray.z * ray.z), py = (down.xy * ray.z - ray.xy * down.z) * (high - eye.z) / (ray.z * ray.z);
  off = max(length(vec2(dot(p, px), dot(p, py))) / max(r, 1.0e-4), 1.0e-6);
  return t > 0.0;
}

// The light, on the glass, of a sound right above the listener.
vec4 top(vec4 v) {
  float dd = dot(ray, ray), b = dot(eye, ray), q = b * b - dd * (dot(eye, eye) - 1.0);
  if (q <= 0.0) return v;
  vec3 p = eye + ray * ((beyond ? sqrt(q) : -sqrt(q)) - b) / dd;
  for (int k = 0; k < count; k++) if (above(k)) {
    float off = (2.0 - 2.0 * dot(p, normalize(ways[k].xyz))) * 16.0;
    if (off < 3.0) v = over(v, lofty(levels[k]), tints[k].a * exp(-2.1 * off) * clamp(sqrt(q) / 0.06, 0.0, 1.0) * (beyond ? 0.86 : 0.688));
  }
  return v;
}

// 0 to 1: seen from above, what stands on the disc's edge would be seen from its own edge: it lies down outwards instead.
float lying() { return smoothstep(0.80, 0.98, -fore.z); }

// Curtains of light, standing on the circle around the listener; those up high on theirs, along the dome.
vec4 curtain(vec4 v, bool high) {
  float a, b, c, out_ = high ? 0.0 : 2.5 * lying(); // how much wider the curtain is, the higher
  if (high) { a = dot(ray, ray); b = dot(eye, ray); c = dot(eye, eye) - 1.0; }
  else {
    float r = 1.0 + out_ * eye.z, more = out_ * ray.z;
    a = dot(ray.xy, ray.xy) - more * more; b = dot(eye.xy, ray.xy) - r * more; c = dot(eye.xy, eye.xy) - r * r;
  }
  float q = b * b - a * c;
  if (q <= 0.0) return v;
  q = beyond ? sqrt(q) : -sqrt(q);
  vec3 p = eye + ray * (out_ > 0.0 && q * b > 0.0 ? c / (-q - b) : (q - b) / a); // the same: where `a` is nearly 0, the first is right
  float h = high ? asin(clamp(p.z, -1.0, 1.0)) - loft : p.z * sqrt(1.0 + out_ * out_);
  if (h < -0.005 || h > 0.5) return v;
  int line = high ? 1 : 0;
  float at = fract(atan(p.x, p.y) / (2.0 * PI) + 1.0) * float(wide) - 0.5; int k = int(floor(at));
  vec4 here = texelFetch(around, ivec2((k + wide) % wide, line), 0), next = texelFetch(around, ivec2((k + 1) % wide, line), 0);
  vec3 found = mix(vec3((here.r * 255.0 + here.g) / 255.0 * 60.0, here.ba), vec3((next.r * 255.0 + next.g) / 255.0 * 60.0, next.ba), at - float(k));
  float f = min(1.0, found.x / 54.0);
  if (f <= 0.0) return v;
  float reach = (0.03 + (high ? 0.40 : mix(ups ? 0.23 : 0.46, 0.17, lying())) * pow(f, 1.2)) * found.z;
  vec4 light = heard(found.x - 60.0);
  if (high) light.rgb = lofty(found.x - 60.0);
  float lit = light.a * min(f * 4.0, 1.0), part_ = 1.0 - clamp(h / reach, 0.0, 1.0);
  float seen = (lit * found.y * 1.2 * part_ * sqrt(part_) * 0.85 + lit * 0.7 * exp(-h * h * 1.0e4)) * clamp(h / 0.006 + 0.7, 0.0, 1.0);
  return over(v, light.rgb, seen);
}

// The glass itself lights up where a sound comes from: with some up high, close to the circle each stands on.
vec4 glows(vec4 v) {
  float laid = lying(), standing = 1.0 - laid, r, off_; vec2 there;
  if (laid > 0.0 && beyond && level_at(0.0, there, r, off_)) for (int k = 0; k < count; k++) if (ways[k].z < HIGH) {
    float off = (2.0 - 2.0 * dot(there / max(r, 1.0e-4), normalize(ways[k].xy)) + (r - 1.0) * (r - 1.0) * 9.0) * ways[k].w;
    if (off < 3.0) v = over(v, tints[k].rgb, tints[k].a * exp(-2.1 * off) * 0.86 * laid);
  }
  float dd = dot(ray, ray), b = dot(eye, ray), q = b * b - dd * (dot(eye, eye) - 1.0);
  if (q <= 0.0) return v;
  vec3 p = eye + ray * ((beyond ? sqrt(q) : -sqrt(q)) - b) / dd;
  float glass = clamp(sqrt(q) / 0.06, 0.0, 1.0) * clamp(p.z / 0.012 + 0.5, 0.0, 1.0) * (beyond ? 0.86 : 0.688);
  if (!ups) {
    if (glass > 0.0) for (int k = 0; k < count; k++) {
      float off = (2.0 - 2.0 * dot(p, ways[k].xyz)) * ways[k].w;
      if (off < 3.0) v = over(v, tints[k].rgb, tints[k].a * exp(-2.1 * off) * glass * standing);
    }
    return v;
  }
  float rise = asin(clamp(p.z, -1.0, 1.0)), h = rise - loft; vec2 way = normalize(p.xy + 1.0e-6);
  for (int k = 0; k < count && glass > 0.0; k++) if (ways[k].z < HIGH) {
    float off = (2.0 - 2.0 * dot(way, normalize(ways[k].xy)) + rise * rise * 4.4) * ways[k].w;
    if (off < 3.0) v = over(v, tints[k].rgb, tints[k].a * exp(-2.1 * off) * glass * standing);
  }
  glass *= clamp(h / 0.012 + 0.7, 0.0, 1.0);
  for (int k = 0; k < count && glass > 0.0; k++) if (of(k, true)) {
    float off = ((1.0 - dot(way, normalize(ways[k].xy))) + h * h * 1.6) * ways[k].w;
    if (off < 3.0) v = over(v, lofty(levels[k]), tints[k].a * exp(-2.1 * off) * glass);
  }
  return v;
}

// A point of light where the sound comes from.
vec4 point(vec2 here) {
  vec3 from = ways[one].xyz - eye; vec4 light = tints[one];
  if (ways[one].z >= HIGH) light.rgb = lofty(levels[one]);
  float deep = dot(from, fore), size = 21.0 * 6.0 / deep * lens.z / 1450.0;
  float d = distance(here, lens.xy + lens.z * vec2(dot(from, right), -dot(from, up)) / deep) / size;
  vec4 v = over(vec4(0.0), light.rgb, 0.55 * pow(clamp(1.0 - d, 0.0, 1.0), 2.4) * light.a);
  return over(v, light.rgb * 0.55 + 0.45, clamp((0.17 - d) * size + 0.5, 0.0, 1.0) * min(1.0, 0.35 + light.a));
}

// A circle, that wide and that high, lights up around each of its channels.
vec4 circle(vec4 v, bool high) {
  vec2 p; float wide_ = high ? cos(loft) : 1.0, r, off_;
  if (!level_at(high ? sin(loft) : 0.0, p, r, off_) || r < 0.65 * wide_ || r > 1.15) return v;
  float turn = atan(p.x, p.y), d = abs(r - wide_);
  float shape = 0.95 * clamp(1.3 * lens.z / 1450.0 + 0.5 - d / off_, 0.0, 1.0) + 0.40 * exp(-d * d / 0.001225) + (r < wide_ ? 0.16 * clamp(1.0 - d / 0.35, 0.0, 1.0) : 0.0);
  for (int k = 0; k < count; k++) if (of(k, high)) {
    float off = apart(turn, ways[k].w) / radians(high ? 15.0 : 11.0);
    if (off < 2.6) v = over(v, high ? lofty(levels[k]) : tints[k].rgb, tints[k].a * exp(-off * off) * shape);
  }
  return v;
}

// What lies on the disc: its circle, and the bass that spreads from the listener; over it, the one up high.
vec4 disc(vec4 v) {
  if (ray.z > -1.0e-4) return v;
  vec2 p = eye.xy - ray.xy * eye.z / ray.z;
  float r = length(p);
  if (look == 1 && count > 0) v = circle(v, false);
  if (bass > -69.0 && r < 0.62) {
    float f = strong(bass), seen;
    if (look == 1) {
      vec3 away = (vec3(r) - vec3(0.27, 0.37, 0.47)) / 0.012;
      seen = dot(exp(-away * away), vec3(0.55, 0.36, 0.20));
    } else {
      float edge = 0.20 + 0.34 * f, away = (r - edge) / 0.010;
      seen = 0.62 * pow(clamp(1.0 - r / edge, 0.0, 1.0), 0.8) + 0.5 * exp(-away * away);
    }
    v = over(v, low.rgb, low.a * seen);
  }
  return v;
}

void main() {
  if (part == 0) { told = table(); return; }
  vec2 here = vec2(gl_FragCoord.x, tall > 0.0 ? tall - gl_FragCoord.y : gl_FragCoord.y), at = (here - lens.xy) / lens.z;
  ray = fore + right * at.x - up * at.y;
  vec4 v = vec4(0.0);
  if (part == 1) { v = disc(v); if (look == 1 && ups) v = circle(v, true); }
  else if (part == 3) v = point(here);
  else {
    v = look == 2 ? glows(v) : curtain(v, false);
    if (ups) { if (look != 2) v = curtain(v, true); v = top(v); }
  }
  told = v;
}
