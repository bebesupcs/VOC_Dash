(function () {
  "use strict";

  let rcWindowKey = "7d";
  let rcCatFilter = "real_all"; // 기본값: 실질 재인입 전체 (클레임+단순)
  let rcCallbackOnly = false;   // 보조 체크박스: 확인 후 연락 약속 건만
  let rcChannelFilter = "all";
  let rcAgentFilter = "all";
  let rcSearchQuery = "";
  let rcTrendChart = null;
  let rcTransChart = null;

  const CAT_META = {
    real_claim: {
      label: "🔴 클레임 재인입",
      badge: "bg-red-100 text-red-800 border border-red-300 font-bold",
    },
    real_simple: {
      label: "🔵 단순 문의 재인입",
      badge: "bg-sky-100 text-sky-800 border border-sky-200 font-semibold",
    },
    missed_or_drop: {
      label: "📞 부재·시간외",
      badge: "bg-slate-100 text-slate-700 border border-slate-200",
    },
    bot_ivr_handoff: {
      label: "🤖 AI·IVR 이관",
      badge: "bg-violet-100 text-violet-800 border border-violet-200 font-medium",
    },
    excluded_normal: {
      label: "🚫 정상 진행 제외",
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

  function isAdminUser() {
    try {
      const u = typeof window.getCurrentUser === "function" ? window.getCurrentUser() : null;
      return !!(u && u.role === "admin");
    } catch (e) {
      return false;
    }
  }

  function makeEmptyBucket() {
    return {
      total_inbound: 0,
      customer_total: 0,
      customer_identifiable: 0,
      partner_total: 0,
      partner_recontact: 0,
      perceived_recontact: 0,
      real_recontact: 0,
      real_claim: 0,
      real_simple: 0,
      callback_promise: 0,
      callback_no_ob: 0,
      missed_or_drop: 0,
      missed_burst_deduped: 0,
      bot_ivr_handoff: 0,
      excluded_normal: 0,
    };
  }

  function finalizeBucket(acc) {
    const denom = acc.customer_identifiable || acc.customer_total || 0;
    acc.coverage_pct = acc.customer_total ? +(acc.customer_identifiable / acc.customer_total * 100).toFixed(1) : 0;
    acc.perceived_rate = denom ? +(acc.perceived_recontact / denom * 100).toFixed(2) : 0;
    acc.real_rate = denom ? +(acc.real_recontact / denom * 100).toFixed(2) : 0;
    acc.real_claim_rate = denom ? +(acc.real_claim / denom * 100).toFixed(2) : 0;
    acc.real_simple_rate = denom ? +(acc.real_simple / denom * 100).toFixed(2) : 0;
    acc.missed_rate = denom ? +(acc.missed_or_drop / denom * 100).toFixed(2) : 0;
    acc.bot_ivr_rate = denom ? +(acc.bot_ivr_handoff / denom * 100).toFixed(2) : 0;
    acc.excluded_rate = denom ? +(acc.excluded_normal / denom * 100).toFixed(2) : 0;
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
    const yr = pKey.slice(0, 4);
    const isSupportedYear = /^\d{4}$/.test(yr) && Number(yr) >= 2025;

    if (mode === "weekly") {
      // pKey는 '2026-W49' 형식 (신규 YYYY-Wxx 키 우선, 구버전 W49 폴백)
      const wkShort = pKey.replace(/^\d{4}-/, "");
      const bucket =
        (isSupportedYear && winData.by_week && (winData.by_week[pKey] || winData.by_week[wkShort])) ||
        finalizeBucket(makeEmptyBucket());
      return {
        mode,
        year: yr,
        periodKey: pKey,
        wkKey: (winData.by_week && winData.by_week[pKey]) ? pKey : wkShort,
        periodLabel: `${pLabel} (${period.week_of_month || wkShort})`,
        bucket,
        matchCase: (c) => isSupportedYear && (c.week === pKey || (c.year === yr && c.week === wkShort)),
        isOutOfRange: !isSupportedYear,
      };
    }

    if (mode === "monthly") {
      const bucket = (winData.by_month && winData.by_month[pKey]) || finalizeBucket(makeEmptyBucket());
      return {
        mode,
        year: yr,
        periodKey: pKey,
        wkKey: "",
        periodLabel: pLabel,
        bucket,
        matchCase: (c) => c.month === pKey,
        isOutOfRange: !isSupportedYear,
      };
    }

    if (mode === "quarterly") {
      const qMonths = getQuarterMonths(pKey);
      const bucket = isSupportedYear
        ? sumBuckets(qMonths.map((mk) => winData.by_month && winData.by_month[mk]))
        : finalizeBucket(makeEmptyBucket());
      return {
        mode,
        year: yr,
        periodKey: pKey,
        wkKey: "",
        qMonths,
        periodLabel: pLabel,
        bucket,
        matchCase: (c) => isSupportedYear && qMonths.includes(c.month),
        isOutOfRange: !isSupportedYear,
      };
    }

    // yearly (2026, 2027, ... 동적 지원)
    const bucket = isSupportedYear
      ? (winData.by_year && winData.by_year[yr]) || (yr === "2026" ? winData.summary : finalizeBucket(makeEmptyBucket()))
      : finalizeBucket(makeEmptyBucket());
    return {
      mode: "yearly",
      year: yr,
      periodKey: pKey,
      wkKey: "",
      periodLabel: pLabel,
      bucket,
      matchCase: (c) => isSupportedYear && (!c.year || c.year === yr || (c.month || "").startsWith(yr)),
      isOutOfRange: !isSupportedYear,
    };
  }

  function getPeriodChannelMap(winData, ctx) {
    const chOrder = ["전화", "채팅", "네이버톡톡"];
    if (ctx.isOutOfRange) return {};
    if (ctx.mode === "weekly") {
      return (winData.by_week_channel && winData.by_week_channel[ctx.wkKey]) || {};
    }
    if (ctx.mode === "monthly") {
      return (winData.by_month_channel && winData.by_month_channel[ctx.periodKey]) || {};
    }
    if (ctx.mode === "quarterly") {
      const out = {};
      chOrder.forEach((ch) => {
        const list = (ctx.qMonths || []).map((m) => winData.by_month_channel && winData.by_month_channel[m] && winData.by_month_channel[m][ch]);
        out[ch] = sumBuckets(list);
      });
      return out;
    }
    return (winData.by_year_channel && winData.by_year_channel[ctx.year]) || winData.by_channel || {};
  }

  function getPeriodPartners(winData, ctx) {
    if (ctx.isOutOfRange) return [];
    if (ctx.mode === "weekly") {
      return (winData.partners_by_week && winData.partners_by_week[ctx.wkKey]) || [];
    }
    if (ctx.mode === "monthly") {
      return (winData.partners_by_month && winData.partners_by_month[ctx.periodKey]) || [];
    }
    if (ctx.mode === "quarterly") {
      const acc = {};
      (ctx.qMonths || []).forEach((m) => {
        ((winData.partners_by_month && winData.partners_by_month[m]) || []).forEach((p) => {
          acc[p.name] = (acc[p.name] || 0) + Number(p.count || 0);
        });
      });
      return Object.entries(acc)
        .map(([name, count]) => ({ name, count }))
        .sort((a, b) => b.count - a.count)
        .slice(0, 12);
    }
    return (winData.partners_by_year && winData.partners_by_year[ctx.year]) || winData.top_partners || [];
  }

  function getPeriodRealAgg(winData, ctx) {
    if (ctx.isOutOfRange) return { transitions: [], topTags: [] };
    if (ctx.mode === "yearly") {
      return {
        transitions: winData.transitions_real || [],
        topTags: winData.top_tags_real || [],
      };
    }
    const transMap = {};
    const tagMap = {};
    (winData.cases || []).forEach((c) => {
      if (c.category !== "real_claim" && c.category !== "real_simple") return;
      if (!ctx.matchCase(c)) return;
      const pair = `${c.prev_channel} → ${c.curr_channel}`;
      transMap[pair] = (transMap[pair] || 0) + 1;
      const tLabel = (c.category === "real_claim" && c.curr_tags && !c.curr_tags.startsWith("단순/") ? c.curr_tags : c.prev_tags) || c.curr_tags || "미분류";
      tagMap[tLabel] = (tagMap[tLabel] || 0) + 1;
    });
    const transitions = Object.entries(transMap)
      .map(([pair, count]) => ({ pair, count }))
      .sort((a, b) => b.count - a.count)
      .slice(0, 10);
    const topTags = Object.entries(tagMap)
      .map(([tag, count]) => ({ tag, count }))
      .sort((a, b) => b.count - a.count)
      .slice(0, 12);
    return { transitions, topTags };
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
           ⚠️ 옴니채널 재인입 분석은 <strong>2025년 데이터</strong>부터 제공됩니다. 좌측 사이드바에서 2025년 이후 기간을 선택해 주세요.
         </div>`
      : "";

    // North Star 구성 비율 계산 (고객 체감 재인입 = 실질 + 부재 + AI·IVR + 정상제외)
    const pTotal = Math.max(s.perceived_recontact || 0, 1);
    const pctReal = +((s.real_recontact || 0) / pTotal * 100).toFixed(1);
    const pctMissed = +((s.missed_or_drop || 0) / pTotal * 100).toFixed(1);
    const pctBot = +((s.bot_ivr_handoff || 0) / pTotal * 100).toFixed(1);
    const pctExcl = Math.max(0, +(100 - pctReal - pctMissed - pctBot).toFixed(1));

    // 채널별 비교 카드 (좌측 사이드바 기간 100% 연동)
    const chOrder = ["전화", "채팅", "네이버톡톡"];
    const periodChMap = getPeriodChannelMap(winData, ctx);
    const chCardsHtml = chOrder
      .map((ch) => {
        const b = periodChMap[ch] || finalizeBucket(makeEmptyBucket());
        const icon = ch === "전화" ? "📞" : ch === "채팅" ? "💬" : "🟢";
        const isChActive = rcChannelFilter === ch;
        return `
          <div data-rc-ch="${ch}" class="rc-ch-card cursor-pointer rounded-xl p-3.5 transition hover:shadow-md hover:-translate-y-0.5 ${isChActive ? "bg-teal-50/70 border-2 border-teal-600 shadow-sm" : "bg-zinc-50 border border-black/5 hover:border-teal-400"}">
            <div class="flex items-center justify-between mb-1">
              <span class="text-xs font-bold text-zinc-800">${icon} ${ch}</span>
              <span class="text-[11px] text-zinc-400">모수 ${fmtNum(b.customer_identifiable)}건 · 클릭</span>
            </div>
            <div class="flex items-baseline gap-2">
              <span class="text-lg font-black text-teal-700">${b.real_rate}%</span>
              <span class="text-[11px] text-zinc-600">실질 ${fmtNum(b.real_recontact)}건 <span class="text-zinc-400">(🔴${b.real_claim} / 🔵${b.real_simple})</span></span>
            </div>
            <div class="mt-1 flex items-center justify-between text-[11px] text-zinc-500">
              <span>부재·시간외 ${fmtNum(b.missed_or_drop)}건 (${b.missed_rate}%)</span>
              <span>AI·IVR ${fmtNum(b.bot_ivr_handoff)}건</span>
            </div>
          </div>`;
      })
      .join("");

    // 담당자 드롭다운 옵션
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

    // 기간 연동 태그 TOP 10 & 채널 이동 경로
    const periodAgg = getPeriodRealAgg(winData, ctx);
    const topTagsHtml = periodAgg.topTags
      .slice(0, 10)
      .map((item, idx) => {
        const maxCnt = (periodAgg.topTags[0] && periodAgg.topTags[0].count) || 1;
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

    // 기간 연동 제휴사별 재인입 현황 (별도 표시)
    const periodPartners = getPeriodPartners(winData, ctx);
    const topPartnersHtml = periodPartners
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

    const trendTitle =
      ctx.mode === "weekly"
        ? `주차별 재인입율 추이 (${rcWindowKey === "7d" ? "7일" : "3일"} · 선택 주차 강조)`
        : ctx.mode === "quarterly"
        ? `분기별 재인입율 추이 (${rcWindowKey === "7d" ? "7일" : "3일"} · 선택 분기 강조)`
        : `월별 재인입율 추이 (${rcWindowKey === "7d" ? "7일" : "3일"}${ctx.mode === "monthly" ? " · 선택 월 강조" : ""})`;

    // 정상 제외 세부 사유 요약 텍스트
    const exReasonsText = (winData.exclude_reasons || [])
      .slice(0, 5)
      .map((x) => `${x.reason} ${fmtNum(x.count)}`)
      .join(" · ");

    root.innerHTML = `
      <div class="space-y-5">
        ${outOfRangeNotice}

        <!-- 1단: 헤더 + 고객 체감 전체 재인입율 (North Star) -->
        <div class="rounded-2xl bg-white p-5 border border-black/5 shadow-sm">
          <div class="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3">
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
                  🏢 제휴사·택배 재인입 ${fmtNum(s.partner_recontact)}건 (KPI 제외·별도)
                </span>
              </div>
              <p class="text-xs text-zinc-500 mt-1">
                일반 고객 <strong>${fmtNum(s.customer_total)}건</strong>(100% 식별) 중 <strong>${rcWindowKey === "7d" ? "7일" : "3일(72h)"} 이내</strong> 2회 이상 연락한 비중 · 좌측 사이드바 기간 자동 연동
              </p>
            </div>

            <div class="flex items-center gap-2 shrink-0 flex-wrap">
              <button type="button" id="rcRuleToggleBtn" class="px-2.5 py-1.5 rounded-xl border border-black/10 bg-zinc-50 hover:bg-zinc-100 text-[11px] font-semibold text-zinc-600 transition">
                ⓘ KPI 산출 기준
              </button>
              <div class="inline-flex rounded-xl bg-zinc-100 p-1 border border-black/5">
                <button id="rcWin7d" class="px-3 py-1.5 rounded-lg text-xs font-bold transition ${rcWindowKey === "7d" ? "bg-teal-700 text-white shadow-sm" : "text-zinc-600 hover:text-zinc-900"}">
                  7일 이내 (공식 KPI)
                </button>
                <button id="rcWin3d" class="px-3 py-1.5 rounded-lg text-xs font-bold transition ${rcWindowKey === "3d" ? "bg-teal-700 text-white shadow-sm" : "text-zinc-600 hover:text-zinc-900"}">
                  3일(72h) 이내
                </button>
              </div>
            </div>
          </div>

          <!-- KPI 산출 기준 안내 패널 (접이식) -->
          <div id="rcRulePanel" hidden class="mt-3 rounded-xl bg-zinc-50 border border-black/10 p-3.5 text-[11px] text-zinc-600 space-y-1.5 leading-relaxed">
            <div class="font-bold text-zinc-800">📌 베베숲 CX팀 공식 「동일 사유 7일 내 재인입율」 산출 기준</div>
            <div>1. <strong>대상</strong>: 전화·채팅·네이버톡톡 전 채널 통합 (동일 고객 <code>userId</code> / 발신번호 기준). 제휴사·택배·업체는 모수 제외 후 건수만 별도 표기.</div>
            <div>2. <strong>실질 재인입 (핵심 KPI)</strong>: 상담 응대 완료 후 동일 사유로 7일 내 재문의한 건 → <strong>🔴 클레임 재인입</strong>(하나라도 클레임 태그) / <strong>🔵 단순 문의 재인입</strong>(둘 다 단순 태그).</div>
            <div>3. <strong>정상 진행 제외 (3원칙)</strong>: ① 당사 발신 부재 회신(OUTBOUND 포함) · ② 회수/시일/시간양해·사진/자료/폼 요청·전화주문/입금 · ③ 별개 주제 신규문의 및 30분 내 부재 연타 병합.</div>
            <div class="text-zinc-400">※ 공식 주간 KPI 확정 보고는 매주 채널톡 원본 엑셀 업로드 완료 후 기준을 권장합니다.</div>
          </div>

          <!-- 고객 체감 전체 재인입율 (North Star) & 4분할 시각화 바 -->
          <div class="mt-4 pt-4 border-t border-black/5">
            <div class="flex flex-col sm:flex-row sm:items-baseline sm:justify-between gap-2 mb-2">
              <div class="flex items-baseline gap-2.5 flex-wrap">
                <span class="text-xs font-bold text-zinc-600">🧭 고객 체감 전체 재인입율</span>
                <span class="text-2xl font-black text-zinc-900">${s.perceived_rate}%</span>
                <span class="text-xs font-semibold text-zinc-500">${fmtNum(s.perceived_recontact)}건</span>
                <span class="text-[11px] text-zinc-400">(30분 내 연타 ${fmtNum(s.missed_burst_deduped)}건 병합)</span>
              </div>
              <button type="button" data-rc-cat="excluded_normal" class="rc-kpi-card text-[11px] font-semibold text-zinc-500 hover:text-zinc-900 underline decoration-dotted text-left">
                🚫 정상 진행 제외 ${fmtNum(s.excluded_normal)}건 (${s.excluded_rate}%) 검증하기 ▾
              </button>
            </div>

            <!-- 4색 구성 바 -->
            <div class="h-3 w-full rounded-full bg-zinc-100 overflow-hidden flex">
              <div style="width:${pctReal}%" class="bg-teal-600 h-full" title="응대 후 실질 재인입 ${pctReal}%"></div>
              <div style="width:${pctMissed}%" class="bg-slate-500 h-full" title="부재·시간외 재인입 ${pctMissed}%"></div>
              <div style="width:${pctBot}%" class="bg-violet-500 h-full" title="AI·IVR 이관 ${pctBot}%"></div>
              <div style="width:${pctExcl}%" class="bg-zinc-300 h-full" title="정상 진행 제외 ${pctExcl}%"></div>
            </div>

            <div class="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-zinc-600">
              <span class="inline-flex items-center gap-1"><span class="w-2.5 h-2.5 rounded-sm bg-teal-600 inline-block"></span>실질 재인입 <strong>${s.real_rate}%</strong> (${fmtNum(s.real_recontact)}건)</span>
              <span class="inline-flex items-center gap-1"><span class="w-2.5 h-2.5 rounded-sm bg-slate-500 inline-block"></span>부재·시간외 <strong>${s.missed_rate}%</strong> (${fmtNum(s.missed_or_drop)}건)</span>
              <span class="inline-flex items-center gap-1"><span class="w-2.5 h-2.5 rounded-sm bg-violet-500 inline-block"></span>AI·IVR 이관 <strong>${s.bot_ivr_rate}%</strong> (${fmtNum(s.bot_ivr_handoff)}건)</span>
              <span class="inline-flex items-center gap-1"><span class="w-2.5 h-2.5 rounded-sm bg-zinc-300 inline-block"></span>정상 진행 제외 <strong>${s.excluded_rate}%</strong> (${fmtNum(s.excluded_normal)}건)</span>
            </div>
          </div>
        </div>

        <!-- 2단: 팀 액션 5개 핵심 KPI 카드 (클릭 시 하단 상세 필터 자동 적용) -->
        <div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-5 gap-3.5">
          <!-- 1. 응대 후 실질 재인입 전체 -->
          <div data-rc-cat="real_all" class="rc-kpi-card cursor-pointer rounded-2xl bg-white p-4 shadow-sm transition hover:shadow-md hover:-translate-y-0.5 ${rcCatFilter === "real_all" ? "border-2 border-teal-600 ring-2 ring-teal-500/20" : "border-2 border-teal-600/30 hover:border-teal-600"}">
            <div class="flex items-center justify-between">
              <div class="text-[11px] font-bold text-teal-700">🎯 응대 후 실질 재인입</div>
              <span class="text-[10px] text-teal-600/70">클릭 ▾</span>
            </div>
            <div class="mt-2 flex items-baseline gap-2">
              <span class="text-2xl font-black text-teal-800">${s.real_rate}%</span>
              <span class="text-xs font-semibold text-zinc-500">${fmtNum(s.real_recontact)}건</span>
            </div>
            <div class="mt-1.5 text-[11px] text-zinc-500">
              확인후연락 약속 <strong class="text-rose-600">${fmtNum(s.callback_promise)}건</strong> (미발신 ${fmtNum(s.callback_no_ob)})
            </div>
          </div>

          <!-- 2. 🔴 클레임 재인입 -->
          <div data-rc-cat="real_claim" class="rc-kpi-card cursor-pointer rounded-2xl bg-red-50/50 p-4 shadow-sm transition hover:shadow-md hover:-translate-y-0.5 ${rcCatFilter === "real_claim" ? "border-2 border-red-600 ring-2 ring-red-500/20" : "border border-red-200 hover:border-red-500"}">
            <div class="flex items-center justify-between">
              <div class="text-[11px] font-bold text-red-700">🔴 클레임 재인입</div>
              <span class="text-[10px] text-red-500/80">클릭 ▾</span>
            </div>
            <div class="mt-2 flex items-baseline gap-2">
              <span class="text-2xl font-black text-red-700">${s.real_claim_rate}%</span>
              <span class="text-xs font-semibold text-red-600">${fmtNum(s.real_claim)}건</span>
            </div>
            <div class="mt-1.5 text-[11px] text-red-700/80">직전·재인입 중 1건 이상 클레임</div>
          </div>

          <!-- 3. 🔵 단순 문의 재인입 -->
          <div data-rc-cat="real_simple" class="rc-kpi-card cursor-pointer rounded-2xl bg-sky-50/50 p-4 shadow-sm transition hover:shadow-md hover:-translate-y-0.5 ${rcCatFilter === "real_simple" ? "border-2 border-sky-600 ring-2 ring-sky-500/20" : "border border-sky-200 hover:border-sky-500"}">
            <div class="flex items-center justify-between">
              <div class="text-[11px] font-bold text-sky-700">🔵 단순 문의 재인입</div>
              <span class="text-[10px] text-sky-600/80">클릭 ▾</span>
            </div>
            <div class="mt-2 flex items-baseline gap-2">
              <span class="text-2xl font-black text-sky-800">${s.real_simple_rate}%</span>
              <span class="text-xs font-semibold text-sky-600">${fmtNum(s.real_simple)}건</span>
            </div>
            <div class="mt-1.5 text-[11px] text-sky-700/80">둘 다 단순 문의 (FAQ·안내 개선)</div>
          </div>

          <!-- 4. 📞 부재·시간외 재인입 -->
          <div data-rc-cat="missed_or_drop" class="rc-kpi-card cursor-pointer rounded-2xl bg-white p-4 shadow-sm transition hover:shadow-md hover:-translate-y-0.5 ${rcCatFilter === "missed_or_drop" ? "border-2 border-slate-700 ring-2 ring-slate-500/20" : "border border-black/10 hover:border-slate-500"}">
            <div class="flex items-center justify-between">
              <div class="text-[11px] font-bold text-slate-700">📞 부재·시간외 재인입</div>
              <span class="text-[10px] text-slate-400">클릭 ▾</span>
            </div>
            <div class="mt-2 flex items-baseline gap-2">
              <span class="text-2xl font-black text-slate-800">${s.missed_rate}%</span>
              <span class="text-xs font-semibold text-zinc-500">${fmtNum(s.missed_or_drop)}건</span>
            </div>
            <div class="mt-1.5 text-[11px] text-zinc-500">연결 실패 · 인력배치/콜백 개선</div>
          </div>

          <!-- 5. 🤖 AI(ALF)·IVR 이관 -->
          <div data-rc-cat="bot_ivr_handoff" class="rc-kpi-card cursor-pointer rounded-2xl bg-violet-50/50 p-4 shadow-sm transition hover:shadow-md hover:-translate-y-0.5 ${rcCatFilter === "bot_ivr_handoff" ? "border-2 border-violet-600 ring-2 ring-violet-500/20" : "border border-violet-200 hover:border-violet-500"}">
            <div class="flex items-center justify-between">
              <div class="text-[11px] font-bold text-violet-700">🤖 AI(ALF)·IVR 이관</div>
              <span class="text-[10px] text-violet-500/80">클릭 ▾</span>
            </div>
            <div class="mt-2 flex items-baseline gap-2">
              <span class="text-2xl font-black text-violet-800">${s.bot_ivr_rate}%</span>
              <span class="text-xs font-semibold text-violet-600">${fmtNum(s.bot_ivr_handoff)}건</span>
            </div>
            <div class="mt-1.5 text-[11px] text-violet-700/80">챗봇/자동응답 미해결 → 상담사</div>
          </div>
        </div>

        <!-- 채널별 실질 재인입율 요약 -->
        <div class="rounded-2xl bg-white p-4 border border-black/5 shadow-sm">
          <div class="text-xs font-bold text-zinc-700 mb-3">채널별 재인입 비중 (${esc(ctx.periodLabel)} · 클릭 시 채널 필터 적용)</div>
          <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
            ${chCardsHtml}
          </div>
        </div>

        <!-- 차트 2단: 기간별 추이 + 교차 채널 전환 -->
        <div class="grid grid-cols-1 xl:grid-cols-12 gap-4">
          <div class="xl:col-span-7 rounded-2xl bg-white p-5 border border-black/5 shadow-sm">
            <div class="mb-3">
              <h3 class="text-sm font-bold text-zinc-900">${esc(trendTitle)}</h3>
              <p class="text-[11px] text-zinc-400">실질 재인입(클레임+단순) · AI·IVR 이관 · 부재/시간외 추이 (좌측 기간 모드 자동 연동)</p>
            </div>
            <div class="h-64 relative">
              <canvas id="rcTrendCanvas"></canvas>
            </div>
          </div>

          <div class="xl:col-span-5 rounded-2xl bg-white p-5 border border-black/5 shadow-sm">
            <div class="mb-3">
              <h3 class="text-sm font-bold text-zinc-900">채널 이동 경로 TOP (${esc(ctx.periodLabel)})</h3>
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
            <h3 class="text-sm font-bold text-zinc-900 mb-3">실질 재인입 주요 상담 유형(태그) TOP 10 (${esc(ctx.periodLabel)})</h3>
            <div class="space-y-2.5">
              ${topTagsHtml || '<p class="text-xs text-zinc-400">선택 기간 내 실질 재인입 데이터 없음</p>'}
            </div>
          </div>

          <div class="xl:col-span-5 rounded-2xl bg-white p-5 border border-black/5 shadow-sm">
            <div class="flex items-center justify-between mb-3">
              <h3 class="text-sm font-bold text-zinc-900">🏢 제휴사·택배·업체 재인입 (${esc(ctx.periodLabel)})</h3>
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

        <!-- 건별 상세 드릴다운 테이블 (초심플 6개 필터 + 콜백 약속 체크박스) -->
        <div id="rcCasesSection" class="rounded-2xl bg-white p-5 border border-black/5 shadow-sm">
          <div class="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3 mb-3">
            <div>
              <h3 class="text-sm font-bold text-zinc-900">📋 재인입 건별 상세 검증 리스트 (${esc(ctx.periodLabel)})</h3>
              <p class="text-[11px] text-zinc-400">정상 진행 제외 사유: ${esc(exReasonsText || "-")}</p>
            </div>
            <div class="flex flex-wrap items-center gap-2">
              <select id="rcCatSel" class="rounded-lg border border-black/10 bg-white px-2.5 py-1.5 text-xs font-semibold text-zinc-800">
                <option value="real_all" ${rcCatFilter === "real_all" ? "selected" : ""}>🎯 실질 재인입 전체 (클레임+단순)</option>
                <option value="real_claim" ${rcCatFilter === "real_claim" ? "selected" : ""}>🔴 클레임 재인입</option>
                <option value="real_simple" ${rcCatFilter === "real_simple" ? "selected" : ""}>🔵 단순 문의 재인입</option>
                <option value="missed_or_drop" ${rcCatFilter === "missed_or_drop" ? "selected" : ""}>📞 부재·시간외 재인입</option>
                <option value="bot_ivr_handoff" ${rcCatFilter === "bot_ivr_handoff" ? "selected" : ""}>🤖 AI(ALF)·IVR 이관</option>
                <option value="excluded_normal" ${rcCatFilter === "excluded_normal" ? "selected" : ""}>🚫 정상 진행 제외 (검증용 전체)</option>
              </select>

              <label class="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50/70 px-2.5 py-1.5 text-xs font-semibold text-rose-700 cursor-pointer select-none">
                <input id="rcCbOnlyChk" type="checkbox" ${rcCallbackOnly ? "checked" : ""} class="rounded text-rose-600 focus:ring-rose-500" />
                확인 후 연락 약속만
              </label>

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
    const btnRule = document.getElementById("rcRuleToggleBtn");
    const rulePanel = document.getElementById("rcRulePanel");
    const selC = document.getElementById("rcCatSel");
    const chkCb = document.getElementById("rcCbOnlyChk");
    const selCh = document.getElementById("rcChSel");
    const selAg = document.getElementById("rcAgentSel");
    const inpS = document.getElementById("rcSearchInp");

    if (btnRule && rulePanel) btnRule.addEventListener("click", () => { rulePanel.hidden = !rulePanel.hidden; });
    if (btn7) btn7.addEventListener("click", () => { rcWindowKey = "7d"; renderRecontact(); });
    if (btn3) btn3.addEventListener("click", () => { rcWindowKey = "3d"; renderRecontact(); });
    if (selC) selC.addEventListener("change", (e) => { rcCatFilter = e.target.value; renderRecontact(); });
    if (chkCb) chkCb.addEventListener("change", (e) => { rcCallbackOnly = !!e.target.checked; renderCasesTable(winData, ctx); });
    if (selCh) selCh.addEventListener("change", (e) => { rcChannelFilter = e.target.value; renderRecontact(); });
    if (selAg) selAg.addEventListener("change", (e) => { rcAgentFilter = e.target.value; renderCasesTable(winData, ctx); });
    if (inpS) inpS.addEventListener("input", (e) => { rcSearchQuery = e.target.value; renderCasesTable(winData, ctx); });

    // 상단 KPI 카드 클릭 -> 하단 필터 자동 적용 + 부드러운 스크롤
    root.querySelectorAll(".rc-kpi-card[data-rc-cat]").forEach((el) => {
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        const targetCat = el.getAttribute("data-rc-cat");
        rcCatFilter = targetCat;
        renderRecontact();
        const sec = document.getElementById("rcCasesSection");
        if (sec) sec.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    });

    // 채널별 카드 클릭 -> 하단 채널 필터 자동 적용
    root.querySelectorAll(".rc-ch-card[data-rc-ch]").forEach((el) => {
      el.addEventListener("click", () => {
        const targetCh = el.getAttribute("data-rc-ch");
        rcChannelFilter = rcChannelFilter === targetCh ? "all" : targetCh;
        renderRecontact();
        const sec = document.getElementById("rcCasesSection");
        if (sec) sec.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    });

    renderCharts(winData, ctx, periodAgg);
    renderCasesTable(winData, ctx);
  }

  function renderCharts(winData, ctx, periodAgg) {
    if (typeof Chart === "undefined") return;

    const trendCanvas = document.getElementById("rcTrendCanvas");
    if (trendCanvas) {
      if (rcTrendChart) rcTrendChart.destroy();

      let labels = [];
      let buckets = [];
      let activeIdx = -1;

      if (ctx.mode === "weekly") {
        const allWeeks = Object.keys(winData.by_week || {}).sort();
        const selIdx = allWeeks.indexOf(ctx.wkKey);
        let sliceWeeks = allWeeks.slice(-12);
        if (selIdx !== -1 && selIdx < allWeeks.length - 12) {
          const start = Math.max(0, selIdx - 5);
          sliceWeeks = allWeeks.slice(start, start + 12);
        }
        labels = sliceWeeks;
        buckets = sliceWeeks.map((w) => winData.by_week[w]);
        activeIdx = sliceWeeks.indexOf(ctx.wkKey);
      } else if (ctx.mode === "quarterly") {
        const qYr = ctx.year || "2026";
        const qList = [`${qYr}-Q1`, `${qYr}-Q2`, `${qYr}-Q3`, `${qYr}-Q4`];
        labels = qList;
        buckets = qList.map((qk) => sumBuckets(getQuarterMonths(qk).map((m) => winData.by_month && winData.by_month[m])));
        activeIdx = qList.indexOf(ctx.periodKey);
      } else {
        const months = Object.keys(winData.by_month || {})
          .filter((m) => !ctx.year || m.startsWith(ctx.year))
          .sort();
        labels = months;
        buckets = months.map((m) => winData.by_month[m]);
        activeIdx = ctx.mode === "monthly" ? months.indexOf(ctx.periodKey) : -1;
      }

      const realRates = buckets.map((b) => (b && b.real_rate) || 0);
      const botRates = buckets.map((b) => (b && b.bot_ivr_rate) || 0);
      const missedRates = buckets.map((b) => (b && b.missed_rate) || 0);
      const barColors = labels.map((_, i) =>
        i === activeIdx ? "rgba(15, 118, 110, 0.35)" : "rgba(148, 163, 184, 0.30)"
      );
      const barBorders = labels.map((_, i) =>
        i === activeIdx ? "rgba(15, 118, 110, 0.9)" : "rgba(100, 116, 139, 0.45)"
      );

      rcTrendChart = new Chart(trendCanvas.getContext("2d"), {
        type: "bar",
        data: {
          labels,
          datasets: [
            {
              type: "line",
              label: "실질 재인입율 (%)",
              data: realRates,
              borderColor: "#0f766e",
              backgroundColor: "#0f766e",
              borderWidth: 2.5,
              tension: 0.25,
              pointRadius: labels.map((_, i) => (i === activeIdx ? 6 : 3.5)),
              order: 0,
            },
            {
              type: "line",
              label: "AI·IVR 이관율 (%)",
              data: botRates,
              borderColor: "#7c3aed",
              backgroundColor: "#7c3aed",
              borderWidth: 2,
              borderDash: [4, 3],
              tension: 0.25,
              pointRadius: labels.map((_, i) => (i === activeIdx ? 5 : 3)),
              order: 1,
            },
            {
              type: "bar",
              label: "부재·시간외 재인입율 (%)",
              data: missedRates,
              backgroundColor: barColors,
              borderColor: barBorders,
              borderWidth: labels.map((_, i) => (i === activeIdx ? 2 : 1)),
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
            tooltip: {
              callbacks: {
                title: (items) => {
                  const idx = items && items[0] ? items[0].dataIndex : -1;
                  const lbl = labels[idx] || "";
                  const mb = buckets[idx];
                  return mb ? `${lbl} (일반 고객 ${fmtNum(mb.customer_identifiable)}건)` : lbl;
                },
                label: (tCtx) => {
                  const mb = buckets[tCtx.dataIndex];
                  if (!mb) return `${tCtx.dataset.label}: ${tCtx.parsed.y}%`;
                  if (tCtx.datasetIndex === 0) {
                    return ` 실질 재인입: ${fmtNum(mb.real_recontact)}건 (${mb.real_rate}%) [클레임 ${fmtNum(mb.real_claim)} / 단순 ${fmtNum(mb.real_simple)}]`;
                  }
                  if (tCtx.datasetIndex === 1) {
                    return ` AI·IVR 이관: ${fmtNum(mb.bot_ivr_handoff)}건 (${mb.bot_ivr_rate}%)`;
                  }
                  return ` 부재·시간외: ${fmtNum(mb.missed_or_drop)}건 (${mb.missed_rate}%)`;
                },
              },
            },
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

    const transCanvas = document.getElementById("rcTransCanvas");
    if (transCanvas) {
      if (rcTransChart) rcTransChart.destroy();
      const items = ((periodAgg && periodAgg.transitions) || []).slice(0, 7);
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
            x: { beginAtZero: true, ticks: { stepSize: 1, font: { size: 10 } }, grid: { color: "rgba(0,0,0,0.04)" } },
            y: { ticks: { font: { size: 11, weight: "600" } }, grid: { display: false } },
          },
        },
      });
    }
  }

  function renderCasesTable(winData, ctx) {
    const wrap = document.getElementById("rcCasesWrap");
    if (!wrap) return;
    const isAdmin = isAdminUser();

    const q = (rcSearchQuery || "").trim().toLowerCase();
    const list = (winData.cases || []).filter((c) => {
      if (ctx && typeof ctx.matchCase === "function" && !ctx.matchCase(c)) return false;
      if (rcCatFilter === "real_all") {
        if (c.category !== "real_claim" && c.category !== "real_simple") return false;
      } else if (c.category !== rcCatFilter) {
        return false;
      }
      if (rcCallbackOnly && !c.is_callback_promise) return false;
      if (rcChannelFilter === "cross" && !c.cross_channel) return false;
      if (rcChannelFilter !== "all" && rcChannelFilter !== "cross" && c.curr_channel !== rcChannelFilter) return false;
      if (rcAgentFilter !== "all" && c.prev_agent !== rcAgentFilter && c.curr_agent !== rcAgentFilter) return false;
      if (q) {
        const custSearch = isAdmin ? (c.customer_full || c.customer || "") : (c.customer || "");
        const hay = `${custSearch} ${c.prev_agent || ""} ${c.curr_agent || ""} ${c.prev_tags} ${c.curr_tags} ${c.prev_action} ${c.curr_issue} ${c.exclude_reason || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const shown = list.slice(0, 100);
    if (!shown.length) {
      wrap.innerHTML = `<div class="py-8 text-center text-xs text-zinc-400">선택한 기간 및 조건에 해당하는 재인입 케이스가 없습니다.</div>`;
      return;
    }

    const isChatId = (id) => /^[a-f0-9]{16,}$/i.test(String(id || "").trim());

    const rowsHtml = shown
      .map((c) => {
        const meta = CAT_META[c.category] || { label: c.category, badge: "bg-zinc-100 text-zinc-700" };
        const crossBadge = c.cross_channel
          ? `<span class="ml-1 inline-block rounded bg-rose-50 px-1 py-0.5 text-[10px] font-bold text-rose-600">교차</span>`
          : "";
        const reasonBadge =
          c.category === "excluded_normal" && c.exclude_reason
            ? `<div class="mt-1"><span class="inline-block rounded bg-zinc-100 px-1.5 py-0.5 text-[10px] text-zinc-600 border border-zinc-200">${esc(c.exclude_reason)}</span></div>`
            : "";
        const cbBadge = c.is_callback_promise
          ? c.outbound_attempted
            ? `<div class="mt-1"><span class="inline-block rounded bg-amber-50 px-1.5 py-0.5 text-[9px] font-semibold text-amber-800 border border-amber-200">📞 확인약속(발신있음)</span></div>`
            : `<div class="mt-1"><span class="inline-block rounded bg-rose-50 px-1.5 py-0.5 text-[9px] font-bold text-rose-700 border border-rose-200">⚠️ 확인약속(당사 미발신)</span></div>`
          : "";

        const prevAg = esc(c.prev_agent || "미배정");
        const currAg = esc(c.curr_agent || "미배정");
        const agentHtml =
          prevAg === currAg
            ? `<span class="inline-block rounded bg-zinc-100 px-1.5 py-0.5 text-[10px] font-semibold text-zinc-700">${prevAg}</span>`
            : `<div class="text-[10px] leading-snug"><span class="text-zinc-500">직전</span> <strong class="text-zinc-800">${prevAg}</strong></div><div class="text-[10px] leading-snug mt-0.5"><span class="text-teal-600">재인입</span> <strong class="text-teal-800">${currAg}</strong></div>`;

        const displayCust = isAdmin ? (c.customer_full || c.customer || "-") : (c.customer || "-");
        const prevLinkHtml = isChatId(c.prev_id)
          ? `<a href="https://channel.works/bebesup/user-chats/${encodeURIComponent(c.prev_id)}" target="_blank" rel="noopener noreferrer" class="inline-flex items-center gap-0.5 rounded bg-zinc-100 hover:bg-zinc-200 px-1.5 py-0.5 text-[10px] font-semibold text-zinc-700 transition">🔗 원문</a>`
          : "";
        const currLinkHtml = isChatId(c.curr_id)
          ? `<a href="https://channel.works/bebesup/user-chats/${encodeURIComponent(c.curr_id)}" target="_blank" rel="noopener noreferrer" class="inline-flex items-center gap-0.5 rounded bg-teal-50 hover:bg-teal-100 px-1.5 py-0.5 text-[10px] font-semibold text-teal-700 border border-teal-200/70 transition">🔗 원문</a>`
          : "";

        return `
          <tr class="border-b border-black/5 hover:bg-zinc-50/80 align-top">
            <td class="py-3 px-2 text-[11px] text-zinc-600 whitespace-nowrap font-mono">
              <div>${esc(c.dt)}</div>
              <div class="text-[10px] text-zinc-400 mt-0.5">경과 ${c.hours}h</div>
            </td>
            <td class="py-3 px-2 whitespace-nowrap">
              <span class="inline-flex items-center rounded-md px-2 py-0.5 text-[10px] ${meta.badge}">${meta.label}</span>${reasonBadge}${cbBadge}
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
