<script setup>
/**
 * SpaceAgents —— 智能体角色管理（S3 增量6）：persona CRUD。
 * 角色 = 系统提示词 + 工具子集；子集只与当前暴露集相交生效（UX/提示层，非权限层）。
 * 聊天侧在 AI 对话页顶栏选择绑定到会话（PUT /conversations/{cid}/persona）。
 */
import { ref, onMounted } from 'vue'
import { api, asList, errOf } from '../api/client'
import DataState from '../components/ui/DataState.vue'
import GlassButton from '../components/vue-bits/GlassButton.vue'
import { confirmAsk } from '../composables/useConfirm'

const personas = ref([])
const toolNames = ref([])
const state = ref('loading')
const note = ref('')
const showForm = ref(false)
const editingId = ref(0)
const form = ref({ name: '', system_prompt: '', tool_allowlist: [] })

const load = async () => {
  state.value = 'loading'
  const [r1, r2] = await Promise.all([api('/api/space/ai/personas'), api('/api/space/ai/personas/tools')])
  if (!r1.ok) { state.value = 'error'; note.value = errOf(r1.data, '加载失败'); return }
  personas.value = asList(r1.data)
  toolNames.value = asList(r2.ok ? r2.data : [])
  state.value = personas.value.length ? 'ok' : 'empty'
}

const openCreate = () => {
  editingId.value = 0
  form.value = { name: '', system_prompt: '', tool_allowlist: [] }
  showForm.value = true
}
const openEdit = p => {
  editingId.value = p.id
  form.value = {
    name: p.name,
    system_prompt: p.system_prompt,
    tool_allowlist: (p.tool_allowlist || '').split(',').filter(Boolean),
  }
  showForm.value = true
}
const toggleTool = t => {
  const i = form.value.tool_allowlist.indexOf(t)
  if (i >= 0) form.value.tool_allowlist.splice(i, 1)
  else form.value.tool_allowlist.push(t)
}
const save = async () => {
  if (!form.value.name.trim()) { note.value = '角色名必填'; return }
  const body = JSON.stringify({
    name: form.value.name.trim(),
    system_prompt: form.value.system_prompt,
    tool_allowlist: form.value.tool_allowlist.join(','),
  })
  const r = editingId.value
    ? await api('/api/space/ai/personas/' + editingId.value, { method: 'PUT', body })
    : await api('/api/space/ai/personas', { method: 'POST', body })
  if (!r.ok) { note.value = errOf(r.data, '保存失败'); return }
  showForm.value = false
  note.value = '已保存角色：' + form.value.name
  load()
}
const remove = async pr => {
  const okc = await confirmAsk('删除角色「' + pr.name + '」？已绑定该角色的会话会回到默认助手。')
  if (!okc) return
  const res = await api('/api/space/ai/personas/' + pr.id, { method: 'DELETE' })
  note.value = res.ok ? '已删除角色：' + pr.name : errOf(res.data, '删除失败')
  load()
}

onMounted(load)
</script>

