// The part of metal_stdlib that translated shaders use, for clang on a normal
// computer. Types are as strict as in MSL: no conversion between vector types,
// and one type for all arguments of a function. SHIM_HALF selects a real 16-bit
// half; without it half is computed as float so that two routes can be compared.
#pragma once
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <type_traits>

typedef unsigned uint;
typedef unsigned short ushort;
typedef unsigned char uchar;
typedef unsigned atomic_uint;
#ifdef SHIM_HALF
typedef _Float16 half;
#else
typedef float half;
#endif
constexpr half operator""h(long double v) { return half(v); }

#define __HAVE_FMA__ 1
#define constant const
#define device
#define thread
#define vertex
#define fragment

template <class T, int N> using vec = T __attribute__((ext_vector_type(N)));
#define SHIM_VECTORS(T, E) typedef vec<E, 2> T##2; typedef vec<E, 3> T##3; typedef vec<E, 4> T##4;
SHIM_VECTORS(float, float)
#ifdef SHIM_HALF
SHIM_VECTORS(half, half)
#else
typedef float2 half2; typedef float3 half3; typedef float4 half4;
#endif
SHIM_VECTORS(int, int)
SHIM_VECTORS(uint, uint)
SHIM_VECTORS(bool, int)
typedef float2 packed_float2; typedef float3 packed_float3; typedef float4 packed_float4;

template <class T> struct shape { typedef T E; static constexpr int n = 1; static constexpr bool vector = false; };
template <class T, int N> struct shape<T __attribute__((ext_vector_type(N)))> {
    typedef T E; static constexpr int n = N; static constexpr bool vector = true;
};
template <class T> using elem = typename shape<T>::E;
template <class T> constexpr bool real = std::is_same_v<elem<T>, float> || std::is_same_v<elem<T>, half>;

// ------------------------------------------------ constructors, called by name

template <class V, class A> V shim_one(A a) {
    typedef elem<V> E;
    V o;
    if constexpr (!shape<A>::vector) o = V((E)a);
    else {
        static_assert(shape<A>::n == shape<V>::n, "vector conversion between different sizes");
        for (int i = 0; i < shape<V>::n; i++) o[i] = (E)a[i];
    }
    return o;
}
template <class V, class A> void shim_put(V &o, int &at, A a) {
    if constexpr (!shape<A>::vector) o[at++] = (elem<V>)a;
    else {
        static_assert(std::is_same_v<elem<A>, elem<V>>, "vector component of another type");
        for (int i = 0; i < shape<A>::n; i++) o[at++] = a[i];
    }
}
template <class V, class... A> V shim_make(A... a) {
    if constexpr (sizeof...(A) == 1) return shim_one<V>(a...);
    else {
        static_assert((shape<A>::n + ...) == shape<V>::n, "component count");
        V o;
        int at = 0;
        (shim_put(o, at, a), ...);
        return o;
    }
}
template <class V, class A> V shim_bool(A a) {
    V o;
    if constexpr (shape<A>::vector) for (int i = 0; i < shape<V>::n; i++) o[i] = a[i] != 0;
    else o = V((int)(a != 0));
    return o;
}

