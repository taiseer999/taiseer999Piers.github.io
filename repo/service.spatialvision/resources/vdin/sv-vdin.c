/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * sv-vdin: the video's own picture on CoreELEC 22, for the HDR tools of Spatial Vision (livecapture.py).
 *
 * CoreELEC 22 has no /dev/amvideocap0, and what Kodi 22 gives add-ons (xbmc.RenderCapture) is tone-mapped to SDR. Here the
 * chip's own loopback (vdin) is read: the video layer alone, 10 bits a colour. How it is opened and what its numbers are is as in
 * CoreELEC's Kodi (xbmc/utils/AMLCapture.cpp, AMLCaptureConvert.cpp, GPL-2.0-or-later, Team CoreELEC).
 *
 *   sv-vdin <folder> <pq|hlg|sdr> <wide>x<high> [<wide>x<high>]
 *
 * leaves the newest picture as <folder>/frame-<wide>x<high>: capture.Camera's header, then blue, green and red of each point, as
 * the film's own curve has them. It ends when its input is closed. What it has to say goes to its output, a line each.
 *
 *   aarch64-linux-gnu-gcc -O3 -fopenmp -static -s -o sv-vdin sv-vdin.c -lm
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <drm/drm.h>
#include <drm/drm_mode.h>
#include <linux/videodev2.h>
#ifdef FAKE
#include "fake.h"
#endif

#define TEN v4l2_fourcc('A', 'Y', '2', 'P') /* V4L2_PIX_FMT_AML_YUV422_10P: Cb, Y, Cr, Y of two points in 40 bits */
#define KIND V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE
#define BUFFERS 4
#define MOST_WIDE 1920
#define MOST_HIGH 1440
#ifndef AXIS
#define AXIS "/sys/class/video/axis"
#define SCREEN "/sys/class/video/device_resolution"
#define NODES "/sys/class/video4linux"
#endif

enum curve { PQ, HLG, SDR };
enum signal_ { S_SDR, S_PQ, S_HLG, S_DOLBY };
static const char *SIGNALS[] = {"SDR", "PQ", "HLG", "Dolby Vision"};

static volatile sig_atomic_t halt;
static void stop(int number) { (void)number; halt = 1; }

static void say(const char *text, ...)
{
  va_list more;
  va_start(more, text);
  vprintf(text, more);
  va_end(more);
  putchar('\n');
  fflush(stdout);
}

static double now(void)
{
  struct timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  return t.tv_sec + t.tv_nsec / 1e9;
}

/* ---- light: 1.0 is 10000 nits */

static double from_pq(double v)
{
  double p = pow(fmin(fmax(v, 0), 1), 1 / 78.84375);
  return pow(fmax(p - 0.8359375, 0) / (18.8515625 - 18.6875 * p), 1 / 0.1593017578125);
}
static double to_pq(double l)
{
  double y = pow(fmax(l, 0), 0.1593017578125);
  return pow((0.8359375 + 18.8515625 * y) / (1 + 18.6875 * y), 78.84375);
}
static double from_hlg(double v) /* the scene's light, 0 to 1 */
{
  return v <= 0.5 ? v * v / 3 : (exp((v - 0.55991073) / 0.17883277) + 0.28466892) / 12;
}
static double to_hlg(double l)
{
  l *= 12;
  return l < 1 ? 0.5 * sqrt(l) : 0.17883277 * log(l - 0.28466892) + 0.55991073;
}
static double to_sdr(double l) { return pow(fmin(l * 100, 1), 1 / 2.4); } /* white at 100 nits */

#define STEPS 4096
static float pq_light[STEPS + 2];
/* by the number's own bits: as fine at each brightness, and no root to take */
#define OCTAVES 32
#define FINE 7
#define ENTRIES ((OCTAVES << FINE) + 2)
static float light_pq[ENTRIES], light_hlg[ENTRIES], light_sdr[ENTRIES];

