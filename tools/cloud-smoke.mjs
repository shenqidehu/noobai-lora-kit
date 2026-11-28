#!/usr/bin/env node
/**
 * tools/cloud-smoke.mjs —— 云端接口链路自测
 *
 *   # 先起 mock 服务（另开一个终端）
 *   python 50_server.py --mock --port 7871 --token t1 --outdir _out
 *
 *   # 再跑本脚本
 *   node tools/cloud-smoke.mjs [http://127.0.0.1:7871] [t1]
 *
 * 做法：把插件 Host 的路由挂到一个临时 http server 上（不需要启动 DSH），
 * 然后用真实 fetch 走一遍 配置 → 探活 → 出图 → 取图。
 * 结束时恢复 ~/.dsh/dsh-sdxl-kit.json 里的 cloud 字段。
 */

import fs from 'node:fs'
import http from 'node:http'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const KIT = path.resolve(HERE, '..')
const PLUGIN = path.join(KIT, 'dsh-sdxl-kit')
const STORE = path.join(os.homedir(), '.dsh', 'dsh-sdxl-kit.json')

const base = (process.argv[2] || 'http://127.0.0.1:7871').replace(/\/+$/, '')
const token = process.argv[3] || 't1'

let failures = 0
const ok = (m) => console.log('  ok   ' + m)
const bad = (m) => { failures++; console.log('  FAIL ' + m) }

/* ── 备份 store ──────────────────────────────────────────────────────────── */
const hadStore = fs.existsSync(STORE)
const backup = hadStore ? fs.readFileSync(STORE, 'utf8') : null

/* ── 挂路由 ──────────────────────────────────────────────────────────────── */
const routes = []
const register = (r) => { routes.push(r); return () => {} }
const mockCtx = {
  effect: () => {},
  logger: () => () => {},
  get: () => undefined,
  inject: (deps, cb) => cb({ webServer: { register } }),
}

const hostUrl = new URL('file:///' + path.join(PLUGIN, 'index.js').replace(/\\/g, '/'))
const host = await import(hostUrl.href)
host.apply(mockCtx, { kitDir: KIT })

if (!routes.length) { bad('一条路由都没注册'); process.exit(1) }
ok('注册路由 ' + routes.length + ' 条')

const server = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://127.0.0.1')
  const route = routes.find((r) => r.path === u.pathname)
  if (!route) { res.writeHead(404); res.end('no route'); return }
  Promise.resolve(route.handler(req, res)).catch((e) => {
    res.writeHead(500); res.end(String(e && e.message || e))
  })
})
await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
const port = server.address().port
const local = `http://127.0.0.1:${port}/sdxl-kit`
ok('本地测试服务 ' + local)

const jpost = async (p, body) => {
  const r = await fetch(local + p, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  })
  return { status: r.status, data: await r.json().catch(() => ({})) }
}
const jget = async (p) => {
  const r = await fetch(local + p)
  return { status: r.status, data: await r.json().catch(() => ({})) }
}

try {
  /* 1. 保存配置 */
  const saved = await jpost('/cloud/config', {
    cloud: { provider: 'aistudio', base, token },
  })
  if (saved.data.ok && saved.data.data.config.provider === 'aistudio') ok('保存配置（token 打码为 ' + saved.data.data.config.token + '）')
  else bad('保存配置失败：' + JSON.stringify(saved.data))

  /* 2. 探活 */
  const ping = await jpost('/cloud/ping', {})
  if (ping.data.ok && ping.data.data && ping.data.data.mock) ok('探活：mock=' + ping.data.data.mock + ' loaded=' + ping.data.data.loaded)
  else bad('探活失败：' + JSON.stringify(ping.data).slice(0, 300))

  /* 3. 出图 */
  const gen = await jpost('/cloud/generate', {
    prompt: 'mystyle, 1girl, solo, cloud smoke',
    size: '832x1216', seeds: '1-2', steps: 8, cfg: 5,
    rating: 'explicit', unlock: true, loraScale: 0.8,
  })
  const imgs = (gen.data.data && gen.data.data.images) || []
  if (gen.data.ok && imgs.length === 2 && imgs.every((i) => i.name && i.bytes > 100)) {
    ok('出图 2 张：' + imgs.map((i) => i.name + '(' + i.bytes + 'B)').join(', '))
  } else {
    bad('出图失败：' + JSON.stringify(gen.data).slice(0, 400))
  }

  /* 4. 取图 */
  if (imgs.length) {
    const r = await fetch(local + '/cloud/image?name=' + encodeURIComponent(imgs[0].name))
    const buf = Buffer.from(await r.arrayBuffer())
    const isPng = buf.length > 8 && buf[0] === 0x89 && buf[1] === 0x50
    if (r.ok && isPng) ok('取图 PNG ' + buf.length + ' 字节')
    else bad('取图失败：status=' + r.status + ' bytes=' + buf.length)
  }

  /* 5. 文件列表 */
  const files = await jget('/cloud/files')
  if (files.data.ok && files.data.data.items.length >= 2) ok('本地已存 ' + files.data.data.items.length + ' 张')
  else bad('文件列表异常：' + JSON.stringify(files.data).slice(0, 200))

  /* 6. 路径穿越拦截 */
  const evil = await fetch(local + '/cloud/image?name=..%2F..%2Fetc%2Fpasswd')
  if (evil.status === 400 || evil.status === 404) ok('路径穿越被拦（' + evil.status + '）')
  else bad('路径穿越没拦住：' + evil.status)

  /* 7. 训练状态（mock 服务也实现了） */
  const tr = await jget('/cloud/train')
  if (tr.data && (tr.data.ok || tr.data.error)) ok('训练状态接口可读：running=' + JSON.stringify(tr.data.data && tr.data.data.running))
  else bad('训练状态接口异常')
} finally {
  server.close()
  if (hadStore && backup !== null) fs.writeFileSync(STORE, backup, 'utf8')
  else if (!hadStore) { try { fs.unlinkSync(STORE) } catch { /* ignore */ } }
}

console.log(failures ? `\n${failures} 项失败` : '\n全部通过')
process.exit(failures ? 1 : 0)
