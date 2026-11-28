#!/usr/bin/env node
/**
 * tools/plugin-smoke.mjs —— 插件自测（不需要启动 DSH，也不需要装 react）
 *
 *   node tools/plugin-smoke.mjs
 *
 * 用一个最小 React 替身执行 client.js 的 factory，验证：
 *   1. Host 半侧能被 import，导出 name / apply
 *   2. load id 与 package.json name 一致
 *   3. apply 注册了 4 个槽位（main / sidebar.panellist / plugin-hub.usage / plugin-hub.settings）
 *   4. 组件能被"渲染"成文本，且命令里含关键参数
 *
 * 真正的视觉验证仍需重启 DSH 后在浏览器里看。
 */

import path from 'node:path'
import fs from 'node:fs'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const KIT = path.resolve(HERE, '..')
const PLUGIN = path.join(KIT, 'dsh-sdxl-kit')

let failures = 0
const ok = (msg) => console.log('  ok   ' + msg)
const bad = (msg) => { failures++; console.log('  FAIL ' + msg) }

/* ── 最小 React 替身 ─────────────────────────────────────────────────────── */
const React = {
  createElement(type, props, ...children) {
    const p = Object.assign({}, props || {})
    if (children.length === 1) p.children = children[0]
    else if (children.length > 1) p.children = children
    return { type, props: p }
  },
  useState(init) {
    return [typeof init === 'function' ? init() : init, () => {}]
  },
  useEffect() {},
  useMemo(fn) { return fn() },
  useCallback(fn) { return fn },
  Fragment: Symbol('Fragment'),
}

function render(node, depth = 0) {
  if (depth > 80) return ''
  if (node == null || node === false || node === true) return ''
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map((n) => render(n, depth + 1)).join('')
  if (typeof node === 'function') return render(node({}), depth + 1)
  if (node.type === React.Fragment) return render(node.props.children, depth + 1)
  if (typeof node.type === 'function') {
    try {
      return render(node.type(node.props || {}), depth + 1)
    } catch (e) {
      throw new Error('组件 ' + (node.type.name || 'anonymous') + ' 抛错：' + (e && e.message))
    }
  }
  return render(node.props && node.props.children, depth + 1)
}

/* ── 1. Host ─────────────────────────────────────────────────────────────── */
console.log('Host 半侧')
const hostUrl = new URL('file:///' + path.join(PLUGIN, 'index.js').replace(/\\/g, '/'))
const host = await import(hostUrl.href)
const pkg = JSON.parse(fs.readFileSync(path.join(PLUGIN, 'package.json'), 'utf8'))
if (host.name === pkg.name) ok('name = ' + host.name)
else bad('name 与 package.json 不一致：' + host.name + ' vs ' + pkg.name)
if (typeof host.apply === 'function') ok('apply 是函数')
else bad('apply 缺失')

/* ── 2. client factory ───────────────────────────────────────────────────── */
console.log('浏览器半侧')
let loaded = null
globalThis.window = { __ModuleLoader__: { load: (o) => { loaded = o } } }
await import(new URL('file:///' + path.join(PLUGIN, 'client.js').replace(/\\/g, '/')).href)
if (!loaded) { bad('client.js 没有调用 __ModuleLoader__.load'); process.exit(1) }
if (loaded.id === pkg.name) ok('load id = ' + loaded.id)
else bad('load id 不一致：' + loaded.id + ' vs ' + pkg.name)

let exported
try {
  exported = loaded.factory((name) => {
    if (name === 'react') return React
    throw new Error('factory 不该 require：' + name)
  })
  ok('factory 只 require react')
} catch (e) {
  bad(String(e && e.message))
  process.exit(1)
}
if (typeof exported.apply === 'function') ok('factory 导出 apply')
else bad('factory 没有导出 apply')