static void tables(void)
{
  for (int k = 0; k <= STEPS + 1; k++)
    pq_light[k] = from_pq((double)(k > STEPS ? STEPS : k) / STEPS);
  for (int k = 0; k < ENTRIES; k++)
  {
    int in = k >= ENTRIES - 1 ? k - 1 : k;
    double l = ldexp(1 + (double)(in & ((1 << FINE) - 1)) / (1 << FINE), (in >> FINE) - OCTAVES);
    light_pq[k] = to_pq(l);
    light_hlg[k] = to_hlg(fmin(l, 1));
    light_sdr[k] = to_sdr(l);
  }
}

static inline float light_of(float v)
{
  v = v < 0 ? 0 : v > 1 ? 1 : v;
  float at = v * STEPS;
  int k = (int)at;
  return pq_light[k] + (pq_light[k + 1] - pq_light[k]) * (at - k);
}

static inline float coded(const float *table, float l)
{
  const float least = 1.0f / (1ull << OCTAVES);
  union { float f; uint32_t u; } v = {l < least ? least : l > 1 ? 1 : l}, zero = {least};
  uint32_t far = v.u - zero.u, k = far >> (23 - FINE);
  return table[k] + (table[k + 1] - table[k]) * ((far & ((1u << (23 - FINE)) - 1)) * (1.0f / (1u << (23 - FINE))));
}

static inline uint8_t byte(float v)
{
  v = v * 255 + 0.5f;
  return v <= 0 ? 0 : v >= 255 ? 255 : (uint8_t)v;
}

/* BT.2020's red, green and blue light (1.0: 10000 nits) as the film's own curve has it: blue, green, red */
static inline void put(uint8_t *out, float r, float g, float b, enum curve curve)
{
  if (curve == PQ)
  {
    out[0] = byte(coded(light_pq, b));
    out[1] = byte(coded(light_pq, g));
    out[2] = byte(coded(light_pq, r));
  }
  else if (curve == HLG)
  { /* back from a display of 1000 nits to the scene */
    r = fmaxf(r * 10, 0), g = fmaxf(g * 10, 0), b = fmaxf(b * 10, 0);
    float y = 0.2627f * r + 0.6780f * g + 0.0593f * b, gain = y > 1e-6f ? powf(y, (1 - 1.2f) / 1.2f) : 0;
    out[0] = byte(b * gain > 0 ? coded(light_hlg, b * gain) : 0);
    out[1] = byte(g * gain > 0 ? coded(light_hlg, g * gain) : 0);
    out[2] = byte(r * gain > 0 ? coded(light_hlg, r * gain) : 0);
  }
  else
  {
    float r7 = 1.6604910f * r - 0.5876411f * g - 0.0728499f * b, g7 = -0.1245505f * r + 1.1328999f * g - 0.0083494f * b,
          b7 = -0.0181508f * r - 0.1005789f * g + 1.1187297f * b;
    out[0] = byte(b7 > 0 ? coded(light_sdr, b7) : 0);
    out[1] = byte(g7 > 0 ? coded(light_sdr, g7) : 0);
    out[2] = byte(r7 > 0 ? coded(light_sdr, r7) : 0);
  }
}

