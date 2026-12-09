<script setup>
/**
 * 主动交流设置（10 项，全部可改、立即生效）
 *
 * 入口在能量球/对话面板的齿轮，**不放 `/space/ai/config`** ——
 * 那里是"模型服务配置"（基础设施），这里是"助手怎么跟我相处"（个人偏好），
 * 层级完全不同：换模型不该影响要不要打招呼。
 *
 * 保存后立即生效：后端每次 `emit` / `prompt` 都现读设置，没有缓存，
 * 所以改完不需要重启；前端只需要把 `saved` 事件往上传，由 Dock 决定
 * 停止/恢复轮询（关掉总开关时）。
 */
import { computed, onMounted, ref } from 'vue'
import { api, errOf } from '../api/client'

const emit = defineEmits(['close', 'saved'])

const FREQ = [
  { key: 'quiet', label: '安静', hint: '只放行逾期与项目风险，最小间隔 4 分钟' },
  { key: 'normal', label: '正常', hint: '全部类型，最小间隔 90 秒' },
  { key: 'chatty', label: '活跃', hint: '全部类型，最小间隔 30 秒' },
]
const STYLES = [
  { key: 'concise', label: '简洁' },
  { key: 'friendly', label: '温和' },
  { key: 'playful', label: '轻松' },
]
const SWITCHES = [
  { key: 'proactive_enabled', label: '启用主动交流', hint: '总开关。关掉后不再产生任何主动消息' },
  { key: 'greeting_enabled', label: '主动问候', hint: '每次登录问候一次' },
  { key: 'task_reminders', label: '任务提醒', hint: '临期、逾期、今日计划、周报' },
  { key: 'project_risk_reminders', label: '项目风险提醒', hint: '进度落后、阶段停滞等高风险项' },
  { key: 'completion_feedback', label: '完成反馈', hint: '完成重要任务、结束一次专注时报一句' },
  { key: 'show_bubble', label: '显示气泡', hint: '关掉后仍然接收（会被标记已读），只是不弹出来' },
]

const loading = ref(true)
const saving = ref(false)
const error = ref('')
const form = ref(null)
const snapshot = ref('')

const dirty = computed(() => !!form.value && JSON.stringify(form.value) !== snapshot.value)
const dndOff = computed(() => !!form.value && form.value.dnd_start === form.value.dnd_end)

const load = async () => {
  loading.value = true
  const r = await api('/api/assistant/settings')
  loading.value = false
  if (!r.ok) { error.value = errOf(r.data, '读取设置失败'); return }
  form.value = { ...r.data.settings }
  snapshot.value = JSON.stringify(form.value)
}

const save = async () => {
  if (!dirty.value || saving.value) return
  saving.value = true
  error.value = ''
  const r = await api('/api/assistant/settings', {
    method: 'PUT', body: JSON.stringify(form.value),
  })
  saving.value = false
  if (!r.ok) { error.value = errOf(r.data, '保存失败'); return }
  form.value = { ...r.data.settings }
  snapshot.value = JSON.stringify(form.value)
  emit('saved', r.data.settings)
}

const toggle = (key, value) => { form.value[key] = value ? 1 : 0 }
const reset = () => { form.value = JSON.parse(snapshot.value) }

onMounted(load)
</script>

<template>
  <div class="as-settings">
    <header class="as-head">
      <div>
        <h3>主动交流设置</h3>
        <p class="as-sub">改完点保存立即生效，不需要重启</p>
      </div>
      <button type="button" class="as-icon" title="关闭" @click="emit('close')">×</button>
    </header>

    <p v-if="loading" class="as-hint">正在读取设置…</p>
    <template v-else-if="form">
      <div class="as-body">
        <section v-for="s in SWITCHES" :key="s.key" class="as-row">
          <div class="as-row-text">
            <b>{{ s.label }}</b>
            <span class="as-hint">{{ s.hint }}</span>
          </div>
          <button type="button" class="as-switch" :class="{ on: !!form[s.key] }"
                  role="switch" :aria-checked="!!form[s.key]"
                  @click="toggle(s.key, !form[s.key])">
            <span class="as-knob"></span>
          </button>
        </section>

        <section class="as-row col">
          <b>提醒频率</b>
          <div class="as-seg">
            <button v-for="f in FREQ" :key="f.key" type="button"
                    :class="{ on: form.frequency === f.key }"
                    @click="form.frequency = f.key">{{ f.label }}</button>
          </div>
          <span class="as-hint">{{ (FREQ.find(f => f.key === form.frequency) || {}).hint }}</span>
        </section>

        <section class="as-row col">
          <b>免打扰时段</b>
          <div class="as-dnd">
            <input type="time" v-model="form.dnd_start" aria-label="免打扰开始" />
            <span>至</span>
            <input type="time" v-model="form.dnd_end" aria-label="免打扰结束" />
          </div>
          <span class="as-hint" :class="{ warn: dndOff }">
            {{ dndOff ? '起止相同 = 不启用免打扰（不会全天静音）'
                      : '可跨日，例如 23:00 至 07:00；此区间内不投递，事件保留到时段结束' }}
          </span>
        </section>

        <section class="as-row col">
          <b>回复风格</b>
          <div class="as-seg">
            <button v-for="s in STYLES" :key="s.key" type="button"
                    :class="{ on: form.reply_style === s.key }"
                    @click="form.reply_style = s.key">{{ s.label }}</button>
          </div>
          <span class="as-hint">只影响语气与篇幅，不影响事实与数字的准确要求</span>
        </section>
      </div>

      <p v-if="error" class="as-error">{{ error }}</p>

      <footer class="as-foot">
        <span v-if="dirty" class="as-dirty">有未保存的修改</span>
        <span v-else class="as-hint">已是最新</span>
        <div class="as-ops">
          <button type="button" class="g-btn--sm" :disabled="!dirty || saving" @click="reset">撤销</button>
          <button type="button" class="g-btn--sm g-btn--primary"
                  :disabled="!dirty || saving" @click="save">
            {{ saving ? '保存中…' : '保存' }}
          </button>
        </div>
      </footer>
    </template>
  </div>