namespace metal {

template <class T, class F> T each(T a, F f) {
    if constexpr (shape<T>::vector) { T o; for (int i = 0; i < shape<T>::n; i++) o[i] = f(a[i]); return o; }
    else return f(a);
}
template <class T, class F> T each(T a, T b, F f) {
    if constexpr (shape<T>::vector) { T o; for (int i = 0; i < shape<T>::n; i++) o[i] = f(a[i], b[i]); return o; }
    else return f(a, b);
}
template <class T, class F> T each(T a, T b, T c, F f) {
    if constexpr (shape<T>::vector) { T o; for (int i = 0; i < shape<T>::n; i++) o[i] = f(a[i], b[i], c[i]); return o; }
    else return f(a, b, c);
}
#define SHIM_1(name, value) template <class T> std::enable_if_t<real<T>, T> name(T v) \
    { return each(v, [](float x) -> elem<T> { return elem<T>(value); }); }
SHIM_1(sin, sinf(x)) SHIM_1(cos, cosf(x)) SHIM_1(tan, tanf(x)) SHIM_1(asin, asinf(x)) SHIM_1(acos, acosf(x))
SHIM_1(atan, atanf(x)) SHIM_1(exp, expf(x)) SHIM_1(exp2, exp2f(x)) SHIM_1(log, logf(x)) SHIM_1(log2, log2f(x))
SHIM_1(sqrt, sqrtf(x)) SHIM_1(rsqrt, 1.f / sqrtf(x)) SHIM_1(floor, floorf(x)) SHIM_1(ceil, ceilf(x))
SHIM_1(trunc, truncf(x)) SHIM_1(round, roundf(x)) SHIM_1(rint, rintf(x)) SHIM_1(fract, x - floorf(x))
SHIM_1(sign, x > 0.f ? 1.f : x < 0.f ? -1.f : 0.f)
// One invocation has no neighbours: any fixed function shows which value goes in.
SHIM_1(dfdx, x * 0.375f - 0.0625f) SHIM_1(dfdy, x * -0.21875f + 0.03125f) SHIM_1(fwidth, fabsf(x) * 0.59375f)
template <class T> T abs(T v) { return each(v, [](elem<T> x) -> elem<T> { return x < 0 ? -x : x; }); }

template <class T> T min(T a, T b) { return each(a, b, [](elem<T> x, elem<T> y) -> elem<T> { return y < x ? y : x; }); }
template <class T> T max(T a, T b) { return each(a, b, [](elem<T> x, elem<T> y) -> elem<T> { return x < y ? y : x; }); }
template <class T> T clamp(T a, T b, T c) { return min(max(a, b), c); }
template <class T> std::enable_if_t<real<T>, T> pow(T a, T b) { return each(a, b, [](float x, float y) -> elem<T> { return powf(x, y); }); }
template <class T> std::enable_if_t<real<T>, T> powr(T a, T b) { return pow(a, b); }
template <class T> std::enable_if_t<real<T>, T> atan2(T a, T b) { return each(a, b, [](float x, float y) -> elem<T> { return atan2f(x, y); }); }
template <class T> std::enable_if_t<real<T>, T> fmod(T a, T b) { return each(a, b, [](float x, float y) -> elem<T> { return fmodf(x, y); }); }
template <class T> std::enable_if_t<real<T>, T> step(T a, T b) { return each(a, b, [](elem<T> x, elem<T> y) -> elem<T> { return y < x ? 0 : 1; }); }
template <class T> std::enable_if_t<real<T>, T> fma(T a, T b, T c) { return a * b + c; }
template <class T> std::enable_if_t<real<T>, T> mix(T a, T b, T c) { return a + (b - a) * c; }
template <class T> std::enable_if_t<real<T>, T> smoothstep(T a, T b, T x) {
    T t = clamp((x - a) / (b - a), T(elem<T>(0)), T(elem<T>(1)));
    return t * t * (elem<T>(3) - elem<T>(2) * t);
}
template <class T, class B> T select(T a, T b, B c) {
    if constexpr (shape<T>::vector) { T o; for (int i = 0; i < shape<T>::n; i++) o[i] = c[i] ? b[i] : a[i]; return o; }
    else return c ? b : a;
}
template <class T> std::enable_if_t<shape<T>::vector, elem<T>> dot(T a, T b) {
    elem<T> o = a[0] * b[0];
    for (int i = 1; i < shape<T>::n; i++) o = o + a[i] * b[i];
    return o;
}
template <class T> std::enable_if_t<shape<T>::vector, elem<T>> length(T a) { return sqrt(dot(a, a)); }
template <class T> std::enable_if_t<shape<T>::vector, elem<T>> distance(T a, T b) { return length(a - b); }
template <class T> std::enable_if_t<shape<T>::vector, T> normalize(T a) { return a * rsqrt(dot(a, a)); }
template <class T> std::enable_if_t<shape<T>::n == 3, T> cross(T a, T b) { return a.yzx * b.zxy - a.zxy * b.yzx; }
template <class T> std::enable_if_t<shape<T>::vector, T> reflect(T i, T n) { return i - n * (dot(n, i) * elem<T>(2)); }
template <class T> bool any(T a) { bool o = false; if constexpr (shape<T>::vector) { for (int i = 0; i < shape<T>::n; i++) o |= a[i] != 0; } else o = a; return o; }
template <class T> bool all(T a) { bool o = true; if constexpr (shape<T>::vector) { for (int i = 0; i < shape<T>::n; i++) o &= a[i] != 0; } else o = a; return o; }
template <class T> T extract_bits(T v, uint at, uint n) {
    return each(v, [=](elem<T> x) -> elem<T> {
        if (!n) return 0;
        if constexpr (std::is_signed_v<elem<T>>) return x << (32 - n - at) >> (32 - n);
        else return x >> at & (n < 32 ? (1u << n) - 1 : ~0u);
    });
}
template <class To, class From> To as_type(From v) {
#ifndef SHIM_HALF
    // half2 is float2 here, but the word still holds two 16-bit numbers.
    if constexpr (std::is_same_v<To, half2> && std::is_same_v<From, uint>) {
        _Float16 part[2];
        memcpy(part, &v, sizeof(part));
        return half2{(half)part[0], (half)part[1]};
    } else
#endif
    {
    static_assert(sizeof(To) == sizeof(From) || shape<To>::n == 3, "as_type size");
    To o;
    memcpy(&o, &v, sizeof(o));
    return o;
    }
}
namespace fast { using namespace metal; }
namespace precise { using namespace metal; }

// ------------------------------------------------------------------- matrices

template <class T, int C, int R> struct matrix {
    vec<T, R> column[C];
    matrix() {}
    template <class S, class = std::enable_if_t<std::is_arithmetic_v<S>>> explicit matrix(S v) {
        for (int i = 0; i < C; i++) { column[i] = vec<T, R>(T(0)); if (i < R) column[i][i] = v; }
    }
    template <class... A, class = std::enable_if_t<sizeof...(A) == C && (std::is_same_v<A, vec<T, R>> && ...)>>
    matrix(A... a) : column{a...} {}
    vec<T, R> &operator[](int i) { return column[i]; }
    const vec<T, R> &operator[](int i) const { return column[i]; }
};
template <class T, int C, int R> vec<T, R> operator*(const matrix<T, C, R> &m, vec<T, C> v) {
    vec<T, R> o = m[0] * v[0];
    for (int i = 1; i < C; i++) o += m[i] * v[i];
    return o;
}
template <class T, int C, int R> vec<T, C> operator*(vec<T, R> v, const matrix<T, C, R> &m) {
    vec<T, C> o;
    for (int i = 0; i < C; i++) o[i] = dot(v, m[i]);
    return o;
}
template <class T, int C, int R, int K> matrix<T, K, R> operator*(const matrix<T, C, R> &a, const matrix<T, K, C> &b) {
    matrix<T, K, R> o;
    for (int i = 0; i < K; i++) o[i] = a * b[i];
    return o;
}
template <class T, int C, int R> matrix<T, C, R> operator*(const matrix<T, C, R> &a, T b) {
    matrix<T, C, R> o;
    for (int i = 0; i < C; i++) o[i] = a[i] * b;
    return o;
}
template <class T, int C, int R> matrix<T, R, C> transpose(const matrix<T, C, R> &m) {
    matrix<T, R, C> o;
    for (int c = 0; c < C; c++) for (int r = 0; r < R; r++) o[r][c] = m[c][r];
    return o;
}
typedef matrix<float, 2, 2> float2x2;
typedef matrix<float, 3, 3> float3x3;
typedef matrix<float, 4, 4> float4x4;

// ------------------------------------------------------------------- textures

enum class access { sample, read };
struct sampler {};
struct level { float v; explicit level(float a) : v(a) {} };
struct bias { float v; explicit bias(float a) : v(a) {} };
struct gradient2d { float2 x, y; gradient2d(float2 a, float2 b) : x(a), y(b) {} };

} // namespace metal

