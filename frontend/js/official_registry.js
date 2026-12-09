import { recordLine, shortTime } from "./format.js";

export const OfficialRegistry = {
  props: {
    records: { type: Array, default: () => [] },
    stats: { type: Object, default: null },
    summary: { type: Object, default: null },
    registryVersions: { type: Array, default: () => [] },
  },
  methods: {
    recordLine,
    shortTime,
    isRegisteredVersion(version) {
      return this.registryVersions.map(Number).includes(Number(version));
    },
  },
  template: `
    <section class="desk-panel">
      <header class="panel-head">
        <h2>正式记录册</h2>
        <p v-if="stats">共 {{ stats.record_total }} 条 · 在开会话 {{ stats.open_sessions }}</p>
        <p class="registry-note">升册口径（甲路径）：仅 BF02 版本登记表内版本可入册；未登记版本拒升，册内不得出现 v{{ registryVersions.join(' / v') || '—' }} 之外的容器版本。</p>
      </header>
      <div class="stats-row" v-if="summary">
        <span>本席官方 {{ summary.official_count }}</span>
        <span>拒收 {{ summary.reject_count }}</span>
        <span>隔离 {{ summary.isolated_count }}</span>
        <span>通过率 {{ summary.ratio_ok }}%</span>
      </div>
      <table class="registry-table">
        <thead><tr><th>记录</th><th>会话</th><th>容器版本</th><th>时间</th><th>摘要</th></tr></thead>
        <tbody>
          <tr v-for="r in records" :key="r.id" :class="{ 'row-version-unknown': !isRegisteredVersion(r.container_version) }">
            <td>{{ recordLine(r) }}</td>
            <td class="num">{{ r.session_code }}</td>
            <td class="num">
              <span :class="['version-tag', isRegisteredVersion(r.container_version) ? 'is-reg' : 'is-unk']">
                v{{ r.container_version }}{{ isRegisteredVersion(r.container_version) ? '·登记' : '·未登记' }}
              </span>
            </td>
            <td>{{ shortTime(r.decoded_at) }}</td>
            <td>{{ r.body_preview }}</td>
          </tr>
        </tbody>
      </table>
      <p v-if="!records.length" class="muted">正式册暂无记录</p>
    </section>
  `,
};