/* One line of `wide` points (even) */
static void line(const uint8_t *in, int wide, enum signal_ is, enum curve curve, uint8_t *out)
{
  const int own = (is == S_PQ && curve == PQ) || (is == S_HLG && curve == HLG) || (is == S_SDR && curve == SDR);
  const float kr = is == S_SDR ? 0.2126f : 0.2627f, kb = is == S_SDR ? 0.0722f : 0.0593f, kg = 1 - kr - kb;
  for (int x = 0; x + 1 < wide; x += 2, in += 5, out += 6)
  {
    uint64_t both = in[0] | (uint64_t)in[1] << 8 | (uint64_t)in[2] << 16 | (uint64_t)in[3] << 24 | (uint64_t)in[4] << 32;
    float cb = both & 1023, cr = both >> 20 & 1023;
    int y[2] = {both >> 10 & 1023, both >> 30 & 1023};
    if (is == S_DOLBY)
    { /* ICtCp, full range, Ct at a quarter and Cp at half of I's scale */
      float ct = (cb - 512) / 256, cp = (cr - 512) / 512, a = 0.008609038f * ct + 0.111029625f * cp, s = 0.560031336f * ct - 0.320627175f * cp;
      for (int k = 0; k < 2; k++)
      {
        float i = y[k] / 1024.0f, l = light_of(i + a), m = light_of(i - a), n = light_of(i + s);
        put(out + 3 * k, 3.436606694f * l - 2.506452118f * m + 0.069845424f * n, -0.791329556f * l + 1.983600452f * m - 0.192270896f * n,
            -0.025949900f * l - 0.098913715f * m + 1.124863614f * n, curve);
      }
      continue;
    }
    cb = (cb - 512) / 896, cr = (cr - 512) / 896;
    float to_r = 2 * (1 - kr) * cr, to_b = 2 * (1 - kb) * cb, to_g = -(kr * to_r + kb * to_b) / kg;
    for (int k = 0; k < 2; k++)
    {
      float v = (y[k] - 64) / 876.0f, r = v + to_r, g = v + to_g, b = v + to_b;
      if (own)
      {
        out[3 * k] = byte(b), out[3 * k + 1] = byte(g), out[3 * k + 2] = byte(r);
        continue;
      }
      if (is == S_PQ)
        r = light_of(r), g = light_of(g), b = light_of(b);
      else if (is == S_HLG)
      {
        r = from_hlg(fmaxf(r, 0)), g = from_hlg(fmaxf(g, 0)), b = from_hlg(fmaxf(b, 0));
        float lit = 0.2627f * r + 0.6780f * g + 0.0593f * b, gain = lit > 0 ? powf(lit, 0.2f) / 10 : 0;
        r *= gain, g *= gain, b *= gain;
      }
      else
      {
        float r7 = powf(fmaxf(r, 0), 2.4f) / 100, g7 = powf(fmaxf(g, 0), 2.4f) / 100, b7 = powf(fmaxf(b, 0), 2.4f) / 100;
        r = 0.6274039f * r7 + 0.3292830f * g7 + 0.0433131f * b7;
        g = 0.0690973f * r7 + 0.9195404f * g7 + 0.0113623f * b7;
        b = 0.0163914f * r7 + 0.0880133f * g7 + 0.8955953f * b7;
      }
      put(out + 3 * k, r, g, b, curve);
    }
  }
}

/* ---- what the numbers are: the display's properties, as Kodi goes by them (CAMLCapture::GetSignal) */

static int card = -1;
static uint32_t crtc;
static struct { const char *name; uint32_t id; int64_t value; } props[] = {
  {"dv_enable", 0, 0}, {"dv_video_on", 0, 0}, {"dv_mode", 0, 0}, {"dv_ll_policy", 0, 0}, {"hdr_conversion_ctrl", 0, 0}};
#define PROPS (int)(sizeof props / sizeof *props)

static int properties(int first)
{
  uint32_t ids[128];
  uint64_t values[128];
  struct drm_mode_obj_get_properties ask = {.props_ptr = (uintptr_t)ids, .prop_values_ptr = (uintptr_t)values, .count_props = 128, .obj_id = crtc, .obj_type = DRM_MODE_OBJECT_CRTC};
  if (ioctl(card, DRM_IOCTL_MODE_OBJ_GETPROPERTIES, &ask) < 0)
    return -1;
  int known = 0;
  for (uint32_t k = 0; k < ask.count_props && k < 128; k++)
  {
    struct drm_mode_get_property one = {.prop_id = ids[k]};
    if (first && ioctl(card, DRM_IOCTL_MODE_GETPROPERTY, &one) < 0)
      continue;
    for (int p = 0; p < PROPS; p++)
      if (first ? !strncmp(one.name, props[p].name, DRM_PROP_NAME_LEN) : props[p].id == ids[k])
        props[p].id = ids[k], props[p].value = values[k], known++;
  }
  return known;
}

