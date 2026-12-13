<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api'

const route = useRoute()
const router = useRouter()
const stages = ['现在做', '以后再说', '已放弃']
const types = ['重复', '互补', '冲突']

const idea = ref(null)
const sources = ref([])
const relations = ref([])
const similar = ref([])
const others = ref([])
const error = ref('')
const editing = ref(false)
const form = reactive({ title: '', summary: '', tags: '', premise: '', project_id: '' })
const target = ref('')
const type = ref('冲突')
const checks = ref({})
const checkError = ref('')
const rebinding = ref('')
const rebind = reactive({ message_id: '', quote: '', projectId: '', sessionId: '', charStart: '', charEnd: '' })
// 三态文案与任务页对齐：有效 / 原文已改动 / 失效；"暂无法核对"指检索服务没响应，不算失效
const checkText = { ok: '有效', drifted: '原文已改动', missing: '失效', unknown: '暂无法核对' }
const checkClass = { ok: 'state--ok', drifted: 'state--warn', missing: 'state--bad', unknown: 'state--muted' }
const checkHint = {
  drifted: '原文还在，但内容对不上了：这条结论可能要复核',
  missing: '已经找不到这条原文：请重新绑定或移除',
  unknown: '检索服务没有响应：稍后点「核对出处」再试',
}
// 需要动手处理的条数，只有失效和已改动算，暂无法核对不算
const todoCount = computed(() =>
  sources.value.filter((source) => ['drifted', 'missing'].includes(checks.value[source.message_id])).length,
)

async function load() {
  try {
    idea.value = await api.get(route.params.id)
    sources.value = await api.sources(route.params.id)
    relations.value = await api.relations(route.params.id)
    similar.value = await api.similar(route.params.id)
  } catch (e) {
    error.value = e.message
  }
}

function startEdit() {
  Object.assign(form, {
    title: idea.value.title,
    summary: idea.value.summary || '',
    tags: (idea.value.tags || []).join(','),
    premise: idea.value.premise || '',
    project_id: idea.value.project_id || '',
  })
  editing.value = true
}

async function save() {
  try {
    idea.value = await api.update(idea.value.idea_id, {
      ...form,
      tags: form.tags.split(/[,，]/).map((t) => t.trim()).filter(Boolean),
    })
    editing.value = false
  } catch (e) {
    error.value = e.message
  }
}

async function patch(changes) {
  try {
    idea.value = await api.update(idea.value.idea_id, changes)
  } catch (e) {
    error.value = e.message
  }
}

async function removeIdea() {
  if (!confirm(`删除「${idea.value.title}」？它的出处和关系也会一起删掉`)) return
  try {
    await api.remove(idea.value.idea_id)
    router.push('/ideas')
  } catch (e) {
    error.value = e.message
  }
}

async function removeSource(source) {
  try {
    await api.removeSource(idea.value.idea_id, source.message_id)
    sources.value = await api.sources(idea.value.idea_id)
  } catch (e) {
    error.value = e.message
  }
}

async function addRelation() {
  if (!target.value) {
    error.value = '先选一张卡片'
    return
  }
  try {
    await api.relate({ from_idea_id: idea.value.idea_id, to_idea_id: target.value, relation_type: type.value })
    target.value = ''
    relations.value = await api.relations(idea.value.idea_id)
  } catch (e) {
    error.value = e.message
  }
}

async function setRelation(rel, status) {
  try {
    await api.setRelation(rel.relation_id, status)
    relations.value = await api.relations(idea.value.idea_id)
  } catch (e) {
    error.value = e.message
  }
}

// 相似度仅作提示，是否标记重复由人工判断
async function markDuplicate(item) {
  await markRelation(item, '重复')
}

async function markRelation(item, relationType) {
  try {
    await api.relate({ from_idea_id: idea.value.idea_id, to_idea_id: item.idea_id, relation_type: relationType })
    relations.value = await api.relations(idea.value.idea_id)
    similar.value = similar.value.filter((s) => s.idea_id !== item.idea_id)
  } catch (e) {
    error.value = e.message
  }
}

// 有坐标时请求第二部分生成跳转地址，无坐标只显示原文
async function backToQuote(source) {
  if (!source.ref) return
  try {
    const { link } = await api.sourceLink(source.ref)
    window.open(link, '_blank')
  } catch (e) {
    error.value = e.message
  }
}

// 向第二部分批量核对出处，结果按 message_id 记下来
async function checkAll() {
  checkError.value = ''
  try {
    const rows = await api.checkSources(idea.value.idea_id)
    checks.value = Object.fromEntries(rows.map((row) => [row.message_id, row.status]))
  } catch (e) {
    checkError.value = e.message
  }
}

function startRebind(source) {
  rebinding.value = source.message_id
  const ref = source.ref || {}
  Object.assign(rebind, {
    message_id: source.message_id,
    quote: source.quote || '',
    projectId: ref.projectId || idea.value.project_id || '',
    sessionId: ref.sessionId || '',
    charStart: ref.charStart ?? '',
    charEnd: ref.charEnd ?? '',
  })
}

