(function () {
  "use strict";

  let kpiValidMode = "A"; // "A": 비전화(채팅·톡톡) 전용, "B": 전 채널 통합(전화 포함)
  let kpiDeductPromise = true;
  let chartValidTrend = null;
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

    const csat = aggregateCsat(csatMap, ctx.keys);
    const valid = aggregateValid(validMap, ctx.keys);
    const ai = aggregateAi(aiMap, ctx.keys);
    const rc = aggregateRecontact(ctx);

    const csatOk = csat.sat_rate !== null ? csat.sat_rate >= (targets.csat_rate || 85) : null;
    const validOk = valid.activeRate !== null ? valid.activeRate >= (targets.valid_answer_rate || 95) : null;
    const rcOk = rc.real_rate !== null ? rc.real_rate <= (targets.recontact_rate || 1.5) : null;
    const aiOk = ai.self_rate !== null ? ai.self_rate >= (targets.ai_self_rate || 45) : null;

    const topTransferTags = (data.ai.transfer_top_tags && data.ai.transfer_top_tags[ctx.year]) || [];
    const lowItems = (data.csat.low_items || []).filter((it) => {
      if (isWeek) return ctx.keys.includes(it.week);
      return ctx.keys.includes(it.ym);
    });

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
            <span class="px-2.5 py-1 rounded-lg bg-zinc-100 text-zinc-700 font-medium">핵심 KPI 4종 (가중치 30·20·20·10%)</span>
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
                <span class="text-xs font-bold text-teal-700 bg-teal-50 px-2 py-0.5 rounded-md">KPI 2 · 가중치 20%</span>
                ${statusBadge(validOk)}
              </div>
              <div class="text-sm font-bold text-zinc-900 mt-2">⚡ 24h 내 최초 유효 답변율</div>
              <div class="mt-2 flex items-baseline gap-2">
                <span class="text-2xl font-extrabold text-teal-700 tnum">${valid.activeRate !== null ? valid.activeRate + "%" : "-"}</span>
                <span class="text-[11px] font-semibold text-zinc-500">${kpiValidMode === "A" ? "안A 비전화" : "안B 전채널"}</span>
              </div>
              <div class="text-[11px] text-zinc-500 mt-1">목표: <b>95% 이상</b> · 모수 ${fmtNum(valid.activeDenom)}건</div>
            </div>
            <div class="mt-3 pt-2.5 border-t border-zinc-100 flex items-center justify-between text-[11px] text-zinc-500">
              <span>지연 ${fmtNum(valid.delayCnt)} · 미응답 ${fmtNum(valid.np_no_ans)} · 미발신 ${fmtNum(valid.promise_fail)}</span>
            </div>
          </div>

          <!-- KPI 3: 7일 재인입율 -->
          <div class="bg-white rounded-2xl border border-zinc-200/80 p-4 shadow-sm flex flex-col justify-between">
            <div>
              <div class="flex items-center justify-between gap-2">
                <span class="text-xs font-bold text-indigo-700 bg-indigo-50 px-2 py-0.5 rounded-md">KPI 3 · 가중치 20%</span>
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
              <span class="text-zinc-500">미발신 ${fmtNum(rc.promise_no_ob)}건</span>
              <button type="button" onclick="window.switchView && window.switchView('recontact')" class="text-indigo-600 hover:underline font-semibold">상세 보기 →</button>
            </div>
          </div>

          <!-- KPI 4: AI 상담 운영 -->
          <div class="bg-white rounded-2xl border border-zinc-200/80 p-4 shadow-sm flex flex-col justify-between">
            <div>
              <div class="flex items-center justify-between gap-2">
                <span class="text-xs font-bold text-violet-700 bg-violet-50 px-2 py-0.5 rounded-md">KPI 4 · 가중치 10%</span>
                ${statusBadge(aiOk)}
              </div>
              <div class="text-sm font-bold text-zinc-900 mt-2">🤖 AI 상담 운영 & 품질</div>
              <div class="mt-2 flex items-baseline gap-2">
                <span class="text-2xl font-extrabold text-violet-700 tnum">${ai.cx_pass_rate !== null ? ai.cx_pass_rate + "%" : (ai.self_rate !== null ? ai.self_rate + "%" : "-")}</span>
                <span class="text-[11px] font-semibold text-zinc-500">${ai.cx_pass_rate !== null ? "alfCxScore 4.0+" : "자체처리"}</span>
              </div>
              <div class="text-[11px] text-zinc-500 mt-1">목표: <b>품질 85%+</b> / <b>자체처리 45%+</b></div>
            </div>
            <div class="mt-3 pt-2.5 border-t border-zinc-100 flex items-center justify-between text-[11px] text-zinc-500">
              <span>자체처리 <b>${ai.self_rate !== null ? ai.self_rate + "%" : "-"}</b> (톡톡 ${ai.naver_rate !== null ? ai.naver_rate + "%" : "-"})</span>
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
            <div class="text-xs text-zinc-500">
              기간 응답률: <b>${csat.resp_rate !== null ? csat.resp_rate + "%" : "-"}</b> (${fmtNum(csat.resp)} / ${fmtNum(csat.agent_handled)}건)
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

        <!-- 섹션 2: KPI 2 (24시간 내 최초 유효 답변율 — 안 A/B 토글) -->
        <div class="bg-white rounded-2xl border border-zinc-200/80 p-5 shadow-sm space-y-4">
          <div class="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 class="text-base font-bold text-zinc-900">⚡ [KPI 2] 24시간(1영업일) 내 최초 유효 답변율 <span class="text-xs font-normal text-zinc-400 ml-1">(${esc(trendUnitLabel)})</span></h3>
              <p class="text-xs text-zinc-500 mt-0.5">영업시간(<code>InOperation</code>) 기준 · 주말/공휴일 자동 제외 · 종료(Closed) 및 프로세스 안내 보류(Snoozed) 기준</p>
            </div>
            <div class="flex flex-wrap items-center gap-2">
              <div class="inline-flex rounded-lg bg-zinc-100 p-0.5 border border-zinc-200">
                <button type="button" id="kpiValidBtnA" class="px-3 py-1.5 rounded-md text-xs font-semibold transition ${kpiValidMode === "A" ? "bg-teal-700 text-white shadow-sm" : "text-zinc-600 hover:text-zinc-900"}">안 A · 비전화(채팅·톡톡)</button>
                <button type="button" id="kpiValidBtnB" class="px-3 py-1.5 rounded-md text-xs font-semibold transition ${kpiValidMode === "B" ? "bg-teal-700 text-white shadow-sm" : "text-zinc-600 hover:text-zinc-900"}">안 B · 전 채널(전화 포함)</button>
              </div>
              <label class="inline-flex items-center gap-1.5 text-xs text-zinc-700 bg-zinc-50 px-2.5 py-1.5 rounded-lg border border-zinc-200 cursor-pointer">
                <input type="checkbox" id="kpiDeductPromiseChk" ${kpiDeductPromise ? "checked" : ""} class="rounded text-teal-600" />
                <span>확인약속 미발신 차감 (${fmtNum(valid.promise_fail)}건)</span>
              </label>
            </div>
          </div>

          <div class="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-3">
            <div class="rounded-xl bg-teal-50/70 border border-teal-100 p-3">
              <div class="text-[11px] text-teal-800 font-semibold">안 A (비전화)</div>
              <div class="text-lg font-extrabold text-teal-900 tnum mt-0.5">${valid.rateA !== null ? valid.rateA + "%" : "-"}</div>
              <div class="text-[10px] text-teal-700">모수 ${fmtNum(valid.np_tot)}건</div>
            </div>
            <div class="rounded-xl bg-sky-50/70 border border-sky-100 p-3">
              <div class="text-[11px] text-sky-800 font-semibold">안 B (전 채널)</div>
              <div class="text-lg font-extrabold text-sky-900 tnum mt-0.5">${valid.rateB !== null ? valid.rateB + "%" : "-"}</div>
              <div class="text-[10px] text-sky-700">모수 ${fmtNum(valid.np_tot + valid.ph_tot)}건</div>
            </div>
            <div class="rounded-xl bg-zinc-50 border border-zinc-200/70 p-3">
              <div class="text-[11px] text-zinc-500 font-medium">💬 채팅 1영업일 내</div>
              <div class="text-lg font-bold text-zinc-900 tnum mt-0.5">${fmtPct(valid.chat_ok8, valid.chat_tot, 2)}</div>
              <div class="text-[10px] text-zinc-500">${fmtNum(valid.chat_ok8)} / ${fmtNum(valid.chat_tot)}</div>
            </div>
            <div class="rounded-xl bg-zinc-50 border border-zinc-200/70 p-3">
              <div class="text-[11px] text-zinc-500 font-medium">🟢 네이버톡톡 1영업일 내</div>
              <div class="text-lg font-bold text-zinc-900 tnum mt-0.5">${fmtPct(valid.naver_ok8, valid.naver_tot, 2)}</div>
              <div class="text-[10px] text-zinc-500">${fmtNum(valid.naver_ok8)} / ${fmtNum(valid.naver_tot)}</div>
            </div>
            <div class="rounded-xl bg-zinc-50 border border-zinc-200/70 p-3">
              <div class="text-[11px] text-zinc-500 font-medium">1영업일 내 종결 / 스누즈</div>
              <div class="text-lg font-bold text-zinc-900 tnum mt-0.5">${valid.close8Rate !== null ? valid.close8Rate + "%" : "-"}</div>
              <div class="text-[10px] text-zinc-500">스누즈 전환 ${fmtNum(valid.np_snooze)}건</div>
            </div>
            <div class="rounded-xl bg-zinc-50 border border-zinc-200/70 p-3">
              <div class="text-[11px] text-zinc-500 font-medium">⚡ 영업 2시간 내 응답</div>
              <div class="text-lg font-bold text-zinc-900 tnum mt-0.5">${valid.rate2h !== null ? valid.rate2h + "%" : "-"}</div>
              <div class="text-[10px] text-zinc-500">비전화 초고속 지표</div>
            </div>
          </div>

          <div class="h-60">
            <canvas id="kpiValidTrendChart"></canvas>
          </div>
        </div>

        <!-- 섹션 3: KPI 3 (동일 사유 7일 내 실질 재문의율 요약) -->
        <div class="bg-white rounded-2xl border border-zinc-200/80 p-5 shadow-sm space-y-4">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 class="text-base font-bold text-zinc-900">🔁 [KPI 3] 동일 사유 7일 내 실질 재문의율 <span class="text-xs font-normal text-zinc-400 ml-1">(${esc(ctx.label)})</span></h3>
              <p class="text-xs text-zinc-500 mt-0.5">전 채널 통합 (전화·채팅·네이버톡톡) · 목표: <b>1.5% 이하</b> (도전 1.0% 이하)</p>
            </div>
            <button type="button" onclick="window.switchView && window.switchView('recontact')" class="px-3 py-1.5 rounded-lg bg-indigo-50 text-indigo-700 hover:bg-indigo-100 text-xs font-semibold border border-indigo-200 transition">7. 재인입 분석 상세 보기 →</button>
          </div>
          <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
            <div class="rounded-xl bg-indigo-50/70 border border-indigo-100 p-3">
              <div class="text-[11px] text-indigo-800 font-semibold">🎯 실질 재인입율</div>
              <div class="text-lg font-extrabold text-indigo-900 tnum mt-0.5">${rc.real_rate !== null ? rc.real_rate + "%" : "-"}</div>
              <div class="text-[10px] text-indigo-700">${fmtNum(rc.real)} / ${fmtNum(rc.denom)}건</div>
            </div>
            <div class="rounded-xl bg-rose-50/70 border border-rose-100 p-3">
              <div class="text-[11px] text-rose-800 font-semibold">🔴 클레임 재인입</div>
              <div class="text-lg font-bold text-rose-900 tnum mt-0.5">${rc.claim_rate !== null ? rc.claim_rate + "%" : "-"}</div>
              <div class="text-[10px] text-rose-700">${fmtNum(rc.claim)}건 (목표 월 2건 이하)</div>
            </div>
            <div class="rounded-xl bg-sky-50/70 border border-sky-100 p-3">
              <div class="text-[11px] text-sky-800 font-semibold">🔵 단순 문의 재인입</div>
              <div class="text-lg font-bold text-sky-900 tnum mt-0.5">${fmtPct(rc.simple, rc.denom, 2)}</div>
              <div class="text-[10px] text-sky-700">${fmtNum(rc.simple)}건</div>
            </div>
            <div class="rounded-xl bg-amber-50/70 border border-amber-100 p-3">
              <div class="text-[11px] text-amber-800 font-semibold">⚠️ 확인약속 미발신</div>
              <div class="text-lg font-bold text-amber-900 tnum mt-0.5">${fmtNum(rc.promise_no_ob)}건</div>
              <div class="text-[10px] text-amber-700">목표 월 1건 이하</div>
            </div>
            <div class="rounded-xl bg-zinc-50 border border-zinc-200/70 p-3">
              <div class="text-[11px] text-zinc-500 font-medium">📞 부재·시간외</div>
              <div class="text-lg font-bold text-zinc-900 tnum mt-0.5">${fmtPct(rc.missed, rc.denom, 2)}</div>
              <div class="text-[10px] text-zinc-500">${fmtNum(rc.missed)}건 (목표 8.0% 이하)</div>
            </div>
            <div class="rounded-xl bg-zinc-50 border border-zinc-200/70 p-3">
              <div class="text-[11px] text-zinc-500 font-medium">🤖 AI·IVR 이관</div>
              <div class="text-lg font-bold text-zinc-900 tnum mt-0.5">${fmtPct(rc.bot, rc.denom, 2)}</div>
              <div class="text-[10px] text-zinc-500">${fmtNum(rc.bot)}건 (목표 2.0% 이하)</div>
            </div>
          </div>
        </div>

        <!-- 섹션 4: KPI 4 (AI 상담 운영 분석 & 품질) -->
        <div class="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div class="lg:col-span-7 bg-white rounded-2xl border border-zinc-200/80 p-5 shadow-sm space-y-4">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 class="text-base font-bold text-zinc-900">🤖 [KPI 4 · AI] AI(ALF) 자체 처리율 & 답변 품질 추이 <span class="text-xs font-normal text-zinc-400 ml-1">(${esc(trendUnitLabel)})</span></h3>
                <p class="text-xs text-zinc-500 mt-0.5">목표: <b>AI 답변 품질 통과율(alfCxScore ≥ 4.0) 85%+</b> · <b>자체 처리율 45%+</b></p>
              </div>
            </div>
            <div class="grid grid-cols-3 gap-3">
              <div class="rounded-xl bg-violet-50/70 border border-violet-100 p-3">
                <div class="text-[11px] text-violet-800 font-semibold">AI 답변 품질 (4.0+)</div>
                <div class="text-lg font-extrabold text-violet-900 tnum mt-0.5">${ai.cx_pass_rate !== null ? ai.cx_pass_rate + "%" : "-"}</div>
                <div class="text-[10px] text-violet-700">평가 ${fmtNum(ai.cx_eval)}건 · 저점(&lt;3) ${fmtNum(ai.cx_low3)}건</div>
              </div>
              <div class="rounded-xl bg-zinc-50 border border-zinc-200/70 p-3">
                <div class="text-[11px] text-zinc-600 font-semibold">💬 채팅 자체 처리율</div>
                <div class="text-lg font-bold text-zinc-900 tnum mt-0.5">${ai.chat_rate !== null ? ai.chat_rate + "%" : "-"}</div>
                <div class="text-[10px] text-zinc-500">${fmtNum(ai.chat_cmp)} / ${fmtNum(ai.chat_in)}건</div>
              </div>
              <div class="rounded-xl bg-amber-50/70 border border-amber-200/70 p-3">
                <div class="text-[11px] text-amber-800 font-semibold">🟢 톡톡 자체 처리율</div>
                <div class="text-lg font-bold text-amber-900 tnum mt-0.5">${ai.naver_rate !== null ? ai.naver_rate + "%" : "-"}</div>
                <div class="text-[10px] text-amber-700">${fmtNum(ai.naver_cmp)} / ${fmtNum(ai.naver_in)}건 (목표 42%+)</div>
              </div>
            </div>
            <div class="h-56">
              <canvas id="kpiAiTrendChart"></canvas>
            </div>
          </div>

          <div class="lg:col-span-5 bg-white rounded-2xl border border-zinc-200/80 p-5 shadow-sm space-y-3">
            <div>
              <h3 class="text-base font-bold text-zinc-900">📌 AI → 상담사 이관 TOP 유형 (${esc(ctx.year)}년 누적)</h3>
              <p class="text-xs text-zinc-500 mt-0.5">지식베이스·콘텐츠 개선 최우선 타겟</p>
            </div>
            <div class="overflow-y-auto max-h-72">
              <table class="w-full text-xs">
                <thead class="text-zinc-500 border-b border-zinc-200 bg-zinc-50/80 sticky top-0">
                  <tr>
                    <th class="py-2 px-2 text-left">순위</th>
                    <th class="py-2 px-2 text-left">상담 태그</th>
                    <th class="py-2 px-2 text-right">이관 건수</th>
                  </tr>
                </thead>
                <tbody class="divide-y divide-zinc-100">
                  ${
                    topTransferTags.length
                      ? topTransferTags
                          .slice(0, 12)
                          .map(
                            (t, i) => `
                        <tr class="hover:bg-zinc-50">
                          <td class="py-1.5 px-2 text-zinc-400 font-semibold">${i + 1}</td>
                          <td class="py-1.5 px-2 text-zinc-800 font-medium">${esc(t.tag)}</td>
                          <td class="py-1.5 px-2 text-right font-bold text-violet-700 tnum">${fmtNum(t.count)}건</td>
                        </tr>`
                          )
                          .join("")
                      : `<tr><td colspan="3" class="py-6 text-center text-zinc-400">해당 연도 AI 이관 데이터가 없습니다.</td></tr>`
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
    if (btnA) btnA.addEventListener("click", () => { kpiValidMode = "A"; renderKpi2027(); });
    if (btnB) btnB.addEventListener("click", () => { kpiValidMode = "B"; renderKpi2027(); });
    if (chkP) chkP.addEventListener("change", (e) => { kpiDeductPromise = !!e.target.checked; renderKpi2027(); });

    renderValidChart(validMap, ctx.trendKeys, isWeek);
    renderAiChart(aiMap, ctx.trendKeys, isWeek);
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

    chartValidTrend = new Chart(canvas.getContext("2d"), {
      type: "line",
      data: {
        labels,
        datasets: [
          {
            label: "안 A · 비전화(채팅·톡톡) %",
            data: seriesA,
            borderColor: "#0f766e",
            backgroundColor: "rgba(15,118,110,0.08)",
            borderWidth: kpiValidMode === "A" ? 3 : 1.5,
            tension: 0.25,
            fill: kpiValidMode === "A",
            pointRadius: 3.5,
          },
          {
            label: "안 B · 전 채널 통합 %",
            data: seriesB,
            borderColor: "#0284c7",
            backgroundColor: "rgba(2,132,199,0.08)",
            borderWidth: kpiValidMode === "B" ? 3 : 1.5,
            tension: 0.25,
            fill: kpiValidMode === "B",
            pointRadius: 3.5,
          },
          {
            label: "목표 (95%)",
            data: targetLine,
            borderColor: "#ef4444",
            borderDash: [5, 5],
            borderWidth: 1.5,
            pointRadius: 0,
            fill: false,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: "top", labels: { boxWidth: 12, font: { size: 11 } } } },
        scales: {
          y: { suggestedMin: 70, max: 100, ticks: { callback: (v) => v + "%", font: { size: 11 } } },
          x: { ticks: { font: { size: 11 } } },
        },
      },
    });
  }

  function renderAiChart(aiMap, trendKeys, isWeek) {
    const canvas = document.getElementById("kpiAiTrendChart");
    if (!canvas || typeof Chart === "undefined") return;
    if (chartAiTrend) { chartAiTrend.destroy(); chartAiTrend = null; }

    const labels = trendKeys.map((k) => (isWeek ? k.replace(/^\d{4}-/, "") : k.slice(5) + "월"));
    const selfRates = [];
    const naverRates = [];
    const cxPassRates = [];

    for (const k of trendKeys) {
      const d = aiMap[k];
      if (!d) {
        selfRates.push(null); naverRates.push(null); cxPassRates.push(null);
        continue;
      }
      selfRates.push(d.ai_inflow ? +((d.ai_completed / d.ai_inflow) * 100).toFixed(1) : null);
      naverRates.push(d.naver_in ? +((d.naver_cmp / d.naver_in) * 100).toFixed(1) : null);
      cxPassRates.push(d.cx_eval ? +((d.cx_pass4 / d.cx_eval) * 100).toFixed(1) : null);
    }

    chartAiTrend = new Chart(canvas.getContext("2d"), {
      type: "line",
      data: {
        labels,
        datasets: [
          {
            label: "AI 답변 품질 통과율 (4.0+) %",
            data: cxPassRates,
            borderColor: "#7c3aed",
            backgroundColor: "rgba(124,58,237,0.08)",
            borderWidth: 2.5,
            tension: 0.25,
            spanGaps: true,
            pointRadius: 4,
          },
          {
            label: "전체 자체 처리율 %",
            data: selfRates,
            borderColor: "#0f766e",
            borderWidth: 2.5,
            tension: 0.25,
            pointRadius: 3.5,
          },
          {
            label: "네이버톡톡 자체 처리율 %",
            data: naverRates,
            borderColor: "#f59e0b",
            borderDash: [4, 3],
            borderWidth: 2,
            tension: 0.25,
            pointRadius: 3,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: "top", labels: { boxWidth: 12, font: { size: 11 } } } },
        scales: {
          y: { suggestedMin: 20, max: 100, ticks: { callback: (v) => v + "%", font: { size: 11 } } },
          x: { ticks: { font: { size: 11 } } },
        },
      },
    });
  }

  window.renderKpi2027 = renderKpi2027;
})();