static int display(void)
{
  uint32_t crtcs[16];
  struct drm_mode_card_res all = {.crtc_id_ptr = (uintptr_t)crtcs, .count_crtcs = 16};
  struct drm_set_client_cap atomic = {.capability = DRM_CLIENT_CAP_ATOMIC, .value = 1};
  card = open("/dev/dri/card0", O_RDWR | O_CLOEXEC);
  if (card < 0)
    return -1;
  ioctl(card, DRM_IOCTL_DROP_MASTER, 0); /* the display stays Kodi's, whatever happens */
  ioctl(card, DRM_IOCTL_SET_CLIENT_CAP, &atomic);
  if (ioctl(card, DRM_IOCTL_MODE_GETRESOURCES, &all) < 0 || !all.count_crtcs)
    return -1;
  crtc = crtcs[0];
  return properties(1) == PROPS ? 0 : -1;
}

/* `mapped`: whether the box has fitted the light to the display already */
static enum signal_ signal_now(enum curve curve, int *mapped)
{
  properties(0);
  *mapped = 0;
  if (props[0].value == 1 && props[1].value == 1 && props[2].value >= 0 && props[2].value <= 4)
  {
    *mapped = props[2].value >= 2 || props[3].value >= 1;
    return S_DOLBY;
  }
  if (props[0].value == 1 && props[1].value == 1)
    return curve == PQ ? S_PQ : curve == HLG ? S_HLG : S_SDR;
  int64_t way = props[4].value;
  enum signal_ is = way == 1 || way == 3 || way == 4 ? S_PQ : way == 2 || way == 5 ? S_HLG : S_SDR;
  *mapped = (is == S_SDR) != (curve == SDR) || (is == S_HLG) != (curve == HLG);
  return is;
}

/* ---- the chip's copy */

struct stream { int fd, on, count, wide, high, stride; void *map[BUFFERS + 4]; size_t length[BUFFERS + 4]; };

static int nodes(char found[][40], int *input, int most)
{ /* those that copy the video layer with 10 bits; the one Kodi takes first is the last here */
  int count = 0;
  DIR *all = opendir(NODES);
  for (struct dirent *one; all && (one = readdir(all)) && count < most;)
  {
    char path[320], name[32] = "";
    if (strlen(one->d_name) > 30)
      continue;
    snprintf(path, sizeof path, NODES "/%s/name", one->d_name);
    FILE *file = fopen(path, "r");
    if (!file)
      continue;
    if (!fgets(name, sizeof name, file))
      name[0] = 0;
    fclose(file);
    if (strcmp(strtok(name, "\n") ? name : "", "vdin_video"))
      continue;
    snprintf(path, sizeof path, "/dev/%.30s", one->d_name);
    int fd = open(path, O_RDWR | O_NONBLOCK | O_CLOEXEC), video = -1, ten = 0;
    if (fd < 0)
      continue;
    struct v4l2_capability cap = {0};
    ioctl(fd, VIDIOC_QUERYCAP, &cap);
    struct v4l2_input in = {0};
    for (; ioctl(fd, VIDIOC_ENUMINPUT, &in) == 0; in.index++)
    {
      size_t long_ = strnlen((char *)in.name, sizeof in.name);
      if (video < 0 && !strncmp((char *)in.name, "VIU1_", 5) && long_ > 4 && !strncmp((char *)in.name + long_ - 4, "_VD1", 4))
        video = in.index;
    }
    struct v4l2_fmtdesc kind = {.type = KIND};
    for (; ioctl(fd, VIDIOC_ENUM_FMT, &kind) == 0; kind.index++)
      ten |= kind.pixelformat == TEN;
    close(fd);
    if (video < 0 || !ten)
      continue;
    int at = strcmp((char *)cap.bus_info, "vdin1 v4l2") ? 0 : count;
    memmove(found[at + 1], found[at], (count - at) * sizeof *found);
    memmove(input + at + 1, input + at, (count - at) * sizeof *input);
    snprintf(found[at], sizeof *found, "%.39s", path);
    input[at] = video;
    count++;
  }
  if (all)
    closedir(all);
  return count;
}

static void end(struct stream *s)
{
  int kind = KIND;
  if (s->on)
    ioctl(s->fd, VIDIOC_STREAMOFF, &kind);
  for (int k = 0; k < s->count; k++)
    if (s->map[k] && s->map[k] != MAP_FAILED)
      munmap(s->map[k], s->length[k]);
  if (s->fd >= 0)
    close(s->fd);
  memset(s, 0, sizeof *s);
  s->fd = -1;
}

