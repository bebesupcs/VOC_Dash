(function () {
  "use strict";

  let rcWindowKey = "7d";
  let rcMonthFilter = "all";
  let rcCatFilter = "all";
  let rcChannelFilter = "all";
  let rcSearchQuery = "";
  let rcTrendChart = null;
  let rcTransChart = null;

  const CAT_META = {
    simple_callback: {
      label: "★ 단순확인 약속",
      badge: "bg-rose-100 text-rose-800 border border-rose-200 font-semibold",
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
  };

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

  function getActiveBucket(winData) {
    if (!winData) return null;
    if (rcMonthFilter === "all") return winData.summary;
    if (rcMonthFilter === "full_omni") {
      // 식별율 90% 이상 월 합산 (2026-02, 2026-07~11 등 전채널 100% 구간)
      const acc = {
        total_inbound: 0,
        customer_total: 0,
        customer_identifiable: 0,
        partner_total: 0,
        partner_recontact: 0,
        raw_recontact: 0,
        excluded_wait_process: 0,
        excluded_order_payment: 0,
        excluded_info_photo: 0,
        missed_or_drop: 0,
        simple_callback: 0,
        other_answered: 0,
        real_recontact: 0,
        adj_total_recontact: 0,
        reopened_chats: 0,
      };
      Object.values(winData.by_month || {}).forEach((m) => {
        if ((m.coverage_pct || 0) >= 90) {
          Object.keys(acc).forEach((k) => {
            acc[k] += Number(m[k] || 0);
          });
        }
      });
      const denom = acc.customer_identifiable || acc.customer_total || 1;
      acc.coverage_pct = acc.customer_total ? +(acc.customer_identifiable / acc.customer_total * 100).toFixed(1) : 0;
      acc.excluded_total = acc.excluded_wait_process + acc.excluded_order_payment + acc.excluded_info_photo;
      acc.excluded_rate = +(acc.excluded_total / denom * 100).toFixed(2);
      acc.missed_rate = +(acc.missed_or_drop / denom * 100).toFixed(2);
      acc.real_rate = +(acc.real_recontact / denom * 100).toFixed(2);
      acc.simple_callback_rate = +(acc.simple_callback / denom * 100).toFixed(2);
      acc.other_answered_rate = +(acc.other_answered / denom * 100).toFixed(2);
      acc.adj_total_rate = +(acc.adj_total_recontact / denom * 100).toFixed(2);
      acc.partner_recontact_rate = acc.partner_total ? +(acc.partner_recontact / acc.partner_total * 100).toFixed(2) : 0;
      return acc;
    }
    return (winData.by_month && winData.by_month[rcMonthFilter]) || winData.summary;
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
    const s = getActiveBucket(winData);
    const months = Object.keys(winData.by_month || {}).sort();

    // 월 셀렉트 옵션
    const monthOptions = [
      `<option value="all" ${rcMonthFilter === "all" ? "selected" : ""}>2026년 전체</option>`,
      `<option value="full_omni" ${rcMonthFilter === "full_omni" ? "selected" : ""}>전채널 100% 식별 구간 (2월, 7~11월)</option>`,
      ...months.map(
        (m) =>
          `<option value="${esc(m)}" ${rcMonthFilter === m ? "selected" : ""}>${esc(m)} (식별 ${(winData.by_month[m].coverage_pct || 0).toFixed(0)}%)</option>`
      ),
    ].join("");

    // 채널별 비교 뱃지
    const chOrder = ["전화", "채팅", "네이버톡톡"];
    const chCardsHtml = chOrder
      .map((ch) => {
        const b = winData.by_channel && winData.by_channel[ch];
        if (!b) return "";
        const icon = ch === "전화" ? "📞" : ch === "채팅" ? "💬" : "🟢";
        return `
          <div class="rounded-xl bg-zinc-50 border border-black/5 p-3">
            <div class="flex items-center justify-between mb-1">
              <span class="text-xs font-bold text-zinc-700">${icon} ${ch}</span>
              <span class="text-[11px] text-zinc-400">식별 ${fmtNum(b.customer_identifiable)}건</span>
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
        <!-- 상단 헤더 & 필터 바 -->
        <div class="rounded-2xl bg-white p-5 border border-black/5 shadow-sm">
          <div class="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
            <div>
              <div class="flex items-center gap-2 flex-wrap">
                <h2 class="text-lg font-extrabold text-zinc-900">🔁 옴니채널 재인입 분석</h2>
                <span class="inline-flex items-center rounded-full bg-teal-50 px-2.5 py-0.5 text-[11px] font-semibold text-teal-800 border border-teal-200">
                  전화 · 채팅 · 네이버톡톡 전 채널 통합
                </span>
                <span class="inline-flex items-center rounded-full bg-indigo-50 px-2.5 py-0.5 text-[11px] font-semibold text-indigo-700 border border-indigo-200">
                  제휴사/택배 재인입 ${fmtNum(s.partner_recontact)}건 (KPI 제외·별도표시)
                </span>
              </div>
              <p class="text-xs text-zinc-500 mt-1">
                동일 고객(ChannelTalk userId / 발신번호 기준)이 <strong>${rcWindowKey === "7d" ? "7일" : "3일(72시간)"} 이내</strong> 재인입한 비중 분석 · 정상 프로세스(회수/시일소요, 전화주문/입금) 제외 · A안 적용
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

              <select id="rcMonthSel" class="rounded-xl border border-black/10 bg-white px-3 py-1.5 text-xs font-medium text-zinc-700 focus:outline-none focus:ring-2 focus:ring-teal-500">
                ${monthOptions}
              </select>
            </div>
          </div>

          <!-- 기준 요약 배너 -->
          <div class="mt-3 pt-3 border-t border-black/5 flex flex-wrap items-center gap-x-5 gap-y-1.5 text-[11px] text-zinc-500">
            <span>📌 <strong>일반 고객 모수</strong>: ${fmtNum(s.customer_total)}건 (고객 식별 ${fmtNum(s.customer_identifiable)}건 / ${s.coverage_pct}%)</span>
            <span>🚫 <strong>정상 프로세스 제외</strong>: 회수·시일소요 ${fmtNum(s.excluded_wait_process)}건 + 사진·정보요청/전환 ${fmtNum(s.excluded_info_photo)}건 + 전화주문·입금 ${fmtNum(s.excluded_order_payment)}건</span>
            <span>🏢 <strong>제휴사·택배·업체(별도)</strong>: 총 접수 ${fmtNum(s.partner_total)}건 중 재인입 ${fmtNum(s.partner_recontact)}건 (${s.partner_recontact_rate}%)</span>
          </div>
        </div>

        <!-- A안 핵심 KPI 카드 5개 -->
        <div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-5 gap-3.5">
          <!-- 1. 응대 완료 후 실질 재인입율 -->
          <div class="rounded-2xl bg-white p-4 border-2 border-teal-600/30 shadow-sm">
            <div class="text-[11px] font-bold text-teal-700 uppercase tracking-wide">★ 응대 완료 후 실질 재인입율</div>
            <div class="mt-2 flex items-baseline gap-2">
              <span class="text-2xl font-black text-teal-800">${s.real_rate}%</span>
              <span class="text-xs font-semibold text-zinc-500">${fmtNum(s.real_recontact)}건</span>
            </div>
            <div class="mt-1.5 text-[11px] text-zinc-500">정상 프로세스·부재·제휴사 모두 제외</div>
          </div>

          <!-- 2. 단순 확인 후 재안내 약속 (하이라이트) -->
          <div class="rounded-2xl bg-rose-50/70 p-4 border-2 border-rose-300/70 shadow-sm">
            <div class="text-[11px] font-bold text-rose-700 uppercase tracking-wide">★ 단순 확인 후 재안내 약속</div>
            <div class="mt-2 flex items-baseline gap-2">
              <span class="text-2xl font-black text-rose-700">${s.simple_callback_rate}%</span>
              <span class="text-xs font-semibold text-rose-600">${fmtNum(s.simple_callback)}건</span>
            </div>
            <div class="mt-1.5 text-[11px] text-rose-700/80">"확인 후 안내/재연락" 약속 후 재인입</div>
          </div>

          <!-- 3. 부재/미응대/시간외 후 재인입 (A안 분리) -->
          <div class="rounded-2xl bg-white p-4 border border-black/5 shadow-sm">
            <div class="text-[11px] font-bold text-slate-600 uppercase tracking-wide">부재·미응대·시간외 재인입</div>
            <div class="mt-2 flex items-baseline gap-2">
              <span class="text-2xl font-black text-slate-800">${s.missed_rate}%</span>
              <span class="text-xs font-semibold text-zinc-500">${fmtNum(s.missed_or_drop)}건</span>
            </div>
            <div class="mt-1.5 text-[11px] text-zinc-500">연결 실패·인입후끊김·시간외 재시도</div>
          </div>

          <!-- 4. 조정 전체 재인입율 -->
          <div class="rounded-2xl bg-white p-4 border border-black/5 shadow-sm">
            <div class="text-[11px] font-bold text-zinc-500 uppercase tracking-wide">조정 전체 재인입 (부재+실질)</div>
            <div class="mt-2 flex items-baseline gap-2">
              <span class="text-2xl font-black text-zinc-900">${s.adj_total_rate}%</span>
              <span class="text-xs font-semibold text-zinc-500">${fmtNum(s.adj_total_recontact)}건</span>
            </div>
            <div class="mt-1.5 text-[11px] text-zinc-500">정상 프로세스 제외 후 총 재인입</div>
          </div>

          <!-- 5. 제외 및 제휴사 별도 모니터링 -->
          <div class="rounded-2xl bg-indigo-50/50 p-4 border border-indigo-200/70 shadow-sm">
            <div class="text-[11px] font-bold text-indigo-700 uppercase tracking-wide">제외 · 제휴사 별도 현황</div>
            <div class="mt-2 space-y-1 text-xs">
              <div class="flex justify-between">
                <span class="text-zinc-600">제휴사/택배 재인입</span>
                <strong class="text-indigo-800">${fmtNum(s.partner_recontact)}건</strong>
              </div>
              <div class="flex justify-between">
                <span class="text-zinc-600">회수·시일소요 제외</span>
                <strong class="text-emerald-700">${fmtNum(s.excluded_wait_process)}건</strong>
              </div>
              <div class="flex justify-between">
                <span class="text-zinc-600">사진·정보요청/전환</span>
                <strong class="text-sky-700">${fmtNum(s.excluded_info_photo)}건</strong>
              </div>
              <div class="flex justify-between">
                <span class="text-zinc-600">전화주문·입금 제외</span>
                <strong class="text-teal-700">${fmtNum(s.excluded_order_payment)}건</strong>
              </div>
            </div>
          </div>
        </div>

        <!-- 채널별 실질 재인입율 요약 -->
        <div class="rounded-2xl bg-white p-4 border border-black/5 shadow-sm">
          <div class="text-xs font-bold text-zinc-700 mb-3">채널별 재인입 비중 (2026년 전체 기준)</div>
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
                <p class="text-[11px] text-zinc-400">2026-07 이후 전 채널 100% 고객 식별 구간</p>
              </div>
            </div>
            <div class="h-64 relative">
              <canvas id="rcTrendCanvas"></canvas>
            </div>
          </div>

          <div class="xl:col-span-5 rounded-2xl bg-white p-5 border border-black/5 shadow-sm">
            <div class="mb-3">
              <h3 class="text-sm font-bold text-zinc-900">채널 이동 경로 TOP (실질 재인입 기준)</h3>
              <p class="text-[11px] text-zinc-400">직전 채널 → 재인입 채널 (교차 채널 이동 포함)</p>
            </div>
            <div class="h-64 relative">
              <canvas id="rcTransCanvas"></canvas>
            </div>
          </div>
        </div>

        <!-- 원인 유형 TOP 10 + 제휴사별 재인입 현황 -->
        <div class="grid grid-cols-1 xl:grid-cols-12 gap-4">
          <div class="xl:col-span-7 rounded-2xl bg-white p-5 border border-black/5 shadow-sm">
            <h3 class="text-sm font-bold text-zinc-900 mb-3">실질 재인입 주요 상담 유형(태그) TOP 10</h3>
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
        <div class="rounded-2xl bg-white p-5 border border-black/5 shadow-sm">
          <div class="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3 mb-4">
            <div>
              <h3 class="text-sm font-bold text-zinc-900">📋 재인입 건별 상세 검증 리스트</h3>
              <p class="text-[11px] text-zinc-400">직전 상담 조치내용과 재인입 문의내용을 비교해 원인을 바로 확인할 수 있습니다.</p>
            </div>
            <div class="flex flex-wrap items-center gap-2">
              <select id="rcCatSel" class="rounded-lg border border-black/10 bg-white px-2.5 py-1.5 text-xs text-zinc-700">
                <option value="all" ${rcCatFilter === "all" ? "selected" : ""}>전체 분류</option>
                <option value="simple_callback" ${rcCatFilter === "simple_callback" ? "selected" : ""}>★ 단순확인 약속만</option>
                <option value="real_all" ${rcCatFilter === "real_all" ? "selected" : ""}>실질 재인입 전체 (단순확인+기타)</option>
                <option value="other_answered" ${rcCatFilter === "other_answered" ? "selected" : ""}>기타 응대후 재인입</option>
                <option value="missed_or_drop" ${rcCatFilter === "missed_or_drop" ? "selected" : ""}>부재/미응대/시간외</option>
                <option value="excluded_wait_process" ${rcCatFilter === "excluded_wait_process" ? "selected" : ""}>[제외] 회수·시일소요</option>
                <option value="excluded_info_photo" ${rcCatFilter === "excluded_info_photo" ? "selected" : ""}>[제외] 사진·정보요청/전환</option>
                <option value="excluded_order_payment" ${rcCatFilter === "excluded_order_payment" ? "selected" : ""}>[제외] 전화주문·입금</option>
              </select>
              <select id="rcChSel" class="rounded-lg border border-black/10 bg-white px-2.5 py-1.5 text-xs text-zinc-700">
                <option value="all" ${rcChannelFilter === "all" ? "selected" : ""}>전체 채널</option>
                <option value="cross" ${rcChannelFilter === "cross" ? "selected" : ""}>🔀 교차 채널만</option>
                <option value="전화" ${rcChannelFilter === "전화" ? "selected" : ""}>전화 재인입</option>
                <option value="채팅" ${rcChannelFilter === "채팅" ? "selected" : ""}>채팅 재인입</option>
                <option value="네이버톡톡" ${rcChannelFilter === "네이버톡톡" ? "selected" : ""}>네이버톡톡 재인입</option>
              </select>
              <input id="rcSearchInp" type="text" value="${esc(rcSearchQuery)}" placeholder="고객명·태그·내용 검색..." class="rounded-lg border border-black/10 px-2.5 py-1.5 text-xs w-44 focus:outline-none focus:ring-2 focus:ring-teal-500" />
            </div>
          </div>

          <div id="rcCasesWrap" class="overflow-x-auto"></div>
        </div>
      </div>
    `;

    // 이벤트 바인딩
    const btn7 = document.getElementById("rcWin7d");
    const btn3 = document.getElementById("rcWin3d");
    const selM = document.getElementById("rcMonthSel");
    const selC = document.getElementById("rcCatSel");
    const selCh = document.getElementById("rcChSel");
    const inpS = document.getElementById("rcSearchInp");

    if (btn7) btn7.addEventListener("click", () => { rcWindowKey = "7d"; renderRecontact(); });
    if (btn3) btn3.addEventListener("click", () => { rcWindowKey = "3d"; renderRecontact(); });
    if (selM) selM.addEventListener("change", (e) => { rcMonthFilter = e.target.value; renderRecontact(); });
    if (selC) selC.addEventListener("change", (e) => { rcCatFilter = e.target.value; renderCasesTable(winData); });
    if (selCh) selCh.addEventListener("change", (e) => { rcChannelFilter = e.target.value; renderCasesTable(winData); });
    if (inpS) inpS.addEventListener("input", (e) => { rcSearchQuery = e.target.value; renderCasesTable(winData); });

    renderCharts(winData);
    renderCasesTable(winData);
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

  function renderCasesTable(winData) {
    const wrap = document.getElementById("rcCasesWrap");
    if (!wrap) return;

    const q = (rcSearchQuery || "").trim().toLowerCase();
    const list = (winData.cases || []).filter((c) => {
      if (rcMonthFilter !== "all" && rcMonthFilter !== "full_omni" && c.month !== rcMonthFilter) return false;
      if (rcCatFilter === "real_all") {
        if (c.category !== "simple_callback" && c.category !== "other_answered") return false;
      } else if (rcCatFilter !== "all" && c.category !== rcCatFilter) {
        return false;
      }
      if (rcChannelFilter === "cross" && !c.cross_channel) return false;
      if (rcChannelFilter !== "all" && rcChannelFilter !== "cross" && c.curr_channel !== rcChannelFilter) return false;
      if (q) {
        const hay = `${c.customer} ${c.prev_tags} ${c.curr_tags} ${c.prev_action} ${c.curr_issue}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const shown = list.slice(0, 80);
    if (!shown.length) {
      wrap.innerHTML = `<div class="py-8 text-center text-xs text-zinc-400">조건에 해당하는 재인입 케이스가 없습니다.</div>`;
      return;
    }

    const rowsHtml = shown
      .map((c) => {
        const meta = CAT_META[c.category] || { label: c.category, badge: "bg-zinc-100 text-zinc-700" };
        const crossBadge = c.cross_channel
          ? `<span class="ml-1 inline-block rounded bg-rose-50 px-1 py-0.5 text-[10px] font-bold text-rose-600">교차</span>`
          : "";
        return `
          <tr class="border-b border-black/5 hover:bg-zinc-50/80 align-top">
            <td class="py-2.5 px-2 text-[11px] text-zinc-600 whitespace-nowrap font-mono">${esc(c.dt)}</td>
            <td class="py-2.5 px-2 text-[11px] font-bold text-zinc-700 whitespace-nowrap">${c.hours}h</td>
            <td class="py-2.5 px-2 whitespace-nowrap">
              <span class="inline-flex items-center rounded-md px-2 py-0.5 text-[10px] ${meta.badge}">${meta.label}</span>
            </td>
            <td class="py-2.5 px-2 text-[11px] whitespace-nowrap font-medium text-zinc-700">
              ${esc(c.prev_channel)} → ${esc(c.curr_channel)}${crossBadge}
            </td>
            <td class="py-2.5 px-2 text-xs font-semibold text-zinc-800 whitespace-nowrap">${esc(c.customer)}</td>
            <td class="py-2.5 px-2 text-[11px] text-zinc-600 max-w-xs">
              <div class="font-semibold text-zinc-700 truncate">${esc(c.prev_tags || "-")}</div>
              <div class="text-zinc-500 line-clamp-2 mt-0.5">${esc(c.prev_action || "-")}</div>
            </td>
            <td class="py-2.5 px-2 text-[11px] text-zinc-600 max-w-xs">
              <div class="font-semibold text-teal-800 truncate">${esc(c.curr_tags || "-")}</div>
              <div class="text-zinc-600 line-clamp-2 mt-0.5">${esc(c.curr_issue || "-")}</div>
            </td>
          </tr>`;
      })
      .join("");

    wrap.innerHTML = `
      <div class="text-[11px] text-zinc-400 mb-2">검색 결과 총 <strong>${fmtNum(list.length)}</strong>건 (최신 ${shown.length}건 표시)</div>
      <table class="w-full text-left border-collapse">
        <thead>
          <tr class="border-b border-black/10 text-[11px] text-zinc-500 bg-zinc-50/70">
            <th class="py-2 px-2">재인입 일시</th>
            <th class="py-2 px-2">경과</th>
            <th class="py-2 px-2">분류</th>
            <th class="py-2 px-2">채널 이동</th>
            <th class="py-2 px-2">고객명</th>
            <th class="py-2 px-2">직전 상담 (태그 / 조치)</th>
            <th class="py-2 px-2">재인입 상담 (태그 / 문의)</th>
          </tr>
        </thead>
        <tbody>${rowsHtml}</tbody>
      </table>`;
  }

  window.renderRecontact = renderRecontact;
})();