async function saveRebind(oldId) {
  const quote = rebind.quote.trim()
  if (!quote) {
    error.value = '原文片段不能为空'
    return
  }
  // 填了会话编号才带坐标，否则只存原文
  const ref = rebind.sessionId.trim()
    ? {
        projectId: rebind.projectId.trim(),
        sessionId: rebind.sessionId.trim(),
        messageId: rebind.message_id.trim() || oldId,
        charStart: rebind.charStart === '' ? null : Number(rebind.charStart),
        charEnd: rebind.charEnd === '' ? null : Number(rebind.charEnd),
        snippet: quote,
      }
    : null
  try {
    await api.updateSource(idea.value.idea_id, oldId, {
      message_id: rebind.message_id.trim() || oldId,
      quote,
      ref,
    })
    rebinding.value = ''
    sources.value = await api.sources(idea.value.idea_id)
  } catch (e) {
    error.value = e.message
  }
}

onMounted(async () => {
  await load()
  try {
    const all = await api.list('')
    others.value = all.filter((item) => item.idea_id !== route.params.id)
  } catch (e) {
    error.value = e.message
  }
})
</script>

<template>
  <main class="page">
    <RouterLink to="/ideas">← 返回列表</RouterLink>
    <p v-if="error" class="error">{{ error }}</p>

    <template v-if="idea">
      <div class="head">
        <h1>{{ idea.title }}</h1>
        <button type="button" class="star" :class="{ on: idea.favorite }"
                @click="patch({ favorite: !idea.favorite })">
          {{ idea.favorite ? '★' : '☆' }}
        </button>
      </div>

      <template v-if="!editing">
        <p>{{ idea.summary || '（还没有说明）' }}</p>
        <p class="premise">前提：{{ idea.premise || '未填' }}</p>
        <p class="hint">项目：{{ idea.project_id || '未归属项目' }}</p>
        <p v-if="idea.tags.length" class="tags">
          <span v-for="tag in idea.tags" :key="tag">{{ tag }}</span>
        </p>
        <div class="bar">
          <select :value="idea.stage" @change="patch({ stage: $event.target.value })">
            <option v-for="stage in stages" :key="stage" :value="stage">{{ stage }}</option>
          </select>
          <button type="button" class="plain" @click="startEdit">编辑</button>
          <button type="button" class="danger" @click="removeIdea">删除</button>
        </div>
      </template>

      <form v-else class="card edit" @submit.prevent="save">
        <input v-model="form.title" placeholder="标题" maxlength="200" />
        <input v-model="form.summary" placeholder="一句话说明" />
        <input v-model="form.tags" placeholder="标签，逗号分隔" />
        <input v-model="form.premise" placeholder="适用条件" />
        <input v-model="form.project_id" placeholder="项目编号，留空＝不绑定项目" />
        <div class="bar">
          <button type="submit">保存更改</button>
          <button type="button" class="plain" @click="editing = false">取消</button>
        </div>
      </form>

      <div class="row">
        <h2>出处</h2>
        <button type="button" class="plain" @click="checkAll">核对出处</button>
      </div>
      <p v-if="checkError" class="error">{{ checkError }}</p>
      <p v-else-if="todoCount" class="todo">有 {{ todoCount }} 条出处需要处理，标黄的先复核结论，标红的重新绑定或移除。</p>
      <p v-if="!sources.length" class="hint">暂无出处。</p>
      <ul class="list">
        <li v-for="source in sources" :key="source.message_id" class="card"
            :class="{
              'src--warn': checks[source.message_id] === 'drifted',
              'src--bad': checks[source.message_id] === 'missing',
              'src--muted': checks[source.message_id] === 'unknown',
            }">
          <div class="row">
            <strong>{{ source.message_id }}</strong>
            <span v-if="checks[source.message_id]" class="state" :class="checkClass[checks[source.message_id]]">
              {{ checkText[checks[source.message_id]] }}
            </span>
            <span v-if="source.source_ref && !source.ref" class="hint">{{ source.source_ref }}</span>
            <span v-else-if="source.ref" class="hint">
              会话 {{ source.ref.sessionId }} · 第 {{ source.ref.charStart }}–{{ source.ref.charEnd }} 字
            </span>
          </div>
          <p v-if="source.quote" class="quote">“{{ source.quote }}”</p>
          <p v-if="checkHint[checks[source.message_id]]" class="state-hint">
            {{ checkHint[checks[source.message_id]] }}
          </p>
          <div class="bar">
            <button type="button" class="plain" :disabled="!source.ref"
                    :title="source.ref ? '跳到原文那一句' : '这条出处没存坐标，跳不回去'"
                    @click="backToQuote(source)">回到原话</button>
            <button type="button" class="plain" @click="startRebind(source)">重新绑定</button>
            <button type="button" class="danger" @click="removeSource(source)">移除出处</button>
          </div>
          <form v-if="rebinding === source.message_id" class="rebind" @submit.prevent="saveRebind(source.message_id)">
            <p class="hint">把这条出处指到另一条消息，或补上坐标。填了会话编号才会记住坐标。</p>
            <input v-model="rebind.message_id" placeholder="消息编号" />
            <input v-model="rebind.quote" placeholder="原文片段" />
            <input v-model="rebind.projectId" placeholder="项目编号" />
            <input v-model="rebind.sessionId" placeholder="会话编号（可以不填）" />
            <input v-model="rebind.charStart" placeholder="起始字" />
            <input v-model="rebind.charEnd" placeholder="结束字" />
            <div class="bar">
              <button type="submit">保存出处</button>
              <button type="button" class="plain" @click="rebinding = ''">取消</button>
            </div>
          </form>
        </li>
      </ul>

      <h2>可能重复</h2>
      <p class="hint">只在同一项目的卡片里比较。</p>
      <p v-if="!similar.length" class="hint">没有措辞接近的卡片。</p>
      <p v-else-if="similar[0].weak" class="hint">这张卡片没写说明，推荐可能不准。</p>
      <ul v-if="similar.length" class="list">
        <li v-for="item in similar" :key="item.idea_id" class="card">
          <div class="row">
            <RouterLink :to="'/ideas/' + item.idea_id">{{ item.title }}</RouterLink>
            <span class="score">{{ item.stage }} · {{ Math.round(item.score * 100) }}% 像</span>
          </div>
          <p v-if="item.negated" class="hint">两边说法里的否定词数量不同，可能是相反结论。</p>
          <div class="bar">
            <button type="button" class="plain" @click="markDuplicate(item)">标为重复</button>
            <button v-if="item.negated" type="button" class="plain"
                    @click="markRelation(item, '冲突')">标为冲突</button>
          </div>
        </li>
      </ul>

      <h2>关联卡片</h2>
      <p v-if="!relations.length" class="hint">还没有关联。</p>
      <ul class="list">
        <li v-for="rel in relations" :key="rel.relation_id" class="card"
            :class="{ warn: rel.status === '待确认' }">
          <div class="row">
            <RouterLink :to="'/ideas/' + (rel.from_idea_id === idea.idea_id ? rel.to_idea_id : rel.from_idea_id)">
              {{ rel.from_idea_id === idea.idea_id ? rel.to_title : rel.from_title }}
            </RouterLink>
            <span>{{ rel.relation_type }} · {{ rel.status }}</span>
          </div>
          <div class="bar">
            <template v-if="rel.status === '待确认'">
              <button type="button" @click="setRelation(rel, '已确认')">确认</button>
              <button type="button" class="plain" @click="setRelation(rel, '已拒绝')">拒绝</button>
            </template>
            <template v-else-if="rel.status === '已确认'">
              <button type="button" class="plain" @click="setRelation(rel, '待确认')">撤销确认</button>
              <button type="button" class="plain" @click="setRelation(rel, '已拒绝')">改判拒绝</button>
            </template>
            <template v-else>
              <button type="button" class="plain" @click="setRelation(rel, '已确认')">改判确认</button>
              <button type="button" class="plain" @click="setRelation(rel, '待确认')">恢复待确认</button>
            </template>
          </div>
        </li>
      </ul>

      <div class="bar">
        <select v-model="target">
          <option value="">选另一张卡片</option>
          <option v-for="other in others" :key="other.idea_id" :value="other.idea_id">{{ other.title }}</option>
        </select>
        <select v-model="type">
          <option v-for="item in types" :key="item" :value="item">{{ item }}</option>
        </select>
        <button type="button" class="plain" @click="addRelation">标记关系</button>
      </div>
    </template>
  </main>
