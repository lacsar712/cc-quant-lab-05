import { api } from "../api.js";

export const RiskPanel = {
  name: "RiskPanel",
  data() {
    return { alerts: [], rejected: [], tracks: null, scanning: false };
  },
  async mounted() {
    await this.load();
  },
  template: `
  <section>
    <h2>风控尺</h2>
    <div class="sim-bar">
      <button :disabled="scanning" @click="scan">扫描组合风险</button>
      <button @click="loadTracks">联查两轨</button>
    </div>
    <h3>风控告警</h3>
    <table class="data-table" style="margin-top:0.5rem">
      <thead><tr><th>级别</th><th>类别</th><th>摘要</th><th>时间</th><th></th></tr></thead>
      <tbody>
        <tr v-for="a in alerts" :key="a.id">
          <td :class="{ 'alert-warn': a.级别==='拦截' }">{{ a.级别 }}</td>
          <td>{{ a.类别 }}</td>
          <td :class="{ 'alert-warn': a.摘要.indexOf('触线拒新')>=0 }">{{ a.摘要 }}</td>
          <td>{{ a.产生时间 }}</td>
          <td><button @click="dismiss(a.id)">处置</button></td>
        </tr>
        <tr v-if="!alerts.length"><td colspan="5">暂无告警</td></tr>
      </tbody>
    </table>

    <h3 style="margin-top:1rem">超限只读旁路（日损触线拒新，分轨不入仿真簿）</h3>
    <table class="data-table" style="margin-top:0.5rem">
      <thead>
        <tr><th>时间</th><th>品种</th><th>方向</th><th>开平</th><th>手数</th><th>请求价</th><th>触线状态</th><th>拒因</th><th>骨签</th></tr>
      </thead>
      <tbody>
        <tr v-for="r in rejected" :key="r.id">
          <td>{{ r.产生时间 }}</td>
          <td>{{ r.品种代码 }}</td>
          <td>{{ r.方向 }}</td>
          <td>{{ r.开平 }}</td>
          <td class="num">{{ r.手数 }}</td>
          <td class="num">{{ r.请求价 }}</td>
          <td :class="{ 'alert-warn': r.触线状态==='已触线' }">{{ r.触线状态 }}</td>
          <td>{{ r.拒因 }}</td>
          <td>{{ r.骨签 }}</td>
        </tr>
        <tr v-if="!rejected.length"><td colspan="9">暂无触线拒新超限单</td></tr>
      </tbody>
    </table>

    <div v-if="tracks" style="margin-top:1rem">
      <h3>联查分轨（两套读法严禁并轨）</h3>
      <p class="num">现行安全段成交 {{ tracks.live.length }} 笔 ｜ 只读旁路超限 {{ tracks.rejected.length }} 笔</p>
    </div>
  </section>
  `,
  methods: {
    async load() {
      const data = await api.rejectedOrders();
      this.rejected = data.items || [];
      const al = await api.alerts();
      this.alerts = al.items || [];
    },
    async loadTracks() {
      this.tracks = await api.orderTracks();
    },
    async dismiss(id) {
      await api.dismissAlert(id);
      await this.load();
    },
    async scan() {
      this.scanning = true;
      try {
        await api.riskScan();
        await this.load();
      } finally {
        this.scanning = false;
      }
    },
  },
};
