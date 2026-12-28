// The heat maps, worked out for each point by a graphics chip. One text for both: the box draws with it over the film
// (lib/heatsheet.py), and the web page (heatlight.js). In the room, or around the listener's head (« Vue binaurale »).
// Lines that begin with //== part it: "all" goes before each of the others, which are programs' words of their own.
//== all
precision highp float; precision highp int;
const float PI = 3.14159265;
// What is seen: from `eye`, a point `at` of the picture shows what is on fore + right * at.x - up * at.y; the room's units are
// half its width, with the floor at 0; the sphere's are lib/dome.py's, the ears at 0.
uniform vec3 eye, right, up, fore;
uniform vec3 lens;      // where the middle of what is seen is in this picture (x, y from the top), and its focal length, in points
uniform float tall;     // the picture's height in points if its lines go from the bottom up, 0 if from the top down
uniform bool domed;     // whether it is the sphere's upper half, not the room
uniform vec3 box;       // the room's: half its width, half its depth, its height; the sphere's: 1
uniform vec4 ink[7];    // the palette: red, green, blue, from that many dB on
uniform float seen[7];  // and how opaque it is there
uniform vec4 from[32];  // of a film without objects, where each sound is heard from on the floor (x, y), and its power
uniform int count;      // how many of them there are

float decibels(float power) { return power > 1.0e-12 ? 4.3429448 * log(power) : -120.0; }
vec4 inked(float level) {
  int k = 0;
  for (int j = 1; j < 6; j++) if (level > ink[j].a) k = j;
  float part = clamp((level - ink[k].a) / (ink[k + 1].a - ink[k].a), 0.0, 1.0);
  return vec4(mix(ink[k].rgb, ink[k + 1].rgb, part), mix(seen[k], seen[k + 1], part));
}
// How much of a sound there is at a point of the floor: a fan from where it is to the listener, in power (make_heat.fan). One
// that is at the listener's own place is the bass in headphones: all around the head.
float fan(vec2 p, vec2 at) {
  float far = length(at);
  if (far < 0.01) return exp(-dot(p, p) / 0.10);
  vec2 way = at / far;
  float along = dot(p, way), off = p.x * way.y - p.y * way.x, part = clamp(along / far, 0.0, 1.0);
  float wide = 0.10 + 0.32 * part * min(1.0, far), over = along > far ? along - far : max(-along, 0.0);
  return exp(-(off * off + over * over) / (wide * wide)) * exp2(-4.65069934 * pow(1.0 - part, 1.5));
}
float warmth(vec2 p) {
  float sum = 0.0;
  for (int k = 0; k < count; k++) sum += from[k].z * fan(p, from[k].xy);
  return sum;
}
// dB in two of a picture's numbers, from -90 to 38: what is in between two points of it is in between their dB.
vec2 pack_(float level) { float v = clamp((level + 90.0) * 2.0, 0.0, 255.0); return vec2(floor(v), fract(v) * 255.0) / 255.0; }
float unpack_(vec2 v) { return (v.x * 255.0 + v.y) / 2.0 - 90.0; }

//== maps
// Whole pictures, one after the other. Of the fog: 1: how much louder each place's has to be, for a sound to be seen as loud as
// it is wherever it is; 2: how thick it is all over the room; 3: what is seen of that, on a small picture; 4: that, as large as
// it is shown. Of the floor: 5: how warm it is; 6: that, as it is shown.
uniform int part;
uniform vec4 homes[147]; // where each of the fog's places is (fog.PLACES), and how loud it is there, in power
uniform vec3 grid, ear;  // into how many cells the room is parted; the point the fog of each sound goes toward
uniform vec2 small, size; // the small picture's size, in points; that of the one shown
uniform float cross_, when; // the fog across a sound's way (heat.js crossing); the film's time
uniform int side;        // 0: all the fog, 1: that beyond the head, 2: that before it
uniform vec4 sides[8];   // the sides of what is drawn in the picture: a * x + b * y + c is how far inside a point is
uniform int edges;       // how many of them there are
uniform float ground;    // the height the floor's map lies at
uniform highp sampler2D under; // the picture made before
uniform highp sampler2D gains; // the first of them
out vec4 told;