// What the test sets up. `picture` is a smooth image that differs for every
// texture, `bytes` one with independent 8-bit texels for tables read by address.
struct Shim {
    unsigned trial = 0;
    float gain = 1, offset = 0;
    int width = 1280, height = 720;
    bool discarded = false;
    bool second = false; // the other route is running
    int reads = 0;
    unsigned nudge = 0; // moves every input by the last bit, another way for each number
};
extern Shim shim;
extern bool (*shim_texel)(int texture, float x, float y, float *out);
inline float shim_picture(int id, float u, float v, float w, float lod, int channel) {
    float a = sinf(u * 5.1f + v * 3.7f + w * 2.3f + lod * 0.31f + channel * 1.9f + id * 0.77f + shim.trial * 0.61f);
    float o = shim.offset + shim.gain * (0.5f + 0.5f * a);
    return o < 0 ? 0 : o > 1 ? 1 : o;
}
inline unsigned shim_hash(unsigned a) { a ^= a >> 16; a *= 0x7feb352du; a ^= a >> 15; a *= 0x846ca68bu; return a ^ a >> 16; }
inline float shim_bytes(int id, unsigned x, unsigned y, unsigned z, unsigned lod, int channel) {
    unsigned h = shim_hash(x * 0x9e3779b1u ^ y * 0x85ebca77u ^ z * 0xc2b2ae3du ^ lod * 0x27d4eb2fu ^ (id * 8 + channel + shim.trial * 64) * 0x165667b1u);
    return (h & 255) / 255.f;
}

