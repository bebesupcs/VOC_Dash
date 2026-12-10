(function () {
  "use strict";

  let rcWindowKey = "7d";
  let rcCatFilter = "all";
  let rcChannelFilter = "all";
  let rcAgentFilter = "all";
  let rcSearchQuery = "";
  let rcTrendChart = null;
  let rcTransChart = null;

  const CAT_META = {
    claim_escalation: {
      label: "🚨 클레임·이슈 심화",
      badge: "bg-red-100 text-red-800 border border-red-300 font-bold",
    },
    simple_callback: {
      label: "★ 단순확인 약속",
      badge: "bg-rose-100 text-rose-800 border border-rose-200 font-semibold",
    },
    chat_reopen: {
      label: "💬 동일창 재오픈",
      badge: "bg-purple-100 text-purple-800 border border-purple-200 font-semibold",
    },
    same_topic_followup: {
      label: "🔁 동일주제 추가·재문의",
      badge: "bg-amber-100 text-amber-800 border border-amber-200",
    },
    other_answered: {
      label: "기타 응대후 재인입",
      badge: "bg-amber-100 text-amber-800 border border-amber-200",
    },
    missed_or_drop: {
      label: "부재/미응대/시간외",
      badge: "bg-slate-100 text-slate-700 border border-slate-200",
    },
    excluded_wait_process: {
      label: "[제외] 회수·시일소요",
      badge: "bg-emerald-50 text-emerald-700 border border-emerald-200",
    },
    excluded_order_payment: {
      label: "[제외] 전화주문·입금",
      badge: "bg-teal-50 text-teal-700 border border-teal-200",
    },
    excluded_info_photo: {
      label: "[제외] 사진·정보요청/전환",
      badge: "bg-sky-50 text-sky-700 border border-sky-200",
    },
    excluded_outbound_callback: {
      label: "[제외] 당사발신 부재회신",
      badge: "bg-indigo-50 text-indigo-700 border border-indigo-200",
    },
    excluded_bot_ivr: {
      label: "🤖 [제외] IVR·AI이관/동시",
      badge: "bg-violet-50 text-violet-700 border border-violet-200",
    },
    excluded_diff_topic: {
      label: "[제외] 별개 주제 신규문의",
      badge: "bg-zinc-100 text-zinc-600 border border-zinc-200",
    },
  };

  function esc(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatMemoLines(str) {
    const raw = String(str == null ? "" : str).trim();
    if (!raw) return "-";
    // 베베숲 상담 메모의 ' / ' 구분자 및 줄바꿈을 깔끔한 다중 행으로 변환
    const parts = raw
      .split(/\s*\/\s*|\r?\n/)
      .map((p) => p.trim())
      .filter(Boolean);
    if (parts.length <= 1) return esc(raw);
    return parts.map((p) => `<div class="leading-relaxed">· ${esc(p)}</div>`).join("");
  }

  function fmtNum(n) {
    return Number(n || 0).toLocaleString("ko-KR");
  }

  function makeEmptyBucket() {
    return {
      total_inbound: 0,
      customer_total: 0,
      customer_identifiable: 0,
      partner_total: 0,
      partner_recontact: 0,
      raw_recontact: 0,
      excluded_wait_process: 0,
      excluded_order_payment: 0,
      excluded_info_photo: 0,
      excluded_outbound_callback: 0,
      excluded_bot_ivr: 0,
      excluded_diff_topic: 0,
      missed_or_drop: 0,
      missed_burst_deduped: 0,
      claim_escalation: 0,
      simple_callback: 0,
      simple_callback_no_ob: 0,
      chat_reopen: 0,
      same_topic_followup: 0,
      other_answered: 0,
      real_recontact: 0,
      adj_total_recontact: 0,
      reopened_chats: 0,
    };
  }

  function finalizeBucket(acc) {
    const denom = acc.customer_identifiable || acc.customer_total || 0;
    acc.coverage_pct = acc.customer_total ? +(acc.customer_identifiable / acc.customer_total * 100).toFixed(1) : 0;
    acc.excluded_total = (acc.excluded_wait_process || 0) + (acc.excluded_order_payment || 0) + (acc.excluded_info_photo || 0) + (acc.excluded_outbound_callback || 0) + (acc.excluded_bot_ivr || 0) + (acc.excluded_diff_topic || 0);
    acc.excluded_rate = denom ? +(acc.excluded_total / denom * 100).toFixed(2) : 0;
    acc.missed_rate = denom ? +(acc.missed_or_drop / denom * 100).toFixed(2) : 0;
    acc.real_rate = denom ? +(acc.real_recontact / denom * 100).toFixed(2) : 0;
    acc.simple_callback_rate = denom ? +(acc.simple_callback / denom * 100).toFixed(2) : 0;
    acc.other_answered_rate = denom ? +(acc.other_answered / denom * 100).toFixed(2) : 0;
    acc.adj_total_rate = denom ? +(acc.adj_total_recontact / denom * 100).toFixed(2) : 0;
    acc.partner_recontact_rate = acc.partner_total ? +(acc.partner_recontact / acc.partner_total * 100).toFixed(2) : 0;
    return acc;
  }

  function sumBuckets(buckets) {
    const acc = makeEmptyBucket();
    buckets.forEach((b) => {
      if (!b) return;
      Object.keys(acc).forEach((k) => {
        acc[k] += Number(b[k] || 0);
      });
    });
    return finalizeBucket(acc);
  }

  function getQuarterMonths(qKey) {
    // e.g. "2026-Q4" -> ["2026-10", "2026-11", "2026-12"]
    const m = String(qKey || "").match(/^(\d{4})-Q([1-4])$/);
    if (!m) return [];
    const yr = m[1];
    const q = Number(m[2]);
    const startM = (q - 1) * 3 + 1;
    return [0, 1, 2].map((i) => `${yr}-${String(startM + i).padStart(2, "0")}`);
  }

  function resolveSidebarContext(winData) {
    const E = window.VOC_ENGINE;
    const mode = (E && E.state && E.state.mode) || "yearly";
    const period = (E && typeof E.getPeriod === "function" && E.getPeriod()) || { key: "2026", label: "2026년 전체" };
    const pKey = String(period.key || "2026");
    const pLabel = period.label || pKey;

    if (mode === "weekly") {
      const wkShort = pKey.replace(/^\d{4}-/, ""); // "2026-W48" -> "W48"
      const is2026 = pKey.startsWith("2026");
      const bucket = (is2026 && winData.by_week && winData.by_week[wkShort]) || finalizeBucket(makeEmptyBucket());
      return {
        mode,
        periodKey: pKey,
        periodLabel: `${pLabel} (${period.week_of_month || wkShort})`,
        bucket,
        matchCase: (c) => is2026 && c.week === wkShort,
        isOutOfRange: !is2026,
      };
    }

    if (mode === "monthly") {
      const bucket = (winData.by_month && winData.by_month[pKey]) || finalizeBucket(makeEmptyBucket());
      return {
        mode,
        periodKey: pKey,
        periodLabel: pLabel,
        bucket,
        matchCase: (c) => c.month === pKey,
        isOutOfRange: !pKey.startsWith("2026"),
      };
    }

    if (mode === "quarterly") {
      const qMonths = getQuarterMonths(pKey);
      const is2026 = pKey.startsWith("2026");
      const bucket = is2026
        ? sumBuckets(qMonths.map((mk) => winData.by_month && winData.by_month[mk]))
        : finalizeBucket(makeEmptyBucket());
      return {
        mode,
        periodKey: pKey,
        periodLabel: pLabel,
        bucket,
        matchCase: (c) => is2026 && qMonths.includes(c.month),
        isOutOfRange: !is2026,
      };
    }

    // yearly
    const is2026 = pKey === "2026";
    return {
      mode: "yearly",
      periodKey: pKey,
      periodLabel: pLabel,
      bucket: is2026 ? winData.summary : finalizeBucket(makeEmptyBucket()),
      matchCase: () => is2026,
      isOutOfRange: !is2026,
    };
  }

  function renderRecontact() {
    const root = document.getElementById("recontactView");
    if (!root) return;

    const payload = window.VOC_DATA && window.VOC_DATA.RECONTACT_ANALYTICS;
    if (!payload || !payload.windows || !payload.windows[rcWindowKey]) {
      root.innerHTML = `
        <div class="rounded-2xl bg-white p-8 border border-black/5 shadow-sm text-center">
          <div class="text-lg font-bold text-zinc-800 mb-2">재인입 분석 데이터가 아직 생성되지 않았습니다</div>
          <p class="text-xs text-zinc-500">통합 데이터 동기화 또는 export_dashboard_data.py 실행 후 확인해 주세요.</p>
        </div>`;
      return;
    }

    const winData = payload.windows[rcWindowKey];
    const ctx = resolveSidebarContext(winData);
    const s = ctx.bucket;

    const outOfRangeNotice = ctx.isOutOfRange
      ? `<div class="rounded-xl bg-amber-50 border border-amber-200 px-4 py-2.5 text-xs text-amber-800">
           ⚠️ 옴니채널 재인입 분석은 <strong>2026년 데이터</strong>부터 제공됩니다. 좌측 사이드바에서 2026년 기간을 선택해 주세요.
         </div>`
      : "";

    // 채널별 비교 뱃지 (2026년 누적 — 클릭 시 하단 채널 필터 자동 적용)
    const chOrder = ["전화", "채팅", "네이버톡톡"];
    const chCardsHtml = chOrder
      .map((ch) => {
        const b = winData.by_channel && winData.by_channel[ch];
        if (!b) return "";
        const icon = ch === "전화" ? "📞" : ch === "채팅" ? "💬" : "🟢";
        const isChActive = rcChannelFilter === ch;
        return `
          <div data-rc-ch="${ch}" class="rc-ch-card cursor-pointer rounded-xl p-3 transition hover:shadow-md hover:-translate-y-0.5 ${isChActive ? "bg-teal-50/70 border-2 border-teal-600 shadow-sm" : "bg-zinc-50 border border-black/5 hover:border-teal-400"}">
            <div class="flex items-center justify-between mb-1">
              <span class="text-xs font-bold text-zinc-700">${icon} ${ch}</span>
              <span class="text-[11px] text-zinc-400">식별 ${fmtNum(b.customer_identifiable)}건 · 클릭 필터</span>
            </div>
            <div class="flex items-baseline gap-2">
              <span class="text-lg font-extrabold text-teal-700">${b.real_rate}%</span>
              <span class="text-[11px] text-zinc-500">실질 ${fmtNum(b.real_recontact)}건</span>
            </div>
            <div class="mt-1 flex items-center justify-between text-[11px] text-zinc-500">
              <span>단순확인 <strong class="text-rose-600">${fmtNum(b.simple_callback)}건</strong></span>
              <span>부재/시간외 ${fmtNum(b.missed_or_drop)}건 (${b.missed_rate}%)</span>
            </div>
          </div>`;
      })
      .join("");

    // 태그 TOP 10
    const topTagsHtml = (winData.top_tags_real || [])
      .slice(0, 10)
      .map((item, idx) => {
        const maxCnt = (winData.top_tags_real[0] && winData.top_tags_real[0].count) || 1;
        const pct = Math.round((item.count / maxCnt) * 100);
        return `
          <div class="space-y-1">
            <div class="flex items-center justify-between text-xs">
              <span class="text-zinc-700 truncate pr-2"><span class="text-zinc-400 font-mono mr-1">${idx + 1}.</span>${esc(item.tag)}</span>
              <span class="font-bold text-zinc-800 shrink-0">${fmtNum(item.count)}건</span>
            </div>
            <div class="h-1.5 rounded-full bg-zinc-100 overflow-hidden">
              <div class="h-full rounded-full bg-teal-600" style="width:${pct}%"></div>
            </div>
          </div>`;
      })
      .join("");

    // 담당자 드롭다운 옵션 수집
    const agentSet = new Set();
    (winData.cases || []).forEach((c) => {
      if (c.prev_agent) agentSet.add(c.prev_agent);
      if (c.curr_agent) agentSet.add(c.curr_agent);
    });
    const agentOptionsHtml = [
      `<option value="all" ${rcAgentFilter === "all" ? "selected" : ""}>전체 담당자</option>`,
      ...Array.from(agentSet)
        .sort((a, b) => a.localeCompare(b, "ko"))
        .map((ag) => `<option value="${esc(ag)}" ${rcAgentFilter === ag ? "selected" : ""}>👤 ${esc(ag)}</option>`),
    ].join("");

    // 제휴사별 재인입 현황 (별도 표시)
    const topPartnersHtml = (winData.top_partners || [])
      .slice(0, 10)
      .map(
        (p, idx) => `
          <tr class="border-b border-black/5 hover:bg-zinc-50/70">
            <td class="py-1.5 px-2 text-xs text-zinc-400 font-mono">${idx + 1}</td>
            <td class="py-1.5 px-2 text-xs font-medium text-zinc-700">${esc(p.name)}</td>
            <td class="py-1.5 px-2 text-xs font-bold text-right text-indigo-700">${fmtNum(p.count)}건</td>
          </tr>`
      )
      .join("");

    root.innerHTML = `
      <div class="space-y-5">
        ${outOfRangeNotice}

        <!-- 상단 헤더 & 필터 바 (좌측 사이드바 기간 필터 100% 연동) -->
        <div class="rounded-2xl bg-white p-5 border border-black/5 shadow-sm">
          <div class="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
            <div>
              <div class="flex items-center gap-2 flex-wrap">
                <h2 class="text-lg font-extrabold text-zinc-900">🔁 옴니채널 재인입 분석</h2>
                <span class="inline-flex items-center rounded-full bg-zinc-100 px-2.5 py-0.5 text-[11px] font-bold text-zinc-800 border border-black/10">
                  📅 ${esc(ctx.periodLabel)}
                </span>
                <span class="inline-flex items-center rounded-full bg-teal-50 px-2.5 py-0.5 text-[11px] font-semibold text-teal-800 border border-teal-200">
                  전화 · 채팅 · 네이버톡톡 통합
                </span>
                <span class="inline-flex items-center rounded-full bg-indigo-50 px-2.5 py-0.5 text-[11px] font-semibold text-indigo-700 border border-indigo-200">
                  제휴사/택배 재인입 ${fmtNum(s.partner_recontact)}건 (KPI 제외·별도표시)
                </span>
              </div>
              <p class="text-xs text-zinc-500 mt-1">
                좌측 사이드바 기간 설정(주간·월간·분기·연간)에 자동 연동됩니다 · 동일 고객 <strong>${rcWindowKey === "7d" ? "7일" : "3일(72시간)"} 이내</strong> 재인입 분석 · 정상 프로세스 제외 · A안 적용
              </p>
            </div>

            <div class="flex items-center gap-2 flex-wrap">
              <div class="inline-flex rounded-xl bg-zinc-100 p-1 border border-black/5">
                <button id="rcWin7d" class="px-3 py-1.5 rounded-lg text-xs font-bold transition ${rcWindowKey === "7d" ? "bg-teal-700 text-white shadow-sm" : "text-zinc-600 hover:text-zinc-900"}">
                  7일 이내 (기본)
                </button>
                <button id="rcWin3d" class="px-3 py-1.5 rounded-lg text-xs font-bold transition ${rcWindowKey === "3d" ? "bg-teal-700 text-white shadow-sm" : "text-zinc-600 hover:text-zinc-900"}">
                  3일(72h) 이내
                </button>
              </div>
            </div>
          </div>

          <!-- 기준 요약 배너 -->
          <div class="mt-3 pt-3 border-t border-black/5 flex flex-wrap items-center gap-x-5 gap-y-1.5 text-[11px] text-zinc-500">
            <span>📌 <strong>일반 고객 모수</strong>: ${fmtNum(s.customer_total)}건 (식별 ${s.coverage_pct}%)</span>
            <span>🚫 <strong>제외 합계(${fmtNum(s.excluded_total)}건)</strong>: 당사발신부재 ${fmtNum(s.excluded_outbound_callback)} · IVR/AI이관 ${fmtNum(s.excluded_bot_ivr)} · 사진/정보 ${fmtNum(s.excluded_info_photo)} · 회수/시일 ${fmtNum(s.excluded_wait_process)} · 전화주문 ${fmtNum(s.excluded_order_payment)}건</span>
            <span>🔁 <strong>30분 내 부재 연타 병합</strong>: ${fmtNum(s.missed_burst_deduped)}건 중복 제거</span>
          </div>
        </div>

        <!-- A안 핵심 KPI 카드 5개 (클릭 시 하단 상세 필터 자동 적용) -->
        <div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-5 gap-3.5">
          <!-- 1. 응대 완료 후 실질 재인입율 -->
          <div data-rc-cat="real_all" class="rc-kpi-card cursor-pointer rounded-2xl bg-white p-4 shadow-sm transition hover:shadow-md hover:-translate-y-0.5 ${rcCatFilter === "real_all" ? "border-2 border-teal-600 ring-2 ring-teal-500/20" : "border-2 border-teal-600/30 hover:border-teal-600"}">
            <div class="flex items-center justify-between">
              <div class="text-[11px] font-bold text-teal-700 uppercase tracking-wide">★ 응대 완료 후 실질 재인입율</div>
              <span class="text-[10px] text-teal-600/70">클릭 ▾</span>
            </div>
            <div class="mt-2 flex items-baseline gap-2">
              <span class="text-2xl font-black text-teal-800">${s.real_rate}%</span>
              <span class="text-xs font-semibold text-zinc-500">${fmtNum(s.real_recontact)}건</span>
            </div>
            <div class="mt-1.5 text-[11px] text-zinc-500">
              <button type="button" data-rc-cat="claim_escalation" class="rc-kpi-card underline decoration-dotted font-bold text-red-700 hover:text-red-900">🚨 클레임심화 ${fmtNum(s.claim_escalation)}건</button>
              <span class="mx-1 text-zinc-300">·</span>
              <span>재오픈 <strong class="text-purple-700">${fmtNum(s.chat_reopen)}건</strong></span>
            </div>
          </div>

          <!-- 2. 단순 확인 후 재안내 약속 (하이라이트) -->
          <div data-rc-cat="simple_callback" class="rc-kpi-card cursor-pointer rounded-2xl bg-rose-50/70 p-4 shadow-sm transition hover:shadow-md hover:-translate-y-0.5 ${rcCatFilter === "simple_callback" ? "border-2 border-rose-600 ring-2 ring-rose-500/20" : "border-2 border-rose-300/70 hover:border-rose-500"}">
            <div class="flex items-center justify-between">
              <div class="text-[11px] font-bold text-rose-700 uppercase tracking-wide">★ 단순 확인 후 재안내 약속</div>
              <span class="text-[10px] text-rose-600/70">클릭 ▾</span>
            </div>
            <div class="mt-2 flex items-baseline gap-2">
              <span class="text-2xl font-black text-rose-700">${s.simple_callback_rate}%</span>
              <span class="text-xs font-semibold text-rose-600">${fmtNum(s.simple_callback)}건</span>
            </div>
            <div class="mt-1.5 text-[11px] text-rose-700/90">이 중 당사 미발신(콜백지연) <strong>${fmtNum(s.simple_callback_no_ob)}건</strong></div>
          </div>

          <!-- 3. 부재/미응대/시간외 후 재인입 (A안 분리) -->
          <div data-rc-cat="missed_or_drop" class="rc-kpi-card cursor-pointer rounded-2xl bg-white p-4 shadow-sm transition hover:shadow-md hover:-translate-y-0.5 ${rcCatFilter === "missed_or_drop" ? "border-2 border-slate-700 ring-2 ring-slate-500/20" : "border border-black/5 hover:border-slate-400"}">
            <div class="flex items-center justify-between">
              <div class="text-[11px] font-bold text-slate-600 uppercase tracking-wide">부재·미응대·시간외 재인입</div>
              <span class="text-[10px] text-slate-400">클릭 ▾</span>
            </div>
            <div class="mt-2 flex items-baseline gap-2">
              <span class="text-2xl font-black text-slate-800">${s.missed_rate}%</span>
              <span class="text-xs font-semibold text-zinc-500">${fmtNum(s.missed_or_drop)}건</span>
            </div>
            <div class="mt-1.5 text-[11px] text-zinc-500">30분 연타 ${fmtNum(s.missed_burst_deduped)}건 병합 제거됨</div>
          </div>

          <!-- 4. 조정 전체 재인입율 -->
          <div data-rc-cat="adj_all" class="rc-kpi-card cursor-pointer rounded-2xl bg-white p-4 shadow-sm transition hover:shadow-md hover:-translate-y-0.5 ${rcCatFilter === "adj_all" ? "border-2 border-zinc-800 ring-2 ring-zinc-500/20" : "border border-black/5 hover:border-zinc-400"}">
            <div class="flex items-center justify-between">
              <div class="text-[11px] font-bold text-zinc-500 uppercase tracking-wide">조정 전체 재인입 (부재+실질)</div>
              <span class="text-[10px] text-zinc-400">클릭 ▾</span>
            </div>
            <div class="mt-2 flex items-baseline gap-2">
              <span class="text-2xl font-black text-zinc-900">${s.adj_total_rate}%</span>
              <span class="text-xs font-semibold text-zinc-500">${fmtNum(s.adj_total_recontact)}건</span>
            </div>
            <div class="mt-1.5 text-[11px] text-zinc-500">정상 프로세스·발신회신 제외 총합</div>
          </div>

          <!-- 5. 제외 및 제휴사 별도 모니터링 (항목별 클릭 필터) -->
          <div class="rounded-2xl bg-indigo-50/50 p-4 border border-indigo-200/70 shadow-sm">
            <div class="text-[11px] font-bold text-indigo-700 uppercase tracking-wide">제외 · 제휴사 별도 현황</div>
            <div class="mt-1.5 space-y-1 text-[11px]">
              <div class="flex justify-between">
                <span class="text-zinc-600">제휴사/택배 재인입</span>
                <strong class="text-indigo-800">${fmtNum(s.partner_recontact)}건</strong>
              </div>
              <div class="flex justify-between items-center gap-1">
                <span class="text-zinc-600">당사발신 / IVR·AI</span>
                <span>
                  <button type="button" data-rc-cat="excluded_outbound_callback" class="rc-kpi-card underline decoration-dotted font-bold text-indigo-700 hover:text-indigo-900">${fmtNum(s.excluded_outbound_callback)}</button>
                  <span class="text-zinc-400">/</span>
                  <button type="button" data-rc-cat="excluded_bot_ivr" class="rc-kpi-card underline decoration-dotted font-bold text-violet-700 hover:text-violet-900">${fmtNum(s.excluded_bot_ivr)}건</button>
                </span>
              </div>
              <div class="flex justify-between items-center">
                <span class="text-zinc-600">사진·정보요청/전환</span>
                <button type="button" data-rc-cat="excluded_info_photo" class="rc-kpi-card underline decoration-dotted font-bold text-sky-700 hover:text-sky-900">${fmtNum(s.excluded_info_photo)}건</button>
              </div>
              <div class="flex justify-between items-center gap-1">
                <span class="text-zinc-600">회수·시일 / 전화주문</span>
                <span>
                  <button type="button" data-rc-cat="excluded_wait_process" class="rc-kpi-card underline decoration-dotted font-bold text-emerald-700 hover:text-emerald-900">${fmtNum(s.excluded_wait_process)}</button>
                  <span class="text-zinc-400">/</span>
                  <button type="button" data-rc-cat="excluded_order_payment" class="rc-kpi-card underline decoration-dotted font-bold text-teal-700 hover:text-teal-900">${fmtNum(s.excluded_order_payment)}건</button>
                </span>
              </div>
            </div>
          </div>
        </div>

        <!-- 채널별 실질 재인입율 요약 -->
        <div class="rounded-2xl bg-white p-4 border border-black/5 shadow-sm">
          <div class="text-xs font-bold text-zinc-700 mb-3">채널별 재인입 비중 (2026년 전체 누적 기준)</div>
          <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
            ${chCardsHtml}
          </div>
        </div>

        <!-- 차트 2단: 월별 추이 + 교차 채널 전환 -->
        <div class="grid grid-cols-1 xl:grid-cols-12 gap-4">
          <div class="xl:col-span-7 rounded-2xl bg-white p-5 border border-black/5 shadow-sm">
            <div class="flex items-center justify-between mb-3">
              <div>
                <h3 class="text-sm font-bold text-zinc-900">월별 재인입율 추이 (${rcWindowKey === "7d" ? "7일" : "3일"} 기준)</h3>
                <p class="text-[11px] text-zinc-400">2026년 전 월 100% 고객 식별 기준</p>
              </div>
            </div>
            <div class="h-64 relative">
              <canvas id="rcTrendCanvas"></canvas>
            </div>
          </div>

          <div class="xl:col-span-5 rounded-2xl bg-white p-5 border border-black/5 shadow-sm">
            <div class="mb-3">
              <h3 class="text-sm font-bold text-zinc-900">채널 이동 경로 TOP (실질 재인입 기준)</h3>
              <p class="text-[11px] text-zinc-400">직전 채널 → 재인입 채널 (빨간 막대: 교차 채널 이동)</p>
            </div>
            <div class="h-64 relative">
              <canvas id="rcTransCanvas"></canvas>
            </div>
          </div>
        </div>

        <!-- 원인 유형 TOP 10 + 제휴사별 재인입 현황 -->
        <div class="grid grid-cols-1 xl:grid-cols-12 gap-4">
          <div class="xl:col-span-7 rounded-2xl bg-white p-5 border border-black/5 shadow-sm">
            <h3 class="text-sm font-bold text-zinc-900 mb-3">실질 재인입 주요 상담 유형(태그) TOP 10 (2026년 누적)</h3>
            <div class="space-y-2.5">
              ${topTagsHtml || '<p class="text-xs text-zinc-400">데이터 없음</p>'}
            </div>
          </div>

          <div class="xl:col-span-5 rounded-2xl bg-white p-5 border border-black/5 shadow-sm">
            <div class="flex items-center justify-between mb-3">
              <h3 class="text-sm font-bold text-zinc-900">🏢 제휴사·택배·업체 재인입 현황</h3>
              <span class="text-[11px] font-semibold text-indigo-700 bg-indigo-50 px-2 py-0.5 rounded-full">KPI 제외 · 별도표시</span>
            </div>
            <div class="overflow-x-auto">
              <table class="w-full text-left border-collapse">
                <thead>
                  <tr class="border-b border-black/10 text-[11px] text-zinc-500">
                    <th class="py-1.5 px-2 w-8">#</th>
                    <th class="py-1.5 px-2">제휴사 / 업체명</th>
                    <th class="py-1.5 px-2 text-right">재인입 건수</th>
                  </tr>
                </thead>
                <tbody>
                  ${topPartnersHtml || '<tr><td colspan="3" class="py-4 text-center text-xs text-zinc-400">데이터 없음</td></tr>'}
                </tbody>
              </table>
            </div>
          </div>
        </div>

        <!-- 건별 상세 드릴다운 테이블 -->
        <div id="rcCasesSection" class="rounded-2xl bg-white p-5 border border-black/5 shadow-sm">
          <div class="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3 mb-4">
            <div>
              <h3 class="text-sm font-bold text-zinc-900">📋 재인입 건별 상세 검증 리스트 (${esc(ctx.periodLabel)})</h3>
              <p class="text-[11px] text-zinc-400">직전 상담 조치내용과 재인입 문의내용을 비교해 원인을 바로 확인할 수 있습니다.</p>
            </div>
            <div class="flex flex-wrap items-center gap-2">
              <select id="rcCatSel" class="rounded-lg border border-black/10 bg-white px-2.5 py-1.5 text-xs text-zinc-700">
                <option value="all" ${rcCatFilter === "all" ? "selected" : ""}>전체 분류</option>
                <option value="adj_all" ${rcCatFilter === "adj_all" ? "selected" : ""}>조정 전체 (부재+실질)</option>
                <option value="real_all" ${rcCatFilter === "real_all" ? "selected" : ""}>실질 재인입 전체 (심화+약속+재오픈+동일주제)</option>
                <option value="claim_escalation" ${rcCatFilter === "claim_escalation" ? "selected" : ""}>🚨 클레임·이슈 심화만</option>
                <option value="simple_callback" ${rcCatFilter === "simple_callback" ? "selected" : ""}>★ 단순확인 약속만</option>
                <option value="chat_reopen" ${rcCatFilter === "chat_reopen" ? "selected" : ""}>💬 동일창 재오픈만</option>
                <option value="same_topic_followup" ${rcCatFilter === "same_topic_followup" ? "selected" : ""}>🔁 동일주제 추가·재문의</option>
                <option value="missed_or_drop" ${rcCatFilter === "missed_or_drop" ? "selected" : ""}>부재/미응대/시간외</option>
                <option value="excluded_outbound_callback" ${rcCatFilter === "excluded_outbound_callback" ? "selected" : ""}>[제외] 당사발신 부재회신</option>
                <option value="excluded_bot_ivr" ${rcCatFilter === "excluded_bot_ivr" ? "selected" : ""}>🤖 [제외] IVR·AI이관/동시진행</option>
                <option value="excluded_wait_process" ${rcCatFilter === "excluded_wait_process" ? "selected" : ""}>[제외] 회수·시일소요</option>
                <option value="excluded_info_photo" ${rcCatFilter === "excluded_info_photo" ? "selected" : ""}>[제외] 사진·정보요청/전환</option>
                <option value="excluded_order_payment" ${rcCatFilter === "excluded_order_payment" ? "selected" : ""}>[제외] 전화주문·입금</option>
                <option value="excluded_diff_topic" ${rcCatFilter === "excluded_diff_topic" ? "selected" : ""}>[제외] 별개 주제 신규문의</option>
              </select>
              <select id="rcChSel" class="rounded-lg border border-black/10 bg-white px-2.5 py-1.5 text-xs text-zinc-700">
                <option value="all" ${rcChannelFilter === "all" ? "selected" : ""}>전체 채널</option>
                <option value="cross" ${rcChannelFilter === "cross" ? "selected" : ""}>🔀 교차 채널만</option>
                <option value="전화" ${rcChannelFilter === "전화" ? "selected" : ""}>전화 재인입</option>
                <option value="채팅" ${rcChannelFilter === "채팅" ? "selected" : ""}>채팅 재인입</option>
                <option value="네이버톡톡" ${rcChannelFilter === "네이버톡톡" ? "selected" : ""}>네이버톡톡 재인입</option>
              </select>
              <select id="rcAgentSel" class="rounded-lg border border-black/10 bg-white px-2.5 py-1.5 text-xs text-zinc-700">
                ${agentOptionsHtml}
              </select>
              <input id="rcSearchInp" type="text" value="${esc(rcSearchQuery)}" placeholder="고객명·담당자·태그·내용 검색..." class="rounded-lg border border-black/10 px-2.5 py-1.5 text-xs w-48 focus:outline-none focus:ring-2 focus:ring-teal-500" />
            </div>
          </div>

          <div id="rcCasesWrap" class="overflow-x-auto"></div>
        </div>
      </div>
    `;

    // 이벤트 바인딩
    const btn7 = document.getElementById("rcWin7d");
    const btn3 = document.getElementById("rcWin3d");
    const selC = document.getElementById("rcCatSel");
    const selCh = document.getElementById("rcChSel");
    const selAg = document.getElementById("rcAgentSel");
    const inpS = document.getElementById("rcSearchInp");

    if (btn7) btn7.addEventListener("click", () => { rcWindowKey = "7d"; renderRecontact(); });
    if (btn3) btn3.addEventListener("click", () => { rcWindowKey = "3d"; renderRecontact(); });
    if (selC) selC.addEventListener("change", (e) => { rcCatFilter = e.target.value; renderRecontact(); });
    if (selCh) selCh.addEventListener("change", (e) => { rcChannelFilter = e.target.value; renderRecontact(); });
    if (selAg) selAg.addEventListener("change", (e) => { rcAgentFilter = e.target.value; renderCasesTable(winData, ctx); });
    if (inpS) inpS.addEventListener("input", (e) => { rcSearchQuery = e.target.value; renderCasesTable(winData, ctx); });

    // 상단 KPI 카드 클릭 -> 하단 분류 필터 자동 적용 + 부드러운 스크롤
    root.querySelectorAll(".rc-kpi-card[data-rc-cat]").forEach((el) => {
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        const targetCat = el.getAttribute("data-rc-cat");
        rcCatFilter = rcCatFilter === targetCat ? "all" : targetCat;
        renderRecontact();
        const sec = document.getElementById("rcCasesSection");
        if (sec) sec.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    });

    // 채널별 카드 클릭 -> 하단 채널 필터 자동 적용 + 부드러운 스크롤
    root.querySelectorAll(".rc-ch-card[data-rc-ch]").forEach((el) => {
      el.addEventListener("click", () => {
        const targetCh = el.getAttribute("data-rc-ch");
        rcChannelFilter = rcChannelFilter === targetCh ? "all" : targetCh;
        renderRecontact();
        const sec = document.getElementById("rcCasesSection");
        if (sec) sec.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    });

    renderCharts(winData);
    renderCasesTable(winData, ctx);
  }

  function renderCharts(winData) {
    if (typeof Chart === "undefined") return;

    // 1. 월별 추이 차트
    const trendCanvas = document.getElementById("rcTrendCanvas");
    if (trendCanvas) {
      if (rcTrendChart) rcTrendChart.destroy();
      const months = Object.keys(winData.by_month || {}).sort();
      const realRates = months.map((m) => winData.by_month[m].real_rate || 0);
      const simpleRates = months.map((m) => winData.by_month[m].simple_callback_rate || 0);
      const missedRates = months.map((m) => winData.by_month[m].missed_rate || 0);

      rcTrendChart = new Chart(trendCanvas.getContext("2d"), {
        type: "bar",
        data: {
          labels: months,
          datasets: [
            {
              type: "line",
              label: "실질 재인입율 (%)",
              data: realRates,
              borderColor: "#0f766e",
              backgroundColor: "#0f766e",
              borderWidth: 2.5,
              tension: 0.25,
              pointRadius: 3.5,
              order: 1,
            },
            {
              type: "line",
              label: "단순확인 약속 재인입율 (%)",
              data: simpleRates,
              borderColor: "#e11d48",
              backgroundColor: "#e11d48",
              borderWidth: 2,
              borderDash: [4, 3],
              tension: 0.25,
              pointRadius: 3,
              order: 0,
            },
            {
              type: "bar",
              label: "부재/시간외 재인입율 (%)",
              data: missedRates,
              backgroundColor: "rgba(148, 163, 184, 0.35)",
              borderColor: "rgba(100, 116, 139, 0.5)",
              borderWidth: 1,
              borderRadius: 4,
              order: 2,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          interaction: { mode: "index", intersect: false },
          plugins: {
            legend: { position: "top", labels: { boxWidth: 10, font: { size: 11 } } },
            datalabels: { display: false },
          },
          scales: {
            y: {
              beginAtZero: true,
              ticks: { callback: (v) => v + "%", font: { size: 10 } },
              grid: { color: "rgba(0,0,0,0.04)" },
            },
            x: { ticks: { font: { size: 10 } }, grid: { display: false } },
          },
        },
      });
    }

    // 2. 채널 이동 경로 차트
    const transCanvas = document.getElementById("rcTransCanvas");
    if (transCanvas) {
      if (rcTransChart) rcTransChart.destroy();
      const items = (winData.transitions_real || []).slice(0, 7);
      rcTransChart = new Chart(transCanvas.getContext("2d"), {
        type: "bar",
        data: {
          labels: items.map((x) => x.pair),
          datasets: [
            {
              label: "실질 재인입 건수",
              data: items.map((x) => x.count),
              backgroundColor: items.map((x) =>
                x.pair.split("→")[0].trim() !== x.pair.split("→")[1].trim()
                  ? "rgba(225, 29, 72, 0.75)"
                  : "rgba(15, 118, 110, 0.75)"
              ),
              borderRadius: 6,
            },
          ],
        },
        options: {
          indexAxis: "y",
          responsive: true,
          maintainAspectRatio: false,
          plugins: {
            legend: { display: false },
            datalabels: { display: false },
          },
          scales: {
            x: { beginAtZero: true, ticks: { font: { size: 10 } }, grid: { color: "rgba(0,0,0,0.04)" } },
            y: { ticks: { font: { size: 11, weight: "600" } }, grid: { display: false } },
          },
        },
      });
    }
  }

  function isAdminUser() {
    try {
      const u = typeof window.getCurrentUser === "function" ? window.getCurrentUser() : null;
      return !!(u && u.role === "admin");
    } catch (e) {
      return false;
    }
  }

  function renderCasesTable(winData, ctx) {
    const wrap = document.getElementById("rcCasesWrap");
    if (!wrap) return;
    const isAdmin = isAdminUser();

    const q = (rcSearchQuery || "").trim().toLowerCase();
    const list = (winData.cases || []).filter((c) => {
      if (ctx && typeof ctx.matchCase === "function" && !ctx.matchCase(c)) return false;
      const realCats = ["claim_escalation", "simple_callback", "chat_reopen", "same_topic_followup", "other_answered"];
      if (rcCatFilter === "real_all") {
        if (!realCats.includes(c.category)) return false;
      } else if (rcCatFilter === "adj_all") {
        if (!realCats.includes(c.category) && c.category !== "missed_or_drop") return false;
      } else if (rcCatFilter !== "all" && c.category !== rcCatFilter) {
        return false;
      }
      if (rcChannelFilter === "cross" && !c.cross_channel) return false;
      if (rcChannelFilter !== "all" && rcChannelFilter !== "cross" && c.curr_channel !== rcChannelFilter) return false;
      if (rcAgentFilter !== "all" && c.prev_agent !== rcAgentFilter && c.curr_agent !== rcAgentFilter) return false;
      if (q) {
        const custSearch = isAdmin ? (c.customer_full || c.customer || "") : (c.customer || "");
        const hay = `${custSearch} ${c.prev_agent || ""} ${c.curr_agent || ""} ${c.prev_tags} ${c.curr_tags} ${c.prev_action} ${c.curr_issue}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const shown = list.slice(0, 80);
    if (!shown.length) {
      wrap.innerHTML = `<div class="py-8 text-center text-xs text-zinc-400">선택한 기간 및 조건에 해당하는 재인입 케이스가 없습니다.</div>`;
      return;
    }

    const rowsHtml = shown
      .map((c) => {
        const meta = CAT_META[c.category] || { label: c.category, badge: "bg-zinc-100 text-zinc-700" };
        const crossBadge = c.cross_channel
          ? `<span class="ml-1 inline-block rounded bg-rose-50 px-1 py-0.5 text-[10px] font-bold text-rose-600">교차</span>`
          : "";
        const obBadge =
          c.category === "simple_callback"
            ? c.outbound_attempted
              ? `<div class="mt-1"><span class="inline-block rounded bg-slate-100 px-1.5 py-0.5 text-[9px] text-slate-600">📞 발신시도 있음</span></div>`
              : `<div class="mt-1"><span class="inline-block rounded bg-rose-50 px-1.5 py-0.5 text-[9px] font-bold text-rose-700 border border-rose-200">⚠️ 당사 미발신</span></div>`
            : "";
        const prevAg = esc(c.prev_agent || "미배정");
        const currAg = esc(c.curr_agent || "미배정");
        const agentHtml =
          prevAg === currAg
            ? `<span class="inline-block rounded bg-zinc-100 px-1.5 py-0.5 text-[10px] font-semibold text-zinc-700">${prevAg}</span>`
            : `<div class="text-[10px] leading-snug"><span class="text-zinc-500">직전</span> <strong class="text-zinc-800">${prevAg}</strong></div><div class="text-[10px] leading-snug mt-0.5"><span class="text-teal-600">재인입</span> <strong class="text-teal-800">${currAg}</strong></div>`;
        const displayCust = isAdmin ? (c.customer_full || c.customer || "-") : (c.customer || "-");
        const isChatId = (id) => /^[a-f0-9]{16,}$/i.test(String(id || "").trim());
        const prevLinkHtml = isChatId(c.prev_id)
          ? `<a href="https://channel.works/bebesup/user-chats/${encodeURIComponent(c.prev_id)}" target="_blank" rel="noopener noreferrer" class="inline-flex items-center gap-0.5 rounded bg-zinc-100 hover:bg-zinc-200 px-1.5 py-0.5 text-[10px] font-semibold text-zinc-700 transition" title="채널톡 직전 상담 원문 열기">🔗 원문</a>`
          : "";
        const currLinkHtml = isChatId(c.curr_id)
          ? `<a href="https://channel.works/bebesup/user-chats/${encodeURIComponent(c.curr_id)}" target="_blank" rel="noopener noreferrer" class="inline-flex items-center gap-0.5 rounded bg-teal-50 hover:bg-teal-100 px-1.5 py-0.5 text-[10px] font-semibold text-teal-700 border border-teal-200/70 transition" title="채널톡 재인입 상담 원문 열기">🔗 원문</a>`
          : "";
        return `
          <tr class="border-b border-black/5 hover:bg-zinc-50/80 align-top">
            <td class="py-3 px-2 text-[11px] text-zinc-600 whitespace-nowrap font-mono">
              <div>${esc(c.dt)}</div>
              <div class="text-[10px] text-zinc-400 mt-0.5">${c.category === "chat_reopen" ? "동일창 재오픈" : "경과 " + c.hours + "h"}</div>
            </td>
            <td class="py-3 px-2 whitespace-nowrap">
              <span class="inline-flex items-center rounded-md px-2 py-0.5 text-[10px] ${meta.badge}">${meta.label}</span>${obBadge}
            </td>
            <td class="py-3 px-2 text-[11px] whitespace-nowrap font-medium text-zinc-700">
              <div>${esc(c.prev_channel)} → ${esc(c.curr_channel)}${crossBadge}</div>
              <div class="mt-1">${agentHtml}</div>
            </td>
            <td class="py-3 px-2 text-xs font-semibold text-zinc-800 whitespace-nowrap">${esc(displayCust)}</td>
            <td class="py-3 px-2 text-[11px] text-zinc-600 min-w-[260px] max-w-md break-words">
              <div class="flex items-center justify-between gap-2 mb-1">
                <span class="font-semibold text-zinc-800">[${esc(c.prev_tags || "-")}]</span>
                <span class="flex items-center gap-1.5 shrink-0">
                  <span class="text-[10px] text-zinc-400 font-mono">${esc(c.prev_dt || "")}</span>
                  ${prevLinkHtml}
                </span>
              </div>
              <div class="text-zinc-600 space-y-0.5">${formatMemoLines(c.prev_action)}</div>
            </td>
            <td class="py-3 px-2 text-[11px] text-zinc-600 min-w-[260px] max-w-md break-words">
              <div class="flex items-center justify-between gap-2 mb-1">
                <span class="font-semibold text-teal-800">[${esc(c.curr_tags || "-")}]</span>
                <span class="shrink-0">${currLinkHtml}</span>
              </div>
              <div class="text-zinc-700 space-y-0.5">${formatMemoLines(c.curr_issue)}</div>
            </td>
          </tr>`;
      })
      .join("");

    wrap.innerHTML = `
      <div class="text-[11px] text-zinc-400 mb-2">검색 결과 총 <strong>${fmtNum(list.length)}</strong>건 (최신 ${shown.length}건 표시)</div>
      <table class="w-full text-left border-collapse">
        <thead>
          <tr class="border-b border-black/10 text-[11px] text-zinc-500 bg-zinc-50/70">
            <th class="py-2 px-2">일시 / 경과</th>
            <th class="py-2 px-2">분류</th>
            <th class="py-2 px-2">채널 / 담당자</th>
            <th class="py-2 px-2">고객명</th>
            <th class="py-2 px-2">직전 상담 (태그 / 조치내용)</th>
            <th class="py-2 px-2">재인입 상담 (태그 / 문의내용)</th>
          </tr>
        </thead>
        <tbody>${rowsHtml}</tbody>
      </table>`;
  }

  window.renderRecontact = renderRecontact;
})();