vec3 rayAt(vec2 here) { vec2 at = (here - lens.xy) / lens.z; return fore + right * at.x - up * at.y; }
vec2 page() { return vec2(gl_FragCoord.x, tall > 0.0 ? tall - gl_FragCoord.y : gl_FragCoord.y); }
vec3 lowest() { return vec3(-box.xy, 0.0); }
// Where a ray from the eye comes in, and where it goes out.
vec2 crossed(vec3 way) {
  vec2 ends;
  if (domed) {
    float a = dot(way, way), b = dot(eye, way), q = b * b - a * (dot(eye, eye) - 1.0);
    if (q <= 0.0) return vec2(0.0);
    ends = (vec2(-1.0, 1.0) * sqrt(q) - b) / a;
    float low = -eye.z / (abs(way.z) < 1.0e-6 ? 1.0e-6 : way.z);
    if (way.z < 0.0) ends.y = min(ends.y, low); else ends.x = max(ends.x, low);
  } else {
    vec3 d = vec3(abs(way.x) < 1.0e-6 ? 1.0e-6 : way.x, abs(way.y) < 1.0e-6 ? 1.0e-6 : way.y, abs(way.z) < 1.0e-6 ? 1.0e-6 : way.z);
    vec3 one = (lowest() - eye) / d, other = (box - eye) / d, near = min(one, other), far = max(one, other);
    ends = vec2(max(near.x, max(near.y, near.z)), min(far.x, min(far.y, far.z)));
  }
  return vec2(max(ends.x, 0.0), ends.y);
}
// How thick the fog of a sound there is at a point: lost to the sides, and less on its way to the listener (make_fog.kernel).
float thick(vec3 p, vec3 home) {
  vec3 way = ear - home, off = p - home;
  float far = dot(way, way), part_ = clamp(dot(off, way) / max(far, 1.0e-6), 0.0, 1.0);
  off -= part_ * way;
  return exp2(-0.33219281 * (24.0 * (sqrt(dot(off, off) + 0.0144) - 0.12) + 7.0 * part_ * sqrt(far)));
}
vec4 gain() {
  vec3 home = homes[int(gl_FragCoord.x)].xyz;
  float most = 0.0;
  for (int k = 0; k < 6; k++) { // the thickest is near where it is
    float along = k == 0 ? 0.0 : k == 1 ? 0.06 : k == 2 ? 0.14 : k == 3 ? 0.25 : k == 4 ? 0.4 : 0.7;
    vec3 ray = normalize(home + along * (ear - home) - eye);
    vec2 ends = crossed(ray);
    float step_ = (ends.y - ends.x) / 24.0, sum = 0.0;
    if (step_ <= 0.0) continue;
    for (int j = 0; j < 24; j++) sum += thick(eye + ray * (ends.x + (float(j) + 0.5) * step_), home);
    most = max(most, sum * step_);
  }
  return vec4(pack_(most > 0.0 ? decibels(cross_ / most) : 0.0), 0.0, 1.0);
}
vec4 cell() {
  ivec2 at = ivec2(gl_FragCoord.xy);
  int wide = int(grid.x);
  vec3 p = lowest() + (vec3(float(at.x % wide), float(at.y), float(at.x / wide)) + 0.5) / grid * (box - lowest());
  float sum = 0.0;
  for (int k = 0; k < 147; k++) if (homes[k].w > 0.0) sum += homes[k].w * exp2(0.33219281 * unpack_(texelFetch(gains, ivec2(k, 0), 0).rg)) * thick(p, homes[k].xyz);
  return vec4(pack_(decibels(sum)), 0.0, 1.0);
}
float power(vec3 p) {
  vec3 g = clamp((p - lowest()) / (box - lowest()) * grid - 0.5, vec3(0.0), grid - 1.0);
  float k0 = floor(g.z), k1 = min(k0 + 1.0, grid.z - 1.0), v = (g.y + 0.5) / grid.y, wide = grid.x * grid.z;
  float level = mix(unpack_(texture(under, vec2((k0 * grid.x + g.x + 0.5) / wide, v)).rg), unpack_(texture(under, vec2((k1 * grid.x + g.x + 0.5) / wide, v)).rg), g.z - k0);
  return exp2(level * 0.33219281);
}
float hash(vec3 p) {
  p = fract(p * vec3(0.1031, 0.1030, 0.0973));
  p += dot(p, p.yxz + 33.33);
  return fract((p.x + p.y) * p.z) * 2.0 - 1.0;
}
float noise(vec3 x) {
  vec3 i = floor(x), f = fract(x);
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(mix(hash(i), hash(i + vec3(1.0, 0.0, 0.0)), f.x), mix(hash(i + vec3(0.0, 1.0, 0.0)), hash(i + vec3(1.0, 1.0, 0.0)), f.x), f.y),
             mix(mix(hash(i + vec3(0.0, 0.0, 1.0)), hash(i + vec3(1.0, 0.0, 1.0)), f.x), mix(hash(i + vec3(0.0, 1.0, 1.0)), hash(i + vec3(1.0, 1.0, 1.0)), f.x), f.y), f.z);
}
float smoke(vec3 p) { return noise(p) + 0.7 * noise(p * 2.03 + 11.0) + 0.45 * noise(p * 4.01 + 23.0); }
// How opaque the fog is, by how loud it is there (fog.SEEN).
float opaque(float level) {
  const vec2 stops[8] = vec2[8](vec2(-70.0, 0.0), vec2(-60.0, 0.03), vec2(-50.0, 0.11), vec2(-40.0, 0.32), vec2(-30.0, 0.52), vec2(-20.0, 0.68), vec2(-10.0, 0.80), vec2(-5.0, 0.86));
  for (int k = 0; k < 7; k++) if (level <= stops[k + 1].x) return mix(stops[k].y, stops[k + 1].y, clamp((level - stops[k].x) / (stops[k + 1].x - stops[k].x), 0.0, 1.0));
  return 0.86;
}
vec4 fog() {
  vec3 ray = rayAt(page());
  vec2 ends = crossed(ray);
  if (side > 0) { float head = -dot(eye, fore) / dot(ray, fore); if (side == 1) ends.x = max(ends.x, head); else ends.y = min(ends.y, head); }
  float step_ = (ends.y - ends.x) / 28.0, sum = 0.0;
  if (step_ <= 0.0) return vec4(0.0);
  for (int k = 0; k < 28; k++) sum += power(eye + ray * (ends.x + (float(k) + 0.5) * step_));
  vec3 middle = eye - ray * dot(eye, fore) / dot(ray, fore); // the smoke is where the listener is, whatever is behind or before
  // How loud it is there, under a soft smoke that drifts and some tints: the louder, the thicker and the hotter, up the palette.
  float level = min(decibels(sum * step_ * length(ray) / cross_), -2.0);
  if (level < -76.0) return vec4(0.0);
  vec3 drift = right / length(right) * when;
  level += clamp(1.6 * smoke(middle * 2.3 - 0.19 * drift) + 3.0, 0.0, 6.0) + clamp(1.6 * smoke(middle * 3.1 + 0.17 * drift + 31.0) + 3.0, 0.0, 6.0)
    + clamp(1.8 * noise(middle * 6.0 + 47.0) + 2.0, 0.0, 4.9) - 8.0;
  level = -4.5 - 1.5 * log(1.0 + exp((-4.5 - level) / 1.5)); // the hottest colour is reached softly (fog.CAP)
  float a = min(opaque(level), 0.88);
  a *= smoothstep(0.004, 0.026, a);
  // Seen almost as low as the ears, what is beyond the head would begin at once above the disc's middle: a line across it.
  if (domed && side == 1 && fore.z > -0.4) a *= mix(1.0, smoothstep(0.0, 1.0, step_ * 28.0 * length(ray)), smoothstep(-0.4, -0.3, fore.z));
  return vec4(inked(level).rgb * a, a);
}
// What is between the points of a small picture, as soft as it is: with no corners from one to the next (cubic, of four looks).
vec4 soft(vec2 at, vec2 size) {
  at = at * size - 0.5;
  vec2 f = fract(at), i = at - f + 0.5, g = 1.0 - f;
  vec2 w0 = g * g * g / 6.0, w3 = f * f * f / 6.0, w1 = (4.0 - 6.0 * f * f + 3.0 * f * f * f) / 6.0, w2 = 1.0 - w0 - w1 - w3;
  vec2 s0 = w0 + w1, s1 = w2 + w3, a = (i - 1.0 + w1 / s0) / size, b = (i + 1.0 + w3 / s1) / size;
  return (texture(under, a) * s0.x + texture(under, vec2(b.x, a.y)) * s1.x) * s0.y + (texture(under, vec2(a.x, b.y)) * s0.x + texture(under, b) * s1.x) * s1.y;
}
float inside(vec2 here) {
  float all = 1.0;
  for (int k = 0; k < edges; k++) all *= clamp(dot(sides[k].xyz, vec3(here, 1.0)) + 0.5, 0.0, 1.0);
  return all;
}
vec4 warm() { vec2 p = (gl_FragCoord.xy / small * 2.0 - 1.0) * box.xy; return vec4(pack_(decibels(warmth(p))), 0.0, 1.0); }
vec4 floor_(vec2 here) {
  vec3 ray = rayAt(here);
  if (ray.z > -1.0e-4) return vec4(0.0);
  vec2 p = eye.xy + ray.xy * (ground - eye.z) / ray.z;
  if (abs(p.x) > box.x * 1.1 || abs(p.y) > box.y * 1.1) return vec4(0.0);
  float a = 1.0;
  if (domed) { // it ends at the disc's circle: how much farther out the next point is, by the ray alone
    float r = length(p);
    vec3 across = right / lens.z, down = up / lens.z;
    vec2 px = (across.xy * ray.z - ray.xy * across.z) * -eye.z / (ray.z * ray.z), py = (down.xy * ray.z - ray.xy * down.z) * -eye.z / (ray.z * ray.z);
    a = clamp((1.0 - r) / max(length(vec2(dot(p, px), dot(p, py))) / max(r, 1.0e-3), 1.0e-6) + 0.5, 0.0, 1.0);
  }
  float level = unpack_(soft((p / box.xy + 1.0) / 2.0, small).rg);
  vec4 found = inked(level);
  a *= found.a * clamp((level + 73.0) / 3.0, 0.0, 1.0);
  return vec4(found.rgb * a, a);
}
void main() {
  if (part == 1) told = gain();
  else if (part == 2) told = cell();
  else if (part == 3) told = fog();
  else if (part == 5) told = warm();
  else {
    vec2 here = page();
    told = (part == 4 ? soft(here / size, small) : floor_(here)) * inside(here);
  }
}

