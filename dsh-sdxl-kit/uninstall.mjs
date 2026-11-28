#!/usr/bin/env node
/**
 * uninstall.mjs —— 从本机 DSH 移除 dsh-sdxl-kit
 *
 *   node uninstall.mjs
 *   node uninstall.mjs --profile desktop
 *
 * 只删两样东西：cordis.patch.yml 里的标记块、node_modules 下的 junction。
 * 插件目录本身与你的预设文件（~/.dsh/dsh-sdxl-kit.json）都保留。
 */

import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'

const NAME = 'dsh-sdxl-kit'
const DSH_HOME = process.env.DSH_HOME || path.join(os.homedir(), '.dsh')
const PROFILES_DIR = path.join(DSH_HOME, 'profiles')
const MARK_START = `# >>> ${NAME}`
const MARK_END = `# <<< ${NAME}`

const argv = process.argv.slice(2)
const onlyIdx = argv.indexOf('--profile')
const only = onlyIdx >= 0 ? argv[onlyIdx + 1] : ''

function stripBlock(text) {
  const start = text.indexOf(MARK_START)
  if (start < 0) return text
  const end = text.indexOf(MARK_END, start)
  if (end < 0) return text.slice(0, start)
  return text.slice(0, start) + text.slice(end + MARK_END.length)
}

function profiles() {
  if (!fs.existsSync(PROFILES_DIR)) return []
  return fs.readdirSync(PROFILES_DIR).filter((d) => {
    const dir = path.join(PROFILES_DIR, d)
    return fs.statSync(dir).isDirectory() && fs.existsSync(path.join(dir, 'cordis.yml'))
  }).filter((p) => !only || p === only)
}

let changed = 0
for (const profile of profiles()) {
  const profileDir = path.join(PROFILES_DIR, profile)
  const patchFile = path.join(profileDir, 'cordis.patch.yml')
  if (fs.existsSync(patchFile)) {
    const original = fs.readFileSync(patchFile, 'utf8')
    const next = stripBlock(original).replace(/\s+$/, '') + '\n'
    if (next !== original) {
      fs.copyFileSync(patchFile, `${patchFile}.bak-${NAME}-uninstall-${Date.now()}`)
      fs.writeFileSync(patchFile, next, 'utf8')
      console.log(`[${profile}] 已从 patch 移除`)
      changed++
    } else {
      console.log(`[${profile}] patch 里没有 ${NAME}`)
    }
  }
  const link = path.join(profileDir, 'node_modules', NAME)
  try {
    fs.rmSync(link, { recursive: true, force: true })
    console.log(`[${profile}] 已删除 junction`)
    changed++
  } catch {
    /* ignore */
  }
}

console.log(changed ? '\n重启 DSH 后生效。' : '\n没有需要改动的内容。')