const registered = []
const ctx = {
  effect: () => {},
  slots: {
    inject: (key, cb) => { cb() },
    register: (opts, component) => { registered.push({ opts, component }); return () => {} },
  },
}
exported.apply(ctx)
const names = registered.map((r) => r.opts.name).sort()
const expect = ['main', 'plugin-hub.settings', 'plugin-hub.usage', 'sidebar.panellist']
if (JSON.stringify(names) === JSON.stringify(expect)) ok('槽位：' + names.join(', '))
else bad('槽位不对：' + names.join(','))

const mainReg = registered.find((r) => r.opts.name === 'main')
const sidebarReg = registered.find((r) => r.opts.name === 'sidebar.panellist')
if (mainReg && sidebarReg && mainReg.opts.key === sidebarReg.opts.id) ok('main.key === sidebar.id (' + sidebarReg.opts.id + ')')
else bad('main.key 与 sidebar.id 不一致')

/* ── 3. 渲染 ─────────────────────────────────────────────────────────────── */
console.log('组件渲染')
let mainText = ''
let trainText = ''
let envText = ''
for (const r of registered) {
  const label = r.opts.name + (r.opts.key ? ':' + r.opts.key : '')
  try {
    const text = render(React.createElement(r.component, { size: 18, active: false }))
    // 侧边栏只画 svg 图标，没有文本是正常的
    if (r.opts.name === 'sidebar.panellist') {
      ok(label + ' 渲染通过（图标无文本）')
      continue
    }
    if (!text || text.length < 10) bad(label + ' 渲染为空')
    else ok(label + ' 渲染 ' + text.length + ' 字符')
    if (r.opts.name === 'main') mainText = text
  } catch (e) {
    bad(label + ' ' + (e && e.message))
  }
}

// 主面板的另外两个页签（初始 tab 由 props.initialTab 决定）
if (mainReg) {
  try {
    trainText = render(React.createElement(mainReg.component, { initialTab: 'train' }))
    ok('main(tab=train) 渲染 ' + trainText.length + ' 字符')
  } catch (e) { bad('main(tab=train) ' + (e && e.message)) }
  try {
    envText = render(React.createElement(mainReg.component, { initialTab: 'env' }))
    ok('main(tab=env) 渲染 ' + envText.length + ' 字符')
  } catch (e) { bad('main(tab=env) ' + (e && e.message)) }
  let cloudText = ''
  try {
    cloudText = render(React.createElement(mainReg.component, { initialTab: 'cloud' }))
    ok('main(tab=cloud) 渲染 ' + cloudText.length + ' 字符')
  } catch (e) { bad('main(tab=cloud) ' + (e && e.message)) }
  if (cloudText && cloudText.indexOf('云端') < 0) bad('云端页没渲染出标题')
}
const allText = mainText + '\n' + trainText + '\n' + envText

/* ── 4. 命令内容 ─────────────────────────────────────────────────────────── */
console.log('命令内容')
const checks = [
  ['40_generate.py', '批量出图命令'],
  ['30_infer.py', '单张验证命令'],
  ['20_train_lora.sh', '训练命令'],
  ['10_dataset.py', '数据整理命令'],
  ['00_setup.sh', '一次性环境命令'],
  ['--unlock', '破甲开关'],
  ['--undress', '压服装开关'],
  ['rating', 'rating 前缀'],
  ['--hires', 'hires 参数'],
  ['FLIP=0', '训练侧 flip 关闭'],
  ['KEEP_TOKENS', '触发词保护提示'],
]
for (const [needle, label] of checks) {
  if (allText.includes(needle)) ok(label)
  else if (needle === 'KEEP_TOKENS') {
    // 面板文案用的是 keep_tokens 小写形式
    if (allText.includes('keep_tokens')) ok(label)
    else bad(label + '（缺 ' + needle + '）')
  } else bad(label + '（缺 ' + needle + '）')
}

console.log(failures ? `\n${failures} 项失败` : '\n全部通过')
process.exit(failures ? 1 : 0)
