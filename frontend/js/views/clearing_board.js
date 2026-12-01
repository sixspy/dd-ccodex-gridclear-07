export const clearingBoardView = `
<section class="view clearing-board" v-if="tab===0">
  <header class="view-head"><h2>出清看板</h2><p class="muted">边际电价、叠供阶梯与演算痕迹</p></header>
  <div class="toolbar">
    <select v-model.number="selectedPeriod" @change="loadPeriodBoard">
      <option v-for="p in periods" :key="p.id" :value="p.id">{{ p.trade_date }} {{ p.period_code }}</option>
    </select>
    <button class="btn accent" v-if="canDispatch" @click="doCloseGate">关申报闸</button>
    <button class="btn" v-if="canDispatch" @click="doFormalRun">正式出清</button>
    <button class="btn ghost" v-if="canDispatch" @click="doTrialRun">试算出清</button>
    <button class="btn" v-if="canDispatch" @click="doSealLatest">封存最近快照</button>
  </div>
  <div class="kpi-grid" v-if="board">
    <motion-card v-for="k in boardKpis" :key="k.label" :label="k.label" :value="k.value"/>
  </div>
  <div class="price-edit-bar" v-if="board">
    <form v-if="canDispatch && board.marginal_price_editable" class="bid-form" @submit.prevent="doEditPrice">
      <h4>改边际价（待封存真绿 · 单写口）</h4>
      <input v-model.number="priceForm.new_price" type="number" step="0.01" min="0" placeholder="新边际价 元/MWh"/>
      <input v-model="priceForm.reason" placeholder="改价事由"/>
      <button class="btn accent">提交改价</button>
    </form>
    <p class="pill locked" v-if="board.sealed_snapshot">
      已封存 · 边际价禁改（封存于 {{ board.sealed_snapshot.sealed_at }}，改价一律 409）
    </p>
  </div>
  <svg class="merit-svg" viewBox="0 0 480 200" v-if="meritPolyline">
    <polyline :points="meritPolyline" fill="none" stroke="#48f2b5" stroke-width="2"/>
  </svg>
  <table class="data-table"><thead><tr><th>时间</th><th>模式</th><th>边际价</th><th>出清量</th></tr></thead>
    <tbody><tr v-for="r in clearingRuns" :key="r.id"><td>{{r.created_at}}</td><td>{{r.run_mode}}</td><td class="num">{{r.marginal_price}}</td><td class="num">{{r.total_cleared_mwh}}</td></tr></tbody>
  </table>
</section>`;