</template>

<style scoped>
.as-settings { display: flex; flex-direction: column; height: 100%; min-height: 0; }
.as-head {
  display: flex; align-items: flex-start; justify-content: space-between; gap: 10px;
  padding: 12px 14px 10px; border-bottom: 1px solid var(--hairline);
}
.as-head h3 { margin: 0; font-size: 13.5px; font-weight: 600; color: var(--ink); }
.as-sub { margin: 3px 0 0; font-size: 10.5px; color: var(--ink-3); }
.as-icon {
  width: 22px; height: 22px; flex: none; border: 1px solid transparent; border-radius: 7px;
  background: none; color: var(--ink-3); font-size: 15px; line-height: 1; cursor: pointer;
}
.as-icon:hover { background: var(--gbtn-bg-soft); border-color: var(--hairline); }

.as-body { flex: 1; min-height: 0; overflow-y: auto; padding: 8px 14px 4px; overscroll-behavior: contain; }
/* 细滚动条：内容超出时给个可见提示，否则"回复风格"被折叠到下面时像被裁切 */
.as-body::-webkit-scrollbar { width: 6px; }
.as-body::-webkit-scrollbar-thumb { background: var(--hairline-strong); border-radius: 999px; }
.as-body::-webkit-scrollbar-track { background: transparent; }
.as-body { scrollbar-width: thin; scrollbar-color: var(--hairline-strong) transparent; }
.as-row {
  display: flex; align-items: center; justify-content: space-between; gap: 10px;
  padding: 9px 0; border-bottom: 1px solid var(--hairline);
}
.as-row:last-child { border-bottom: none; }
.as-row.col { display: block; }
.as-row.col b { display: block; margin-bottom: 7px; font-size: 12.5px; color: var(--ink); }
.as-row.b > b, .as-row-text b { display: block; font-size: 12.5px; font-weight: 500; color: var(--ink); }
.as-row-text { min-width: 0; }
.as-hint { display: block; margin-top: 2px; font-size: 10.5px; line-height: 1.5; color: var(--ink-3); }
.as-hint.warn { color: var(--warn); }

.as-switch {
  position: relative; flex: none; width: 38px; height: 22px; padding: 0;
  border: none; border-radius: 999px; cursor: pointer;
  background: var(--gbtn-bg); box-shadow: var(--gbtn-rim);
  transition: background .15s;
}
.as-switch.on { background: var(--accent); box-shadow: none; }
.as-knob {
  position: absolute; top: 3px; left: 3px; width: 16px; height: 16px; border-radius: 50%;
  background: var(--surface-raised); box-shadow: 0 1px 2px rgba(0, 0, 0, .2);
  transition: transform .18s var(--ease);
}
.as-switch.on .as-knob { transform: translateX(16px); }

.as-seg { display: inline-flex; gap: 4px; }
.as-seg button {
  padding: 5px 12px; border: 1px solid var(--hairline); border-radius: 8px;
  background: var(--gbtn-bg); color: var(--ink-3); font-size: 12px; cursor: pointer;
}
.as-seg button.on { border-color: var(--accent); color: var(--accent); background: var(--gbtn-tint-accent); }

.as-dnd { display: flex; align-items: center; gap: 8px; }
.as-dnd span { font-size: 11.5px; color: var(--ink-3); }
.as-dnd input {
  padding: 5px 8px; border: 1px solid var(--hairline); border-radius: 8px;
  background: var(--glass-bg-strong); color: var(--ink); font-size: 12px;
}

.as-error {
  margin: 0 14px 8px; padding: 7px 10px; border-radius: 8px; font-size: 11.5px;
  color: var(--danger); background: color-mix(in srgb, var(--danger) 10%, transparent);
  border: 1px solid color-mix(in srgb, var(--danger) 35%, var(--hairline));
}

.as-foot {
  display: flex; align-items: center; justify-content: space-between; gap: 10px;
  padding: 10px 14px; border-top: 1px solid var(--hairline);
}
.as-dirty { font-size: 11.5px; color: var(--warn); }
.as-ops { display: flex; gap: 8px; }
</style>
