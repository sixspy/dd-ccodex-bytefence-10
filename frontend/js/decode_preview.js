import { bytesText, hexPreview } from "./format.js";

export const DecodePreview = {
  props: {
    preview: { type: Object, default: null },
    chunkBody: { type: String, default: "" },
    encoding: { type: String, default: "hex" },
  },
  emits: ["run-preview", "oneshot"],
  computed: {
    gate() {
      return (this.preview && this.preview.gate) || null;
    },
    gateBlocked() {
      if (!this.preview || !this.preview.ok) return false;
      if (this.preview.blocked === true) return true;
      return !!(this.gate && this.gate.passed === false);
    },
    gatePassed() {
      return !!(this.preview && this.preview.ok && this.gate && this.gate.passed === true);
    },
    gateReason() {
      if (!this.preview) return "";
      return this.preview.reason || (this.gate && this.gate.reason) || "";
    },
    registeredText() {
      const versions = (this.gate && this.gate.registered_versions) || [];
      return versions.length ? versions.map((v) => `v${v}`).join("、") : "（登记表为空）";
    },
    canOneshot() {
      // 已明确判为未登记阻断时禁用整包写入；其余情况由后端闸做最终强制。
      return !this.gateBlocked;
    },
  },
  methods: {
    bytesText,
    hexPreview,
    emitPreview() {
      this.$emit("run-preview");
    },
    emitOneshot() {
      this.$emit("oneshot");
    },
  },
  template: `
    <section class="desk-panel">
      <header class="panel-head">
        <h2>解码预览</h2>
        <p>先预览 TLV 树与提取记录，再决定整包写入或继续流式投喂；版本未登记一律不可交割。</p>
      </header>
      <div class="preview-actions">
        <button type="button" @click="emitPreview">刷新预览</button>
        <button type="button" class="ghost" :disabled="!canOneshot" @click="emitOneshot">整包一次写入</button>
        <span class="num">正文 {{ hexPreview(chunkBody, 64) }}</span>
      </div>
      <div v-if="preview" class="preview-body">
        <p v-if="!preview.ok" class="reject-line">拒解：{{ preview.reason }}（{{ bytesText(preview.byte_len || preview.raw_len) }}）</p>
        <template v-else>
          <div v-if="gateBlocked" class="gate-verdict gate-block" role="alert">
            <strong>［版本闸拒升］不可交割（甲路径）</strong>
            <p>{{ gateReason }}</p>
            <p class="gate-meta num">版本 v{{ preview.version }} 未登记 · 登记表现行：{{ registeredText }} · 闸判定 {{ gate.latency_ms }} ms（预算 {{ gate.budget_ms }} ms，{{ gate.within_budget ? "未越线" : "越线" }}）</p>
          </div>
          <div v-else-if="gatePassed" class="gate-verdict gate-pass">
            <strong>［版本已登记］可升正式记录</strong>
            <p>BF02 v{{ preview.version }} 在版本登记表（{{ registeredText }}），结构与版本双过闸。</p>
          </div>
          <p>版本 <span class="num" :class="{ 'version-unk': gateBlocked, 'version-reg': gatePassed }">{{ preview.version }}</span>
             · TLV {{ preview.tlv_count }} · 记录 {{ (preview.records || []).length }}
             <span v-if="gateBlocked" class="version-tag is-unk">未登记·禁升</span>
             <span v-else-if="gatePassed" class="version-tag is-reg">已登记</span>
          </p>
          <ul class="tree-list">
            <li v-for="(node, idx) in preview.tree || []" :key="idx">
              <span class="num">{{ node.label }}</span> len={{ node.len }}
              <pre v-if="node.json" class="json-block">{{ JSON.stringify(node.json, null, 2) }}</pre>
            </li>
          </ul>
        </template>
      </div>
      <p v-else class="muted">尚无预览结果</p>
    </section>
  `,
};
