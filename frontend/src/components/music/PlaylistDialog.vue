<script setup>
/** 歌单新建 / 重命名弹窗（复用站点的玻璃模态语言） */
import { nextTick, ref, watch } from 'vue'
import GlassButton from '../../components/vue-bits/GlassButton.vue'

const props = defineProps({
  open: { type: Boolean, default: false },
  title: { type: String, default: '新建歌单' },
  value: { type: String, default: '' },
  confirmText: { type: String, default: '保存' },
})
const emit = defineEmits(['save', 'close'])
const name = ref('')
const input = ref(null)

watch(() => props.open, async v => {
  if (!v) return
  name.value = props.value
  await nextTick()
  input.value?.focus()
  input.value?.select()
})
const submit = () => {
  const n = name.value.trim()
  if (!n) return
  emit('save', n)
}
</script>

<template>
  <div v-if="open" class="pl-dialog" @click.self="emit('close')">
    <form class="card" @submit.prevent="submit">
      <h3>{{ title }}</h3>
      <input ref="input" v-model="name" maxlength="40" placeholder="歌单名称" aria-label="歌单名称" />
      <div class="row">
        <GlassButton class="pl-cancel" :width="52" :height="28" :radius="9" @click="emit('close')">取消</GlassButton>
        <GlassButton class="pl-save" :width="64" :height="28" :radius="9"
                     :disabled="!name.trim()">{{ confirmText }}</GlassButton>
      </div>
    </form>
  </div>
</template>

<style scoped>
/* vue-bits GlassSurface 迁移（2026-12-08）：玻璃外观由组件承担，scoped 补墨色 */
.pl-save :deep(.gs-btn) { color: #dbe7ff; font-weight: 500; }
</style>