//== balls: where each is
// Balls all over the floor: small and grey where it is quiet, they grow and get hotter with what is heard there (heat.Balls).
layout(location = 0) in vec4 cell; // where on the floor
uniform mat3 seeing; uniform vec3 shift; // how far to the right, up and ahead of the eye each point of the room is
uniform vec2 size;   // the picture's, in points
uniform float square, ground; // how large a square of the floor is, a ball of its own on each; the height they lie at
out vec2 at; flat out vec4 colour; flat out vec2 more;
void main() {
  float level = clamp(decibels(warmth(cell.xy)), -70.0, -7.0), lit = min(1.0, (level + 70.0) / 8.0);
  const vec2 sizes[7] = vec2[7](vec2(-70.0, 0.17), vec2(-52.0, 0.24), vec2(-38.0, 0.34), vec2(-30.0, 0.48), vec2(-24.0, 0.68), vec2(-15.0, 0.90), vec2(-7.0, 1.0));
  float wide = 0.17;
  for (int k = 0; k < 6; k++) if (level >= sizes[k].x) wide = mix(sizes[k].y, sizes[k + 1].y, clamp((level - sizes[k].x) / (sizes[k + 1].x - sizes[k].x), 0.0, 1.0));
  wide *= square / 2.0;
  vec3 there = seeing * vec3(cell.xy, ground + wide) + shift;
  float radius = lens.z * wide / there.z;
  vec2 corner = vec2(gl_VertexID & 1, gl_VertexID >> 1) * 2.0 - 1.0, middle = lens.xy + lens.z * vec2(there.x, -there.y) / there.z;
  at = corner * (radius + 1.0) / radius;
  colour = vec4(mix(vec3(96.0, 108.0, 122.0) / 255.0, inked(level).rgb, lit), 0.6 + 0.35 * lit);
  more = vec2(radius, lit);
  vec2 here = (middle + corner * (radius + 1.0)) / size * 2.0 - 1.0;
  gl_Position = vec4(here.x, tall > 0.0 ? -here.y : here.y, 0.0, 1.0);
}

