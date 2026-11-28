/**
 * dsh-sdxl-kit — Host 半侧
 * ---------------------------------------------------------------------------
 * 浏览器面板只负责表单与命令拼装；这里提供它拿不到的三类信息：
 *
 *   1. kit 目录到底在哪、5 个脚本在不在
 *   2. 本机 python / torch / CUDA 的真实状态（不在浏览器里猜）
 *   3. 落盘能力：预设、prompts.txt，以及白名单内的脚本执行
 *
 * 路由前缀 /sdxl-kit。Web 只监听 127.0.0.1，不额外加鉴权；
 * /run 只接受 ALLOWED_SCRIPTS 里的文件名，参数做字符白名单过滤。
 */

import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import { execFile, spawn } from 'node:child_process'

export const name = 'dsh-sdxl-kit'

const ROUTE_BASE = '/sdxl-kit'
const STORE_FILE = path.join(os.homedir(), '.dsh', 'dsh-sdxl-kit.json')
const SCRIPTS = ['00_setup.sh', '10_dataset.py', '20_train_lora.sh', '30_infer.py', '40_generate.py']
const ALLOWED_SCRIPTS = new Set(['30_infer.py', '40_generate.py'])
const LOG_LIMIT = 200 * 1024

const PROBE_CODE = [
  'import json,sys',
  'info={"python":sys.version.split()[0],"torch":None,"cuda":False,"gpu":"","vram":None}',
  'try:',
  '    import torch',
  '    info["torch"]=torch.__version__',
  '    info["cuda"]=bool(torch.cuda.is_available())',
  '    if info["cuda"]:',
  '        info["gpu"]=torch.cuda.get_device_name(0)',
  '        info["vram"]=round(torch.cuda.get_device_properties(0).total_memory/1024**3,1)',
  'except Exception as exc:',
  '    info["torch_error"]=str(exc)[:200]',
  'print(json.dumps(info))',
].join('\n')

/* ── 小工具 ──────────────────────────────────────────────────────────────── */

function readStore() {
  try {
    return JSON.parse(fs.readFileSync(STORE_FILE, 'utf8'))
  } catch {
    return { presets: {}, kitDir: '' }
  }
}

function writeStore(data) {
  const dir = path.dirname(STORE_FILE)
  fs.mkdirSync(dir, { recursive: true })
  const tmp = STORE_FILE + '.tmp'
  fs.writeFileSync(tmp, JSON.stringify(data, null, 2), 'utf8')
  fs.renameSync(tmp, STORE_FILE)
}

function isKitDir(dir) {
  try {
    return fs.statSync(path.join(dir, '40_generate.py')).isFile()
  } catch {
    return false
  }
}

function detectKit(config) {
  const candidates = [
    config?.kitDir,
    process.env.DSH_SDXL_KIT,
    'C:\\DSHA1\\noobai-lora-kit',
    path.join(os.homedir(), 'Desktop', 'noobai-lora-kit'),
    path.join(os.homedir(), '.dsh', 'noobai-lora-kit'),
  ].filter(Boolean)
  for (const c of candidates) {
    if (isKitDir(c)) return path.resolve(c)
  }
  return candidates[2] || candidates[0] || ''
}

function listScripts(kitDir) {
  return SCRIPTS.map((f) => {
    const full = path.join(kitDir, f)
    try {
      const st = fs.statSync(full)
      return { name: f, exists: st.isFile(), size: st.size, mtime: st.mtimeMs }
    } catch {
      return { name: f, exists: false, size: 0, mtime: 0 }
    }
  })
}

function runPython(args, timeout = 15000) {
  return new Promise((resolve) => {
    execFile('python', args, { timeout, windowsHide: true, maxBuffer: 4 << 20 },
      (error, stdout, stderr) => {
        if (!error) return resolve({ ok: true, out: String(stdout || ''), err: String(stderr || '') })
        execFile('py', ['-3', ...args], { timeout, windowsHide: true, maxBuffer: 4 << 20 },
          (err2, out2, err3) => {
            if (!err2) return resolve({ ok: true, out: String(out2 || ''), err: String(err3 || '') })
            resolve({ ok: false, out: String(stdout || out2 || ''), err: String(stderr || err3 || error?.message || '') })
          })
      })
  })
}

/* ── 插件主体 ────────────────────────────────────────────────────────────── */

