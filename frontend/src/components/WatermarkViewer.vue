<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = withDefaults(
  defineProps<{
    text: string
    count?: number
  }>(),
  { count: 64 },
)

const root = ref<HTMLElement | null>(null)
const layer = ref<HTMLElement | null>(null)
let observer: MutationObserver | null = null
let rebuilding = false

function build() {
  const el = layer.value
  if (!el) return
  rebuilding = true
  el.innerHTML = ''
  for (let i = 0; i < props.count; i++) {
    const span = document.createElement('span')
    span.textContent = props.text || '智域灵枢 · 受控预览'
    el.appendChild(span)
  }
  rebuilding = false
}

function ensureLayer() {
  const host = root.value
  const el = layer.value
  if (!host || !el) return
  if (!el.isConnected) {
    host.appendChild(el)
    build()
  } else if (el.childElementCount < 8) {
    build()
  }
}

onMounted(() => {
  nextTick(build)
  observer = new MutationObserver(() => {
    if (rebuilding) return
    ensureLayer()
  })
  if (root.value) observer.observe(root.value, { childList: true, subtree: true })
  window.addEventListener('resize', build)
})

onBeforeUnmount(() => {
  observer?.disconnect()
  window.removeEventListener('resize', build)
})

watch(() => props.text, build)
</script>

<template>
  <div ref="root" class="relative overflow-hidden rounded-xl border border-line bg-white">
    <slot />
    <div
      ref="layer"
      class="wm-layer absolute inset-0 pointer-events-none select-none overflow-hidden z-20"
      aria-hidden="true"
    ></div>
  </div>
</template>

<style scoped>
.wm-layer {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 46px 24px;
  padding: 28px;
  align-content: flex-start;
}
.wm-layer :deep(span) {
  transform: rotate(-22deg);
  transform-origin: center;
  font-size: 11px;
  line-height: 1;
  white-space: nowrap;
  color: rgba(15, 23, 42, 0.13);
  letter-spacing: 0.04em;
  font-family: 'JetBrains Mono', ui-monospace, monospace;
}
</style>