//== balls: what is seen of each
in vec2 at; flat in vec4 colour; flat in vec2 more; out vec4 told;
void main() {
  float r = length(at), covered = clamp((1.0 - r) * more.x + 0.5, 0.0, 1.0);
  if (covered <= 0.0) discard;
  // Lit from the upper left, as make_heat.ball has it.
  float lean = clamp(-0.42 * at.x - 0.62 * at.y + 0.66 * sqrt(max(0.0, 1.0 - r * r)), 0.0, 1.0);
  float shine = exp(-(pow(at.x + 0.36, 2.0) + pow(at.y + 0.44, 2.0)) / 0.10);
  vec3 full = colour.rgb * (0.42 + 0.58 * pow(lean, 0.8));
  full = mix(full, vec3(1.0), 0.46 * shine * shine * more.y);
  float a = colour.a * covered;
  told = vec4(full * a, a);
}

//== comets: where each piece is
// The ways of the objects: from one look at each to the next (heat.chains), and its head. Where two meet the brighter one shows.
layout(location = 0) in vec4 ends;  // in the picture: from (x, y), to (x, y)
layout(location = 1) in vec4 looks; // how far it reaches at each end, and how bright it is there, 0 to 1
layout(location = 2) in vec4 kind;  // how loud at each end, dB; whether it is a head
uniform vec2 size; uniform float unit; // the picture's size, and how many of its points are one of the panel's
out vec2 here; flat out vec4 line, look; flat out vec3 which;
void main() {
  vec2 a = ends.xy, b = ends.zw, corner = vec2(gl_VertexID & 1, gl_VertexID >> 1) * 2.0 - 1.0;
  float reach = max(looks.x, looks.y) * (kind.z > 0.5 ? 1.0 : 2.6) + 2.0 * unit, far = distance(a, b);
  vec2 way = far > 1.0e-3 ? (b - a) / far : vec2(1.0, 0.0);
  here = (a + b) / 2.0 + way * corner.x * (far / 2.0 + reach) + vec2(-way.y, way.x) * corner.y * reach;
  line = ends; look = looks; which = kind.xyz;
  vec2 there = here / size * 2.0 - 1.0;
  gl_Position = vec4(there.x, tall > 0.0 ? -there.y : there.y, 0.0, 1.0);
}