static int queue(struct stream *s, int index, unsigned long what)
{
  struct v4l2_plane plane = {0};
  struct v4l2_buffer buffer = {.index = index, .type = KIND, .memory = V4L2_MEMORY_MMAP, .length = 1, .m.planes = &plane};
  if (ioctl(s->fd, what, &buffer) < 0)
    return -1;
  if (what == VIDIOC_QUERYBUF)
  {
    s->length[index] = plane.length;
    s->map[index] = mmap(NULL, plane.length, PROT_READ, MAP_SHARED, s->fd, plane.m.mem_offset);
    return s->map[index] == MAP_FAILED || plane.length < (size_t)s->stride * s->high ? -1 : 0;
  }
  return buffer.index;
}

static const char *begin(struct stream *s, const char *path, int input, int wide, int high)
{
  int kind = KIND;
  s->fd = open(path, O_RDWR | O_NONBLOCK | O_CLOEXEC);
  if (s->fd < 0)
    return "open";
  if (ioctl(s->fd, VIDIOC_S_INPUT, &input) < 0)
    return "input";
  struct v4l2_format f = {.type = KIND};
  f.fmt.pix_mp.width = wide, f.fmt.pix_mp.height = high, f.fmt.pix_mp.pixelformat = TEN;
  f.fmt.pix_mp.field = V4L2_FIELD_NONE, f.fmt.pix_mp.num_planes = 1;
  if (ioctl(s->fd, VIDIOC_S_FMT, &f) < 0)
    return "format";
  s->wide = f.fmt.pix_mp.width, s->high = f.fmt.pix_mp.height, s->stride = f.fmt.pix_mp.plane_fmt[0].bytesperline;
  errno = EINVAL;
  if (f.fmt.pix_mp.pixelformat != TEN || s->wide < 2 || s->wide > 4096 || s->high < 2 || s->high > 4096 || s->stride < s->wide / 2 * 5)
    return "another format";
  struct v4l2_requestbuffers want = {.count = BUFFERS, .type = KIND, .memory = V4L2_MEMORY_MMAP};
  if (ioctl(s->fd, VIDIOC_REQBUFS, &want) < 0 || !want.count || want.count > BUFFERS + 4)
    return "buffers";
  s->count = want.count;
  for (int k = 0; k < s->count; k++)
    if (queue(s, k, VIDIOC_QUERYBUF) < 0 || queue(s, k, VIDIOC_QBUF) < 0)
      return "a buffer";
  if (ioctl(s->fd, VIDIOC_STREAMON, &kind) < 0)
    return "start";
  s->on = 1;
  return NULL;
}

/* Where the video is on the display, in parts of it. The copy has it at its upper left corner, as large as there. */
static void place(double *wide, double *high)
{
  int l, t, r, b, w, h;
  FILE *axis = fopen(AXIS, "r"), *screen = fopen(SCREEN, "r");
  *wide = *high = 1;
  if (axis && screen && fscanf(axis, "%d %d %d %d", &l, &t, &r, &b) == 4 && fscanf(screen, "%dx%d", &w, &h) == 2 && w > 0 && h > 0)
  {
    l = l < 0 ? 0 : l, t = t < 0 ? 0 : t, r = r >= w ? w - 1 : r, b = b >= h ? h - 1 : b;
    if (r - l >= w / 16 && b - t >= h / 16)
      *wide = (r + 1.0 - l) / w, *high = (b + 1.0 - t) / h;
  }
  if (axis)
    fclose(axis);
  if (screen)
    fclose(screen);
}

/* ---- what is left of it */

struct __attribute__((packed)) head { char mark[8]; uint16_t wide, high; int64_t count; };
struct size { int wide, high, fd; uint8_t *out; };

