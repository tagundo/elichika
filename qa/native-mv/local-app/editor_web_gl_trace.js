(() => {
  const send = window.__elichikaWebOnlyQaRecord;
  const draws = window.__elichikaWebOnlyQaDraws = { webgl1: 0, webgl2: 0 };
  const contexts = new WeakMap();
  const contextOptions = new WeakMap();
  const shaders = new WeakMap();
  const programs = new WeakMap();
  let nextContext = 0;
  let nextProgram = 0;

  function report(event, details) {
    send(JSON.stringify({ event, milliseconds: Math.round(performance.now()), ...details }));
  }

  function inPreview(gl) {
    return gl.canvas instanceof HTMLCanvasElement && gl.canvas.closest('#mv-scene') !== null;
  }

  function summarizeShader(source) {
    let hash = 2166136261;
    for (let index = 0; index < source.length; index++) {
      hash = Math.imul(hash ^ source.charCodeAt(index), 16777619);
    }
    const version = source.match(/^\s*#version\s+(\d+)/)?.[1] ?? '100';
    const name = source.match(/^\s*#define SHADER_NAME\s+([A-Za-z0-9_.-]{1,80})[ \t]*$/m)?.[1] ?? null;
    const definitions = Array.from(source.matchAll(/^\s*#define ((?:USE|NUM|HAS)_[A-Z0-9_]{1,60})\b(?:[ \t]+(\d{1,4})\b)?/gm),
      ([, flag, value]) => value === undefined ? flag : `${flag}=${value}`);
    return {
      hash: (hash >>> 0).toString(16).padStart(8, '0'),
      length: source.length,
      version,
      name,
      defines: definitions.slice(0, 44),
      fragmentDepth: /\bgl_FragDepth(?:EXT)?\s*=/.test(source),
      centroid: /\bcentroid\s+(?:in|out|varying)\b/.test(source),
    };
  }

  function context(gl, kind) {
    let state = contexts.get(gl);
    if (!state) {
      const attributes = contextOptions.get(gl);
      state = { id: ++nextContext, program: null };
      contexts.set(gl, state);
      report('context', { context: state.id, kind, antialias: attributes?.antialias,
        depth: attributes?.depth, stencil: attributes?.stencil });
    }
    return state;
  }

  function wrap(prototype, name, hook) {
    // WebGL1 and WebGL2 can share methods through their prototype chain.
    if (!Object.hasOwn(prototype, name) || typeof prototype[name] !== 'function') return;
    const actual = prototype[name];
    prototype[name] = function(...args) {
      if (!inPreview(this)) return Reflect.apply(actual, this, args);
      return hook(this, args, () => Reflect.apply(actual, this, args));
    };
  }

  const getContext = HTMLCanvasElement.prototype.getContext;
  HTMLCanvasElement.prototype.getContext = function(kind, ...options) {
    const gl = Reflect.apply(getContext, this, [kind, ...options]);
    if (gl && /^(?:experimental-)?webgl2?$/.test(kind) && !contextOptions.has(gl)) {
      const optionsRequested = options[0];
      contextOptions.set(gl, { antialias: optionsRequested?.antialias,
        depth: optionsRequested?.depth, stencil: optionsRequested?.stencil });
    }
    return gl;
  };

  for (const [type, kind] of [[window.WebGLRenderingContext, 'webgl1'], [window.WebGL2RenderingContext, 'webgl2']]) {
    if (!type) continue;
    const prototype = type.prototype;
    wrap(prototype, 'createShader', (gl, [stage], actual) => {
      const shader = actual();
      if (shader) shaders.set(shader, { stage: stage === gl.VERTEX_SHADER ? 'vertex' : 'fragment' });
      return shader;
    });
    wrap(prototype, 'shaderSource', (gl, [shader, source], actual) => {
      const state = shaders.get(shader);
      if (state && typeof source === 'string') Object.assign(state, summarizeShader(source));
      return actual();
    });
    wrap(prototype, 'compileShader', (gl, [shader], actual) => {
      const source = shaders.get(shader);
      if (source?.hash) report('compile', { context: context(gl, kind).id, shader: source });
      return actual();
    });
    wrap(prototype, 'createProgram', (gl, _args, actual) => {
      const program = actual();
      if (program) programs.set(program, { id: ++nextProgram, shaders: new Set(), drawn: false });
      return program;
    });
    wrap(prototype, 'attachShader', (gl, [program, shader], actual) => {
      programs.get(program)?.shaders.add(shader);
      return actual();
    });
    wrap(prototype, 'detachShader', (gl, [program, shader], actual) => {
      programs.get(program)?.shaders.delete(shader);
      return actual();
    });
    wrap(prototype, 'linkProgram', (gl, [program], actual) => {
      const state = programs.get(program);
      if (state) {
        state.drawn = false;
        const pairs = Array.from(state.shaders, shader => {
          const summary = shaders.get(shader);
          return summary ? { stage: summary.stage, hash: summary.hash } : null;
        });
        report('link', { context: context(gl, kind).id, program: state.id, shaders: pairs });
      }
      return actual();
    });
    wrap(prototype, 'useProgram', (gl, [program], actual) => {
      context(gl, kind).program = programs.get(program);
      return actual();
    });
    for (const name of ['drawElements', 'drawArrays', 'drawElementsInstanced', 'drawArraysInstanced']) {
      wrap(prototype, name, (gl, _args, actual) => {
        const state = context(gl, kind);
        if (state.program && !state.program.drawn) {
          state.program.drawn = true;
          report('firstDraw', { context: state.id, program: state.program.id, operation: name });
        }
        const result = actual();
        draws[kind]++;
        return result;
      });
    }
  }
})()