</template>

<style scoped>
.head { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }
.head h1 { margin: 12px 0; font-size: 22px; }

.premise { color: #92400e; }
.bar { display: flex; gap: 8px; align-items: center; margin: 12px 0; flex-wrap: wrap; }
.row { display: flex; gap: 10px; align-items: center; justify-content: space-between; }

h2 { font-size: 16px; margin: 24px 0 8px; }
.list { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }
.quote { margin: 8px 0 0; color: #374151; background: #f9fafb; padding: 8px 10px; border-radius: 8px; }

.state { font-size: 12px; padding: 2px 6px; border-radius: 6px; color: #6b7280; background: #f3f4f6; }
.state--ok { color: #047857; background: #d1fae5; }
.state--warn { color: #b45309; background: #fef3c7; }
.state--bad { color: #b91c1c; background: #fee2e2; }
.state--muted { color: #6b7280; background: #f3f4f6; }
.src--warn { border-color: #fcd34d; background: #fffbeb; }
.src--bad { border-color: #fca5a5; background: #fef2f2; }
.src--muted { border-color: #e5e7eb; }
.state-hint { margin: 6px 0 0; font-size: 13px; color: #6b7280; }
.todo { margin: 0 0 8px; font-size: 13px; color: #92400e; }
.rebind { display: grid; gap: 8px; margin-top: 10px; padding-top: 10px; border-top: 1px dashed #e5e7eb; }
.score { color: #6b7280; font-size: 13px; white-space: nowrap; }
.edit { display: grid; gap: 10px; }
</style>