namespace metal {

template <class T> struct texture_base {
    int id = 0;
    vec<T, 4> look(float u, float v, float w, float lod) const {
        shim.reads++;
        vec<T, 4> o;
        float given[4];
        bool own = shim_texel && shim_texel(id, u, v, given);
        for (int i = 0; i < 4; i++) o[i] = T(own ? given[i] : shim_picture(id, u, v, w, lod, i));
        return o;
    }
    vec<T, 4> cell(unsigned x, unsigned y, unsigned z, unsigned lod) const {
        shim.reads++;
        vec<T, 4> o;
        float given[4];
        bool own = shim_texel && shim_texel(id, x, y, given);
        for (int i = 0; i < 4; i++) o[i] = T(own ? given[i] : shim_bytes(id, x, y, z, lod, i));
        return o;
    }
    uint get_width(uint lod = 0) const { return std::max(shim.width >> lod, 1); }
    uint get_height(uint lod = 0) const { return std::max(shim.height >> lod, 1); }
    static float of(level a) { return a.v; }
    static float of(bias a) { return a.v + 0.125f; }
    static float of(gradient2d a) { return dot(a.x, a.y); }
};
template <class T, access A = access::sample> struct texture2d : texture_base<T> {
    vec<T, 4> sample(sampler, float2 p) const { return this->look(p.x, p.y, 0, 0.125f); }
    template <class O> vec<T, 4> sample(sampler, float2 p, O o) const { return this->look(p.x, p.y, 0, this->of(o)); }
    vec<T, 4> read(uint2 p, uint lod = 0) const { return this->cell(p.x, p.y, 0, lod); }
};
template <class T, access A = access::sample> struct texturecube : texture_base<T> {
    vec<T, 4> sample(sampler, float3 p) const { return this->look(p.x, p.y, p.z, 0.125f); }
    template <class O> vec<T, 4> sample(sampler, float3 p, O o) const { return this->look(p.x, p.y, p.z, this->of(o)); }
};
template <class T, access A = access::sample> struct texture2d_array : texture_base<T> {
    vec<T, 4> sample(sampler, float2 p, uint z) const { return this->look(p.x, p.y, z, 0.125f); }
    template <class O> vec<T, 4> sample(sampler, float2 p, uint z, O o) const { return this->look(p.x, p.y, z, this->of(o)); }
    vec<T, 4> read(uint2 p, uint z, uint lod = 0) const { return this->cell(p.x, p.y, z, lod); }
    uint get_array_size() const { return 16; }
};

inline void discard_fragment() { shim.discarded = true; }

} // namespace metal
