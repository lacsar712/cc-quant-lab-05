import { api } from "../api.js";

export const RulesPanel = {
  name: "RulesPanel",
  data() {
    return { rules: [], draft: {}, touch: null };
  },
  async mounted() {
    await this.load();
  },
  template: `
  <section>
    <h2>规则键值</h2>
    <p v-if="touch" class="num" :class="{ 'alert-warn': touch.touched }">
      日损设置：日损线 {{ touch.limit }} 元 ｜ 当日净亏 {{ touch.net }} 元 ｜
      {{ touch.touched ? "已触线，触线拒新已生效" : "未触线" }}
    </p>
    <table class="data-table">
      <thead><tr><th>键</th><th>值</th><th>说明</th><th>硬闸</th><th>操作</th></tr></thead>
      <tbody>
        <tr v-for="r in rules" :key="r.键" :class="{ 'alert-warn': r.键==='max_daily_loss' }">
          <td class="num">{{ r.键 }}</td>
          <td><input class="num" v-model="draft[r.键]" /></td>
          <td>{{ r.说明 }}</td>
          <td>{{ r.键 === 'max_daily_loss' ? '日损硬闸·触线拒新' : '—' }}</td>
          <td><button @click="save(r)">保存</button></td>
        </tr>
      </tbody>
    </table>
  </section>
  `,
  methods: {
    async load() {
      const data = await api.rules();
      this.rules = data.items || [];
      const d = {};
      this.rules.forEach((r) => {
        d[r.键] = r.值;
      });
      this.draft = d;
      try {
        const today = await api.pnlDaily();
        const row = (today.items || [])[0];
        const limitRule = this.rules.find((r) => r.键 === "max_daily_loss");
        if (limitRule && row) {
          this.touch = {
            limit: Number(limitRule.值),
            net: row.净盈亏,
            touched: row.日损触线 === 1 || row.日损触线 === "1" || row.日损触线 === true,
          };
        }
      } catch (e) {
        this.touch = null;
      }
    },
    async save(r) {
      await api.saveRule(r.键, this.draft[r.键], r.说明 || "");
      await this.load();
    },
  },
};
