<template>
  <div class="ruling-table-wrap">
    <table class="data-table ruling-table">
      <thead>
        <tr>
          <th>裁定</th>
          <th>关键词</th>
          <th>分句原文 / 命中上下文</th>
          <th>语境</th>
          <th>有效性</th>
          <th>计分</th>
          <th>裁定理由与依据</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="hit in hits" :key="hit['裁定编号'] + '-' + hit['起始偏移']">
          <td>{{ hit['裁定编号'] }}</td>
          <td><strong>{{ hit['关键词'] }}</strong></td>
          <td class="clause-cell">
            <div class="clause-text">{{ hit['分句原文'] }}</div>
            <div class="context-phrase">命中：{{ hit['命中上下文'] }}</div>
            <div class="offset">原文偏移 {{ hit['起始偏移'] }}–{{ hit['结束偏移'] }} · 分句{{ hit['分句序号'] }}</div>
          </td>
          <td>{{ hit['语境方向'] || '—' }}</td>
          <td>
            <span class="verdict" :class="hit['有效性'] === '有效' ? 'valid' : 'excluded'">
              {{ hit['有效性'] }}
            </span>
          </td>
          <td>{{ hit['计入分值'] ?? 0 }}</td>
          <td class="reason-cell">
            <div>{{ hit['裁定理由'] }}</div>
            <div v-if="hit['实际依据']" class="basis">
              依据 {{ hit['实际依据']['规则编号'] }} ·
              词库 {{ hit['实际依据']['词库裁定版本'] || '—' }}
            </div>
          </td>
        </tr>
        <tr v-if="!hits.length">
          <td colspan="7" class="empty-state">暂无命中裁定</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<script setup lang="ts">
defineProps<{ hits: Array<Record<string, any>> }>()
</script>

<style scoped>
.ruling-table-wrap {
  max-height: 46vh;
  overflow: auto;
  margin: 10px 0;
  border: 1px solid var(--border-color, #e3e6ee);
  border-radius: 8px;
}
.ruling-table {
  font-size: 12.5px;
}
.clause-cell {
  min-width: 180px;
}
.clause-text {
  font-weight: 600;
}
.context-phrase {
  color: #1d4ed8;
  margin-top: 2px;
}
.offset,
.basis {
  color: #8a90a2;
  font-size: 11.5px;
  margin-top: 2px;
}
.reason-cell {
  min-width: 260px;
  line-height: 1.5;
}
.verdict {
  display: inline-block;
  padding: 2px 10px;
  border-radius: 999px;
  font-weight: 700;
  white-space: nowrap;
}
.verdict.valid {
  background: #e7f6ec;
  color: #15803d;
}
.verdict.excluded {
  background: #fdecec;
  color: #b42318;
}
</style>
