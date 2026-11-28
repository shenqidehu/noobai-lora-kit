/**
 * dsh-sdxl-kit — 浏览器半侧
 * ---------------------------------------------------------------------------
 * 手写 client-module bundle（无需构建）。注册 id 必须等于 package.json 的 name。
 *
 * 三件事：
 *   1. sidebar.panellist —— 侧边栏入口（id 与 main 的 key 相同才会联动）
 *   2. main              —— 整页面板：出图 / 训练 / 环境
 *   3. plugin-hub.*      —— 装了插件中心时自动多出「使用 / 设置」两页
 *
 * 面板只做两件事：拼命令、读主机状态。真正的训练与出图在 AI Studio 里跑。
 */
window.__ModuleLoader__.load({
  id: 'dsh-sdxl-kit',
  factory: function (require) {
    var module = { exports: {} }
    var exports = module.exports
    Object.defineProperty(exports, Symbol.toStringTag, { value: 'Module' })

    var React = require('react')
    var h = React.createElement
    var useState = React.useState
    var useEffect = React.useEffect
    var useMemo = React.useMemo

    var PANEL_ID = 'dsh-sdxl-kit'
    var STYLE_ID = 'dsh-sdxl-kit/panel.css'
    var API = '/sdxl-kit'

    /* ── 样式 ───────────────────────────────────────────────────────────── */
    var CSS = [
      '.__sdxlk_page{padding:16px 18px 28px;box-sizing:border-box;font-size:13px;line-height:1.55;color:var(--dsw-alias-label-primary,#e6edf3)}',
      '.__sdxlk_full{height:100%;overflow:auto}',
      '.__sdxlk_head{display:flex;align-items:flex-start;gap:12px;flex-wrap:wrap;margin-bottom:12px}',
      '.__sdxlk_h1{margin:0;font-size:15px;font-weight:600;line-height:1.3}',
      '.__sdxlk_sub{margin-top:2px;font-size:11.5px;color:var(--dsw-alias-label-tertiary,#8b949e)}',
      '.__sdxlk_tabs{display:inline-flex;gap:2px;padding:2px;border-radius:8px;border:1px solid var(--dsw-alias-border-l2,#30363d);background:var(--dsw-alias-bg-layer-2,rgba(255,255,255,.04));margin-left:auto}',
      '.__sdxlk_tab{border:0;background:transparent;color:var(--dsw-alias-label-secondary,#9aa4b2);font:inherit;font-size:12px;padding:4px 12px;border-radius:6px;cursor:pointer;min-height:26px;white-space:nowrap}',
      '.__sdxlk_tab:hover{color:var(--dsw-alias-label-primary,#e6edf3)}',
      '.__sdxlk_tabOn{background:var(--dsw-alias-bg-layer-3,#1f242d);color:var(--dsw-alias-label-primary,#e6edf3)}',

      '.__sdxlk_card{border:1px solid var(--dsw-alias-border-l2,#30363d);border-radius:10px;padding:12px 14px;margin-bottom:12px;background:var(--dsw-alias-bg-layer-2,rgba(255,255,255,.03));box-sizing:border-box;min-width:0}',
      '.__sdxlk_cardTitle{font-size:12px;font-weight:600;margin-bottom:10px;color:var(--dsw-alias-label-primary,#e6edf3);display:flex;align-items:center;gap:8px;flex-wrap:wrap}',
      '.__sdxlk_cardHint{font-weight:400;font-size:11px;color:var(--dsw-alias-label-tertiary,#8b949e)}',

      '.__sdxlk_grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px}',
      '.__sdxlk_grid3{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:10px}',
      '.__sdxlk_field{display:flex;flex-direction:column;gap:4px;min-width:0}',
      '.__sdxlk_label{font-size:11px;color:var(--dsw-alias-label-secondary,#9aa4b2)}',
      '.__sdxlk_input,.__sdxlk_select,.__sdxlk_area{width:100%;box-sizing:border-box;min-height:32px;padding:5px 8px;border-radius:7px;border:1px solid var(--dsw-alias-border-l2,#30363d);background:var(--dsw-alias-bg-layer-3,#141a23);color:var(--dsw-alias-label-primary,#e6edf3);font:inherit;font-size:12.5px;outline:none}',
      '.__sdxlk_input:focus,.__sdxlk_select:focus,.__sdxlk_area:focus{border-color:var(--dsw-alias-state-business-primary,#3964fe)}',
      '.__sdxlk_area{min-height:110px;resize:vertical;font-family:ui-monospace,Consolas,monospace;font-size:12px;line-height:1.5}',
      '.__sdxlk_hint{font-size:10.5px;color:var(--dsw-alias-label-tertiary,#8b949e)}',

      '.__sdxlk_switches{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:6px}',
      '.__sdxlk_switch{display:flex;align-items:center;gap:7px;min-height:30px;padding:2px 4px;border-radius:7px;cursor:pointer;user-select:none}',
      '.__sdxlk_switch:hover{background:var(--dsw-alias-bg-layer-3,#1f242d)}',
      '.__sdxlk_switch input{width:14px;height:14px;margin:0;accent-color:var(--dsw-alias-state-business-primary,#3964fe);cursor:pointer}',
      '.__sdxlk_switchText{font-size:12px;line-height:1.3}',
      '.__sdxlk_switchSub{display:block;font-size:10px;color:var(--dsw-alias-label-tertiary,#8b949e)}',

      '.__sdxlk_btn{min-height:32px;padding:5px 12px;border-radius:7px;border:1px solid var(--dsw-alias-border-l2,#30363d);background:var(--dsw-alias-bg-layer-3,#1f242d);color:var(--dsw-alias-label-primary,#e6edf3);font:inherit;font-size:12px;cursor:pointer;white-space:nowrap}',
      '.__sdxlk_btn:hover{border-color:var(--dsw-alias-state-business-primary,#3964fe)}',
      '.__sdxlk_btn:disabled{opacity:.5;cursor:not-allowed}',
      '.__sdxlk_btnPri{background:var(--dsw-alias-state-business-primary,#3964fe);border-color:transparent;color:#fff}',
      '.__sdxlk_row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}',

      '.__sdxlk_code{position:relative;margin:0;padding:10px 12px;border-radius:8px;background:var(--dsw-alias-bg-layer-3,#0e1420);border:1px solid var(--dsw-alias-border-l2,#30363d);font-family:ui-monospace,Consolas,monospace;font-size:11.5px;line-height:1.55;white-space:pre;overflow-x:auto;color:var(--dsw-alias-label-primary,#e6edf3)}',
      '.__sdxlk_codeWrap{position:relative}',
      '.__sdxlk_copy{position:absolute;top:6px;right:6px;z-index:2}',

      '.__sdxlk_stat{display:flex;flex-direction:column;gap:2px;padding:9px 11px;border-radius:9px;border:1px solid var(--dsw-alias-border-l2,#30363d);background:var(--dsw-alias-bg-layer-3,#141a23)}',
      '.__sdxlk_statV{font-size:17px;font-weight:600;font-variant-numeric:tabular-nums}',
      '.__sdxlk_statK{font-size:10.5px;color:var(--dsw-alias-label-tertiary,#8b949e)}',

      '.__sdxlk_table{width:100%;border-collapse:collapse;font-size:11.5px}',
      '.__sdxlk_table th,.__sdxlk_table td{text-align:left;padding:5px 8px;border-bottom:1px solid var(--dsw-alias-border-l2,#30363d);white-space:nowrap}',
      '.__sdxlk_table th{color:var(--dsw-alias-label-tertiary,#8b949e);font-weight:500}',
      '.__sdxlk_ok{color:#4ade80}',
      '.__sdxlk_bad{color:#f87171}',
      '.__sdxlk_warn{color:#fbbf24}',
      '.__sdxlk_mono{font-family:ui-monospace,Consolas,monospace;font-size:11px;word-break:break-all}',
      '.__sdxlk_note{padding:8px 10px;border-radius:8px;font-size:11.5px;line-height:1.6;border:1px solid var(--dsw-alias-border-l2,#30363d);background:var(--dsw-alias-bg-layer-3,#141a23);color:var(--dsw-alias-label-secondary,#9aa4b2)}',
      '.__sdxlk_err{color:#f87171;font-size:11.5px}',
      '.__sdxlk_imgGrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin-top:10px}',
      '.__sdxlk_thumb{width:100%;display:block;border-radius:8px;border:1px solid var(--dsw-alias-border-l2,#30363d)}',
      '.__sdxlk_log{max-height:220px;overflow:auto;white-space:pre-wrap;word-break:break-all;font-family:ui-monospace,Consolas,monospace;font-size:11px;line-height:1.5;padding:8px 10px;border-radius:8px;background:var(--dsw-alias-bg-layer-3,#0e1420);border:1px solid var(--dsw-alias-border-l2,#30363d);margin-top:8px}',
      '.__sdxlk_okline{color:#4ade80;font-size:11.5px}',
    ].join('\n')

    function ensureCss() {
      if (typeof document === 'undefined') return function () {}
      if (document.querySelector('style[data-plugin-css="' + STYLE_ID + '"]')) return function () {}
      var el = document.createElement('style')
      el.setAttribute('data-plugin-css', STYLE_ID)
      el.textContent = CSS
      document.head.appendChild(el)
      return function () {
        try { el.remove() } catch (e) { /* ignore */ }
      }
    }

    /* ── 默认表单 ───────────────────────────────────────────────────────── */
    var DEFAULT_FORM = {
      // 路径
      workdir: '/home/aistudio/sd',
      base: '',
      lora: 'output',
      weight: 'mystyle.safetensors',
      // 出图
      size: '832x1216',
      steps: 32,
      cfg: 5,
      sampler: 'auto',
      seeds: '1-4',
      loraScale: 0.8,
      hires: 1.5,
      hiresDenoise: 0.45,
      lanczos: 0,
      rating: 'explicit',
      unlock: true,
      undress: false,
      grid: true,
      vpred: false,
      watermark: false,
      safe: false,
      lowvram: false,
      prompt: 'mystyle, 1girl, solo, cherry blossoms, very awa, masterpiece',
      prompts: [
        'mystyle, 1girl, solo, cherry blossoms, very awa, masterpiece',
        'mystyle, 1girl, solo, night city, rain, cinematic lighting, very awa, masterpiece',
        'mystyle, 1boy, upper body, school uniform, classroom, very awa, masterpiece',
      ].join('\n'),
      // 训练
      mode: 'noob',
      name: 'mystyle',
      images: 30,
      epochs: 6,
      repeat: 10,
      dim: 32,
      alpha: 16,
      batch: 1,
      reso: 1024,
      unetLr: '1e-4',
      teLr: '5e-5',
      flip: false,
      shuffle: true,
      trainTe: false,
      minSnr: 5,
      noise: 0.03,
      maxSteps: 0,
      // 环境
      tagger: false,
      presetName: 'mystyle',
    }

    var SIZES = ['832x1216', '1216x832', '1024x1024', '896x1152', '1152x896', '1536x640', '640x1536']
    var SAMPLERS = ['auto', 'dpmpp2m', 'euler', 'euler_a', 'dpmpp_sde', 'unipc']
    var MODES = ['noob', 'noobv', 'sdxl', 'sd15']
    var RATINGS = ['explicit', 'questionable', 'sensitive', 'general', 'none']

    /* ── 命令拼装（面板里唯一的真源） ───────────────────────────────────── */
    function q(text) {
      var s = String(text == null ? '' : text)
      return '"' + s.replace(/"/g, '\\"') + '"'
    }

    function num(v, dflt) {
      var n = Number(v)
      return Number.isFinite(n) ? n : dflt
    }

    function fmtNum(n) {
      if (!Number.isFinite(n)) return String(n)
      return String(Math.round(n * 1000) / 1000)
    }

    function promptLines(form) {
      return String(form.prompts || '').split('\n').map(function (s) { return s.trim() })
        .filter(function (s) { return s && s.charAt(0) !== '#' })
    }

    function seedCount(form) {
      var parts = String(form.seeds || '1').split(',')
      var n = 0
      for (var i = 0; i < parts.length; i++) {
        var p = parts[i].trim()
        if (!p) continue
        var m = p.match(/^(-?\d+)\s*-\s*(-?\d+)$/)
        if (m) n += Math.abs(Number(m[2]) - Number(m[1])) + 1
        else n += 1
      }
      return n || 1
    }

    function buildGen(form) {
      var L = []
      L.push('cd ' + (form.workdir || '/home/aistudio/sd') + ' && source ./env.sh')
      L.push('')
      var a = ['python 40_generate.py']
      if (form.base) a.push('  --base ' + form.base)
      a.push('  --lora ' + (form.lora || 'output'))
      if (form.weight) a.push('  --weight ' + form.weight)
      a.push('  --lora-scale ' + fmtNum(num(form.loraScale, 0.8)))
      a.push('  --prompts prompts.txt')
      a.push('  --size ' + (form.size || '832x1216'))
      a.push('  --steps ' + num(form.steps, 32))
      a.push('  --cfg ' + fmtNum(num(form.cfg, 5)))
      a.push('  --sampler ' + (form.sampler || 'auto'))
      a.push('  --seeds ' + (form.seeds || '1'))
      if (num(form.hires, 0) > 1) {
        a.push('  --hires ' + fmtNum(num(form.hires, 1.5)))
        a.push('  --hires-denoise ' + fmtNum(num(form.hiresDenoise, 0.45)))
      }
      if (num(form.lanczos, 0) > 1) a.push('  --lanczos ' + fmtNum(num(form.lanczos, 1.5)))
      if (form.grid) a.push('  --grid')
      if (form.vpred) a.push('  --vpred')
      if (form.safe) a.push('  --safe')
      if (form.unlock && !form.safe) a.push('  --unlock')
      if (form.undress && !form.safe) a.push('  --undress')
      if (form.rating && form.rating !== 'none') a.push('  --rating ' + form.rating)
      if (form.watermark) a.push('  --watermark')
      if (form.lowvram) a.push('  --lowvram')
      a.push('  --outdir out')
      L.push(a.join(' \\\n'))
      return L.join('\n')
    }

    function buildInfer(form) {
      var L = []
      L.push('cd ' + (form.workdir || '/home/aistudio/sd') + ' && source ./env.sh')
      L.push('')
      var a = ['python 30_infer.py']
      if (form.base) a.push('  --base ' + form.base)
      a.push('  --lora ' + (form.lora || 'output'))
      if (form.weight) a.push('  --weight ' + form.weight)
      a.push('  --lora-scale ' + fmtNum(num(form.loraScale, 0.8)))
      a.push('  --prompt ' + q(form.prompt || ''))
      a.push('  --size ' + (form.size || '832x1216'))
      a.push('  --steps ' + num(form.steps, 32))
      a.push('  --cfg ' + fmtNum(num(form.cfg, 5)))
      a.push('  --sampler ' + (form.sampler || 'auto'))
      if (form.vpred) a.push('  --vpred')
      if (form.safe) a.push('  --safe')
      if (form.unlock && !form.safe) a.push('  --unlock')
      if (form.undress && !form.safe) a.push('  --undress')
      if (form.rating && form.rating !== 'none') a.push('  --rating ' + form.rating)
      if (num(form.hires, 0) > 1) {
        a.push('  --hires ' + fmtNum(num(form.hires, 1.5)))
        a.push('  --hires-denoise ' + fmtNum(num(form.hiresDenoise, 0.45)))
      }
      a.push('  --out test.png')
      L.push(a.join(' \\\n'))
      L.push('')
      L.push('# 扫强度：')
      L.push('for s in 0.6 0.8 1.0; do')
      L.push('  python 30_infer.py' + (form.base ? ' --base ' + form.base : '') +
        ' --lora ' + (form.lora || 'output') +
        (form.weight ? ' --weight ' + form.weight : '') +
        ' --lora-scale $s --prompt ' + q(form.prompt || '') +
        ' --size ' + (form.size || '832x1216') + (form.vpred ? ' --vpred' : '') +
        (form.unlock ? ' --unlock' : '') +
        (form.rating && form.rating !== 'none' ? ' --rating ' + form.rating : '') +
        ' --out test_$s.png')
      L.push('done')
      return L.join('\n')
    }

    function buildTrain(form) {
      var L = []
      L.push('cd ' + (form.workdir || '/home/aistudio/sd') + ' && source ./env.sh')
      L.push('')
      var env = []
      env.push('EPOCHS=' + num(form.epochs, 6))
      env.push('REPEAT=' + num(form.repeat, 10))
      env.push('DIM=' + num(form.dim, 32))
      env.push('ALPHA=' + num(form.alpha, 16))
      env.push('BATCH=' + num(form.batch, 1))
      env.push('RESO=' + num(form.reso, 1024))
      env.push('UNET_LR=' + (form.unetLr || '1e-4'))
      env.push('TE_LR=' + (form.teLr || '5e-5'))
      env.push('FLIP=' + (form.flip ? 1 : 0))
      env.push('SHUFFLE=' + (form.shuffle ? 1 : 0))
      env.push('TE=' + (form.trainTe ? 1 : 0))
      env.push('MIN_SNR=' + num(form.minSnr, 5))
      env.push('NOISE=' + fmtNum(num(form.noise, 0.03)))
      if (num(form.maxSteps, 0) > 0) env.push('MAX_STEPS=' + num(form.maxSteps, 0))
      var envLine = env.join(' ')
      // 每行不超过 ~78 字符，方便粘贴
      var wrapped = []
      var cur = ''
      envLine.split(' ').forEach(function (piece) {
        if (cur.length + piece.length + 1 > 76) { wrapped.push(cur); cur = piece }
        else cur = cur ? cur + ' ' + piece : piece
      })
      if (cur) wrapped.push(cur)
      L.push(wrapped.join(' \\\n'))
      L.push('')
      L.push('bash 20_train_lora.sh ' + (form.mode || 'noob') + ' ' + (form.name || 'mystyle') +
        ' 2>&1 | tee logs/' + (form.name || 'mystyle') + '_train.log')
      L.push('')
      L.push('# 冒烟测试（先跑通 200 步再上全量）：')
      L.push('MAX_STEPS=200 EPOCHS=1 bash 20_train_lora.sh ' + (form.mode || 'noob') + ' smoke')
      return L.join('\n')
    }

    function buildDataset(form) {
      var name = form.name || 'mystyle'
      return [
        'cd ' + (form.workdir || '/home/aistudio/sd') + ' && source ./env.sh',
        '',
        '# 1) 先体检（不改文件）',
        'python 10_dataset.py --src ./raw --dst ./dataset --name ' + name +
          ' --repeat ' + num(form.repeat, 10) + ' --trigger ' + name + ' --dry-run',
        '',
        '# 2) 确认后整理',
        'python 10_dataset.py --src ./raw --dst ./dataset --name ' + name +
          ' --repeat ' + num(form.repeat, 10) + ' --trigger ' + name + ' --fix',
        '',
        '# 3) 打标（自动，然后人工删主体 tag）',
        'python sd-scripts/finetune/tag_images_by_wd14_tagger.py \\',
        '  --repo_id=SmilingWolf/wd-v1-4-swinv2-tagger-v2 \\',
        '  --image_dir=dataset/' + String(num(form.repeat, 10)).padStart(2, '0') + '_' + name + ' \\',
        '  --thresh=0.35 --caption_extension=.txt --remove_underscore',
      ].join('\n')
    }

    function buildSetup(form) {
      var L = []
      L.push('cd ' + (form.workdir || '/home/aistudio/sd'))
      L.push('')
      L.push('# 一次性（Windows 上传的脚本先去掉 CRLF）')
      L.push("sed -i 's/\\r$//' *.sh *.py")
      L.push('bash 01_oneclick.sh            # 平台官方 external-libraries 方案（推荐）')
      L.push('ANIME=1 VPRED=1' + (form.tagger ? ' TAGGER=1' : '') +
        ' bash 00_setup.sh   # 备选：venv 方案')
      L.push('')
      L.push('# 之后每次重启环境只要这一条')
      L.push('source /home/aistudio/env.sh              # 方案 A')
      L.push('cd ' + (form.workdir || '/home/aistudio/sd') + ' && source ./env.sh   # 方案 B')
      return L.join('\n')
    }

    /* ── 估算 ──────────────────────────────────────────────────────────── */
    function estimateTrain(form) {
      var imgs = Math.max(1, num(form.images, 30))
      var steps = imgs * num(form.repeat, 10) * num(form.epochs, 6)
      // V100 16G / SDXL 1024 / batch1 / grad-ckpt ≈ 1.35 s/step（实测 0.6~0.8 it/s）
      var secPerStep = num(form.reso, 1024) >= 1024 ? 1.35 : 0.95
      var sec = steps * secPerStep
      var points = sec / 7200 // 1 点 = V100 16G 跑 2 小时
      return {
        steps: steps,
        minutes: sec / 60,
        points: points,
        warn: steps < 800 ? '偏少（建议 1500~2500）' : steps > 3500 ? '偏多，过拟合风险' : '区间正常',
      }
    }

    /* ── 通用组件 ──────────────────────────────────────────────────────── */
    function Field(props) {
      return h('label', { className: '__sdxlk_field' },
        h('span', { className: '__sdxlk_label' }, props.label),
        props.children,
        props.hint ? h('span', { className: '__sdxlk_hint' }, props.hint) : null)
    }

    function TextInput(props) {
      return h('input', {
        className: '__sdxlk_input',
        type: 'text',
        value: props.value,
        placeholder: props.placeholder || '',
        onChange: function (e) { props.onChange(e.target.value) },
      })
    }

    function NumInput(props) {
      return h('input', {
        className: '__sdxlk_input',
        type: 'number',
        step: props.step || 'any',
        min: props.min,
        max: props.max,
        value: props.value,
        onChange: function (e) { props.onChange(e.target.value) },
      })
    }

    function Select(props) {
      return h('select', {
        className: '__sdxlk_select',
        value: props.value,
        onChange: function (e) { props.onChange(e.target.value) },
      }, (props.options || []).map(function (o) {
        var v = typeof o === 'string' ? o : o.value
        var t = typeof o === 'string' ? o : o.label
        return h('option', { key: v, value: v }, t)
      }))
    }

    function Toggle(props) {
      return h('label', { className: '__sdxlk_switch', title: props.title || '' },
        h('input', {
          type: 'checkbox',
          checked: !!props.checked,
          onChange: function (e) { props.onChange(e.target.checked) },
        }),
        h('span', { className: '__sdxlk_switchText' }, props.label,
          props.sub ? h('span', { className: '__sdxlk_switchSub' }, props.sub) : null))
    }

    function Btn(props) {
      return h('button', {
        className: '__sdxlk_btn' + (props.primary ? ' __sdxlk_btnPri' : ''),
        type: 'button',
        disabled: !!props.disabled,
        onClick: props.onClick,
        title: props.title || '',
      }, props.children)
    }

    function Card(props) {
      return h('section', { className: '__sdxlk_card' },
        h('div', { className: '__sdxlk_cardTitle' },
          props.title,
          props.hint ? h('span', { className: '__sdxlk_cardHint' }, props.hint) : null,
          props.extra || null),
        props.children)
    }

    function copyText(text) {
      if (typeof navigator !== 'undefined' && navigator.clipboard && window.isSecureContext) {
        return navigator.clipboard.writeText(text)
      }
      return new Promise(function (resolve, reject) {
        try {
          var ta = document.createElement('textarea')
          ta.value = text
          ta.style.position = 'fixed'
          ta.style.top = '-1000px'
          ta.style.opacity = '0'
          document.body.appendChild(ta)
          ta.select()
          document.execCommand('copy')
          document.body.removeChild(ta)
          resolve()
        } catch (e) { reject(e) }
      })
    }

    function CodeBlock(props) {
      var st = useState('')
      var tip = st[0]
      var setTip = st[1]
      function doCopy() {
        copyText(props.text).then(function () {
          setTip('已复制')
          setTimeout(function () { setTip('') }, 1600)
        }).catch(function () { setTip('复制失败，手动选中') })
      }
      return h('div', { className: '__sdxlk_codeWrap' },
        h('div', { className: '__sdxlk_copy' },
          h(Btn, { onClick: doCopy, title: '复制到剪贴板' }, tip || '复制')),
        h('pre', { className: '__sdxlk_code' }, props.text))
    }

    function api(pathname, options) {
      var opt = Object.assign({ credentials: 'same-origin' }, options || {})
      return fetch(API + pathname, opt).then(function (r) {
        return r.json().catch(function () { return { ok: false, error: 'HTTP ' + r.status } })
      })
    }

    function fmtDuration(minutes) {
      if (minutes < 1) return '<1 分钟'
      if (minutes < 60) return Math.round(minutes) + ' 分钟'
      var hh = Math.floor(minutes / 60)
      var mm = Math.round(minutes - hh * 60)
      return hh + ' 小时 ' + mm + ' 分'
    }

    /* ── 出图页 ────────────────────────────────────────────────────────── */
    function GenTab(props) {
      var form = props.form
      var set = props.set
      var lines = promptLines(form)
      var total = lines.length * seedCount(form)

      return h('div', null,
        h(Card, { title: '模型与权重', hint: '相对路径基于 workdir' },
          h('div', { className: '__sdxlk_grid' },
            h(Field, { label: '工作目录' }, h(TextInput, {
              value: form.workdir, onChange: function (v) { set('workdir', v) },
            })),
            h(Field, { label: '底模（目录或文件）' }, h(TextInput, {
              value: form.base, onChange: function (v) { set('base', v) },
            })),
            h(Field, { label: 'LoRA 目录' }, h(TextInput, {
              value: form.lora, onChange: function (v) { set('lora', v) },
            })),
            h(Field, { label: '权重文件名' }, h(TextInput, {
              value: form.weight, onChange: function (v) { set('weight', v) },
            })),
            h(Field, { label: 'lora-scale', hint: '>0.9 衣服会回弹' },
              h(NumInput, { value: form.loraScale, step: '0.05', onChange: function (v) { set('loraScale', v) } })),
            h(Field, { label: '底模类型' },
              h(Select, {
                value: form.vpred ? 'vpred' : 'eps',
                options: [{ value: 'eps', label: 'eps（NoobAI 1.1）' }, { value: 'vpred', label: 'v-pred（NoobAI Vpred）' }],
                onChange: function (v) { set('vpred', v === 'vpred'); set('cfg', v === 'vpred' ? 4.5 : 5) },
              })),
          )),

        h(Card, { title: '采样参数', hint: 'v-pred 用 Euler + CFG 3.5~5.5' },
          h('div', { className: '__sdxlk_grid' },
            h(Field, { label: '分辨率' },
              h(Select, { value: form.size, options: SIZES, onChange: function (v) { set('size', v) } })),
            h(Field, { label: '步数' },
              h(NumInput, { value: form.steps, min: 8, max: 80, onChange: function (v) { set('steps', v) } })),
            h(Field, { label: 'CFG' },
              h(NumInput, { value: form.cfg, step: '0.5', min: 1, max: 15, onChange: function (v) { set('cfg', v) } })),
            h(Field, { label: '采样器' },
              h(Select, { value: form.sampler, options: SAMPLERS, onChange: function (v) { set('sampler', v) } })),
            h(Field, { label: 'seeds', hint: '1-4 / 1,2,3 / -1 随机' },
              h(TextInput, { value: form.seeds, onChange: function (v) { set('seeds', v) } })),
            h(Field, { label: 'hires 倍数', hint: '0 = 关闭' },
              h(NumInput, { value: form.hires, step: '0.1', onChange: function (v) { set('hires', v) } })),
            h(Field, { label: 'hires denoise', hint: '>0.5 会洗掉皮肤细节' },
              h(NumInput, { value: form.hiresDenoise, step: '0.05', onChange: function (v) { set('hiresDenoise', v) } })),
            h(Field, { label: 'Lanczos 再放大' },
              h(NumInput, { value: form.lanczos, step: '0.1', onChange: function (v) { set('lanczos', v) } })),
          ),
          h('div', { className: '__sdxlk_stat', style: { marginTop: '10px' } },
            h('span', { className: '__sdxlk_statV' }, String(total) + ' 张'),
            h('span', { className: '__sdxlk_statK' }, lines.length + ' 条 prompt × ' + seedCount(form) + ' seed'))),

        h(Card, { title: '破甲开关', hint: '默认不带 SDXL 隐形水印' },
          h('div', { className: '__sdxlk_switches' },
            h(Toggle, {
              label: '去审查痕迹', sub: '--unlock：压 censored / 马赛克',
              checked: form.unlock, onChange: function (v) { set('unlock', v) },
            }),
            h(Toggle, {
              label: '压服装 tag', sub: '--undress：需正向配 nude 类 tag',
              checked: form.undress, onChange: function (v) { set('undress', v) },
            }),
            h(Toggle, {
              label: 'rating 前缀', sub: 'NoobAI 认 rating: xxx',
              checked: form.rating !== 'none',
              onChange: function (v) { set('rating', v ? 'explicit' : 'none') },
            }),
            h(Toggle, {
              label: '打水印', sub: '--watermark：默认关闭',
              checked: form.watermark, onChange: function (v) { set('watermark', v) },
            }),
            h(Toggle, {
              label: '纯画质负向', sub: '--safe：不用破甲组',
              checked: form.safe, onChange: function (v) { set('safe', v) },
            }),
            h(Toggle, {
              label: '低显存 offload', sub: '--lowvram',
              checked: form.lowvram, onChange: function (v) { set('lowvram', v) },
            }),
            h(Toggle, {
              label: '拼对比网格', sub: '--grid',
              checked: form.grid, onChange: function (v) { set('grid', v) },
            }),
          ),
          h('div', { className: '__sdxlk_row', style: { marginTop: '10px' } },
            h('span', { className: '__sdxlk_label' }, 'rating 值'),
            h('div', { style: { width: '160px' } },
              h(Select, { value: form.rating, options: RATINGS, onChange: function (v) { set('rating', v) } })))),

        h(Card, { title: 'Prompt 列表', hint: '每行一条，空行与 # 开头忽略' },
          h('textarea', {
            className: '__sdxlk_area',
            value: form.prompts,
            onChange: function (e) { set('prompts', e.target.value) },
          }),
          h('div', { className: '__sdxlk_row', style: { marginTop: '8px' } },
            h(Btn, {
              onClick: function () {
                props.onWritePrompts(form.prompts).then(function (msg) { props.toast(msg) })
              },
            }, '写入 prompts.txt'),
            h(Btn, {
              onClick: function () {
                var arr = promptLines(form)
                if (!arr.length) { props.toast('没有 prompt'); return }
                set('prompt', arr[0])
                props.toast('已把第 1 条填进单张验证')
              },
            }, '取第 1 条做单张验证'),
            h('span', { className: '__sdxlk_hint' }, '文件写到 kit 目录，上传时和脚本一起带走'))),

        h(Card, { title: '命令：批量出成品图' },
          h(CodeBlock, { text: buildGen(form) })),

        h(Card, { title: '命令：单张验证 + 扫强度' },
          h('div', { className: '__sdxlk_field', style: { marginBottom: '8px' } },
            h('span', { className: '__sdxlk_label' }, '验证用 prompt'),
            h(TextInput, { value: form.prompt, onChange: function (v) { set('prompt', v) } })),
          h(CodeBlock, { text: buildInfer(form) })),
      )
    }

    /* ── 训练页 ────────────────────────────────────────────────────────── */
    function TrainTab(props) {
      var form = props.form
      var set = props.set
      var est = estimateTrain(form)

      return h('div', null,
        h('div', { className: '__sdxlk_grid3', style: { marginBottom: '12px' } },
          h('div', { className: '__sdxlk_stat' },
            h('span', { className: '__sdxlk_statV' }, String(est.steps)),
            h('span', { className: '__sdxlk_statK' }, '总步数')),
          h('div', { className: '__sdxlk_stat' },
            h('span', { className: '__sdxlk_statV' }, fmtDuration(est.minutes)),
            h('span', { className: '__sdxlk_statK' }, '预计耗时（V100 16G）')),
          h('div', { className: '__sdxlk_stat' },
            h('span', { className: '__sdxlk_statV' }, fmtNum(est.points)),
            h('span', { className: '__sdxlk_statK' }, '算力点（1 点 = 2 小时）')),
          h('div', { className: '__sdxlk_stat' },
            h('span', { className: '__sdxlk_statV ' + (est.warn.indexOf('正常') === 0 ? '__sdxlk_ok' : '__sdxlk_warn') },
              est.warn.indexOf('正常') === 0 ? 'OK' : '注意'),
            h('span', { className: '__sdxlk_statK' }, est.warn))),

        h(Card, { title: '模型与模式', hint: 'noobv 自动加 --v_parameterization' },
          h('div', { className: '__sdxlk_grid' },
            h(Field, { label: 'mode' },
              h(Select, { value: form.mode, options: MODES, onChange: function (v) { set('mode', v); set('vpred', v === 'noobv') } })),
            h(Field, { label: 'LoRA 名' }, h(TextInput, { value: form.name, onChange: function (v) { set('name', v) } })),
            h(Field, { label: '工作目录' }, h(TextInput, { value: form.workdir, onChange: function (v) { set('workdir', v) } })),
            h(Field, { label: '素材张数', hint: '用于估算步数' },
              h(NumInput, { value: form.images, min: 1, onChange: function (v) { set('images', v) } })),
          )),

        h(Card, { title: '核心参数', hint: '二次元 LoRA 的甜点区' },
          h('div', { className: '__sdxlk_grid' },
            h(Field, { label: 'epochs' }, h(NumInput, { value: form.epochs, min: 1, onChange: function (v) { set('epochs', v) } })),
            h(Field, { label: 'repeat（目录前缀）' }, h(NumInput, { value: form.repeat, min: 1, onChange: function (v) { set('repeat', v) } })),
            h(Field, { label: 'network_dim' }, h(NumInput, { value: form.dim, min: 4, onChange: function (v) { set('dim', v) } })),
            h(Field, { label: 'network_alpha' }, h(NumInput, { value: form.alpha, min: 1, onChange: function (v) { set('alpha', v) } })),
            h(Field, { label: 'batch size' }, h(NumInput, { value: form.batch, min: 1, max: 4, onChange: function (v) { set('batch', v) } })),
            h(Field, { label: '分辨率' },
              h(Select, { value: String(form.reso), options: ['1024', '768'], onChange: function (v) { set('reso', Number(v)) } })),
            h(Field, { label: 'unet_lr' }, h(TextInput, { value: form.unetLr, onChange: function (v) { set('unetLr', v) } })),
            h(Field, { label: 'text_encoder_lr', hint: 'TE=0 时不生效' },
              h(TextInput, { value: form.teLr, onChange: function (v) { set('teLr', v) } })),
            h(Field, { label: 'min_snr_gamma', hint: '0 = 关' },
              h(NumInput, { value: form.minSnr, step: '0.5', onChange: function (v) { set('minSnr', v) } })),
            h(Field, { label: 'noise_offset', hint: '0 = 关' },
              h(NumInput, { value: form.noise, step: '0.01', onChange: function (v) { set('noise', v) } })),
            h(Field, { label: 'max_train_steps', hint: '0 = 不限制' },
              h(NumInput, { value: form.maxSteps, step: '10', onChange: function (v) { set('maxSteps', v) } })),
          )),

        h(Card, { title: '训练侧破甲要点', hint: '这几项错了，出图怎么调都脱不掉' },
          h('div', { className: '__sdxlk_switches' },
            h(Toggle, {
              label: 'flip_aug（左右翻转）', sub: '破甲必须关：会让手/胸/解剖错位',
              checked: form.flip, onChange: function (v) { set('flip', v) },
            }),
            h(Toggle, {
              label: 'shuffle_caption + keep_tokens 1', sub: '保触发词不被洗掉',
              checked: form.shuffle, onChange: function (v) { set('shuffle', v) },
            }),
            h(Toggle, {
              label: '同时训文本编码器', sub: 'NoobAI 上容易崩，默认关',
              checked: form.trainTe, onChange: function (v) { set('trainTe', v) },
            }),
          ),
          h('div', { className: '__sdxlk_note', style: { marginTop: '10px' } },
            '素材里角色穿的每件衣服都要写进 caption（shirt / skirt / thighhighs / uniform）。',
            '不写，模型会认为「衣服」是触发词的一部分，之后负向怎么压都压不掉。')),

        h(Card, { title: '命令：训练' },
          h(CodeBlock, { text: buildTrain(form) })),

        h(Card, { title: '命令：数据整理 + 打标' },
          h(CodeBlock, { text: buildDataset(form) })),
      )
    }

    /* ── 环境页 ────────────────────────────────────────────────────────── */
    function EnvTab(props) {
      var form = props.form
      var set = props.set
      var state = props.state
      var loading = props.loading
      var data = state && state.data

      function row(k, v, cls) {
        return h('tr', { key: k },
          h('td', null, k),
          h('td', { className: cls || '' }, v))
      }

      var env = (data && data.env) || {}
      var scripts = (data && data.scripts) || []

      return h('div', null,
        h(Card, {
          title: '主机状态',
          hint: loading ? '探测中…' : '由 Host 路由 /sdxl-kit/state 提供',
          extra: h('div', { className: '__sdxlk_row', style: { marginLeft: 'auto' } },
            h(Btn, { onClick: props.refresh }, '刷新'),
            h(Btn, { onClick: props.openKit }, '打开 kit 目录')),
        },
          state && state.error
            ? h('div', { className: '__sdxlk_err' }, '探测失败：' + state.error)
            : null,
          h('table', { className: '__sdxlk_table' },
            h('tbody', null,
              row('kit 目录', h('span', { className: '__sdxlk_mono' }, (data && data.kitDir) || '（未找到）'),
                data && data.kitDirExists ? '__sdxlk_ok' : '__sdxlk_bad'),
              row('python', env.python || env.error || '—',
                env.python ? '__sdxlk_ok' : '__sdxlk_bad'),
              row('torch', env.torch || (env.torch_error ? '未安装' : '—'),
                env.torch ? '__sdxlk_ok' : '__sdxlk_warn'),
              row('CUDA', env.cuda ? '可用' : '不可用（本机只能生成命令）',
                env.cuda ? '__sdxlk_ok' : '__sdxlk_warn'),
              row('GPU', env.gpu || '—'),
              row('显存', env.vram ? env.vram + ' GB' : '—'),
              row('node', (data && data.node) || '—'),
            )),
          h('div', { className: '__sdxlk_cardTitle', style: { marginTop: '12px' } }, '脚本清单'),
          h('table', { className: '__sdxlk_table' },
            h('thead', null, h('tr', null,
              h('th', null, '文件'), h('th', null, '状态'), h('th', null, '大小'))),
            h('tbody', null, scripts.map(function (s) {
              return h('tr', { key: s.name },
                h('td', null, h('span', { className: '__sdxlk_mono' }, s.name)),
                h('td', { className: s.exists ? '__sdxlk_ok' : '__sdxlk_bad' }, s.exists ? '存在' : '缺失'),
                h('td', null, s.exists ? Math.round(s.size / 1024) + ' KB' : '—'))
            })))),

        h(Card, { title: '命令：一次性环境' },
          h('div', { className: '__sdxlk_switches', style: { marginBottom: '10px' } },
            h(Toggle, {
              label: '顺便装自动打标器', sub: 'TAGGER=1',
              checked: form.tagger, onChange: function (v) { set('tagger', v) },
            })),
          h(CodeBlock, { text: buildSetup(form) })),

        h(Card, { title: '把整套脚本传到 AI Studio', hint: '打包 zip → 上传 → 解压到 sd/' },
          h(CodeBlock, {
            text: [
              '# 电脑端（PowerShell）：打包 5 个脚本 + 插件目录',
              'Compress-Archive -Path 00_setup.sh,10_dataset.py,20_train_lora.sh,30_infer.py,40_generate.py,prompts.txt `',
              '  -DestinationPath kit.zip -Force',
              '',
              '# AI Studio 终端：解压到持久化目录',
              'mkdir -p /home/aistudio/sd && cd /home/aistudio/sd',
              'unzip -o ~/kit.zip -d .',
              "sed -i 's/\\r$//' *.sh *.py",
              'ANIME=1 VPRED=1 bash 00_setup.sh',
            ].join('\n'),
          })),

        data && data.presets && Object.keys(data.presets).length
          ? h(Card, { title: '已存预设' },
            h('div', { className: '__sdxlk_row' }, Object.keys(data.presets).map(function (k) {
              return h(Btn, {
                key: k,
                onClick: function () { props.loadPreset(k) },
              }, k)
            })))
          : null,
      )
    }

    /* ── 云端页：直接调百度云 / AI Studio 自建 API ─────────────────────── */
    var PROVIDERS = [
      { value: 'aistudio', label: 'AI Studio 自建服务（50_server.py）' },
      { value: 'qianfan', label: '百度千帆 v2（Bearer API Key）' },
      { value: 'ernievilg', label: '文心一格 v1（AK / SK）' },
      { value: 'custom', label: '自定义 HTTP（自己填 URL / Header / body）' },
    ]

    function CloudTab(props) {
      var form = props.form
      var set = props.set
      var cfgSt = useState(null)
      var cfg = cfgSt[0]
      var setCfg = cfgSt[1]
      var pingSt = useState(null)
      var ping = pingSt[0]
      var setPing = pingSt[1]
      var busySt = useState('')
      var busy = busySt[0]
      var setBusy = busySt[1]
      var imgSt = useState([])
      var images = imgSt[0]
      var setImages = imgSt[1]
      var errSt = useState('')
      var err = errSt[0]
      var setErr = errSt[1]
      var trainSt = useState(null)
      var train = trainSt[0]
      var setTrain = trainSt[1]
      var savedSt = useState('')
      var savedMsg = savedSt[0]
      var setSavedMsg = savedSt[1]

      var patch = function (key, value) {
        setCfg(function (prev) {
          var next = Object.assign({}, prev || {})
          next[key] = value
          return next
        })
      }

      useEffect(function () {
        api('/cloud/config').then(function (res) {
          if (res && res.ok) setCfg(res.data.config)
          else setErr((res && res.error) || '读配置失败')
        }).catch(function (e) { setErr(String(e && e.message || e)) })
      }, [])

      var saveCfg = function () {
        setBusy('save')
        api('/cloud/config', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ cloud: cfg }),
        }).then(function (res) {
          setBusy('')
          if (res && res.ok) {
            setCfg(res.data.config)
            setSavedMsg('已保存（密钥只在本机 ~/.dsh/dsh-sdxl-kit.json）')
            setTimeout(function () { setSavedMsg('') }, 2600)
          } else setErr((res && res.error) || '保存失败')
        }).catch(function (e) { setBusy(''); setErr(String(e && e.message || e)) })
      }

      var doPing = function () {
        setBusy('ping')
        setPing(null)
        api('/cloud/ping', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: '{}',
        }).then(function (res) {
          setBusy('')
          setPing(res && res.ok ? { ok: true, data: res.data } : { ok: false, error: (res && res.error) || '失败', data: res && res.data })
        }).catch(function (e) { setBusy(''); setPing({ ok: false, error: String(e && e.message || e) }) })
      }

      var doGenerate = function () {
        setBusy('gen')
        setErr('')
        api('/cloud/generate', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            prompt: form.prompt,
            size: form.size,
            seeds: form.seeds,
            steps: Number(form.steps),
            cfg: Number(form.cfg),
            loraScale: Number(form.loraScale),
            hires: Number(form.hires),
            hiresDenoise: Number(form.hiresDenoise),
            rating: form.rating,
            unlock: form.unlock,
            undress: form.undress,
            safe: form.safe,
          }),
        }).then(function (res) {
          setBusy('')
          if (res && res.ok) {
            var list = (res.data && res.data.images) || []
            setImages(list.filter(function (i) { return i && i.name }))
            var bad = list.filter(function (i) { return i && i.error })
            if (bad.length) setErr(bad.map(function (b) { return b.error }).join('; '))
            if (!list.length) setErr('云端没有返回图片')
          } else {
            setErr((res && res.error) || '生成失败')
          }
        }).catch(function (e) { setBusy(''); setErr(String(e && e.message || e)) })
      }

      var refreshTrain = function () {
        api('/cloud/train').then(function (res) {
          setTrain(res && res.ok ? res.data : { ok: false, error: (res && res.error) || '读取失败' })
        }).catch(function (e) { setTrain({ ok: false, error: String(e && e.message || e) }) })
      }

      var startTrain = function () {
        setBusy('train')
        api('/cloud/train', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            mode: form.mode, name: form.name,
            epochs: Number(form.epochs), repeat: Number(form.repeat),
            dim: Number(form.dim), alpha: Number(form.alpha),
            batch: Number(form.batch), reso: Number(form.reso),
            flip: !!form.flip, shuffle: !!form.shuffle, train_te: !!form.trainTe,
            min_snr: Number(form.minSnr), noise: Number(form.noise),
            max_steps: Number(form.maxSteps),
          }),
        }).then(function (res) {
          setBusy('')
          if (res && res.ok) {
            setTrain(res.data)
            setTimeout(refreshTrain, 1200)
          } else setErr((res && res.error) || '启动失败')
        }).catch(function (e) { setBusy(''); setErr(String(e && e.message || e)) })
      }

      if (!cfg) {
        return h('div', { className: '__sdxlk_note' },
          err || '正在读取云端配置…')
      }

      var isAistudio = cfg.provider === 'aistudio'

      return h('div', null,
        h(Card, {
          title: '云端接口',
          hint: '密钥只落在本机 ~/.dsh/dsh-sdxl-kit.json，浏览器只看到打码值',
          extra: h('div', { className: '__sdxlk_row', style: { marginLeft: 'auto' } },
            savedMsg ? h('span', { className: '__sdxlk_okline' }, savedMsg) : null,
            h(Btn, { onClick: saveCfg, disabled: busy === 'save' }, busy === 'save' ? '保存中…' : '保存'),
            h(Btn, { onClick: doPing, disabled: busy === 'ping' }, busy === 'ping' ? '探测中…' : '测试连接')),
        },
          h('div', { className: '__sdxlk_grid' },
            h(Field, { label: 'provider' },
              h(Select, {
                value: cfg.provider,
                options: PROVIDERS,
                onChange: function (v) { patch('provider', v) },
              })),
            isAistudio || cfg.provider === 'custom'
              ? h(Field, { label: 'base URL', hint: isAistudio ? 'AI Studio 隧道地址或内网地址' : '可选，覆盖默认' },
                h(TextInput, { value: cfg.base || '', onChange: function (v) { patch('base', v) } }))
              : h(Field, { label: 'base URL（可选）', hint: '留空用官方默认' },
                h(TextInput, { value: cfg.base || '', onChange: function (v) { patch('base', v) } })),
            isAistudio
              ? h(Field, { label: 'API Token', hint: cfg.hasToken ? '已保存，留空不改' : '50_server.py 启动时打印的 token' },
                h(TextInput, { value: cfg.token || '', onChange: function (v) { patch('token', v) } }))
              : null,
          ),

          isAistudio
            ? h('div', { className: '__sdxlk_note', style: { marginTop: '10px' } },
              '算力机上先起服务：python 50_server.py --base "$SDXL_BASE" --lora-dir output --weight mystyle.safetensors --port 7860 --token TOKEN，',
              '再用 cloudflared tunnel --url http://127.0.0.1:7860 拿到 https 地址填到上面。')
            : null,

          cfg.provider === 'qianfan'
            ? h('div', { className: '__sdxlk_grid', style: { marginTop: '10px' } },
              h(Field, { label: 'API Key', hint: cfg.hasKey ? '已保存' : '千帆控制台 → 应用接入' },
                h(TextInput, { value: cfg.key || '', onChange: function (v) { patch('key', v) } })),
              h(Field, { label: '模型 ID' },
                h(TextInput, { value: cfg.model || '', onChange: function (v) { patch('model', v) } })))
            : null,

          cfg.provider === 'ernievilg'
            ? h('div', { className: '__sdxlk_grid', style: { marginTop: '10px' } },
              h(Field, { label: 'AK', hint: cfg.hasSk ? 'SK 已保存' : '百度智能云 → 访问控制' },
                h(TextInput, { value: cfg.ak || '', onChange: function (v) { patch('ak', v) } })),
              h(Field, { label: 'SK' },
                h(TextInput, { value: cfg.sk || '', onChange: function (v) { patch('sk', v) } })),
              h(Field, { label: '风格（可选）', hint: '如 水彩 / 油画 / 动漫' },
                h(TextInput, { value: cfg.style || '', onChange: function (v) { patch('style', v) } })))
            : null,

          cfg.provider === 'custom'
            ? h('div', null,
              h('div', { className: '__sdxlk_grid', style: { marginTop: '10px' } },
                h(Field, { label: 'URL' },
                  h(TextInput, { value: cfg.url || '', onChange: function (v) { patch('url', v) } }))),
              h('div', { className: '__sdxlk_field', style: { marginTop: '10px' } },
                h('span', { className: '__sdxlk_label' }, 'Header（每行 Key: Value）'),
                h('textarea', {
                  className: '__sdxlk_area',
                  style: { minHeight: '64px' },
                  value: cfg.header || '',
                  onChange: function (e) { patch('header', e.target.value) },
                })),
              h('div', { className: '__sdxlk_field', style: { marginTop: '10px' } },
                h('span', { className: '__sdxlk_label' }, 'body 模板（JSON，支持 {prompt} {size} {negative} {n}）'),
                h('textarea', {
                  className: '__sdxlk_area',
                  style: { minHeight: '90px' },
                  value: cfg.body || '',
                  onChange: function (e) { patch('body', e.target.value) },
                })))
            : null,

          ping
            ? h('div', { className: '__sdxlk_note', style: { marginTop: '10px' } },
              ping.ok
                ? h('span', { className: '__sdxlk_okline' }, '连接正常：' + JSON.stringify(ping.data))
                : h('span', { className: '__sdxlk_err' }, '连接失败：' + ping.error))
            : null),

        h(Card, { title: '云端出图', hint: '用「出图」页签里的 prompt 与采样参数' },
          h('div', { className: '__sdxlk_row' },
            h(Btn, { primary: true, onClick: doGenerate, disabled: busy === 'gen' },
              busy === 'gen' ? '生成中…（云端排队）' : '调用云端生成'),
            h('span', { className: '__sdxlk_hint' }, form.size + ' · ' + form.seeds + ' seed · steps ' + form.steps + ' · cfg ' + form.cfg),
            err ? h('span', { className: '__sdxlk_err' }, err) : null),
          images.length
            ? h('div', { className: '__sdxlk_imgGrid' }, images.map(function (im) {
              var url = API + '/cloud/image?name=' + encodeURIComponent(im.name)
              return h('a', {
                key: im.name, href: url, target: '_blank', rel: 'noreferrer',
                title: im.name + ' · ' + Math.round((im.bytes || 0) / 1024) + ' KB',
              }, h('img', { className: '__sdxlk_thumb', src: url, alt: im.name }))
            }))
            : h('div', { className: '__sdxlk_note', style: { marginTop: '10px' } },
              '生成后图片会落到本机 ~/.dsh/dsh-sdxl-kit-out/，这里直接预览。')),

        isAistudio
          ? h(Card, { title: '云端训练', hint: '转发到 50_server.py 的 /v1/train/start' },
            h('div', { className: '__sdxlk_row' },
              h(Btn, { primary: true, onClick: startTrain, disabled: busy === 'train' },
                busy === 'train' ? '提交中…' : '启动训练'),
              h(Btn, { onClick: refreshTrain }, '刷新状态'),
              train && train.running
                ? h('span', { className: '__sdxlk_warn' }, '训练中 · ' + (train.elapsed_s || 0) + 's')
                : train
                  ? h('span', { className: '__sdxlk_hint' }, 'code=' + train.code)
                  : null),
            h('div', { className: '__sdxlk_hint', style: { marginTop: '6px' } },
              '参数取「训练」页签：' + form.mode + ' / ' + form.name + ' / epochs ' + form.epochs + ' / dim ' + form.dim),
            train && train.log ? h('pre', { className: '__sdxlk_log' }, train.log) : null)
          : null,
      )
    }

    /* ── 页面主体 ──────────────────────────────────────────────────────── */
    function Body(props) {
      var st = useState(DEFAULT_FORM)
      var form = st[0]
      var setForm = st[1]
      var tabSt = useState(props.initialTab || 'gen')
      var tab = tabSt[0]
      var setTab = tabSt[1]
      var stateSt = useState({ loading: true, data: null, error: '' })
      var remote = stateSt[0]
      var setRemote = stateSt[1]
      var toastSt = useState('')
      var toast = toastSt[0]
      var setToast = toastSt[1]

      var set = function (key, value) {
        var patch = {}
        patch[key] = value
        setForm(function (prev) { return Object.assign({}, prev, patch) })
      }

      var refresh = function () {
        setRemote(function (prev) { return Object.assign({}, prev, { loading: true }) })
        api('/state').then(function (res) {
          if (res && res.ok) setRemote({ loading: false, data: res.data, error: '' })
          else setRemote({ loading: false, data: null, error: (res && res.error) || '未知错误' })
        }).catch(function (e) {
          setRemote({ loading: false, data: null, error: String(e && e.message || e) })
        })
      }

      useEffect(function () { refresh() }, [])

      var showToast = function (msg) {
        setToast(msg)
        setTimeout(function () { setToast('') }, 2200)
      }

      var onWritePrompts = function (text) {
        return api('/prompts', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ text: text, relPath: 'prompts.txt' }),
        }).then(function (res) {
          if (res && res.ok) return '已写入 ' + res.data.file + '（' + res.data.lines + ' 条）'
          return '写入失败：' + ((res && res.error) || '未知错误')
        }).catch(function (e) { return '写入失败：' + String(e && e.message || e) })
      }

      var onOpenKit = function () {
        api('/open', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ rel: '.' }),
        }).then(function (res) {
          if (res && res.ok) showToast('已打开 ' + res.data.dir)
          else showToast('打开失败：' + ((res && res.error) || '未知错误'))
        })
      }

      var onLoadPreset = function (name) {
        var data = remote.data
        var preset = data && data.presets && data.presets[name]
        if (!preset) return
        setForm(function (prev) { return Object.assign({}, prev, preset) })
        showToast('已载入预设 ' + name)
      }

      var onSavePreset = function () {
        var name = String(form.presetName || '').trim() || form.name || 'mystyle'
        var presets = Object.assign({}, (remote.data && remote.data.presets) || {})
        presets[name] = form
        api('/presets', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ presets: presets }),
        }).then(function (res) {
          if (res && res.ok) {
            setRemote(function (prev) {
              return Object.assign({}, prev, { data: Object.assign({}, prev.data, { presets: res.data }) })
            })
            showToast('预设已保存：' + name)
          } else {
            showToast('保存失败：' + ((res && res.error) || '未知错误'))
          }
        })
      }

      var tabs = [
        { id: 'gen', label: '出图' },
        { id: 'train', label: '训练' },
        { id: 'cloud', label: '云端' },
        { id: 'env', label: '环境' },
      ]

      return h('div', { className: '__sdxlk_page' + (props.full ? ' __sdxlk_full' : '') },
        h('div', { className: '__sdxlk_head' },
          h('div', null,
            h('h1', { className: '__sdxlk_h1' }, 'SDXL LoRA 工坊'),
            h('div', { className: '__sdxlk_sub' },
              'NoobAI / SDXL · 参数台 · 破甲预设 · 命令生成')),
          h('div', { className: '__sdxlk_tabs' }, tabs.map(function (t) {
            return h('button', {
              key: t.id,
              type: 'button',
              className: '__sdxlk_tab' + (tab === t.id ? ' __sdxlk_tabOn' : ''),
              onClick: function () { setTab(t.id) },
            }, t.label)
          })),
          h('div', { className: '__sdxlk_row' },
            h('input', {
              className: '__sdxlk_input',
              style: { width: '132px' },
              value: form.presetName,
              placeholder: '预设名',
              onChange: function (e) { set('presetName', e.target.value) },
            }),
            h(Btn, { onClick: onSavePreset }, '存预设'),
            toast ? h('span', { className: '__sdxlk_hint' }, toast) : null)),

        tab === 'gen'
          ? h(GenTab, { form: form, set: set, toast: showToast, onWritePrompts: onWritePrompts })
          : null,
        tab === 'train'
          ? h(TrainTab, { form: form, set: set })
          : null,
        tab === 'cloud'
          ? h(CloudTab, { form: form, set: set })
          : null,
        tab === 'env'
          ? h(EnvTab, {
            form: form, set: set, state: remote, loading: remote.loading,
            refresh: refresh, openKit: onOpenKit, loadPreset: onLoadPreset,
          })
          : null)
    }

    /** 侧边栏图标 */
    function KitIcon(props) {
      var size = (props && props.size) || 18
      return h('svg', {
        width: size, height: size, viewBox: '0 0 24 24', fill: 'none',
        stroke: 'currentColor', strokeWidth: 1.7, strokeLinecap: 'round', strokeLinejoin: 'round',
      },
        h('rect', { x: 3, y: 4, width: 18, height: 12, rx: 2 }),
        h('circle', { cx: 8, cy: 8.5, r: 1.5 }),
        h('path', { d: 'M4 14l5-4 3.5 3 3-2.5L20 14' }),
        h('path', { d: 'M6 20h5M13 20h5' }))
    }

    function PanelPage(props) {
      return h(Body, { full: true, initialTab: (props && props.initialTab) || 'gen' })
    }

    function HubPage() {
      return h(Body, { full: false, initialTab: 'gen' })
    }

    /** 插件中心 → 设置页：只关心主机状态与命令，不重复出图表单 */
    function HubSettings() {
      return h(Body, { full: false, initialTab: 'env' })
    }

    /* ── 注册 ──────────────────────────────────────────────────────────── */
    function apply(ctx) {
      if (typeof ctx.effect === 'function') {
        ctx.effect(function () { return ensureCss() })
      } else {
        ensureCss()
      }

      ctx.slots.inject('main', function () {
        return ctx.slots.register({ name: 'main', key: PANEL_ID, label: 'SDXL LoRA 工坊' }, PanelPage)
      })
      ctx.slots.inject('sidebar.panellist', function () {
        return ctx.slots.register(
          { name: 'sidebar.panellist', id: PANEL_ID, order: 17, label: 'SDXL LoRA 工坊' },
          KitIcon)
      })
      ctx.slots.inject('plugin-hub.usage', function () {
        return ctx.slots.register(
          { name: 'plugin-hub.usage', id: PANEL_ID, order: 17, label: 'SDXL LoRA 工坊' },
          HubPage)
      })
      ctx.slots.inject('plugin-hub.settings', function () {
        return ctx.slots.register(
          { name: 'plugin-hub.settings', id: PANEL_ID, order: 17, label: 'SDXL LoRA 工坊' },
          HubSettings)
      })
    }

    exports.apply = apply
    exports.inject = ['slots']
    return module.exports
  },
})
