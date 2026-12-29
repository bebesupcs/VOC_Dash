(function () {
  "use strict";

  let kpiValidMode = "A"; // "A": 비전화(채팅·톡톡) 전용, "B": 전 채널 통합(전화 포함)
  let kpiDeductPromise = true;
  let kpiExcludeNonFault = false; // true: 상담사 비과실(X) 저점 제외하고 순수 응대 CSAT 보기
  let chartValidTrend = null;
  let chartRecontactTrend = null;
  let chartAiTrend = null;

  function esc(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fmtNum(n) {
    return Number(n || 0).toLocaleString("ko-KR");
  }

  function fmtPct(num, den, digits = 1) {
    if (!den) return "-";
    return ((num / den) * 100).toFixed(digits) + "%";
  }

  function resolveSidebarContext(data) {
    const E = window.VOC_ENGINE;
    const allMonths = data.months || [];
    const allWeeks = data.weeks || [];
    const mode = (E && E.state && E.state.mode) || "yearly";
    const period = (E && typeof E.getPeriod === "function" && E.getPeriod()) || {
      key: allMonths.length ? allMonths[allMonths.length - 1].slice(0, 4) : "2026",
      label: "전체",
    };
    const pKey = String(period.key || "");
    const pLabel = period.label || pKey;
    const yr = pKey.slice(0, 4) || "2026";

    if (mode === "weekly") {
      const wkShort = pKey.replace(/^\d{4}-/, "");
      const matchedKey = allWeeks.includes(pKey) ? pKey : (allWeeks.includes(`${yr}-${wkShort}`) ? `${yr}-${wkShort}` : pKey);
      const yrWeeks = allWeeks.filter((w) => w.startsWith(yr + "-"));
      const idx = yrWeeks.indexOf(matchedKey);
      const trendKeys = idx >= 0 ? yrWeeks.slice(Math.max(0, idx - 11), idx + 1) : yrWeeks.slice(-12);
      return {
        mode: "weekly",
        bucketType: "week",
        year: yr,
        periodKey: matchedKey,
        label: `${pLabel}${period.week_of_month ? ` (${period.week_of_month})` : ""}`,
        keys: [matchedKey],
        trendKeys,
      };
    }

    if (mode === "monthly" && /^\d{4}-\d{2}$/.test(pKey)) {
      return {
        mode: "monthly",
        bucketType: "month",
        year: yr,
        periodKey: pKey,
        label: pLabel,
        keys: [pKey],
        trendKeys: allMonths.filter((m) => m.startsWith(yr + "-")),
      };
    }

    if (mode === "quarterly" && /^\d{4}-Q[1-4]$/.test(pKey)) {
      const q = parseInt(pKey.slice(-1), 10);
      const qMonths = [1, 2, 3].map((i) => `${yr}-${String((q - 1) * 3 + i).padStart(2, "0")}`);
      return {
        mode: "quarterly",
        bucketType: "month",
        year: yr,
        periodKey: pKey,
        label: pLabel,
        keys: allMonths.filter((m) => qMonths.includes(m)),
        trendKeys: allMonths.filter((m) => m.startsWith(yr + "-")),
      };
    }

    return {
      mode: "yearly",
      bucketType: "month",
      year: yr,
      periodKey: yr,
      label: pLabel || `${yr}년 전체`,
      keys: allMonths.filter((m) => m.startsWith(yr + "-")),
      trendKeys: allMonths.filter((m) => m.startsWith(yr + "-")),
    };
  }

  function aggregateCsat(bucketMap, keys) {
    const acc = {
      resp: 0, sat45: 0, score_sum: 0,
      simple_resp: 0, simple_sat45: 0, simple_sum: 0,
      claim_resp: 0, claim_sat45: 0, claim_sum: 0,
      agent_handled: 0, chat_agent: 0,
      scores: { "1": 0, "2": 0, "3": 0, "4": 0, "5": 0 },
    };
    for (const k of keys) {
      const d = bucketMap && bucketMap[k];
      if (!d) continue;
      acc.resp += d.resp || 0;
      acc.sat45 += d.sat45 || 0;
      acc.score_sum += d.score_sum || 0;
      acc.simple_resp += d.simple_resp || 0;
      acc.simple_sat45 += d.simple_sat45 || 0;
      acc.simple_sum += d.simple_sum || 0;
      acc.claim_resp += d.claim_resp || 0;
      acc.claim_sat45 += d.claim_sat45 || 0;
      acc.claim_sum += d.claim_sum || 0;
      acc.agent_handled += d.agent_handled || 0;
      acc.chat_agent += d.chat_agent || 0;
      if (d.scores) {
        for (const s of ["1", "2", "3", "4", "5"]) {
          acc.scores[s] += d.scores[s] || 0;
        }
      }
    }
    acc.sat_rate = acc.resp ? +((acc.sat45 / acc.resp) * 100).toFixed(1) : null;
    acc.avg_score = acc.resp ? +(acc.score_sum / acc.resp).toFixed(2) : null;
    acc.simple_rate = acc.simple_resp ? +((acc.simple_sat45 / acc.simple_resp) * 100).toFixed(1) : null;
    acc.claim_rate = acc.claim_resp ? +((acc.claim_sat45 / acc.claim_resp) * 100).toFixed(1) : null;
    acc.resp_rate = acc.agent_handled ? +((acc.resp / acc.agent_handled) * 100).toFixed(2) : null;
    return acc;
  }

  function aggregateValid(bucketMap, keys) {
    const acc = {
      np_tot: 0, np_ok8: 0, np_ok24: 0, np_over24: 0, np_no_ans: 0,
      np_ok2: 0, np_close8: 0, np_snooze: 0,
      chat_tot: 0, chat_ok8: 0, naver_tot: 0, naver_ok8: 0,
      ph_tot: 0, ph_ok8: 0, promise_fail: 0,
    };
    for (const k of keys) {
      const d = bucketMap && bucketMap[k];
      if (!d) continue;
      for (const f of Object.keys(acc)) {
        acc[f] += d[f] || 0;
      }
    }
    const pf = kpiDeductPromise ? acc.promise_fail : 0;
    const denomA = acc.np_tot;
    const numA = Math.max(0, acc.np_ok8 - pf);
    const denomB = acc.np_tot + acc.ph_tot;
    const numB = Math.max(0, acc.np_ok8 + acc.ph_ok8 - pf);

    acc.rateA = denomA ? +((numA / denomA) * 100).toFixed(2) : null;
    acc.rateB = denomB ? +((numB / denomB) * 100).toFixed(2) : null;
    acc.activeDenom = kpiValidMode === "A" ? denomA : denomB;
    acc.activeNum = kpiValidMode === "A" ? numA : numB;
    acc.activeRate = kpiValidMode === "A" ? acc.rateA : acc.rateB;
    acc.delayCnt = acc.np_ok24 + acc.np_over24;
    acc.rate2h = acc.np_tot ? +((acc.np_ok2 / acc.np_tot) * 100).toFixed(1) : null;
    acc.close8Rate = acc.np_tot ? +((acc.np_close8 / acc.np_tot) * 100).toFixed(1) : null;
    return acc;
  }

  function aggregateAi(bucketMap, keys) {
    const acc = {
      ai_inflow: 0, ai_completed: 0, ai_transferred: 0,
      info_in: 0, info_cmp: 0,
      chat_in: 0, chat_cmp: 0, naver_in: 0, naver_cmp: 0,
      cx_eval: 0, cx_pass4: 0, cx_low3: 0, cx_sum: 0,
    };
    for (const k of keys) {
      const d = bucketMap && bucketMap[k];
      if (!d) continue;
      for (const f of Object.keys(acc)) {
        acc[f] += d[f] || 0;
      }
    }
    acc.self_rate = acc.ai_inflow ? +((acc.ai_completed / acc.ai_inflow) * 100).toFixed(1) : null;
    acc.info_rate = acc.info_in ? +((acc.info_cmp / acc.info_in) * 100).toFixed(1) : null;
    acc.chat_rate = acc.chat_in ? +((acc.chat_cmp / acc.chat_in) * 100).toFixed(1) : null;
    acc.naver_rate = acc.naver_in ? +((acc.naver_cmp / acc.naver_in) * 100).toFixed(1) : null;
    acc.cx_pass_rate = acc.cx_eval ? +((acc.cx_pass4 / acc.cx_eval) * 100).toFixed(1) : null;
    acc.cx_avg = acc.cx_eval ? +(acc.cx_sum / acc.cx_eval).toFixed(2) : null;
    return acc;
  }

  function aggregateRecontact(ctx) {
    const rc = window.VOC_DATA && window.VOC_DATA.RECONTACT_ANALYTICS;
    const win = rc && rc.windows && rc.windows["7d"];
    const bucketMap = win && (ctx.bucketType === "week" ? win.by_week : win.by_month);
    const acc = { denom: 0, real: 0, claim: 0, simple: 0, promise_no_ob: 0, missed: 0, bot: 0 };
    if (!bucketMap) return acc;
    for (const k of ctx.keys) {
      const wkShort = k.replace(/^\d{4}-/, "");
      const d = bucketMap[k] || (ctx.bucketType === "week" ? bucketMap[wkShort] : null);
      if (!d) continue;
      acc.denom += d.customer_identifiable || d.customer_total || 0;
      acc.real += d.real_recontact || 0;
      acc.claim += d.real_claim || 0;
      acc.simple += d.real_simple || 0;
      acc.promise_no_ob += d.callback_no_ob || 0;
      acc.missed += d.missed_or_drop || 0;
      acc.bot += d.bot_ivr_handoff || 0;
    }
    acc.real_rate = acc.denom ? +((acc.real / acc.denom) * 100).toFixed(2) : null;
    acc.claim_rate = acc.denom ? +((acc.claim / acc.denom) * 100).toFixed(2) : null;
    return acc;
  }

  function statusBadge(ok, warnText) {
    if (ok === null) {
      return `<span class="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold bg-zinc-100 text-zinc-600">${esc(warnText || "데이터 없음")}</span>`;
    }
    if (ok) {
      return `<span class="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-100 text-emerald-800">✓ 목표 달성</span>`;
    }
    return `<span class="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold bg-amber-100 text-amber-800">▲ 개선 필요</span>`;
  }

  function renderKpi2027() {
    const root = document.getElementById("kpi2027View");
    if (!root) return;

    const data = window.VOC_DATA && window.VOC_DATA.KPI_2027;
    if (!data || !data.months) {
      root.innerHTML = `<div class="p-8 text-center text-zinc-500 text-sm">KPI 종합 현황판 데이터가 아직 생성되지 않았습니다. 데이터 동기화를 실행해 주세요.</div>`;
      return;
    }

    const targets = data.targets || {};
    const ctx = resolveSidebarContext(data);
    const isWeek = ctx.bucketType === "week";

    const csatMap = isWeek ? (data.csat.by_week || {}) : (data.csat.by_month || {});
    const validMap = isWeek ? (data.valid_answer.by_week || {}) : (data.valid_answer.by_month || {});
    const aiMap = isWeek ? (data.ai.by_week || {}) : (data.ai.by_month || {});
    const w7Rc =
      window.VOC_DATA &&
      window.VOC_DATA.RECONTACT_ANALYTICS &&
      window.VOC_DATA.RECONTACT_ANALYTICS.windows &&
      window.VOC_DATA.RECONTACT_ANALYTICS.windows["7d"];
    const rcMap = w7Rc ? (isWeek ? (w7Rc.by_week || {}) : (w7Rc.by_month || {})) : {};

    const csat = aggregateCsat(csatMap, ctx.keys);
    const valid = aggregateValid(validMap, ctx.keys);
    const ai = aggregateAi(aiMap, ctx.keys);
    const rc = aggregateRecontact(ctx);

    // 선택 기간 저점(1~3점) 내역 + 비과실(X) 제외 토글 계산
    const allLowItems = (data.csat.low_items || []).filter((it) => {
      if (isWeek) return ctx.keys.includes(it.week);
      return ctx.keys.includes(it.ym);
    });
    const nonFaultLowItems = allLowItems.filter((it) => String(it.fault || "").trim().toUpperCase() === "X");
    const nonFaultCnt = nonFaultLowItems.length;
    if (kpiExcludeNonFault && nonFaultCnt > 0) {
      for (const nf of nonFaultLowItems) {
        const sc = Number(nf.score || 0);
        const scKey = String(Math.max(1, Math.min(5, Math.round(sc))));
        csat.resp = Math.max(0, csat.resp - 1);
        csat.score_sum = Math.max(0, +(csat.score_sum - sc).toFixed(2));
        if (csat.scores && csat.scores[scKey] > 0) csat.scores[scKey] -= 1;
        if (nf.type === "클레임") {
          csat.claim_resp = Math.max(0, csat.claim_resp - 1);
          csat.claim_sum = Math.max(0, +(csat.claim_sum - sc).toFixed(2));
        } else {
          csat.simple_resp = Math.max(0, csat.simple_resp - 1);
          csat.simple_sum = Math.max(0, +(csat.simple_sum - sc).toFixed(2));
        }
      }
      csat.sat_rate = csat.resp ? +((csat.sat45 / csat.resp) * 100).toFixed(1) : null;
      csat.avg_score = csat.resp ? +(csat.score_sum / csat.resp).toFixed(2) : null;
      csat.simple_rate = csat.simple_resp ? +((csat.simple_sat45 / csat.simple_resp) * 100).toFixed(1) : null;
      csat.claim_rate = csat.claim_resp ? +((csat.claim_sat45 / csat.claim_resp) * 100).toFixed(1) : null;
      csat.resp_rate = csat.agent_handled ? +((csat.resp / csat.agent_handled) * 100).toFixed(2) : null;
    }
    const lowItems = kpiExcludeNonFault
      ? allLowItems.filter((it) => String(it.fault || "").trim().toUpperCase() !== "X")
      : allLowItems;
    const validDelayItems = ((data.valid_answer && data.valid_answer.delay_items) || []).filter((it) => {
      if (isWeek) return ctx.keys.includes(it.week);
      return ctx.keys.includes(it.ym);
    });

    const csatOk = csat.sat_rate !== null ? csat.sat_rate >= (targets.csat_rate || 85) : null;
    const validOk = valid.activeRate !== null ? valid.activeRate >= (targets.valid_answer_rate || 95) : null;
    const rcOk = rc.real_rate !== null ? rc.real_rate <= (targets.recontact_rate || 1.5) : null;
    const aiInfoTarget = targets.ai_info_rate || 65;
    const aiOk = ai.info_rate !== null
      ? ai.info_rate >= aiInfoTarget
      : (ai.self_rate !== null ? ai.self_rate >= (targets.ai_self_rate || 45) : null);

    // ALF 모니터링 보드 기간 집계 (좌측 기간 필터 100% 연동: 주간/월간/분기/연간)
    const devMap = isWeek
      ? ((data.ai && data.ai.dev_by_week) || {})
      : ((data.ai && data.ai.dev_by_month) || {});
    const devAgg = {
      total: 0, done: 0, pending: 0, days_sum: 0, days_cnt: 0,
      recur_checked: 0, recur_ok: 0, recur_fail: 0, cats: {},
    };
    for (const dk of ctx.keys) {
      const b = devMap[dk];
      if (!b) continue;
      devAgg.total += b.total || 0;
      devAgg.done += b.done || 0;
      devAgg.pending += b.pending || 0;
      devAgg.days_sum += b.days_sum || 0;
      devAgg.days_cnt += b.days_cnt || 0;
      devAgg.recur_checked += b.recur_checked || 0;
      devAgg.recur_ok += b.recur_ok || 0;
      devAgg.recur_fail += b.recur_fail || 0;
      for (const [ck, cv] of Object.entries(b.cats || {})) {
        devAgg.cats[ck] = (devAgg.cats[ck] || 0) + cv;
      }
    }
    const devDoneRate = devAgg.total ? +((devAgg.done / devAgg.total) * 100).toFixed(1) : null;
    const devAvgDays = devAgg.days_cnt ? +(devAgg.days_sum / devAgg.days_cnt).toFixed(1) : null;
    const devRecurPreventRate = devAgg.recur_checked ? +((devAgg.recur_ok / devAgg.recur_checked) * 100).toFixed(1) : null;
    const devPendingList = ((data.ai && data.ai.pending_items) || []).filter((it) => !ctx.year || (it.ym || "").startsWith(ctx.year));
    const coreTags = (data.ai && data.ai.core_tags_monthly) || [];
    // 3단계: 주간 표본(1~5건) 노이즈 방지를 위해 항상 마감 월간(표본 충분한 최근 4개월) 기준 표시
    const corePeriods = (() => {
      const mPool = (data.months || []).filter((k) => k.startsWith(ctx.year + "-"));
      const selEndMonth = isWeek
        ? ((ctx.keys[ctx.keys.length - 1] || "").slice(0, 4) === ctx.year ? mPool[mPool.length - 1] : mPool[mPool.length - 1])
        : (ctx.keys[ctx.keys.length - 1] || mPool[mPool.length - 1] || "");
      const idx = mPool.indexOf(selEndMonth);
      // 표본이 충분한 월(최소 1개 핵심 태그가 10건 이상) 우선 선택
      const qualified = mPool.filter((m, i) => {
        if (idx >= 0 && i > idx) return false;
        return coreTags.some((ct) => ((ct.by_month || {})[m] || {}).in >= 10);
      });
      return qualified.slice(-4);
    })();

    const topTransferTags = (data.ai.transfer_top_tags && data.ai.transfer_top_tags[ctx.year]) || [];

    const trendUnitLabel = isWeek ? "최근 12주 추이" : `${ctx.year}년 월별 추이`;

    root.innerHTML = `
      <div class="space-y-6 pb-10">
        <!-- 헤더 -->
        <div class="flex flex-wrap items-center justify-between gap-3 bg-white rounded-2xl border border-zinc-200/80 p-5 shadow-sm">
          <div>
            <div class="flex items-center gap-2">
              <span class="text-xl">🎯</span>
              <h2 class="text-lg font-bold text-zinc-900">CX팀 KPI 종합 현황판</h2>
              <span class="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-teal-50 text-teal-800 border border-teal-200">${esc(ctx.label)}</span>
            </div>
            <p class="text-xs text-zinc-500 mt-1">좌측 기간 필터(주간·월간·분기·연간)에 따라 CX팀 5대 KPI 실측 현황과 목표 달성 여부를 실시간으로 확인합니다.</p>
          </div>
          <div class="flex items-center gap-2 text-xs">
            <span class="px-2.5 py-1 rounded-lg bg-zinc-100 text-zinc-700 font-medium">핵심 KPI 4종 (가중치 30·25·25·20% = 100%)</span>
          </div>
        </div>

        <!-- 4대 KPI 종합 스코어카드 -->
        <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-4">
          <!-- KPI 1: CSAT -->
          <div class="bg-white rounded-2xl border border-zinc-200/80 p-4 shadow-sm flex flex-col justify-between">
            <div>
              <div class="flex items-center justify-between gap-2">
                <span class="text-xs font-bold text-amber-700 bg-amber-50 px-2 py-0.5 rounded-md">KPI 1 · 가중치 30%</span>
                ${statusBadge(csatOk, "응답 없음")}
              </div>
              <div class="text-sm font-bold text-zinc-900 mt-2">⭐ 상담 후 고객만족도 CSAT</div>
              <div class="mt-2 flex items-baseline gap-2">
                <span class="text-2xl font-extrabold text-zinc-900 tnum">${csat.sat_rate !== null ? csat.sat_rate + "%" : "-"}</span>
                <span class="text-xs font-semibold text-zinc-500">${csat.avg_score !== null ? csat.avg_score + "점 / 5 (4~5점 비율)" : ""}</span>
              </div>
              <div class="text-[11px] text-zinc-500 mt-1">목표: <b>85% / 4.3점+</b> · 응답 <b>${fmtNum(csat.resp)}건</b></div>
            </div>
            <div class="mt-3 pt-2.5 border-t border-zinc-100 flex items-center justify-between text-[11px] text-zinc-500">
              <span>단순 ${csat.simple_rate !== null ? csat.simple_rate + "%" : "-"} / 클레임 ${csat.claim_rate !== null ? csat.claim_rate + "%" : "-"}</span>
            </div>
          </div>

          <!-- KPI 2: 24h 유효 답변율 -->
          <div class="bg-white rounded-2xl border border-zinc-200/80 p-4 shadow-sm flex flex-col justify-between">
            <div>
              <div class="flex items-center justify-between gap-2">
                <span class="text-xs font-bold text-teal-700 bg-teal-50 px-2 py-0.5 rounded-md">KPI 2 · 가중치 25%</span>
                ${statusBadge(validOk)}
              </div>
              <div class="text-sm font-bold text-zinc-900 mt-2">⚡ 24h 내 최초 유효 답변율</div>
              <div class="mt-2 flex items-baseline gap-2">
                <span class="text-2xl font-extrabold text-teal-700 tnum">${valid.activeRate !== null ? valid.activeRate + "%" : "-"}</span>
                <span class="text-[11px] font-semibold text-zinc-500">${kpiValidMode === "A" ? "채팅·톡톡 기준" : "전화 포함 전체"}</span>
              </div>
              <div class="text-[11px] text-zinc-500 mt-1">목표: <b>95% 이상</b> · 전체 ${fmtNum(valid.activeDenom)}건</div>
            </div>
            <div class="mt-3 pt-2.5 border-t border-zinc-100 flex items-center justify-between text-[11px] text-zinc-500">
              <span>지연 ${fmtNum(valid.delayCnt)} · 미응답 ${fmtNum(valid.np_no_ans)} · 연락누락 ${fmtNum(valid.promise_fail)}</span>
            </div>
          </div>

          <!-- KPI 3: 7일 재인입율 -->
          <div class="bg-white rounded-2xl border border-zinc-200/80 p-4 shadow-sm flex flex-col justify-between">
            <div>
              <div class="flex items-center justify-between gap-2">
                <span class="text-xs font-bold text-indigo-700 bg-indigo-50 px-2 py-0.5 rounded-md">KPI 3 · 가중치 25%</span>
                ${statusBadge(rcOk)}
              </div>
              <div class="text-sm font-bold text-zinc-900 mt-2">🔁 동일 사유 7일 재문의율</div>
              <div class="mt-2 flex items-baseline gap-2">
                <span class="text-2xl font-extrabold text-indigo-700 tnum">${rc.real_rate !== null ? rc.real_rate + "%" : "-"}</span>
                <span class="text-xs font-semibold text-zinc-500">${fmtNum(rc.real)}건</span>
              </div>
              <div class="text-[11px] text-zinc-500 mt-1">목표: <b>1.5% 이하</b> · 클레임 ${fmtNum(rc.claim)} / 단순 ${fmtNum(rc.simple)}</div>
            </div>
            <div class="mt-3 pt-2.5 border-t border-zinc-100 flex items-center justify-between text-[11px]">
              <span class="text-zinc-500">연락누락(24h+) ${fmtNum(valid.promise_fail)}건</span>
              <button type="button" onclick="window.switchView && window.switchView('recontact')" class="text-indigo-600 hover:underline font-semibold">상세 보기 →</button>
            </div>
          </div>

          <!-- KPI 4: AI 상담 고도화 및 실효 관리 -->
          <div class="bg-white rounded-2xl border border-zinc-200/80 p-4 shadow-sm flex flex-col justify-between">
            <div>
              <div class="flex items-center justify-between gap-2">
                <span class="text-xs font-bold text-violet-700 bg-violet-50 px-2 py-0.5 rounded-md">KPI 4 · 가중치 20%</span>
                ${statusBadge(aiOk)}
              </div>
              <div class="text-sm font-bold text-zinc-900 mt-2">🤖 AI 상담 고도화 & 실효 관리</div>
              <div class="mt-2 flex items-baseline gap-2">
                <span class="text-2xl font-extrabold text-violet-700 tnum">${ai.info_rate !== null ? ai.info_rate + "%" : (ai.self_rate !== null ? ai.self_rate + "%" : "-")}</span>
                <span class="text-[11px] font-semibold text-zinc-500">안내형 핵심 문의 해결률</span>
              </div>
              <div class="text-[11px] text-zinc-500 mt-1">목표: <b>안내형 65%+</b> · <b>수정 95%+</b> · <b>재발방지 90%+</b></div>
            </div>
            <div class="mt-3 pt-2.5 border-t border-zinc-100 flex items-center justify-between text-[11px] text-zinc-500">
              <span>AI 방어 <b>${fmtNum(ai.ai_completed)}건</b> (전체 ${ai.self_rate !== null ? ai.self_rate + "%" : "-"})</span>
              <span>수정 <b>${fmtNum(devAgg.done)}/${fmtNum(devAgg.total)}건</b></span>
            </div>
          </div>
        </div>

        <!-- 섹션 1: KPI 1 (상담 후 고객만족도 CSAT 상세) -->
        <div class="bg-white rounded-2xl border border-zinc-200/80 p-5 shadow-sm space-y-4">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 class="text-base font-bold text-zinc-900">⭐ [KPI 1] 상담 후 고객만족도 (CSAT) 상세 <span class="text-xs font-normal text-zinc-400 ml-1">(${esc(ctx.label)})</span></h3>
              <p class="text-xs text-zinc-500 mt-0.5">구글 시트(<code>[CX팀] 상담만족도조사</code>) + DB 자동 병합 · 목표: <b>만족률(4~5점) 85% / 평균 4.3점+</b></p>
            </div>
            <div class="flex flex-wrap items-center gap-3 text-xs text-zinc-500">
              <label class="inline-flex items-center gap-1.5 text-xs text-zinc-700 bg-amber-50/80 px-2.5 py-1.5 rounded-lg border border-amber-200 cursor-pointer">
                <input type="checkbox" id="kpiExcludeNonFaultChk" ${kpiExcludeNonFault ? "checked" : ""} class="rounded text-amber-600" />
                <span>상담사 비과실(X) 제외 보기 (<b>${fmtNum(nonFaultCnt)}건</b>)</span>
              </label>
              <span>기간 응답률: <b>${csat.resp_rate !== null ? csat.resp_rate + "%" : "-"}</b> (${fmtNum(csat.resp)} / ${fmtNum(csat.agent_handled)}건)</span>
            </div>
          </div>

          <div class="grid grid-cols-1 lg:grid-cols-12 gap-4">
            <div class="lg:col-span-5 space-y-2.5">
              <div class="grid grid-cols-2 gap-2.5">
                <div class="rounded-xl bg-sky-50/70 border border-sky-100 p-3">
                  <div class="text-[11px] text-sky-800 font-semibold">🔵 단순 문의 CSAT</div>
                  <div class="text-lg font-extrabold text-sky-900 tnum mt-0.5">${csat.simple_rate !== null ? csat.simple_rate + "%" : "-"}</div>
                  <div class="text-[10px] text-sky-700">응답 ${fmtNum(csat.simple_resp)}건 · 평균 ${csat.simple_resp ? (csat.simple_sum / csat.simple_resp).toFixed(2) : "-"}점</div>
                </div>
                <div class="rounded-xl bg-rose-50/70 border border-rose-100 p-3">
                  <div class="text-[11px] text-rose-800 font-semibold">🔴 클레임 CSAT</div>
                  <div class="text-lg font-extrabold text-rose-900 tnum mt-0.5">${csat.claim_rate !== null ? csat.claim_rate + "%" : "-"}</div>
                  <div class="text-[10px] text-rose-700">응답 ${fmtNum(csat.claim_resp)}건 · 평균 ${csat.claim_resp ? (csat.claim_sum / csat.claim_resp).toFixed(2) : "-"}점</div>
                </div>
              </div>
              <div class="rounded-xl bg-zinc-50 border border-zinc-200/70 p-3 space-y-1.5">
                <div class="text-[11px] font-semibold text-zinc-600 mb-1">점수 분포 (1~5점)</div>
                ${["5", "4", "3", "2", "1"]
                  .map((s) => {
                    const c = csat.scores[s] || 0;
                    const pct = csat.resp ? Math.round((c / csat.resp) * 100) : 0;
                    const barColor = Number(s) >= 4 ? "bg-emerald-500" : Number(s) === 3 ? "bg-amber-400" : "bg-rose-500";
                    return `
                    <div class="flex items-center gap-2 text-xs">
                      <span class="w-8 font-semibold text-zinc-600">${s}점</span>
                      <div class="flex-1 h-2 bg-zinc-200 rounded-full overflow-hidden">
                        <div class="h-full ${barColor}" style="width:${pct}%"></div>
                      </div>
                      <span class="w-16 text-right text-zinc-600 tnum">${c}건 (${pct}%)</span>
                    </div>`;
                  })
                  .join("")}
              </div>
            </div>

            <div class="lg:col-span-7">
              <div class="text-xs font-semibold text-zinc-700 mb-2">🚨 선택 기간 저점(1~3점) 접수 내역</div>
              <div class="overflow-y-auto max-h-56 border border-zinc-200/70 rounded-xl">
                <table class="w-full text-xs">
                  <thead class="bg-zinc-50 text-zinc-500 border-b border-zinc-200 sticky top-0">
                    <tr>
                      <th class="py-2 px-2.5 text-left">일자</th>
                      <th class="py-2 px-2 text-center">점수</th>
                      <th class="py-2 px-2 text-center">과실</th>
                      <th class="py-2 px-2 text-left">담당자</th>
                      <th class="py-2 px-2 text-left">사유 / 상담 태그</th>
                      <th class="py-2 px-2 text-center">원문</th>
                    </tr>
                  </thead>
                  <tbody class="divide-y divide-zinc-100">
                    ${
                      lowItems.length
                        ? lowItems
                            .slice(0, 15)
                            .map(
                              (it) => `
                          <tr class="hover:bg-zinc-50">
                            <td class="py-1.5 px-2.5 text-zinc-600 tnum">${esc(it.date)}</td>
                            <td class="py-1.5 px-2 text-center"><span class="px-1.5 py-0.5 rounded bg-rose-100 text-rose-800 font-bold">${it.score}점</span></td>
                            <td class="py-1.5 px-2 text-center font-semibold ${it.fault === "O" ? "text-rose-600" : "text-zinc-400"}">${esc(it.fault || "-")}</td>
                            <td class="py-1.5 px-2 text-zinc-700">${esc(it.manager || "-")}</td>
                            <td class="py-1.5 px-2 text-zinc-600 truncate max-w-[200px]">${esc(it.reason || it.tags || "-")}</td>
                            <td class="py-1.5 px-2 text-center">${
                              it.chat_id
                                ? `<a href="https://channel.works/bebesup/user-chats/${encodeURIComponent(it.chat_id)}" target="_blank" rel="noopener" class="inline-flex items-center px-1.5 py-0.5 rounded bg-teal-50 text-teal-700 hover:bg-teal-100 border border-teal-200 text-[11px] font-semibold">🔗 원문</a>`
                                : `<span class="text-zinc-300">-</span>`
                            }</td>
                          </tr>`
                            )
                            .join("")
                        : `<tr><td colspan="6" class="py-6 text-center text-zinc-400">선택 기간 저점(1~3점) 내역이 없습니다.</td></tr>`
                    }
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </div>

        <!-- 섹션 2: KPI 2 (24시간 내 최초 유효 답변율 — 쉬운 한글 표기) -->
        <div class="bg-white rounded-2xl border border-zinc-200/80 p-5 shadow-sm space-y-4">
          <div class="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div class="flex items-center gap-1.5">
                <h3 class="text-base font-bold text-zinc-900">⚡ [KPI 2] 영업 1일(24시간) 내 첫 유효 답변율 <span class="text-xs font-normal text-zinc-400 ml-1">(${esc(trendUnitLabel)})</span></h3>
                <span class="relative group inline-flex items-center cursor-help">
                  <span class="inline-flex items-center justify-center w-4 h-4 rounded-full bg-teal-100 text-teal-800 text-[10px] font-bold">?</span>
                  <span class="hidden group-hover:block absolute left-0 bottom-full mb-1.5 w-72 p-2.5 rounded-xl bg-zinc-900 text-white text-[11px] leading-relaxed font-normal shadow-lg z-50 pointer-events-none">
                    <b>⏱️ 스톱워치 공식 (100% 채널톡 Raw 엑셀 기준)</b><br/><b>순수 진행중 영업시간 = 최초 종료 - 총 보류 시간 ≤ 8시간</b><br/>• 보류(스누즈)는 일시정지 처리되어 N번 재보류해도 억울한 탈락 0%<br/>• "확인중"만 치고 진행중으로 8시간 넘게 방치한 건만 정확히 지연 적발
                  </span>
                </span>
              </div>
              <p class="text-xs text-zinc-500 mt-0.5">주말·공휴일 제외 영업시간 기준 · <b>순수 진행중 시간(최초 종료 − 총 보류) ≤ 8시간</b> (목표 <b>95% 이상</b>)</p>
            </div>
            <div class="flex flex-wrap items-center gap-2">
              <div class="inline-flex rounded-lg bg-zinc-100 p-0.5 border border-zinc-200">
                <button type="button" id="kpiValidBtnA" class="px-3 py-1.5 rounded-md text-xs font-semibold transition ${kpiValidMode === "A" ? "bg-teal-700 text-white shadow-sm" : "text-zinc-600 hover:text-zinc-900"}">채팅·톡톡만 보기</button>
                <button type="button" id="kpiValidBtnB" class="px-3 py-1.5 rounded-md text-xs font-semibold transition ${kpiValidMode === "B" ? "bg-teal-700 text-white shadow-sm" : "text-zinc-600 hover:text-zinc-900"}">전화 포함 전체 보기</button>
              </div>
              <div class="inline-flex items-center gap-1.5 text-xs text-zinc-700 bg-zinc-50 px-2.5 py-1.5 rounded-lg border border-zinc-200">
                <label class="inline-flex items-center gap-1.5 cursor-pointer">
                  <input type="checkbox" id="kpiDeductPromiseChk" ${kpiDeductPromise ? "checked" : ""} class="rounded text-teal-600" />
                  <span>연락 약속 누락 차감 (<b>${fmtNum(valid.promise_fail)}건</b>)</span>
                </label>
                <span class="relative group inline-flex items-center cursor-help">
                  <span class="inline-flex items-center justify-center w-4 h-4 rounded-full bg-zinc-200 text-zinc-700 text-[10px] font-bold">?</span>
                  <span class="hidden group-hover:block absolute right-0 bottom-full mb-1.5 w-64 p-2.5 rounded-xl bg-zinc-900 text-white text-[11px] leading-relaxed font-normal shadow-lg z-50 pointer-events-none">
                    <b>연락 약속 누락 차감 (24시간+ 미회신)</b><br/>"확인 후 다시 연락드리겠다"고 안내했지만 <b>24시간 이상</b> 먼저 연락하지 않아 고객이 다시 문의한 진짜 미회신 건만 차감합니다. (조기 재촉·단순 감사 인사 제외)
                  </span>
                </span>
                ${
                  valid.promise_fail > 0
                    ? `<button type="button" onclick="window.switchView && window.switchView('recontact')" class="ml-1 text-[11px] font-semibold text-teal-700 hover:underline">내역 확인 →</button>`
                    : ""
                }
              </div>
            </div>
          </div>

          <div class="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-3">
            <div class="rounded-xl bg-teal-50/70 border border-teal-100 p-3">
              <div class="text-[11px] text-teal-800 font-semibold">채팅·톡톡 기준</div>
              <div class="text-lg font-extrabold text-teal-900 tnum mt-0.5">${valid.rateA !== null ? valid.rateA + "%" : "-"}</div>
              <div class="text-[10px] text-teal-700">전체 ${fmtNum(valid.np_tot)}건</div>
            </div>
            <div class="rounded-xl bg-sky-50/70 border border-sky-100 p-3">
              <div class="text-[11px] text-sky-800 font-semibold">전화 포함 전체</div>
              <div class="text-lg font-extrabold text-sky-900 tnum mt-0.5">${valid.rateB !== null ? valid.rateB + "%" : "-"}</div>
              <div class="text-[10px] text-sky-700">전체 ${fmtNum(valid.np_tot + valid.ph_tot)}건</div>
            </div>
            <div class="rounded-xl bg-zinc-50 border border-zinc-200/70 p-3">
              <div class="text-[11px] text-zinc-500 font-medium">💬 채팅 당일 답변</div>
              <div class="text-lg font-bold text-zinc-900 tnum mt-0.5">${fmtPct(valid.chat_ok8, valid.chat_tot, 2)}</div>
              <div class="text-[10px] text-zinc-500">${fmtNum(valid.chat_ok8)} / ${fmtNum(valid.chat_tot)}건</div>
            </div>
            <div class="rounded-xl bg-zinc-50 border border-zinc-200/70 p-3">
              <div class="text-[11px] text-zinc-500 font-medium">🟢 네이버톡톡 당일 답변</div>
              <div class="text-lg font-bold text-zinc-900 tnum mt-0.5">${fmtPct(valid.naver_ok8, valid.naver_tot, 2)}</div>
              <div class="text-[10px] text-zinc-500">${fmtNum(valid.naver_ok8)} / ${fmtNum(valid.naver_tot)}건</div>
            </div>
            <div class="rounded-xl bg-zinc-50 border border-zinc-200/70 p-3">
              <div class="text-[11px] text-zinc-500 font-medium">당일 완료 / 처리 보류</div>
              <div class="text-lg font-bold text-zinc-900 tnum mt-0.5">${valid.close8Rate !== null ? valid.close8Rate + "%" : "-"}</div>
              <div class="text-[10px] text-zinc-500">안내 후 보류 ${fmtNum(valid.np_snooze)}건</div>
            </div>
            <div class="rounded-xl bg-zinc-50 border border-zinc-200/70 p-3">
              <div class="text-[11px] text-zinc-500 font-medium">⚡ 2시간 내 빠른 답변</div>
              <div class="text-lg font-bold text-zinc-900 tnum mt-0.5">${valid.rate2h !== null ? valid.rate2h + "%" : "-"}</div>
              <div class="text-[10px] text-zinc-500">채팅·톡톡 빠른 응답</div>
            </div>
          </div>

          <div class="h-60">
            <canvas id="kpiValidTrendChart"></canvas>
          </div>

          <!-- 선택 기간 지연(순수 진행중 8시간 초과) 원문 리스트 -->
          <div class="border-t border-zinc-100 pt-3">
            <div class="flex items-center justify-between mb-2">
              <div class="text-xs font-bold text-zinc-700">⚠️ 선택 기간 지연(순수 진행중 8시간 초과) 상담 내역 <span class="text-rose-600">${fmtNum(validDelayItems.length)}건</span></div>
              <span class="text-[10px] text-zinc-400">원문 클릭으로 지연 원인(확인 지연·종료 누락·보류 미전환) 바로 점검</span>
            </div>
            <div class="overflow-y-auto max-h-52 border border-zinc-200/70 rounded-xl">
              <table class="w-full text-xs">
                <thead class="bg-zinc-50 text-zinc-500 border-b border-zinc-200 sticky top-0">
                  <tr>
                    <th class="py-1.5 px-2.5 text-left">일자</th>
                    <th class="py-1.5 px-2 text-center">채널</th>
                    <th class="py-1.5 px-2 text-left">상담 태그</th>
                    <th class="py-1.5 px-2 text-right">최초 답변</th>
                    <th class="py-1.5 px-2 text-right">총 보류</th>
                    <th class="py-1.5 px-2 text-right">순수 진행중</th>
                    <th class="py-1.5 px-2 text-center">원문</th>
                  </tr>
                </thead>
                <tbody class="divide-y divide-zinc-100">
                  ${
                    validDelayItems.length
                      ? validDelayItems
                          .slice(0, 20)
                          .map(
                            (it) => `
                        <tr class="hover:bg-zinc-50">
                          <td class="py-1.5 px-2.5 text-zinc-600 tnum">${esc(it.date)}</td>
                          <td class="py-1.5 px-2 text-center text-zinc-700">${esc(it.channel)}</td>
                          <td class="py-1.5 px-2 text-zinc-700 truncate max-w-[200px]">${esc(it.tags || "-")}</td>
                          <td class="py-1.5 px-2 text-right text-zinc-500 tnum">${it.fa_h !== null ? it.fa_h + "h" : "-"}</td>
                          <td class="py-1.5 px-2 text-right text-zinc-500 tnum">${it.sn_h}h</td>
                          <td class="py-1.5 px-2 text-right font-bold text-rose-600 tnum">${it.act_h}h</td>
                          <td class="py-1.5 px-2 text-center">${
                            it.chat_id
                              ? `<a href="https://channel.works/bebesup/user-chats/${encodeURIComponent(it.chat_id)}" target="_blank" rel="noopener" class="inline-flex items-center px-1.5 py-0.5 rounded bg-teal-50 text-teal-700 hover:bg-teal-100 border border-teal-200 text-[11px] font-semibold">🔗 원문</a>`
                              : `<span class="text-zinc-300">-</span>`
                          }</td>
                        </tr>`
                          )
                          .join("")
                      : `<tr><td colspan="7" class="py-5 text-center text-zinc-400">선택 기간 내 순수 진행중 8시간 초과 지연 건이 없습니다.</td></tr>`
                  }
                </tbody>
              </table>
            </div>
          </div>
        </div>

        <!-- 섹션 3: KPI 3 (동일 사유 7일 내 실질 재문의율 요약 + 추이 차트) -->
        <div class="bg-white rounded-2xl border border-zinc-200/80 p-5 shadow-sm space-y-4">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 class="text-base font-bold text-zinc-900">🔁 [KPI 3] 같은 사유 7일 내 실질 재문의율 <span class="text-xs font-normal text-zinc-400 ml-1">(${esc(trendUnitLabel)})</span></h3>
              <p class="text-xs text-zinc-500 mt-0.5">전 채널 통합 (전화·채팅·네이버톡톡) · 1차 상담으로 끝나지 않아 7일 내 같은 사유로 다시 문의한 비율 · 목표: <b>1.5% 이하</b> (도전 1.0% 이하)</p>
            </div>
            <button type="button" onclick="window.switchView && window.switchView('recontact')" class="px-3 py-1.5 rounded-lg bg-indigo-50 text-indigo-700 hover:bg-indigo-100 text-xs font-semibold border border-indigo-200 transition">7. 재인입 분석 상세 보기 →</button>
          </div>
          <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
            <div class="rounded-xl bg-indigo-50/70 border border-indigo-100 p-3">
              <div class="text-[11px] text-indigo-800 font-semibold">🎯 실질 재문의율</div>
              <div class="text-lg font-extrabold text-indigo-900 tnum mt-0.5">${rc.real_rate !== null ? rc.real_rate + "%" : "-"}</div>
              <div class="text-[10px] text-indigo-700">${fmtNum(rc.real)} / ${fmtNum(rc.denom)}건</div>
            </div>
            <div class="rounded-xl bg-rose-50/70 border border-rose-100 p-3">
              <div class="text-[11px] text-rose-800 font-semibold">🔴 클레임 재문의</div>
              <div class="text-lg font-bold text-rose-900 tnum mt-0.5">${rc.claim_rate !== null ? rc.claim_rate + "%" : "-"}</div>
              <div class="text-[10px] text-rose-700">${fmtNum(rc.claim)}건 (목표 월 2건 이하)</div>
            </div>
            <div class="rounded-xl bg-sky-50/70 border border-sky-100 p-3">
              <div class="text-[11px] text-sky-800 font-semibold">🔵 단순 문의 재문의</div>
              <div class="text-lg font-bold text-sky-900 tnum mt-0.5">${fmtPct(rc.simple, rc.denom, 2)}</div>
              <div class="text-[10px] text-sky-700">${fmtNum(rc.simple)}건</div>
            </div>
            <div class="relative group rounded-xl bg-amber-50/70 border border-amber-100 p-3 cursor-help">
              <div class="text-[11px] text-amber-800 font-semibold flex items-center gap-1">
                <span>⚠️ 연락 약속 누락</span>
                <span class="inline-flex items-center justify-center w-3.5 h-3.5 rounded-full bg-amber-200/80 text-amber-900 text-[9px] font-bold">?</span>
              </div>
              <div class="hidden group-hover:block absolute left-0 bottom-full mb-1.5 w-60 p-2.5 rounded-xl bg-zinc-900 text-white text-[11px] leading-relaxed font-normal shadow-lg z-50 pointer-events-none">
                <b>연락 약속 누락 (24h+ 미회신)</b><br/>KPI 2와 동일 기준 — 확인 후 재연락 약속을 했으나 24시간 이상 먼저 연락하지 않아 고객이 재문의한 건입니다.
              </div>
              <div class="text-lg font-bold text-amber-900 tnum mt-0.5">${fmtNum(valid.promise_fail)}건</div>
              <div class="text-[10px] text-amber-700">KPI 2 동일 기준 · 월 1건↓</div>
            </div>
            <div class="rounded-xl bg-zinc-50 border border-zinc-200/70 p-3">
              <div class="text-[11px] text-zinc-500 font-medium">📞 부재·시간외 재문의</div>
              <div class="text-lg font-bold text-zinc-900 tnum mt-0.5">${fmtPct(rc.missed, rc.denom, 2)}</div>
              <div class="text-[10px] text-zinc-500">${fmtNum(rc.missed)}건 (목표 8.0% 이하)</div>
            </div>
            <div class="rounded-xl bg-zinc-50 border border-zinc-200/70 p-3">
              <div class="text-[11px] text-zinc-500 font-medium">🤖 챗봇·ARS 재연결</div>
              <div class="text-lg font-bold text-zinc-900 tnum mt-0.5">${fmtPct(rc.bot, rc.denom, 2)}</div>
              <div class="text-[10px] text-zinc-500">${fmtNum(rc.bot)}건 (목표 2.0% 이하)</div>
            </div>
          </div>
          <div class="h-52">
            <canvas id="kpiRecontactTrendChart"></canvas>
          </div>
        </div>

        <!-- 섹션 4: KPI 4 (AI 상담 고도화 및 답변 품질 관리 — 3단계 뷰) -->
        <div class="space-y-5">
          <!-- 1단계 · 경영진 뷰 + 2단계 · 팀장/관리자 뷰 -->
          <div class="grid grid-cols-1 lg:grid-cols-12 gap-5">
            <!-- 1단계: 경영진 뷰 (안내형 AI 해결률 x 전체 참고 x 문서 개선 건수) -->
            <div class="lg:col-span-7 bg-white rounded-2xl border border-zinc-200/80 p-5 shadow-sm space-y-4">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span class="inline-block text-[10px] font-bold text-violet-700 bg-violet-50 px-2 py-0.5 rounded-full mb-1">1단계 · 성과 추이 (경영진 뷰)</span>
                  <h3 class="text-base font-bold text-zinc-900">🤖 AI가 실제로 더 똑똑해지고 있나? <span class="text-xs font-normal text-zinc-400 ml-1">(${esc(trendUnitLabel)})</span></h3>
                  <p class="text-xs text-zinc-500 mt-0.5">목표: <b>안내형 핵심 문의 AI 해결률 65%+</b> · 전산 처리형(취소·반품·배송변경·클레임) 제외 기준</p>
                </div>
              </div>
              <div class="grid grid-cols-3 gap-3">
                <div class="relative group rounded-xl bg-teal-50/70 border border-teal-200/80 p-3 cursor-help">
                  <div class="text-[11px] text-teal-800 font-semibold flex items-center gap-1">
                    <span>🎯 안내형 AI 해결률</span>
                    <span class="inline-flex items-center justify-center w-4 h-4 rounded-full bg-teal-200/80 text-teal-900 text-[10px] font-bold">?</span>
                  </div>
                  <div class="hidden group-hover:block absolute left-0 bottom-full mb-1.5 w-72 p-2.5 rounded-xl bg-zinc-900 text-white text-[11px] leading-relaxed font-normal shadow-lg z-50 pointer-events-none">
                    <b>지식·안내형 10대 핵심 문의 기준</b><br/>문서(FAQ·아티클)로 AI가 직접 끝낼 수 있는 문의만 집계합니다.<br/><span class="text-zinc-300">포함: 제품정보·추천/비교·사용방법·제조일자·이벤트/행사·입고일정·구매처·마음박스·마일리지/쿠폰·가입/탈퇴</span>
                  </div>
                  <div class="text-lg font-extrabold text-teal-900 tnum mt-0.5">${ai.info_rate !== null ? ai.info_rate + "%" : "-"}</div>
                  <div class="text-[10px] text-teal-700">안내형 ${fmtNum(ai.info_cmp)} / ${fmtNum(ai.info_in)}건 (목표 65%+)</div>
                </div>
                <div class="rounded-xl bg-violet-50/70 border border-violet-100 p-3">
                  <div class="text-[11px] text-violet-800 font-semibold">🛡️ AI 직접 처리 (방어)</div>
                  <div class="text-lg font-extrabold text-violet-900 tnum mt-0.5">${fmtNum(ai.ai_completed)}건</div>
                  <div class="text-[10px] text-violet-700">전체 해결률 ${ai.self_rate !== null ? ai.self_rate + "%" : "-"} (채팅 ${ai.chat_rate !== null ? ai.chat_rate + "%" : "-"} · 톡톡 ${ai.naver_rate !== null ? ai.naver_rate + "%" : "-"})</div>
                </div>
                <div class="relative group rounded-xl bg-amber-50/70 border border-amber-200/70 p-3 cursor-help">
                  <div class="text-[11px] text-amber-800 font-semibold flex items-center gap-1">
                    <span>🛠️ 문서 개선 · 참고품질</span>
                    <span class="inline-flex items-center justify-center w-4 h-4 rounded-full bg-amber-200/80 text-amber-900 text-[10px] font-bold">?</span>
                  </div>
                  <div class="hidden group-hover:block absolute right-0 bottom-full mb-1.5 w-64 p-2.5 rounded-xl bg-zinc-900 text-white text-[11px] leading-relaxed font-normal shadow-lg z-50 pointer-events-none">
                    <b>문서 개선 완료 & 채널톡 공식 품질(참고)</b><br/>ALF 모니터링 보드 완료 건수와 채널톡 자동 채점(alfCxScore 4점+) 참고 수치입니다.
                  </div>
                  <div class="text-lg font-bold text-amber-900 tnum mt-0.5">${fmtNum(devAgg.done)}건</div>
                  <div class="text-[10px] text-amber-700">완료율 ${devDoneRate !== null ? devDoneRate + "%" : "-"} · 품질(참고) ${ai.cx_pass_rate !== null ? ai.cx_pass_rate + "%" : "-"}</div>
                </div>
              </div>
              <div class="h-60">
                <canvas id="kpiAiTrendChart"></canvas>
              </div>
            </div>

            <!-- 2단계: 팀장/관리자 뷰 (ALF 모니터링 보드 실시간 연동 + 2주 후 재발 방지율) -->
            <div class="lg:col-span-5 bg-white rounded-2xl border border-zinc-200/80 p-5 shadow-sm flex flex-col justify-between space-y-3">
              <div>
                <div class="flex items-center justify-between gap-2">
                  <div>
                    <span class="inline-block text-[10px] font-bold text-teal-700 bg-teal-50 px-2 py-0.5 rounded-full mb-1">2단계 · 수정·재발 관리 (팀장 뷰)</span>
                    <h3 class="text-base font-bold text-zinc-900">📋 발견된 AI 문제, 고치고 재발 안 했나?</h3>
                  </div>
                  <a href="https://docs.google.com/spreadsheets/d/1mxEyU4WRbGnOxu7cKnJyUowd3bpOFeXcNSfN2GyjsIA/edit" target="_blank" rel="noopener" class="text-[11px] font-semibold text-teal-700 bg-teal-50 hover:bg-teal-100 border border-teal-200 px-2.5 py-1 rounded-lg whitespace-nowrap">시트 열기 ↗</a>
                </div>
                <p class="text-xs text-zinc-500 mt-0.5">ALF 모니터링 보드 연동 (${esc(ctx.label)} 기준 · 수정 95%+ · 재발방지 90%+)</p>

                <!-- 선택 기간 처리 현황 요약 (좌측 필터 연동) -->
                <div class="grid grid-cols-3 gap-2 mt-3">
                  <div class="rounded-xl bg-teal-50/70 border border-teal-100 px-2.5 py-2">
                    <div class="text-[10px] text-teal-800 font-semibold">수정 완료</div>
                    <div class="text-sm font-extrabold text-teal-900 tnum mt-0.5">${fmtNum(devAgg.done)} <span class="text-[11px] font-medium text-teal-700">/ ${fmtNum(devAgg.total)}건</span></div>
                  </div>
                  <div class="rounded-xl bg-zinc-50 border border-zinc-200/80 px-2.5 py-2">
                    <div class="text-[10px] text-zinc-600 font-semibold">완료율 · 소요</div>
                    <div class="text-sm font-extrabold text-zinc-900 tnum mt-0.5">${devDoneRate !== null ? devDoneRate + "%" : "-"} <span class="text-[11px] font-medium text-zinc-500">(${devAvgDays !== null ? devAvgDays + "일" : "-"})</span></div>
                  </div>
                  <div class="relative group rounded-xl bg-indigo-50/70 border border-indigo-100 px-2.5 py-2 cursor-help">
                    <div class="text-[10px] text-indigo-800 font-semibold flex items-center gap-0.5">
                      <span>재발 방지율</span>
                      <span class="inline-flex items-center justify-center w-3.5 h-3.5 rounded-full bg-indigo-200/80 text-indigo-900 text-[9px] font-bold">?</span>
                    </div>
                    <div class="hidden group-hover:block absolute right-0 bottom-full mb-1.5 w-60 p-2.5 rounded-xl bg-zinc-900 text-white text-[11px] leading-relaxed font-normal shadow-lg z-50 pointer-events-none">
                      <b>2주 후 재발 방지율 (목표 90%+)</b><br/>ALF 모니터링 보드 <b>N열(재발여부)</b>에 '미재발' / '재발'을 기록하면 자동 집계됩니다.
                    </div>
                    <div class="text-sm font-extrabold text-indigo-900 tnum mt-0.5">${devRecurPreventRate !== null ? devRecurPreventRate + "%" : "체크 대기"}</div>
                    <div class="text-[9px] text-indigo-600">확인 ${fmtNum(devAgg.recur_checked)} · 재발 ${fmtNum(devAgg.recur_fail)}</div>
                  </div>
                </div>

                <!-- 항목별 보강 분포 칩 -->
                <div class="flex flex-wrap gap-1.5 mt-2.5">
                  ${
                    Object.entries(devAgg.cats).length
                      ? Object.entries(devAgg.cats)
                          .sort((a, b) => b[1] - a[1])
                          .map(([k, v]) => `<span class="px-2 py-0.5 rounded-md bg-zinc-100 text-zinc-700 text-[11px] font-medium">${esc(k)} <b class="text-zinc-900">${fmtNum(v)}</b></span>`)
                          .join("")
                      : `<span class="text-xs text-zinc-400">선택 기간 내 신규 보강 기록 없음</span>`
                  }
                </div>
              </div>

              <!-- 미완료(진행 중) 이슈 알림 리스트 -->
              <div class="border-t border-zinc-100 pt-3 flex-1">
                <div class="flex items-center justify-between mb-2">
                  <span class="text-xs font-bold text-zinc-800">📌 현재 미완료(진행 중) 누적 이슈 <span class="text-rose-600">(${esc(ctx.year)}년 전체 ${fmtNum(devPendingList.length)}건)</span></span>
                  <span class="text-[10px] text-zinc-400">완료 전까지 상시 표시</span>
                </div>
                <div class="overflow-y-auto max-h-48 space-y-1.5">
                  ${
                    devPendingList.length
                      ? devPendingList
                          .slice(0, 8)
                          .map(
                            (it) => `
                        <div class="rounded-lg bg-rose-50/60 border border-rose-100 p-2 text-xs flex items-start justify-between gap-2">
                          <div class="min-w-0">
                            <div class="flex items-center gap-1.5 text-[11px]">
                              <span class="font-bold text-rose-700">#${esc(it.no)}</span>
                              <span class="px-1.5 py-0.2 rounded bg-white border border-rose-200 text-zinc-700 text-[10px]">${esc(it.category)}</span>
                              <span class="text-zinc-500">${esc(it.manager)} · ${esc(it.date)}</span>
                            </div>
                            <div class="text-zinc-800 mt-0.5 truncate" title="${esc(it.issue)}">${esc(it.issue || "(내용 미기재)")}</div>
                          </div>
                          ${it.link ? `<a href="${esc(it.link)}" target="_blank" rel="noopener" class="text-[10px] font-semibold text-teal-700 hover:underline whitespace-nowrap">원문 ↗</a>` : ""}
                        </div>`
                          )
                          .join("")
                      : `<div class="rounded-xl bg-emerald-50/70 border border-emerald-100 p-4 text-center text-xs text-emerald-800 font-medium">✅ 현재 미완료(진행 중) AI 이슈가 없습니다!</div>`
                  }
                </div>
              </div>
            </div>
          </div>

          <!-- 3단계 · 실무자 뷰 (안내형 핵심 6대 문의 월별 AI 해결률 추이 + 신호등) -->
          <div class="bg-white rounded-2xl border border-zinc-200/80 p-5 shadow-sm space-y-3">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div>
                <span class="inline-block text-[10px] font-bold text-amber-700 bg-amber-50 px-2 py-0.5 rounded-full mb-1">3단계 · 우선순위 타겟 (실무자 뷰)</span>
                <h3 class="text-base font-bold text-zinc-900">🎯 다음 주에 어떤 문서를 고쳐야 AI 해결률이 바로 오르나?</h3>
                <p class="text-xs text-zinc-500 mt-0.5">전산 처리형(취소·반품) 제외 · 문서(FAQ·아티클) 보강으로 즉시 개선 가능한 <b>안내형 핵심 6대 문의</b> 최근 4개월 추이</p>
              </div>
              <div class="flex items-center gap-2 text-[11px] text-zinc-500">
                <span class="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 font-semibold">🟢 우수 / 개선 중 (65%↑·+3%p↑)</span>
                <span class="px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 font-semibold">🟡 유지</span>
                <span class="px-2 py-0.5 rounded-full bg-rose-50 text-rose-700 font-semibold">🔴 집중 보강 (45%↓·하락)</span>
              </div>
            </div>
            <div class="overflow-x-auto">
              <table class="w-full text-xs">
                <thead class="text-zinc-500 border-b border-zinc-200 bg-zinc-50/80">
                  <tr>
                    <th class="py-2 px-3 text-left">핵심 문의 유형</th>
                    ${corePeriods.map((p) => `<th class="py-2 px-3 text-center">${esc(p.slice(5))}월</th>`).join("")}
                    <th class="py-2 px-3 text-center">최근 흐름</th>
                    <th class="py-2 px-3 text-center">액션 신호</th>
                  </tr>
                </thead>
                <tbody class="divide-y divide-zinc-100">
                  ${
                    coreTags.length && corePeriods.length
                      ? coreTags
                          .map((ct) => {
                            const srcMap = ct.by_month || {};
                            const minN = 10;
                            const cells = corePeriods.map((p) => {
                              const b = srcMap[p];
                              if (!b || !b.in) return { rate: null, stable: false, txt: "-" };
                              const r = +((b.cmp / b.in) * 100).toFixed(1);
                              const stable = b.in >= minN;
                              return {
                                rate: r,
                                stable,
                                txt: stable
                                  ? `${r}% <span class="text-[10px] text-zinc-400">(${b.cmp}/${b.in})</span>`
                                  : `<span class="text-zinc-400">${r}% (${b.cmp}/${b.in})</span>`,
                              };
                            });
                            const stableRates = cells.filter((c) => c.stable && c.rate !== null).map((c) => c.rate);
                            let diff = null;
                            if (stableRates.length >= 2) {
                              diff = +(stableRates[stableRates.length - 1] - stableRates[0]).toFixed(1);
                            }
                            const lastRate = stableRates.length ? stableRates[stableRates.length - 1] : null;
                            let badge = `<span class="px-2 py-0.5 rounded-full bg-zinc-100 text-zinc-500 font-semibold">표본 수집중</span>`;
                            if (diff !== null) {
                              if ((lastRate !== null && lastRate >= 65) || diff >= 3.0) {
                                badge = `<span class="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 font-semibold">🟢 ${lastRate !== null && lastRate >= 65 ? "목표 달성" : "개선 중"}</span>`;
                              } else if (diff <= -3.0 || (lastRate !== null && lastRate < 45)) {
                                badge = `<span class="px-2 py-0.5 rounded-full bg-rose-50 text-rose-700 border border-rose-200 font-semibold">🔴 집중 보강</span>`;
                              } else {
                                badge = `<span class="px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 border border-amber-200 font-semibold">🟡 유지</span>`;
                              }
                            }
                            const diffTxt = diff === null ? "-" : (diff > 0 ? `<span class="text-emerald-700 font-bold">+${diff}%p</span>` : diff < 0 ? `<span class="text-rose-600 font-bold">${diff}%p</span>` : `<span class="text-zinc-500">0.0%p</span>`);
                            return `
                              <tr class="hover:bg-zinc-50">
                                <td class="py-2 px-3 font-bold text-zinc-800">${esc(ct.label)} <span class="text-[10px] font-normal text-zinc-400 ml-1">${esc(ct.tag)}</span></td>
                                ${cells.map((c) => `<td class="py-2 px-3 text-center tnum font-semibold text-zinc-700">${c.txt}</td>`).join("")}
                                <td class="py-2 px-3 text-center tnum">${diffTxt}</td>
                                <td class="py-2 px-3 text-center">${badge}</td>
                              </tr>`;
                          })
                          .join("")
                      : `<tr><td colspan="7" class="py-6 text-center text-zinc-400">핵심 태그 데이터가 없습니다.</td></tr>`
                  }
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    `;

    const btnA = document.getElementById("kpiValidBtnA");
    const btnB = document.getElementById("kpiValidBtnB");
    const chkP = document.getElementById("kpiDeductPromiseChk");
    const chkNf = document.getElementById("kpiExcludeNonFaultChk");
    if (btnA) btnA.addEventListener("click", () => { kpiValidMode = "A"; renderKpi2027(); });
    if (btnB) btnB.addEventListener("click", () => { kpiValidMode = "B"; renderKpi2027(); });
    if (chkP) chkP.addEventListener("change", (e) => { kpiDeductPromise = !!e.target.checked; renderKpi2027(); });
    if (chkNf) chkNf.addEventListener("change", (e) => { kpiExcludeNonFault = !!e.target.checked; renderKpi2027(); });

    renderValidChart(validMap, ctx.trendKeys, isWeek);
    renderRecontactChart(rcMap, ctx.trendKeys, isWeek);
    renderAiChart(aiMap, devMap, ctx.trendKeys, isWeek);
  }

  function renderRecontactChart(rcMap, trendKeys, isWeek) {
    const canvas = document.getElementById("kpiRecontactTrendChart");
    if (!canvas || typeof Chart === "undefined") return;
    if (chartRecontactTrend) { chartRecontactTrend.destroy(); chartRecontactTrend = null; }

    const labels = trendKeys.map((k) => (isWeek ? k.replace(/^\d{4}-/, "") : k.slice(5) + "월"));
    const realRates = [];
    const targetLine = [];

    for (const k of trendKeys) {
      const d = rcMap ? rcMap[k] : null;
      const denom = d ? (d.customer_identifiable || d.customer_total || 0) : 0;
      const r = denom ? +(((d.real_recontact || 0) / denom) * 100).toFixed(2) : null;
      realRates.push(r);
      targetLine.push(1.5);
    }

    const maxVal = Math.max(2.5, ...realRates.filter((v) => v !== null));
    const yMax = Math.ceil(maxVal + 0.6);

    chartRecontactTrend = new Chart(canvas.getContext("2d"), {
      type: "line",
      data: {
        labels,
        datasets: [
          {
            label: "실질 재문의율 %",
            data: realRates,
            borderColor: "#4f46e5",
            backgroundColor: "rgba(79,70,229,0.08)",
            borderWidth: 2.5,
            tension: 0.25,
            fill: true,
            pointRadius: 4,
            datalabels: {
              display: true,
              align: "top",
              offset: 4,
              color: "#3730a3",
              font: { size: 10, weight: "bold" },
              formatter: (v) => (v !== null && v !== undefined ? v.toFixed(1) + "%" : ""),
            },
          },
          {
            label: "목표 (1.5% 이하)",
            data: targetLine,
            borderColor: "#ef4444",
            borderDash: [5, 5],
            borderWidth: 1.5,
            pointRadius: 0,
            fill: false,
            datalabels: { display: false },
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        layout: { padding: { top: 14, right: 8 } },
        plugins: { legend: { position: "top", labels: { boxWidth: 12, font: { size: 11 } } } },
        scales: {
          y: { min: 0, max: yMax, ticks: { callback: (v) => v + "%", font: { size: 11 } } },
          x: { ticks: { font: { size: 11 } } },
        },
      },
    });
  }

  function renderValidChart(validMap, trendKeys, isWeek) {
    const canvas = document.getElementById("kpiValidTrendChart");
    if (!canvas || typeof Chart === "undefined") return;
    if (chartValidTrend) { chartValidTrend.destroy(); chartValidTrend = null; }

    const labels = trendKeys.map((k) => (isWeek ? k.replace(/^\d{4}-/, "") : k.slice(5) + "월"));
    const seriesA = [];
    const seriesB = [];
    const targetLine = [];

    for (const k of trendKeys) {
      const d = validMap[k];
      if (!d) {
        seriesA.push(null); seriesB.push(null); targetLine.push(95);
        continue;
      }
      const pf = kpiDeductPromise ? (d.promise_fail || 0) : 0;
      const rA = d.np_tot ? +((Math.max(0, (d.np_ok8 || 0) - pf) / d.np_tot) * 100).toFixed(1) : null;
      const totB = (d.np_tot || 0) + (d.ph_tot || 0);
      const rB = totB && (d.ph_tot || 0) > 0 ? +((Math.max(0, (d.np_ok8 || 0) + (d.ph_ok8 || 0) - pf) / totB) * 100).toFixed(1) : null;
      seriesA.push(rA);
      seriesB.push(rB);
      targetLine.push(95);
    }

    const allVals = [...seriesA, ...seriesB].filter((v) => v !== null && v !== undefined);
    const minVal = allVals.length ? Math.min(...allVals, 95) : 90;
    const yMin = minVal >= 92 ? 90 : Math.max(0, Math.floor((minVal - 4) / 5) * 5);

    chartValidTrend = new Chart(canvas.getContext("2d"), {
      type: "line",
      data: {
        labels,
        datasets: [
          {
            label: "채팅·톡톡 기준 %",
            data: seriesA,
            borderColor: "#0f766e",
            backgroundColor: "rgba(15,118,110,0.08)",
            borderWidth: kpiValidMode === "A" ? 3 : 1.5,
            tension: 0.25,
            fill: kpiValidMode === "A",
            pointRadius: kpiValidMode === "A" ? 4.5 : 2.5,
            datalabels: {
              display: kpiValidMode === "A",
              align: "bottom",
              offset: 6,
              color: "#0f766e",
              font: { size: 10, weight: "bold" },
              formatter: (v) => (v !== null && v !== undefined ? v.toFixed(1) + "%" : ""),
            },
          },
          {
            label: "전화 포함 전체 %",
            data: seriesB,
            borderColor: "#0284c7",
            backgroundColor: "rgba(2,132,199,0.08)",
            borderWidth: kpiValidMode === "B" ? 3 : 1.5,
            tension: 0.25,
            fill: kpiValidMode === "B",
            pointRadius: kpiValidMode === "B" ? 4.5 : 2.5,
            datalabels: {
              display: kpiValidMode === "B",
              align: "top",
              offset: 5,
              color: "#0369a1",
              font: { size: 10, weight: "bold" },
              formatter: (v) => (v !== null && v !== undefined ? v.toFixed(1) + "%" : ""),
            },
          },
          {
            label: "목표 (95%)",
            data: targetLine,
            borderColor: "#ef4444",
            borderDash: [5, 5],
            borderWidth: 1.5,
            pointRadius: 0,
            fill: false,
            datalabels: { display: false },
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        layout: { padding: { top: 14, right: 8 } },
        plugins: { legend: { position: "top", labels: { boxWidth: 12, font: { size: 11 } } } },
        scales: {
          y: { min: yMin, max: 101, ticks: { stepSize: yMin >= 90 ? 2 : 5, callback: (v) => (v <= 100 ? v + "%" : ""), font: { size: 11 } } },
          x: { ticks: { font: { size: 11 } } },
        },
      },
    });
  }

  function renderAiChart(aiMap, devMap, trendKeys, isWeek) {
    const canvas = document.getElementById("kpiAiTrendChart");
    if (!canvas || typeof Chart === "undefined") return;
    if (chartAiTrend) { chartAiTrend.destroy(); chartAiTrend = null; }

    const labels = trendKeys.map((k) => (isWeek ? k.replace(/^\d{4}-/, "") : k.slice(5) + "월"));
    const infoRates = [];
    const selfRates = [];
    const targetLine = [];
    const devCounts = [];

    for (const k of trendKeys) {
      const d = aiMap[k];
      infoRates.push(d && d.info_in ? +((d.info_cmp / d.info_in) * 100).toFixed(1) : null);
      selfRates.push(d && d.ai_inflow ? +((d.ai_completed / d.ai_inflow) * 100).toFixed(1) : null);
      targetLine.push(65);
      const dv = devMap ? devMap[k] : null;
      devCounts.push(dv ? dv.done || 0 : 0);
    }

    const datasets = [
      {
        type: "line",
        label: "안내형 AI 해결률 % (핵심 KPI)",
        data: infoRates,
        borderColor: "#0f766e",
        backgroundColor: "rgba(15,118,110,0.08)",
        borderWidth: 2.8,
        tension: 0.25,
        spanGaps: true,
        pointRadius: 4,
        yAxisID: "y",
        datalabels: {
          display: true,
          align: "top",
          offset: 4,
          color: "#0f766e",
          font: { size: 10, weight: "bold" },
          formatter: (v) => (v !== null && v !== undefined ? v.toFixed(0) + "%" : ""),
        },
      },
      {
        type: "line",
        label: "전체 AI 해결률 % (참고)",
        data: selfRates,
        borderColor: "#7c3aed",
        borderWidth: 1.8,
        borderDash: [3, 3],
        tension: 0.25,
        pointRadius: 2.5,
        yAxisID: "y",
        datalabels: { display: false },
      },
      {
        type: "line",
        label: "목표 (65%)",
        data: targetLine,
        borderColor: "#ef4444",
        borderDash: [5, 5],
        borderWidth: 1.5,
        pointRadius: 0,
        fill: false,
        yAxisID: "y",
        datalabels: { display: false },
      },
      {
        type: "bar",
        label: "문서 개선 완료 (건)",
        data: devCounts,
        backgroundColor: "rgba(245, 158, 11, 0.25)",
        borderColor: "rgba(217, 119, 6, 0.7)",
        borderWidth: 1,
        borderRadius: 4,
        yAxisID: "y1",
        order: 3,
        datalabels: {
          display: (ctx) => (ctx.dataset.data[ctx.dataIndex] || 0) > 0,
          anchor: "end",
          align: "top",
          offset: 1,
          color: "#b45309",
          font: { size: 10, weight: "bold" },
          formatter: (v) => v + "건",
        },
      },
    ];

    chartAiTrend = new Chart(canvas.getContext("2d"), {
      type: "bar",
      data: { labels, datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        layout: { padding: { top: 12, right: 6 } },
        plugins: { legend: { position: "top", labels: { boxWidth: 12, font: { size: 11 } } } },
        scales: {
          y: { position: "left", min: 0, max: 105, ticks: { callback: (v) => (v <= 100 ? v + "%" : ""), font: { size: 11 } } },
          y1: {
            position: "right",
            display: true,
            beginAtZero: true,
            grid: { drawOnChartArea: false },
            ticks: { callback: (v) => v + "건", font: { size: 10 } },
          },
          x: { ticks: { font: { size: 11 } } },
        },
      },
    });
  }

  window.renderKpi2027 = renderKpi2027;
})();
