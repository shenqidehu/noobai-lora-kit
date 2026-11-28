#!/usr/bin/env node
/**
 * install.mjs —— 把 dsh-sdxl-kit 装进本机 DSH
 *
 *   node install.mjs                 # 装进所有存在的 profile（desktop / web）
 *   node install.mjs --profile desktop
 *   node install.mjs --dry-run
 *
 * 做三件事（幂等，可重复执行）：
 *   1. profiles/<name>/node_modules 下建 junction 指向本插件目录（Node 才能 resolve）
 *   2. cordis.patch.yml 里替换/追加 dsh-sdxl-kit 的 insert 块（file:// 绝对路径）
 *   3. 备份原 patch，打印需要重启的提示
 *
 * 卸载：node uninstall.mjs
 */

import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const PKG = JSON.parse(fs.readFileSync(path.join(HERE, 'package.json'), 'utf8'))
const NAME = PKG.name
const DSH_HOME = process.env.DSH_HOME || path.join(os.homedir(), '.dsh')
const PROFILES_DIR = path.join(DSH_HOME, 'profiles')
const MARK_START = `# >>> ${NAME}`
const MARK_END = `# <<< ${NAME}`

const argv = process.argv.slice(2)
const dryRun = argv.includes('--dry-run')
const onlyIdx = argv.indexOf('--profile')
const only = onlyIdx >= 0 ? argv[onlyIdx + 1] : ''

function toFileUrl(file) {
  const p = file.replace(/\\/g, '/')
  return `file:///${p.replace(/^\//, '')}`
}

function yamlBlock() {
  const url = `${toFileUrl(path.join(HERE, 'index.js'))}?v=${Date.now()}`
  return [
    MARK_START + '（install.mjs 写入，卸载用 node uninstall.mjs）',
    '- insert:',
    `    - id: ${NAME}`,
    `      name: "${url}"`,
    MARK_END,
  ].join('\n')
}

function stripBlock(text) {
  const start = text.indexOf(MARK_START)
  if (start < 0) return text
  const end = text.indexOf(MARK_END, start)
  if (end < 0) return text.slice(0, start)
  return text.slice(0, start) + text.slice(end + MARK_END.length)
}

function listProfiles() {
  if (!fs.existsSync(PROFILES_DIR)) return []
  return fs.readdirSync(PROFILES_DIR).filter((d) => {
    const dir = path.join(PROFILES_DIR, d)
    return fs.statSync(dir).isDirectory() && fs.existsSync(path.join(dir, 'cordis.yml'))
  })
}

function ensureJunction(profileDir) {
  const modulesDir = path.join(profileDir, 'node_modules')
  if (!fs.existsSync(modulesDir)) fs.mkdirSync(modulesDir, { recursive: true })
  const link = path.join(modulesDir, NAME)
  try {
    const st = fs.lstatSync(link)
    if (st.isSymbolicLink() || st.isDirectory()) {
      const cur = st.isSymbolicLink() ? fs.realpathSync(link) : link
      if (path.resolve(cur) === path.resolve(HERE)) return '已存在'
      fs.rmSync(link, { recursive: true, force: true })
    }
  } catch {
    /* 不存在 */
  }
  fs.symlinkSync(HERE, link, 'junction')
  return '已创建'
}

function patchProfile(profile) {
  const profileDir = path.join(PROFILES_DIR, profile)
  const patchFile = path.join(profileDir, 'cordis.patch.yml')
  if (!fs.existsSync(patchFile)) return { profile, skipped: '没有 cordis.patch.yml' }

  const original = fs.readFileSync(patchFile, 'utf8')
  const cleaned = stripBlock(original).replace(/\s+$/, '')
  const next = `${cleaned}\n\n${yamlBlock()}\n`

  if (dryRun) {
    return { profile, dryRun: true, wouldAppend: yamlBlock() }
  }

  const backup = `${patchFile}.bak-${NAME}-${Date.now()}`
  fs.copyFileSync(patchFile, backup)
  fs.writeFileSync(patchFile, next, 'utf8')
  const junction = ensureJunction(profileDir)
  return { profile, backup: path.basename(backup), junction, patchFile }
}

function main() {
  if (!fs.existsSync(PROFILES_DIR)) {
    console.error(`找不到 ${PROFILES_DIR}，先确认 DSH 已安装并启动过一次。`)
    process.exit(1)
  }
  const profiles = listProfiles().filter((p) => !only || p === only)
  if (!profiles.length) {
    console.error(only ? `profile ${only} 不存在` : '没有可用 profile')
    process.exit(1)
  }

  console.log(`插件目录: ${HERE}`)
  console.log(`DSH home : ${DSH_HOME}`)
  console.log(dryRun ? '模式     : dry-run（不改文件）\n' : '模式     : 写入\n')

  for (const profile of profiles) {
    const r = patchProfile(profile)
    if (r.skipped) {
      console.log(`[${profile}] 跳过：${r.skipped}`)
      continue
    }
    if (r.dryRun) {
      console.log(`[${profile}] 将追加：\n${r.wouldAppend}\n`)
      continue
    }
    console.log(`[${profile}] patch 已更新（备份 ${r.backup}），junction ${r.junction}`)
  }

  if (!dryRun) {
    console.log('\n生效方式：重启 DSH 进程（新增 client.js 与 Host 代码都不会热加载）。')
    console.log('重启后：侧边栏出现「SDXL LoRA 工坊」图标；装了插件中心的话，')
    console.log('        插件中心里也会多出同名「使用 / 设置」两页。')
  }
}

main()