export function apply(ctx, rawConfig = {}) {
  const config = rawConfig && typeof rawConfig === 'object' ? rawConfig : {}
  const state = {
    kitDir: detectKit(config),
    probe: { at: 0, value: null },
    runs: new Map(),
    seq: 0,
  }

  const log = (level, msg) => {
    try {
      ctx?.logger?.(level)?.(msg)
    } catch {
      /* logger 可选 */
    }
  }

  const registerRoutes = (scope) => {
    const webServer = scope?.webServer || (typeof scope?.get === 'function' ? scope.get('webServer') : undefined)
    if (!webServer || typeof webServer.register !== 'function') {
      log('warn', '没有 webServer，面板将只能生成命令（无法探测环境/写文件）')
      return
    }
    const disposers = []

    const sendJson = (res, code, payload) => {
      const body = Buffer.from(JSON.stringify(payload), 'utf8')
      res.writeHead(code, {
        'Content-Type': 'application/json; charset=utf-8',
        'Cache-Control': 'no-store',
        'Content-Length': String(body.length),
      })
      res.end(body)
    }

    const readBody = (req, limit = 512 * 1024) => new Promise((resolve) => {
      let size = 0
      const chunks = []
      req.on('data', (c) => {
        size += c.length
        if (size > limit) { req.destroy(); resolve(''); return }
        chunks.push(c)
      })
      req.on('end', () => resolve(Buffer.concat(chunks).toString('utf8')))
      req.on('error', () => resolve(''))
    })

    const route = (kind, p, handler) => {
      disposers.push(webServer.register({
        kind,
        path: ROUTE_BASE + p,
        handler: async (req, res) => {
          try {
            await handler(req, res)
          } catch (error) {
            sendJson(res, 500, { ok: false, error: String(error?.message || error) })
          }
        },
      }))
    }

    const ensureKit = () => {
      if (!state.kitDir) state.kitDir = detectKit(config)
      return state.kitDir
    }

    /** "1-4" / "1,2" → 张数，用于给云端接口算 n */
    const seedCountOf = (value) => {
      let n = 0
      for (const part of String(value || '1').split(',')) {
        const p = part.trim()
        if (!p) continue
        const m = p.match(/^(-?\d+)\s*-\s*(-?\d+)$/)
        n += m ? Math.abs(Number(m[2]) - Number(m[1])) + 1 : 1
      }
      return Math.max(1, Math.min(8, n))
    }

    /* GET /state —— 面板首屏 */
    route('exact', '/state', async (req, res) => {
      const kitDir = ensureKit()
      const store = readStore()
      let probe = state.probe.value
      if (!probe || Date.now() - state.probe.at > 60_000) {
        const r = await runPython(['-c', PROBE_CODE], 20000)
        probe = r.ok ? safeParse(r.out) : { error: (r.err || 'python 探测失败').slice(0, 300) }
        state.probe = { at: Date.now(), value: probe }
      }
      sendJson(res, 200, {
        ok: true,
        data: {
          kitDir,
          kitDirExists: isKitDir(kitDir),
          scripts: listScripts(kitDir),
          env: probe,
          presets: store.presets || {},
          platform: process.platform,
          node: process.version,
          runs: [...state.runs.values()].slice(-10).map((r) => ({
            id: r.id, script: r.script, running: r.running, code: r.code, startedAt: r.startedAt,
          })),
        },
      })
    })

    /* GET/POST /presets */
    route('exact', '/presets', async (req, res) => {
      const method = (req.method || 'GET').toUpperCase()
      if (method === 'GET') {
        sendJson(res, 200, { ok: true, data: readStore().presets || {} })
        return
      }
      const body = safeParse((await readBody(req)) || '{}')
      const store = readStore()
      if (body.presets && typeof body.presets === 'object') {
        store.presets = body.presets
      } else if (typeof body.name === 'string' && body.form && typeof body.form === 'object') {
        store.presets = store.presets || {}
        store.presets[body.name] = body.form
      }
      writeStore(store)
      sendJson(res, 200, { ok: true, data: store.presets || {} })
    })

    /* POST /prompts —— 把面板里的 prompt 列表落成文件 */
    route('exact', '/prompts', async (req, res) => {
      const body = safeParse((await readBody(req)) || '{}')
      const text = typeof body.text === 'string' ? body.text : ''
      if (!text.trim()) {
        sendJson(res, 400, { ok: false, error: 'text 为空' })
        return
      }
      const kitDir = ensureKit()
      const rel = typeof body.relPath === 'string' && body.relPath ? body.relPath : 'prompts.txt'
      const target = path.resolve(kitDir, rel)
      if (!target.startsWith(path.resolve(kitDir) + path.sep)) {
        sendJson(res, 400, { ok: false, error: '只能写到 kit 目录内' })
        return
      }
      fs.mkdirSync(path.dirname(target), { recursive: true })
      fs.writeFileSync(target, text.endsWith('\n') ? text : text + '\n', 'utf8')
      sendJson(res, 200, { ok: true, data: { file: target, lines: text.split('\n').filter((l) => l.trim()).length } })
    })

    /* /run —— GET 读日志，POST 白名单执行 */
    route('exact', '/run', async (req, res) => {
      const method = (req.method || 'GET').toUpperCase()
      if (method === 'GET') {
        const url = new URL(req.url || '/', 'http://127.0.0.1')
        const id = url.searchParams.get('id') || ''
        const found = state.runs.get(id)
        if (!found) {
          sendJson(res, 404, { ok: false, error: '没有这个运行记录' })
          return
        }
        sendJson(res, 200, {
          ok: true,
          data: {
            id: found.id, script: found.script, args: found.args,
            running: found.running, code: found.code,
            startedAt: found.startedAt, endedAt: found.endedAt || null,
            log: found.log.slice(-20000),
          },
        })
        return
      }
      const body = safeParse((await readBody(req)) || '{}')
      const script = String(body.script || '')
      if (!ALLOWED_SCRIPTS.has(script)) {
        sendJson(res, 400, { ok: false, error: `只允许 ${[...ALLOWED_SCRIPTS].join(' / ')}` })
        return
      }
      const kitDir = ensureKit()
      const scriptPath = path.join(kitDir, script)
      if (!fs.existsSync(scriptPath)) {
        sendJson(res, 404, { ok: false, error: `脚本不存在：${scriptPath}` })
        return
      }
      const args = Array.isArray(body.args)
        ? body.args.map((a) => String(a)).filter((a) => /^[-\w.,:/=\u4e00-\u9fff ]*$/.test(a)).slice(0, 60)
        : []
      const probe = state.probe.value || {}
      if (!probe.cuda && !body.force) {
        sendJson(res, 409, {
          ok: false,
          error: '本机没有可用 CUDA，跑不动 SDXL。加 force=true 仍可执行（会走 CPU，极慢）。',
          data: { env: probe },
        })
        return
      }
      const id = String(++state.seq)
      const run = {
        id, script, args, running: true, code: null,
        startedAt: new Date().toISOString(), log: '',
      }
      state.runs.set(id, run)
      try {
        const child = spawn('python', [scriptPath, ...args], {
          cwd: kitDir, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
        })
        const push = (buf) => {
          run.log += buf.toString('utf8')
          if (run.log.length > LOG_LIMIT) run.log = run.log.slice(-LOG_LIMIT)
        }
        child.stdout.on('data', push)
        child.stderr.on('data', push)
        child.on('error', (error) => {
          run.running = false
          run.code = -1
          run.log += `\n[spawn error] ${error?.message || error}\n`
        })
        child.on('close', (code) => {
          run.running = false
          run.code = code
          run.endedAt = new Date().toISOString()
        })
      } catch (error) {
        run.running = false
        run.code = -1
        run.log += `\n[spawn throw] ${error?.message || error}\n`
      }
      sendJson(res, 202, { ok: true, data: { id, script, args } })
    })

    /* ── 云端 API 代理（AI Studio 自建服务 / 百度云官方接口） ──────────── */

    const CLOUD_OUT = path.join(os.homedir(), '.dsh', 'dsh-sdxl-kit-out')
    const CLOUD_DEFAULTS = {
      provider: 'aistudio',
      base: 'http://127.0.0.1:7860',
      token: '',
      key: '',
      model: 'Stable-Diffusion-XL',
      ak: '',
      sk: '',
      url: '',
      header: '',
      body: '',
      style: '',
    }

    const cloudCfg = () => Object.assign({}, CLOUD_DEFAULTS, readStore().cloud || {})

    const saveCloud = (patch) => {
      const store = readStore()
      store.cloud = Object.assign({}, CLOUD_DEFAULTS, store.cloud || {}, patch || {})
      writeStore(store)
      return store.cloud
    }

    const redact = (cfg) => {
      const out = Object.assign({}, cfg)
      for (const k of ['token', 'key', 'sk']) {
        if (out[k]) out[k] = String(out[k]).slice(0, 4) + '****' + String(out[k]).slice(-2)
      }
      out.hasToken = !!cfg.token
      out.hasKey = !!cfg.key
      out.hasSk = !!cfg.sk
      return out
    }

    const trimBase = (s) => String(s || '').replace(/\/+$/, '')

    const fetchJson = async (url, opts = {}, timeout = 240000) => {
      const signal = typeof AbortSignal !== 'undefined' && AbortSignal.timeout
        ? AbortSignal.timeout(timeout) : undefined
      const res = await fetch(url, Object.assign({ signal }, opts))
      const text = await res.text()
      let data
      try { data = JSON.parse(text) } catch { data = { _raw: text.slice(0, 3000) } }
      return { status: res.status, ok: res.ok, data }
    }

    const fetchBytes = async (url, opts = {}, timeout = 240000) => {
      const signal = typeof AbortSignal !== 'undefined' && AbortSignal.timeout
        ? AbortSignal.timeout(timeout) : undefined
      const res = await fetch(url, Object.assign({ signal }, opts))
      if (!res.ok) throw new Error(`取图失败 HTTP ${res.status}`)
      return Buffer.from(await res.arrayBuffer())
    }

    /** 把接口返回的 b64 / url 统一落盘，前端只拿同源 URL。 */
    const persistImages = async (images, cfg) => {
      fs.mkdirSync(CLOUD_OUT, { recursive: true })
      const out = []
      for (const im of images || []) {
        let buf = null
        try {
          if (im.b64) {
            buf = Buffer.from(String(im.b64), 'base64')
          } else if (im.url) {
            const abs = /^https?:/i.test(im.url)
              ? im.url
              : trimBase(cfg.base || '') + (im.url.startsWith('/') ? '' : '/') + im.url
            const headers = cfg.provider === 'aistudio' && cfg.token ? { 'X-API-Token': cfg.token } : {}
            buf = await fetchBytes(abs, { headers })
          }
        } catch (error) {
          out.push({ error: String(error?.message || error), seed: im.seed })
          continue
        }
        if (!buf || !buf.length) {
          out.push({ error: '空图片数据', seed: im.seed })
          continue
        }
        const name = `cloud_${Date.now()}_${out.length}_${im.seed != null ? im.seed : 'x'}.png`
        fs.writeFileSync(path.join(CLOUD_OUT, name), buf)
        out.push({ name, bytes: buf.length, seed: im.seed, w: im.w, h: im.h })
      }
      return out
    }

    const runBaiduCli = (args, timeout = 300000) => new Promise((resolve) => {
      const script = path.join(ensureKit(), '60_baidu_api.py')
      if (!fs.existsSync(script)) {
        resolve({ ok: false, error: `找不到 ${script}` })
        return
      }
      execFile('python', [script, ...args, '--json'], {
        cwd: ensureKit(), timeout, windowsHide: true, maxBuffer: 64 << 20,
      }, (error, stdout, stderr) => {
        if (error && !stdout) {
          resolve({ ok: false, error: String(stderr || error.message || error).slice(0, 2000) })
          return
        }
        const parsed = safeParse(stdout)
        if (parsed && Array.isArray(parsed.images)) {
          resolve(parsed)
          return
        }
        resolve({ ok: false, error: String(stderr || stdout || '没有解析到图片').slice(0, 2000) })
      })
    })

    route('exact', '/cloud/config', async (req, res) => {
      if ((req.method || 'GET').toUpperCase() === 'POST') {
        const body = safeParse((await readBody(req)) || '{}')
        const next = saveCloud(body.cloud || body)
        sendJson(res, 200, { ok: true, data: { config: redact(next) } })
        return
      }
      sendJson(res, 200, { ok: true, data: { config: redact(cloudCfg()) } })
    })

    route('exact', '/cloud/ping', async (req, res) => {
      const cfg = cloudCfg()
      if (cfg.provider === 'aistudio') {
        try {
          const r = await fetchJson(trimBase(cfg.base) + '/v1/health',
            { headers: cfg.token ? { 'X-API-Token': cfg.token } : {} }, 15000)
          if (!r.ok) {
            sendJson(res, 200, { ok: false, error: `HTTP ${r.status}`, data: r.data })
            return
          }
          sendJson(res, 200, { ok: true, data: r.data })
        } catch (error) {
          sendJson(res, 200, { ok: false, error: String(error?.message || error) })
        }
        return
      }
      if (cfg.provider === 'qianfan') {
        if (!cfg.key) {
          sendJson(res, 200, { ok: false, error: '还没填 API Key' })
          return
        }
        // 千帆没有免费探活接口，直接跑一次最小出图太贵；这里只校验配置完整度
        sendJson(res, 200, {
          ok: true,
          data: { note: '千帆没有免费探活接口，key 已保存；用「出图」验证一次即可', model: cfg.model },
        })
        return
      }
      if (cfg.provider === 'ernievilg') {
        if (!cfg.ak || !cfg.sk) {
          sendJson(res, 200, { ok: false, error: '还没填 AK / SK' })
          return
        }
        sendJson(res, 200, { ok: true, data: { note: 'AK/SK 已保存，首次出图时会换 access_token' } })
        return
      }
      if (!cfg.url) {
        sendJson(res, 200, { ok: false, error: '自定义 provider 需要填 URL' })
        return
      }
      sendJson(res, 200, { ok: true, data: { note: '自定义 URL 已保存：' + cfg.url } })
    })

    route('exact', '/cloud/generate', async (req, res) => {
      const body = safeParse((await readBody(req)) || '{}')
      const cfg = cloudCfg()
      const prompt = String(body.prompt || '').trim()
      if (!prompt) {
        sendJson(res, 400, { ok: false, error: '缺 prompt' })
        return
      }
      const common = {
        prompt,
        size: String(body.size || '832x1216'),
        seeds: String(body.seeds || '1'),
        steps: body.steps,
        cfg: body.cfg,
        lora_scale: body.loraScale,
        negative: body.negative,
        rating: body.rating,
        unlock: !!body.unlock,
        undress: !!body.undress,
        safe: !!body.safe,
        hires: body.hires,
        hires_denoise: body.hiresDenoise,
        b64: true,
      }

      try {
        if (cfg.provider === 'aistudio') {
          const headers = { 'Content-Type': 'application/json' }
          if (cfg.token) headers['X-API-Token'] = cfg.token
          const r = await fetchJson(trimBase(cfg.base) + '/v1/generate', {
            method: 'POST',
            headers,
            body: JSON.stringify(common),
          }, 600000)
          if (!r.ok || !r.data || r.data.ok === false) {
            sendJson(res, 200, {
              ok: false,
              error: (r.data && (r.data.error || r.data.detail)) || `HTTP ${r.status}`,
              data: r.data,
            })
            return
          }
          const saved = await persistImages(r.data.images, cfg)
          sendJson(res, 200, {
            ok: true,
            data: {
              provider: 'aistudio', images: saved, elapsed_s: r.data.elapsed_s,
              negative: r.data.negative, mock: !!r.data.mock,
            },
          })
          return
        }

        // 百度云官方 / 自定义：交给 60_baidu_api.py（CLI 已封装 token 交换与轮询）
        const args = ['--provider', cfg.provider === 'qianfan' ? 'qianfan-v2'
          : cfg.provider === 'ernievilg' ? 'ernievilg-v1' : 'custom',
        '--prompt', prompt, '--size', common.size, '--n', String(seedCountOf(common.seeds)),
        '--timeout', '280']
        if (common.negative) args.push('--negative', String(common.negative))
        if (cfg.base) args.push('--base', cfg.base)
        if (cfg.provider === 'qianfan') {
          if (cfg.key) args.push('--key', cfg.key)
          if (cfg.model) args.push('--model', cfg.model)
        } else if (cfg.provider === 'ernievilg') {
          if (cfg.ak) args.push('--ak', cfg.ak)
          if (cfg.sk) args.push('--sk', cfg.sk)
          if (cfg.style) args.push('--style', cfg.style)
        } else {
          args.push('--url', cfg.url)
          String(cfg.header || '').split('\n').forEach((line) => {
            if (line.includes(':')) args.push('--header', line.trim())
          })
          if (cfg.body) args.push('--body', cfg.body)
        }
        const out = await runBaiduCli(args)
        if (!out.ok) {
          sendJson(res, 200, { ok: false, error: out.error || '调用失败', data: out })
          return
        }
        const saved = await persistImages(out.images, cfg)
        sendJson(res, 200, {
          ok: true,
          data: { provider: out.provider || cfg.provider, images: saved, task_id: out.task_id },
        })
      } catch (error) {
        sendJson(res, 200, { ok: false, error: String(error?.message || error) })
      }
    })

    route('exact', '/cloud/train', async (req, res) => {
      const cfg = cloudCfg()
      if (cfg.provider !== 'aistudio') {
        sendJson(res, 400, { ok: false, error: '训练只有 AI Studio 自建服务支持' })
        return
      }
      const headers = { 'Content-Type': 'application/json' }
      if (cfg.token) headers['X-API-Token'] = cfg.token
      const method = (req.method || 'GET').toUpperCase()
      try {
        if (method === 'GET') {
          const r = await fetchJson(trimBase(cfg.base) + '/v1/train/status', { headers }, 30000)
          sendJson(res, 200, { ok: r.ok, data: r.data })
          return
        }
        const body = safeParse((await readBody(req)) || '{}')
        const r = await fetchJson(trimBase(cfg.base) + '/v1/train/start', {
          method: 'POST', headers, body: JSON.stringify(body),
        }, 60000)
        sendJson(res, 200, { ok: r.ok, data: r.data })
      } catch (error) {
        sendJson(res, 200, { ok: false, error: String(error?.message || error) })
      }
    })

    route('exact', '/cloud/image', async (req, res) => {
      const url = new URL(req.url || '/', 'http://127.0.0.1')
      const name = url.searchParams.get('name') || ''
      if (!name || /[\\/]|\.\./.test(name)) {
        sendJson(res, 400, { ok: false, error: 'name 不合法' })
        return
      }
      const file = path.join(CLOUD_OUT, name)
      if (!fs.existsSync(file)) {
        sendJson(res, 404, { ok: false, error: '图片不存在' })
        return
      }
      const buf = fs.readFileSync(file)
      res.writeHead(200, {
        'Content-Type': 'image/png',
        'Content-Length': String(buf.length),
        'Cache-Control': 'no-store',
      })
      res.end(buf)
    })

    route('exact', '/cloud/files', async (req, res) => {
      let items = []
      try {
        items = fs.readdirSync(CLOUD_OUT)
          .filter((f) => f.endsWith('.png'))
          .map((f) => {
            const st = fs.statSync(path.join(CLOUD_OUT, f))
            return { name: f, bytes: st.size, mtime: st.mtimeMs }
          })
          .sort((a, b) => b.mtime - a.mtime)
          .slice(0, 60)
      } catch {
        items = []
      }
      sendJson(res, 200, { ok: true, data: { dir: CLOUD_OUT, items } })
    })

    /* POST /open —— 资源管理器打开目录 */
    route('exact', '/open', async (req, res) => {
      const body = safeParse((await readBody(req)) || '{}')
      const target = path.resolve(ensureKit(), String(body.rel || '.'))
      if (!fs.existsSync(target)) {
        sendJson(res, 404, { ok: false, error: `不存在：${target}` })
        return
      }
      if (process.platform !== 'win32') {
        sendJson(res, 200, { ok: true, data: { dir: target, unsupported: true } })
        return
      }
      spawn('explorer.exe', [target], { detached: true, stdio: 'ignore' }).unref()
      sendJson(res, 200, { ok: true, data: { dir: target } })
    })

    if (typeof ctx.effect === 'function') {
      ctx.effect(() => () => {
        for (const d of disposers) {
          try { d?.() } catch { /* ignore */ }
        }
      })
    }

    log('info', `路由已注册 ${ROUTE_BASE}/*，kit 目录 ${state.kitDir || '(未找到)'}`)
  }

  if (typeof ctx.inject === 'function') {
    try {
      ctx.inject(['webServer'], (scope) => {
        try {
          registerRoutes(scope)
        } catch (error) {
          log('error', '注册路由失败：' + (error?.message || error))
        }
      })
    } catch (error) {
      log('error', 'inject webServer 失败：' + (error?.message || error))
    }
  }
}

function safeParse(text) {
  try {
    return JSON.parse(text)
  } catch {
    return {}
  }
}