<template>
  <section class="space-page agents-page">
    <header class="ag-head">
      <div>
        <h2>智能体角色</h2>
        <p class="ag-sub">给 AI 助手加可复用的角色设定：系统提示词 + 工具子集；在 AI 对话页顶栏绑定到会话生效。</p>
      </div>
      <GlassButton :width="108" :height="34" :radius="10" @click="openCreate">新建角色</GlassButton>
    </header>

    <DataState :state="state" empty-text="还没有角色，点「新建角色」给助手加一个分身。">
      <div v-if="showForm" class="ag-form">
        <input v-model="form.name" placeholder="角色名（必填，唯一）" class="ag-in" />
        <textarea v-model="form.system_prompt" rows="4" placeholder="系统提示词（选填，作为独立 system 消息前置）" class="ag-in ag-ta"></textarea>
        <div class="ag-tools">
          <span class="ag-tools-lb">工具子集（不勾 = 全部暴露工具）：</span>
          <label v-for="t in toolNames" :key="t" class="ag-tool">
            <input type="checkbox" :checked="form.tool_allowlist.includes(t)" @change="toggleTool(t)" />
            {{ t }}
          </label>
        </div>
        <div class="ag-form-acts">
          <GlassButton :width="88" :height="32" :radius="9" @click="save">保存</GlassButton>
          <GlassButton :width="88" :height="32" :radius="9" plain @click="showForm = false">取消</GlassButton>
        </div>
      </div>

      <ul class="ag-list">
        <li v-for="pr in personas" :key="pr.id" class="ag-row">
          <div class="ag-row-head">
            <b>{{ pr.name }}</b>
            <em class="g-tag" :class="pr.tool_allowlist ? 'p-important' : 'p-normal'">
              {{ pr.tool_allowlist ? pr.tool_allowlist.split(',').length + ' 个工具' : '全部工具' }}
            </em>
            <span class="ag-spacer"></span>
            <button type="button" data-plain class="ag-act" @click="openEdit(pr)">编辑</button>
            <button type="button" data-plain class="ag-act ag-del" @click="remove(pr)">删除</button>
          </div>
          <p v-if="pr.system_prompt" class="ag-prompt">{{ pr.system_prompt }}</p>
          <p v-else class="ag-prompt ag-empty">无系统提示词（仅工具子集生效）</p>
        </li>
      </ul>
    </DataState>

    <p v-if="note" class="ag-note">{{ note }}</p>
  </section>
</template>

<style scoped>
.agents-page { display: flex; flex-direction: column; gap: 14px; }
.ag-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
.ag-head h2 { margin: 0 0 4px; }
.ag-sub { margin: 0; color: rgba(232, 238, 252, .62); font-size: 12.5px; }
.ag-form { display: flex; flex-direction: column; gap: 8px; padding: 12px 14px; border: 1px solid rgba(255, 255, 255, .10); border-radius: 12px; background: rgba(30, 36, 52, .50); }
.ag-in { width: 100%; padding: 7px 10px; border: 1px solid rgba(255, 255, 255, .14); border-radius: 9px; background: rgba(15, 21, 34, .42); color: #e8eefc; font-size: 13px; }
.ag-ta { resize: vertical; font-family: inherit; }
.ag-tools { display: flex; flex-wrap: wrap; gap: 6px 10px; align-items: center; }
.ag-tools-lb { font-size: 12px; color: rgba(232, 238, 252, .62); }
.ag-tool { display: inline-flex; align-items: center; gap: 4px; font-size: 12px; color: rgba(232, 238, 252, .82); cursor: pointer; }
.ag-tool input { accent-color: #6a8ce0; }
.ag-form-acts { display: flex; gap: 8px; }
.ag-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 10px; }
.ag-row { padding: 12px 14px; border: 1px solid rgba(255, 255, 255, .10); border-radius: 12px; background: rgba(30, 36, 52, .50); }
.ag-row-head { display: flex; align-items: center; gap: 8px; }
.ag-row-head b { font-size: 14px; color: #e8eefc; }
.ag-spacer { flex: 1; }
.ag-act { padding: 3px 10px; border: 1px solid rgba(255, 255, 255, .16); border-radius: 8px; background: linear-gradient(180deg, rgba(255, 255, 255, .14), rgba(255, 255, 255, .05)); color: rgba(226, 236, 250, .82); font-size: 12px; cursor: pointer; }
.ag-act:hover { border-color: rgba(255, 255, 255, .30); }
.ag-del { color: rgba(255, 140, 140, .9); }
.ag-prompt { margin: 8px 0 0; font-size: 12.5px; color: rgba(232, 238, 252, .72); white-space: pre-wrap; }
.ag-empty { color: rgba(232, 238, 252, .40); }
.ag-note { margin: 0; font-size: 12.5px; color: rgba(232, 238, 252, .62); }
</style>