//== comets: what is seen of each piece
uniform float unit;
in vec2 here; flat in vec4 line, look; flat in vec3 which; out vec4 told;
void main() {
  vec2 way = line.zw - line.xy, off = here - line.xy;
  float along = dot(off, way) / max(dot(way, way), 1.0e-6), part = clamp(along, 0.0, 1.0), d = length(off - part * way);
  // The farther beyond its ends, the less there is of it: enough where the way turns, and no round of its own over the next one.
  float radius = mix(look.x, look.y, part), past = min(abs(along - part) * length(way) / max(radius, unit), 1.0);
  past *= past;
  float bright = mix(look.z, look.w, part) * (1.0 - past), shown;
  if (which.z > 0.5) { // the head: a bright round in a soft glow
    float x = clamp(1.0 - d * d / (radius * radius), 0.0, 1.0), core = max(0.75 * unit, 0.3 * radius);
    shown = max(0.45 * x * x, smoothstep(core + 1.1 * unit, core - 0.9 * unit, d));
  } else { // the tail, and the wider glow of its young part
    radius = max(0.75 * unit, radius);
    float x = clamp(1.0 - d * d / (6.25 * radius * radius), 0.0, 1.0);
    shown = bright * max(smoothstep(radius + 0.9 * unit, radius - 0.7 * unit, d), 0.42 * x * x * smoothstep(0.40, 0.60, bright));
  }
  float level = clamp(mix(which.x, which.y, part) - 10.0 * past, -70.0, -7.0);
  float a = (0.35 + 0.65 * min(1.0, (level + 70.0) / 30.0)) * min(1.0, 1.15 * shown);
  if (a <= 0.001) discard;
  told = vec4(mix(inked(level).rgb, vec3(1.0), 0.55 * pow(max(0.0, (shown - 0.6) / 0.4), 1.5)) * a, a);
}
