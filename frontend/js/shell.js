import { request } from "./api.js";
import { buildCutBody } from "./cut_actions.js";
import { pairText } from "./format.js";
import { LoginPanel } from "./login_view.js";
import { IngestDesk } from "./ingest_desk.js";
import { DecodePreview } from "./decode_preview.js";
import { OfficialRegistry } from "./official_registry.js";
import { IsolateDesk } from "./isolate_desk.js";
import { StabilityBoard } from "./stability_board.js";
import { PendingStrip } from "./pending_strip.js";

const { createApp } = window.Vue;

const TOKEN_KEY = "fence_token";
const PROFILE_KEY = "fence_profile";

if (!window.Vue) {
  document.getElementById("app").textContent = "页面没能载入界面库";
} else {
  createApp({
    components: {
      LoginPanel,
      IngestDesk,
      DecodePreview,
      OfficialRegistry,
      IsolateDesk,
      StabilityBoard,
      PendingStrip,
    },
    data() {
      return {
        token: sessionStorage.getItem(TOKEN_KEY) || "",
        profile: JSON.parse(sessionStorage.getItem(PROFILE_KEY) || "null"),
        view: "ingest",
        sessions: [],
        sessionCode: "",
        sessionDetail: null,
        samples: [],
        records: [],
        recordStats: null,
        sessionSummary: null,
        drafts: [],
        draftBoard: null,
        buffers: [],
        perf: null,
        cutList: [],
        chunkBody: "",
        encoding: "hex",
        streamId: "ui-stream",
        lastIngest: null,
        preview: null,
        registryVersions: [],
        gateNotice: null,
        error: "",
        pendingText: "",
        loading: false,
      };
    },
    computed: {
      views() {
        return [
          { id: "ingest", label: "样本投喂台" },
          { id: "preview", label: "解码预览" },
          { id: "official", label: "正式记录册" },
          { id: "isolate", label: "隔离草稿台" },
          { id: "stability", label: "内存与稳定看板" },
        ];
      },
      currentSession() {
        return this.sessions.find((s) => s.session_code === this.sessionCode) || null;
      },
    },
    mounted() {
      if (this.token) {
        this.bootstrap();
      }
    },
    methods: {
      pairText,
      authGone(err) {
        return err && (err.message === "未登录" || err.message === "会话失效");
      },
      async onEnter(profile) {
        this.token = profile.token;
        this.profile = profile;
        sessionStorage.setItem(TOKEN_KEY, profile.token);
        sessionStorage.setItem(PROFILE_KEY, JSON.stringify(profile));
        this.error = "";
        await this.bootstrap();
      },
      async leave() {
        try {
          await request("/api/fence/session/leave", { method: "POST", token: this.token });
        } catch (_err) {
          /* ignore */
        }
        this.token = "";
        this.profile = null;
        sessionStorage.removeItem(TOKEN_KEY);
        sessionStorage.removeItem(PROFILE_KEY);
      },
      async bootstrap() {
        this.loading = true;
        try {
          const [sessions, samples, book, perf, stats, registry] = await Promise.all([
            request("/api/fence/sessions?open_only=true", { token: this.token }),
            request("/api/fence/samples", { token: this.token }),
            request("/api/fence/cuts", { token: this.token }),
            request("/api/fence/perf/snapshot", { token: this.token }),
            request("/api/fence/records/stats", { token: this.token }),
            request("/api/fence/version-registry", { token: this.token }),
          ]);
          this.sessions = sessions;
          this.samples = samples;
          this.cutList = book.cuts;
          this.perf = perf;
          this.recordStats = stats;
          this.registryVersions = (registry || []).map((item) => Number(item.version));
          if (!this.sessionCode && sessions.length) {
            this.sessionCode = sessions[0].session_code;
          }
          if (this.sessionCode) {
            await this.loadSession(this.sessionCode);
          }
        } catch (err) {
          this.error = err.message;
          if (this.authGone(err)) {
            this.token = "";
          }
        } finally {
          this.loading = false;
        }
      },
      async loadSession(code) {
        this.sessionCode = code;
        this.pendingText = "";
        try {
          const [summary, records, drafts, board, buffers] = await Promise.all([
            request(`/api/fence/sessions/${code}/summary`, { token: this.token }),
            request(`/api/fence/records?session_code=${encodeURIComponent(code)}`, { token: this.token }),
            request(`/api/fence/isolated?session_code=${encodeURIComponent(code)}`, { token: this.token }),
            request("/api/fence/isolated/board", { token: this.token }),
            request(`/api/fence/buffers?session_code=${encodeURIComponent(code)}`, { token: this.token }),
          ]);
          this.sessionSummary = summary;
          this.records = records;
          this.drafts = drafts;
          this.draftBoard = board;
          this.buffers = buffers;
          this.sessionDetail = this.sessions.find((s) => s.session_code === code) || null;
        } catch (err) {
          this.error = err.message;
        }
      },
      loadSample(s) {
        if (s.hex_preview) {
          this.chunkBody = s.hex_preview.replace(/\s/g, "");
        }
        this.pendingText = `已载入样本 ${s.sample_code}`;
      },
      async sendChunk(payload) {
        if (!this.sessionCode) {
          return;
        }
        this.pendingText = "投喂中…";
        try {
          const result = await request("/api/fence/ingest/chunk", {
            method: "POST",
            token: this.token,
            body: {
              session_code: this.sessionCode,
              stream_id: payload.stream_id,
              body: payload.body,
              encoding: payload.encoding,
            },
          });
          this.lastIngest = result;
          await this.loadSession(this.sessionCode);
          this.perf = await request("/api/fence/perf/snapshot", { token: this.token });
          const blocks = result.gate_blocks || [];
          if (blocks.length) {
            this.gateNotice = {
              blocked: true,
              title: "版本未登记禁升正式记录",
              detail: blocks.map((b) => b.reason).join("；"),
              version: blocks[0].version,
              registered: this.registryVersions,
              latency_ms: blocks[0].latency_ms,
              budget_ms: blocks[0].within_budget !== undefined ? 200 : null,
            };
            this.pendingText = `版本闸拒升 ${blocks.length} 帧，正式册新增 ${result.official_records || 0} 条`;
          } else {
            this.gateNotice = null;
            this.pendingText = `缓冲 ${result.buffer_len} 字节，结构帧 ${result.frames_ok}，写入记录 ${result.official_records || 0} 条`;
          }
        } catch (err) {
          this.pendingText = "";
          this.error = err.message;
        }
      },
      async runPreview() {
        if (!this.sessionCode || !this.chunkBody) {
          return;
        }
        this.preview = await request("/api/fence/decode/preview", {
          method: "POST",
          token: this.token,
          body: {
            session_code: this.sessionCode,
            body: this.chunkBody,
            encoding: this.encoding,
          },
        });
        if (this.preview.blocked) {
          this.gateNotice = {
            blocked: true,
            title: "解码预览·版本闸",
            detail: this.preview.reason,
            version: this.preview.version,
            registered: (this.preview.gate && this.preview.gate.registered_versions) || this.registryVersions,
            latency_ms: this.preview.gate && this.preview.gate.latency_ms,
            budget_ms: this.preview.gate && this.preview.gate.budget_ms,
          };
        } else if (this.preview.ok && this.preview.gate_passed) {
          this.gateNotice = null;
        }
      },
      async oneshot() {
        if (!this.sessionCode || !this.chunkBody) {
          return;
        }
        const result = await request("/api/fence/ingest/oneshot", {
          method: "POST",
          token: this.token,
          body: {
            session_code: this.sessionCode,
            body: this.chunkBody,
            encoding: this.encoding,
          },
        });
        await this.loadSession(this.sessionCode);
        if (result.blocked) {
          this.gateNotice = {
            blocked: true,
            title: "整包写入·版本闸拒升",
            detail: result.reason,
            version: result.version,
            registered: result.registered_versions || this.registryVersions,
            latency_ms: result.latency_ms,
            budget_ms: result.budget_ms,
          };
          this.pendingText = `拒升：${result.reason}`;
        } else {
          this.gateNotice = null;
          this.pendingText = result.ok ? "整包已写入正式册" : `拒写：${result.reason}`;
        }
      },
      async fireCut(cut) {
        const path = cut.path;
        const body = buildCutBody(cut.cut, this.sessionCode, this.streamId);
        const needAuth = cut.cut !== 15 || true;
        try {
          const res = await request(path, {
            method: "POST",
            body,
            token: needAuth ? this.token : undefined,
          });
          if (cut.cut === 10) {
            this.gateNotice = {
              blocked: res.blocked === true,
              title: res.title,
              detail: res.detail || res.reason || "切口返回",
              version: res.version,
              registered: res.registered_versions || this.registryVersions,
              latency_ms: res.latency_ms,
              budget_ms: res.budget_ms,
            };
            this.pendingText = res.detail || "切口待写";
          } else {
            this.pendingText = res.detail || "切口待写";
          }
        } catch (err) {
          this.error = err.message;
        }
      },
    },
    template: `
      <login-panel v-if="!token" @enter="onEnter" />
      <div v-else class="workspace">
        <header class="topbar">
          <div class="brand">畸形字节流对抗编解码台</div>
          <nav class="tabs">
            <button
              v-for="tab in views"
              :key="tab.id"
              type="button"
              :class="{ active: view === tab.id }"
              @click="view = tab.id"
            >{{ tab.label }}</button>
          </nav>
          <div class="run-pick">
            <label>会话
              <select :value="sessionCode" @change="loadSession($event.target.value)">
                <option v-for="s in sessions" :key="s.session_code" :value="s.session_code">
                  {{ s.session_code }} · {{ s.label }}
                </option>
              </select>
            </label>
            <span class="operator">{{ profile?.display_name }}</span>
            <button type="button" class="ghost" @click="leave">退出</button>
          </div>
        </header>
        <p class="error-line" v-if="error">{{ error }}</p>
        <div v-if="gateNotice" :class="['gate-notice', gateNotice.blocked ? 'is-block' : 'is-pass']" role="alert">
          <div class="gate-notice-head">
            <strong>{{ gateNotice.blocked ? '［版本闸拒升］' : '［版本闸放行］' }} · {{ gateNotice.title }}</strong>
            <button type="button" class="ghost mini-btn" @click="gateNotice = null">关闭</button>
          </div>
          <p class="gate-notice-detail">{{ gateNotice.detail }}</p>
          <p class="num gate-notice-meta" v-if="gateNotice.version != null">
            容器版本 v{{ gateNotice.version }} · 已登记 {{ (gateNotice.registered || []).map((v) => 'v' + v).join('、') || '—' }}
            <template v-if="gateNotice.latency_ms != null"> · 拒升耗时 {{ Number(gateNotice.latency_ms).toFixed(2) }} ms<span v-if="gateNotice.budget_ms"> / 预算 {{ gateNotice.budget_ms }} ms</span></template>
          </p>
        </div>
        <pending-strip :text="pendingText" :cuts="cutList" />
        <main class="main-stage" v-show="!loading">
          <ingest-desk
            v-show="view === 'ingest'"
            :session="currentSession"
            :samples="samples"
            :buffers="buffers"
            :last-ingest="lastIngest"
            v-model:chunkBody="chunkBody"
            v-model:encoding="encoding"
            v-model:streamId="streamId"
            @send-chunk="sendChunk"
            @load-sample="loadSample"
          />
          <decode-preview
            v-show="view === 'preview'"
            :preview="preview"
            :chunk-body="chunkBody"
            :encoding="encoding"
            @run-preview="runPreview"
            @oneshot="oneshot"
          />
          <official-registry
            v-show="view === 'official'"
            :records="records"
            :stats="recordStats"
            :summary="sessionSummary"
            :registry-versions="registryVersions"
          />
          <isolate-desk
            v-show="view === 'isolate'"
            :drafts="drafts"
            :board="draftBoard"
          />
          <stability-board v-show="view === 'stability'" :snapshot="perf" />
        </main>
        <aside class="cut-dock" v-if="cutList.length">
          <button v-for="c in cutList" :key="c.cut" type="button" @click="fireCut(c)">
            <span class="num">{{ c.cut }}</span> {{ c.title }}
          </button>
        </aside>
      </div>
    `,
  }).mount("#app");
}