static int leave(struct size *z, const uint8_t *all, int wide, int high, int across, int64_t count)
{ /* `all`: lines of `across` points, of which the picture is the first `wide` x `high` */
  const uint8_t *from = all;
  if (wide != z->wide || high != z->high || across != wide)
  {
    uint8_t *to = z->out;
    for (int y = 0; y < z->high; y++)
    {
      const uint8_t *row = all + (size_t)((2 * y + 1) * high / (2 * z->high)) * across * 3;
      if (wide == z->wide)
        memcpy(to, row, 3 * wide), to += 3 * wide;
      else
        for (int x = 0; x < z->wide; x++, to += 3)
          memcpy(to, row + (size_t)((2 * x + 1) * wide / (2 * z->wide)) * 3, 3);
    }
    from = z->out;
  }
  struct head h = {"picture1", z->wide, z->high, 0}; /* unreadable while the points are written */
  size_t size = (size_t)z->wide * z->high * 3;
  if (pwrite(z->fd, &h, sizeof h, 0) != sizeof h || pwrite(z->fd, from, size, sizeof h) != (ssize_t)size)
    return -1;
  h.count = count;
  return pwrite(z->fd, &h, sizeof h, 0) == sizeof h ? 0 : -1;
}

int main(int argc, char **argv)
{
  static uint8_t frame[MOST_HIGH * 3 / 1 * 4096 / 2]; /* a copy out of the chip's memory, which is slow to read twice */
  static uint8_t points[MOST_HIGH * 2 * (MOST_WIDE + 64) * 3];
  struct size sizes[2];
  int count = 0;
  tables();
  if (argc == 7 && !strcmp(argv[1], "convert"))
  { /* for the tests: convert <signal> <curve> <wide> <high> <stride>, its points on the input */
    int wide = atoi(argv[4]), high = atoi(argv[5]), stride = atoi(argv[6]);
    double began = now();
    size_t got = fread(frame, 1, sizeof frame, stdin);
    if (wide > MOST_WIDE || high > MOST_HIGH || got < (size_t)stride * high)
      return 2;
    began = now();
#pragma omp parallel for num_threads(3) schedule(static)
    for (int y = 0; y < high; y++)
      line(frame + (size_t)y * stride, wide, atoi(argv[2]), atoi(argv[3]), points + (size_t)y * wide * 3);
    fprintf(stderr, "%.1f ms\n", 1000 * (now() - began));
    fwrite(points, 3, (size_t)wide * high, stdout);
    return 0;
  }
  if (argc < 4)
    return 2;
  enum curve curve = !strcmp(argv[2], "hlg") ? HLG : !strcmp(argv[2], "sdr") ? SDR : PQ;
  for (int k = 3; k < argc && count < 2; k++)
  {
    struct size z = {0};
    char path[512];
    if (sscanf(argv[k], "%dx%d", &z.wide, &z.high) != 2 || z.wide < 32 || z.wide > MOST_WIDE || z.high < 32 || z.high > MOST_HIGH)
      return 2;
    snprintf(path, sizeof path, "%s/frame-%dx%d", argv[1], z.wide, z.high);
    z.fd = open(path, O_WRONLY | O_CREAT | O_CLOEXEC, 0600);
    z.out = malloc((size_t)z.wide * z.high * 3);
    if (z.fd < 0 || !z.out)
      return say("no place for the pictures: %s", strerror(errno)), 1;
    sizes[count++] = z;
  }
  if (count == 2 && sizes[1].wide > sizes[0].wide)
  {
    struct size z = sizes[0];
    sizes[0] = sizes[1], sizes[1] = z;
  }
  struct sigaction quit = {.sa_handler = stop};
  sigaction(SIGTERM, &quit, NULL);
  sigaction(SIGINT, &quit, NULL);
  signal(SIGPIPE, SIG_IGN);
  if (display() < 0)
    return say("the display does not tell what it is sent: %s", strerror(errno)), 1;
  char paths[9][40];
  int inputs[9], many = nodes(paths, inputs, 8);
  if (!many)
    return say("no copy of the video here"), 1;

  struct stream s = {.fd = -1};
  int64_t number = (int64_t)(now() * 1000); /* never one that was there before */
  int failed = 0, told = -1, done = 0, mapped = 0;
  double wide = 0, high = 0, looked = 0, came = 0, took = 0, since = 0;
  enum signal_ is = S_SDR;
  while (!halt)
  {
    double at = now();
    if (at - looked > 0.4)
    {
      double w, h;
      looked = at;
      place(&w, &h);
      is = signal_now(curve, &mapped);
      if (told != (int)(is | mapped << 4))
        told = is | mapped << 4, say("the video is %s%s", SIGNALS[is], mapped ? ", fitted to the display" : "");
      if (s.on && (w != wide || h != high))
        end(&s);
      wide = w, high = h;
    }
    if (!s.on)
    {
      int across = (int)ceil(sizes[0].wide / wide - 0.01), down = (int)ceil(sizes[0].high / high - 0.01);
      across = (across > MOST_WIDE ? MOST_WIDE : across) + 1 & ~1, down = (down > MOST_HIGH ? MOST_HIGH : down) + 1 & ~1;
      const char *wrong = NULL;
      for (int k = 0; k < many && !s.on; k++)
      {
        wrong = begin(&s, paths[k], inputs[k], across, down);
        if (wrong)
        {
          int why = errno;
          end(&s);
          errno = why;
        }
        else
          say("reading %s, %d x %d (%d buffers)", paths[k], s.wide, s.high, s.count);
      }
      if (!s.on || (size_t)s.stride * s.high > sizeof frame || (size_t)s.wide * s.high * 3 > sizeof points)
      {
        if (++failed >= 5)
          return say("the copy cannot be read, at: %s (%s)", s.on ? "size" : wrong, strerror(errno)), end(&s), 1;
        end(&s);
        struct pollfd in = {0, POLLIN, 0};
        if (poll(&in, 1, 400) > 0 && read(0, frame, 64) <= 0)
          break;
        continue;
      }
      came = now();
    }
    struct pollfd both[2] = {{s.fd, POLLIN, 0}, {0, POLLIN, 0}};
    int ready = poll(both, 2, 200);
    if (ready > 0 && both[1].revents && read(0, frame, 64) <= 0)
      break; /* the add-on is gone, or wants no more */
    if (ready > 0 && both[0].revents & POLLIN)
    {
      int last = -1, next;
      for (int k = 0; k < s.count; k++)
      { /* the newest of those that are there */
        struct pollfd one = {s.fd, POLLIN, 0};
        if (k && !(poll(&one, 1, 0) > 0 && one.revents & POLLIN))
          break;
        if ((next = queue(&s, 0, VIDIOC_DQBUF)) < 0 || next >= s.count)
          break;
        if (last >= 0)
          queue(&s, last, VIDIOC_QBUF);
        last = next;
      }
      if (last < 0)
        continue;
      double began = now();
      int seen_w = (int)(s.wide * wide + 0.5), seen_h = (int)(s.high * high + 0.5), line_w = seen_w + 1 & ~1;
      line_w = line_w > s.wide ? s.wide & ~1 : line_w, seen_w = seen_w > line_w ? line_w : seen_w, seen_h = seen_h > s.high ? s.high : seen_h;
      const uint8_t *chip = s.map[last];
      const int stride = s.stride;
#pragma omp parallel for num_threads(3) schedule(static)
      for (int y = 0; y < seen_h; y++)
      {
        memcpy(frame + (size_t)y * stride, chip + (size_t)y * stride, line_w / 2 * 5); /* read once: it is not cached */
        line(frame + (size_t)y * stride, line_w, is, curve, points + (size_t)y * line_w * 3);
      }
      if (queue(&s, last, VIDIOC_QBUF) < 0)
      {
        end(&s);
        continue;
      }
      number++;
      for (int k = 0; k < count; k++)
        if (leave(&sizes[k], points, seen_w, seen_h, line_w, number) < 0)
          return say("a picture cannot be left: %s", strerror(errno)), end(&s), 1;
      failed = 0, came = now(), took += came - began;
      if (!done++)
        since = began;
      if (done == 101)
        say("%.1f pictures a second, %.1f ms each", 100 / (came - since), 1000 * took / done);
    }
    else if (ready > 0 && both[0].revents & (POLLERR | POLLHUP | POLLNVAL) || now() - came > 2)
    { /* the display changes over, or the video stopped */
      if (++failed >= 5)
        return say("no more pictures come"), end(&s), 1;
      end(&s);
      usleep(200000);
    }
  }
  end(&s);
  return 0;
}
