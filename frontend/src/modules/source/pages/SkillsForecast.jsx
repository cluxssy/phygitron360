import React, { useState, useEffect, useCallback, useMemo } from 'react';
import {
  Globe, RefreshCw, Search, Loader2, Cpu, TrendingUp,
  CheckCircle2, Clock, XCircle, Sparkles,
  Radar, Database, Briefcase, ArrowRight
} from 'lucide-react';
import {
  ResponsiveContainer, ComposedChart, LineChart, Area, Line, ReferenceLine,
  XAxis, YAxis, CartesianGrid, Tooltip as RechartsTooltip
} from 'recharts';
import { toast } from 'react-hot-toast';
import api from '../../../core/api/axios';

const TREND_STYLE = {
  emerging:  { label: 'Emerging / New', color: '#8b5cf6', badge: 'bg-purple-50 text-purple-700 border-purple-200' },
  rising:    { label: 'Rising',         color: '#10b981', badge: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  stable:    { label: 'Steady Core',    color: '#64748b', badge: 'bg-slate-50 text-slate-700 border-slate-200' },
  declining: { label: 'Declining',      color: '#f43f5e', badge: 'bg-rose-50 text-rose-700 border-rose-200' },
};

const REGION_OPTIONS = [
  { id: 'global', label: 'Global', std: 'O*NET + ESCO + NCO' },
  { id: 'us',     label: 'US',     std: 'O*NET & BLS' },
  { id: 'europe', label: 'Europe / UK', std: 'ESCO & Eurostat' },
  { id: 'india',  label: 'India',  std: 'NCO / NSDC / GCC' },
];

const HORIZON_OPTIONS = [
  { months: 12,  label: '1 Year' },
  { months: 36,  label: '3 Years' },
  { months: 60,  label: '5 Years' },
  { months: 120, label: '10 Years' },
];

const LINE_PALETTE = ['#7c3aed', '#10b981', '#0ea5e9', '#f59e0b', '#f43f5e', '#ec4899'];

function ComparisonTooltip({ active, payload, label }) {
  if (!active || !payload?.length) return null;
  const row = payload[0]?.payload;
  const metaMap = row?._meta || {};
  return (
    <div className="bg-white border border-gray-200 rounded-xl shadow-lg px-3 py-2.5 text-xs max-w-[300px] space-y-1.5">
      <p className="font-extrabold text-gray-900 border-b border-gray-100 pb-1">
        {label} {row?._isForecast ? '(ML Forecast)' : '(Observed)'}
      </p>
      {payload.map((entry) => {
        const meta = metaMap[entry.dataKey] || {};
        return (
          <div key={entry.dataKey} className="space-y-0.5">
            <div className="flex items-center justify-between gap-3">
              <span className="font-bold flex items-center gap-1.5" style={{ color: entry.color }}>
                <span className="w-2 h-2 rounded-full inline-block" style={{ backgroundColor: entry.color }} />
                {entry.name}
              </span>
              <span className="font-extrabold text-gray-900">
                {entry.value}/100
                {meta.delta != null && (
                  <span className={`ml-1 text-[10px] ${meta.delta > 0 ? 'text-emerald-600' : meta.delta < 0 ? 'text-rose-600' : 'text-gray-400'}`}>
                    ({meta.delta > 0 ? `+${meta.delta}` : meta.delta})
                  </span>
                )}
              </span>
            </div>
            {meta.driver && (
              <p className="text-[10px] text-gray-500 pl-3.5 truncate">{meta.driver}</p>
            )}
          </div>
        );
      })}
    </div>
  );
}

function DetailTooltip({ active, payload }) {
  if (!active || !payload?.length) return null;
  const pt = payload[0]?.payload;
  if (!pt) return null;
  const hasDelta = pt.delta != null && pt.delta !== 0;
  return (
    <div className="bg-white border border-gray-200 rounded-xl shadow-lg px-3 py-2.5 text-xs max-w-[270px] space-y-1">
      <div className="flex items-center justify-between gap-2">
        <p className="font-bold text-gray-900">{pt.month}</p>
        {pt.delta != null && (
          <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded ${
            pt.delta > 0 ? 'bg-emerald-50 text-emerald-700' : pt.delta < 0 ? 'bg-rose-50 text-rose-700' : 'bg-gray-100 text-gray-600'
          }`}>
            {pt.delta > 0 ? `↑ +${pt.delta}` : pt.delta < 0 ? `↓ ${pt.delta}` : 'Steady (0)'}
          </span>
        )}
      </div>
      {pt.actual != null ? (
        <p className="text-gray-700">Observed Demand: <span className="font-bold">{pt.actual}/100</span></p>
      ) : (
        <>
          <p className="text-purple-700">ML Forecast: <span className="font-bold">{pt.p50}/100</span></p>
          <p className="text-gray-500 text-[11px]">80% Range: {pt.p10} – {pt.p90}</p>
        </>
      )}
      {pt.driver && (
        <p className="text-[10px] font-bold uppercase tracking-wide text-indigo-600 pt-0.5">{pt.driver}</p>
      )}
      {pt.reason && (
        <p className="text-[11px] text-gray-600 leading-snug">{pt.reason}</p>
      )}
      {!pt.reason && !hasDelta && null}
    </div>
  );
}

export default function SkillsForecast({ canManage = false }) {
  const [activeTab, setActiveTab] = useState('trends'); // trends | radar
  const [horizon, setHorizon] = useState(120);
  const [region, setRegion] = useState('global');
  const [trendFilter, setTrendFilter] = useState('all');
  const [searchQuery, setSearchQuery] = useState('');

  const [overview, setOverview] = useState(null);
  const [loading, setLoading] = useState(true);
  const [syncingPulse, setSyncingPulse] = useState(false);
  const [recomputing, setRecomputing] = useState(false);
  const [predictingLive, setPredictingLive] = useState(false);
  const [customPredictedSkills, setCustomPredictedSkills] = useState([]);
  const [radarData, setRadarData] = useState(null);
  const [loadingRadar, setLoadingRadar] = useState(false);
  const [selectedSkill, setSelectedSkill] = useState(null);

  const fetchOverview = useCallback(async () => {
    try {
      const res = await api.get('/source/forecast/overview', {
        params: { horizon, region, trend: trendFilter },
      });
      const payload = res.data?.data;
      setOverview(payload);
      if (payload?.skills?.length > 0) {
        setSelectedSkill((prev) => {
          const exists = prev && payload.skills.find((s) => s.skill_normalized === prev);
          return exists ? prev : payload.skills[0].skill_normalized;
        });
      } else {
        setSelectedSkill(null);
      }
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to load skill trends');
    } finally {
      setLoading(false);
    }
  }, [horizon, region, trendFilter]);

  useEffect(() => {
    let active = true;
    api.get('/source/forecast/overview', {
      params: { horizon, region, trend: trendFilter },
    })
      .then((res) => {
        if (!active) return;
        const payload = res.data?.data;
        setOverview(payload);
        if (payload?.skills?.length > 0) {
          setSelectedSkill((prev) => {
            const exists = prev && payload.skills.find((s) => s.skill_normalized === prev);
            return exists ? prev : payload.skills[0].skill_normalized;
          });
        } else {
          setSelectedSkill(null);
        }
      })
      .catch((err) => {
        if (active) toast.error(err.response?.data?.detail || 'Failed to load skill trends');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [horizon, region, trendFilter]);

  const handleSyncLiveFeeds = async () => {
    setSyncingPulse(true);
    const tid = toast.loading('Fetching live trends (HN Jobs, GitHub, arXiv, Stack Overflow, PyPI/npm)...');
    try {
      const res = await api.post('/source/forecast/market-pulse/sync', { recompute_tenant: true });
      const d = res.data?.data;
      if (d?.sources_succeeded?.length > 0) {
        toast.success(
          `Synced ${d.sources_succeeded.join(', ')} · ${d.skills_updated || 0} skills updated, ${d.new_emerging_discovered || 0} newly discovered`,
          { id: tid },
        );
      } else {
        toast.error('Live feeds unreachable right now — using ML baseline models.', { id: tid });
      }
      await fetchOverview();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Sync failed', { id: tid });
    } finally {
      setSyncingPulse(false);
    }
  };

  const fetchRadar = useCallback(async () => {
    setLoadingRadar(true);
    try {
      const res = await api.get('/source/forecast/emerging-radar');
      setRadarData(res.data?.data || null);
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to load live emerging radar');
    } finally {
      setLoadingRadar(false);
    }
  }, []);

  const handlePredictLiveSkill = async (explicitSkill) => {
    const query = (explicitSkill ?? searchQuery).trim();
    if (!query) return;
    setPredictingLive(true);
    const tid = toast.loading(`Querying Stack Overflow, GitHub, HN, arXiv & Workspace JDs for "${query}"...`);
    try {
      const res = await api.get('/source/forecast/predict', {
        params: { skill: query, horizon_months: horizon, region },
      });
      const predicted = res.data?.data?.skill;
      if (predicted) {
        setCustomPredictedSkills((prev) => [
          predicted,
          ...prev.filter((s) => s.skill_normalized !== predicted.skill_normalized),
        ]);
        setSelectedSkill(predicted.skill_normalized);
        setActiveTab('trends');
        toast.success(`Real-time ML forecast ready for ${predicted.skill_display}`, { id: tid });
      }
    } catch (err) {
      toast.error(err.response?.data?.detail || `Failed to predict "${query}"`, { id: tid });
    } finally {
      setPredictingLive(false);
    }
  };

  const handleRetrainML = async () => {
    setRecomputing(true);
    const tid = toast.loading('Retraining ML ensemble (GBR + Holt + Ridge + SciPy S-Curve)...');
    try {
      const res = await api.post('/source/forecast/recompute');
      const d = res.data?.data;
      toast.success(`ML Ensemble retrained on ${d?.skills_evaluated || 0} skills`, { id: tid });
      await fetchOverview();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Retrain failed', { id: tid });
    } finally {
      setRecomputing(false);
    }
  };

  const combinedSkills = useMemo(() => {
    const base = overview?.skills || [];
    if (!customPredictedSkills.length) return base;
    const customNorms = new Set(customPredictedSkills.map((s) => s.skill_normalized));
    const customDisplays = new Set(customPredictedSkills.map((s) => (s.skill_display || '').trim().toLowerCase()));
    return [
      ...customPredictedSkills,
      ...base.filter(
        (s) =>
          !customNorms.has(s.skill_normalized) &&
          !customDisplays.has((s.skill_display || '').trim().toLowerCase()),
      ),
    ];
  }, [overview, customPredictedSkills]);

  const filteredSkills = useMemo(() => {
    if (!searchQuery.trim()) return combinedSkills;
    const q = searchQuery.toLowerCase();
    return combinedSkills.filter(
      (s) =>
        s.skill_display.toLowerCase().includes(q) ||
        s.domain.toLowerCase().includes(q) ||
        s.category.toLowerCase().includes(q),
    );
  }, [combinedSkills, searchQuery]);

  // Select up to 6 representative skills for the normal 2D comparison chart
  const plotSkills = useMemo(() => {
    if (!filteredSkills.length) return [];
    const maxSkills = 6;
    let subset = [];
    if (trendFilter !== "all" || searchQuery.trim()) {
      subset = filteredSkills.slice(0, maxSkills);
    } else {
      const emerging = filteredSkills.filter((s) => s.trend_status === "emerging").slice(0, 2);
      const rising = filteredSkills.filter((s) => s.trend_status === "rising").slice(0, 2);
      const declining = filteredSkills.filter((s) => s.trend_status === "declining").slice(0, 2);
      const seen = new Set();
      [...emerging, ...rising, ...declining, ...filteredSkills].forEach((s) => {
        if (!seen.has(s.skill_normalized) && subset.length < maxSkills) {
          seen.add(s.skill_normalized);
          subset.push(s);
        }
      });
    }
    return subset;
  }, [filteredSkills, trendFilter, searchQuery]);

  // Build unified Recharts 2D comparison dataset across plotSkills
  const comparisonChart = useMemo(() => {
    if (!plotSkills.length) return { data: [], nowLabel: "" };
    const monthOrder = [];
    const byMonth = {};
    let nowLabel = "";

    plotSkills.forEach((skill) => {
      (skill.forecast_series || []).forEach((pt) => {
        const m = pt.month;
        if (!byMonth[m]) {
          byMonth[m] = { month: m, _meta: {}, _isForecast: pt.type === "forecast" };
          monthOrder.push(m);
        }
        const val = pt.actual != null ? pt.actual : pt.p50;
        byMonth[m][skill.skill_normalized] = val;
        byMonth[m]._meta[skill.skill_normalized] = {
          delta: pt.delta ?? null,
          driver: pt.driver || "",
          reason: pt.reason || "",
        };
        if (pt.actual != null) {
          nowLabel = m;
        }
      });
    });

    return {
      data: monthOrder.map((m) => byMonth[m]),
      nowLabel,
    };
  }, [plotSkills]);

  const marketPulse = overview?.market_pulse || {};
  const latestRun = marketPulse?.latest_run;
  const sourceDetails = latestRun?.source_details || {};
  const liveSucceeded = latestRun?.sources_succeeded?.length > 0;
  const mlModels = overview?.ml_models_active || [];
  const activeSkill = useMemo(
    () => filteredSkills.find((s) => s.skill_normalized === selectedSkill) || filteredSkills[0] || null,
    [filteredSkills, selectedSkill],
  );

  const detailChartData = useMemo(() => {
    if (!activeSkill?.forecast_series) return [];
    return activeSkill.forecast_series.map((pt) => ({
      month: pt.month,
      actual: pt.actual ?? null,
      p50: pt.p50 ?? null,
      p10: pt.p10 ?? null,
      p90: pt.p90 ?? null,
      delta: pt.delta ?? null,
      driver: pt.driver || '',
      reason: pt.reason || '',
      type: pt.type || (pt.actual != null ? 'historical' : 'forecast'),
    }));
  }, [activeSkill]);

  if (loading && !overview) {
    return (
      <div className="bg-white rounded-2xl border border-gray-200 p-16 flex flex-col items-center justify-center gap-3">
        <Loader2 className="animate-spin text-purple-600" size={30} />
        <p className="text-sm font-semibold text-gray-600">Training ML skill ensemble &amp; building trend forecast...</p>
      </div>
    );
  }

  return (
    <div className="space-y-4 pb-8">
      {/* ── Live Internet & ML Status Bar ── */}
      <div className={`rounded-2xl border px-4 py-3 flex flex-wrap items-center justify-between gap-3 ${
        !latestRun
          ? 'bg-amber-50/70 border-amber-200'
          : liveSucceeded
          ? 'bg-emerald-50/60 border-emerald-200'
          : 'bg-rose-50/70 border-rose-200'
      }`}>
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2 text-xs font-bold">
            {!latestRun ? (
              <>
                <Clock size={14} className="text-amber-600" />
                <span className="text-amber-900">ML Baseline Active · Click &ldquo;Sync Live Feeds&rdquo; to pull real-time global trends</span>
              </>
            ) : liveSucceeded ? (
              <>
                <CheckCircle2 size={14} className="text-emerald-600" />
                <span className="text-emerald-900">
                  Live Feeds Connected ({new Date(latestRun.started_at).toLocaleString()}) · {filteredSkills.length} Skills Tracked
                </span>
              </>
            ) : (
              <>
                <XCircle size={14} className="text-rose-600" />
                <span className="text-rose-900">Live Feeds Unreachable — Running ML Baseline</span>
              </>
            )}
            {mlModels.length > 0 && (
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-purple-100 text-purple-800 text-[10px] font-bold">
                <Cpu size={11} /> ML: {mlModels.join(' + ')}
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
            {(marketPulse.connectors || []).map((c) => {
              const det = sourceDetails[c.id];
              const isOk = det ? det.status === 'ok' : false;
              const isSkip = det ? det.status === 'skipped' : !c.enabled;
              return (
                <span
                  key={c.id}
                  title={det?.message || c.mode}
                  className={`px-2 py-0.5 rounded border font-semibold ${
                    isOk
                      ? 'bg-white text-emerald-700 border-emerald-200'
                      : isSkip
                      ? 'bg-white/60 text-gray-400 border-gray-200'
                      : det
                      ? 'bg-white text-rose-600 border-rose-200'
                      : 'bg-white/70 text-gray-600 border-gray-200'
                  }`}
                >
                  {c.name}: {det ? (isOk ? `✓ ${det.signals} live` : isSkip ? 'No Key' : 'Offline') : 'Ready'}
                </span>
              );
            })}
          </div>
        </div>

        {canManage && (
          <div className="flex items-center gap-2">
            <button
              onClick={handleSyncLiveFeeds}
              disabled={syncingPulse}
              className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-white border border-gray-300 hover:border-purple-400 text-gray-800 text-xs font-bold shadow-xs disabled:opacity-60"
            >
              <Globe size={14} className={syncingPulse ? 'animate-spin text-purple-600' : 'text-purple-600'} />
              <span>{syncingPulse ? 'Syncing...' : 'Sync Live Feeds'}</span>
            </button>
            <button
              onClick={handleRetrainML}
              disabled={recomputing}
              className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-purple-600 hover:bg-purple-700 text-white text-xs font-bold disabled:opacity-60"
            >
              <RefreshCw size={14} className={recomputing ? 'animate-spin' : ''} />
              <span>Retrain ML</span>
            </button>
          </div>
        )}
      </div>

      {/* ── Top Mode Tabs: 2D Trends & Live Search vs. Real-Time Emerging Radar ── */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex items-center bg-gray-100 rounded-xl p-1 border border-gray-200">
          <button
            onClick={() => setActiveTab('trends')}
            className={`flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-bold transition-all ${
              activeTab === 'trends' ? 'bg-white text-purple-700 shadow-xs' : 'text-gray-600 hover:text-gray-900'
            }`}
          >
            <TrendingUp size={14} />
            <span>Skill Trends &amp; Live Search</span>
          </button>
          <button
            onClick={() => {
              setActiveTab('radar');
              if (!radarData && !loadingRadar) fetchRadar();
            }}
            className={`flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-bold transition-all ${
              activeTab === 'radar' ? 'bg-white text-purple-700 shadow-xs' : 'text-gray-600 hover:text-gray-900'
            }`}
          >
            <Radar size={14} />
            <span>Live Emerging Radar (JDs &amp; Feeds)</span>
          </button>
        </div>
      </div>

      {/* ── Minimal Controls Bar (Region · Horizon · Trend · Real-Time Skill Search) ── */}
      <div className="bg-white rounded-2xl border border-gray-200 p-3.5 shadow-xs flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center bg-gray-100 rounded-xl p-1">
            {REGION_OPTIONS.map((r) => (
              <button
                key={r.id}
                onClick={() => setRegion(r.id)}
                title={r.std}
                className={`px-2.5 py-1.5 rounded-lg text-xs font-bold transition-all ${
                  region === r.id ? 'bg-white text-purple-700 shadow-xs' : 'text-gray-600 hover:text-gray-900'
                }`}
              >
                {r.label}
              </button>
            ))}
          </div>

          <div className="flex items-center bg-gray-100 rounded-xl p-1">
            {HORIZON_OPTIONS.map((h) => (
              <button
                key={h.months}
                onClick={() => setHorizon(h.months)}
                className={`px-2.5 py-1.5 rounded-lg text-xs font-bold transition-all ${
                  horizon === h.months ? 'bg-white text-purple-700 shadow-xs' : 'text-gray-600 hover:text-gray-900'
                }`}
              >
                {h.label}
              </button>
            ))}
          </div>

          {activeTab === 'trends' && (
            <div className="flex items-center gap-1">
              {[
                { id: 'all', label: 'All Trends' },
                { id: 'emerging', label: 'Emerging' },
                { id: 'rising', label: 'Rising' },
                { id: 'declining', label: 'Declining' },
              ].map((t) => (
                <button
                  key={t.id}
                  onClick={() => setTrendFilter(t.id)}
                  className={`px-2.5 py-1.5 rounded-lg text-xs font-semibold border transition-colors ${
                    trendFilter === t.id
                      ? 'bg-purple-600 text-white border-purple-600'
                      : 'bg-white text-gray-600 border-gray-200 hover:bg-gray-50'
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>
          )}
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            handlePredictLiveSkill();
          }}
          className="flex items-center gap-1.5"
        >
          <div className="relative w-60">
            <Search size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search ANY skill (e.g. Zig, Mojo, Java)..."
              className="w-full pl-8 pr-3 py-1.5 text-xs border border-gray-200 rounded-xl outline-none focus:border-purple-400"
            />
          </div>
          <button
            type="submit"
            disabled={predictingLive || !searchQuery.trim()}
            className="flex items-center gap-1 px-3 py-1.5 rounded-xl bg-purple-600 hover:bg-purple-700 text-white text-xs font-bold disabled:opacity-50"
            title="Query live Stack Overflow, GitHub, HN, arXiv & Workspace JDs in real time"
          >
            {predictingLive ? <Loader2 size={12} className="animate-spin" /> : <Database size={12} />}
            <span>{predictingLive ? 'Predicting...' : 'Predict Live'}</span>
          </button>
        </form>
      </div>

      {activeTab === 'radar' ? (
        /* ── REAL-TIME EMERGING RADAR (Active Workspace JDs + Live Internet Feeds) ── */
        <div className="bg-white rounded-2xl border border-gray-200 shadow-xs overflow-hidden">
          <div className="px-5 py-4 border-b border-gray-100 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-black text-gray-900 flex items-center gap-2">
                <Radar size={16} className="text-purple-600" />
                Live Emerging Skills Radar (Real-Time Workspace JDs &amp; External Feeds)
              </h2>
              <p className="text-xs text-gray-500 mt-0.5">
                {radarData
                  ? `Scanned ${radarData.workspace_jds_scanned} active JDs + live Hacker News, GitHub, arXiv & PyPI/npm · ${radarData.total_emerging} genuinely emerging skills (excludes mature legacy stacks like Java/SQL)`
                  : 'Scanning active Job Descriptions and live internet developer feeds...'}
              </p>
            </div>
            <button
              onClick={fetchRadar}
              disabled={loadingRadar}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-purple-50 hover:bg-purple-100 text-purple-700 text-xs font-bold border border-purple-200 disabled:opacity-50"
            >
              <RefreshCw size={13} className={loadingRadar ? 'animate-spin' : ''} />
              <span>Rescan Live JDs &amp; Feeds</span>
            </button>
          </div>

          {loadingRadar && !radarData ? (
            <div className="p-12 flex items-center justify-center gap-2 text-xs text-gray-500">
              <Loader2 size={16} className="animate-spin text-purple-600" />
              <span>Scanning live JDs and external feeds...</span>
            </div>
          ) : (
            <div className="divide-y divide-gray-100">
              {(radarData?.items || []).map((item) => (
                <div key={item.skill_normalized} className="px-5 py-3.5 flex flex-wrap items-center justify-between gap-4 hover:bg-gray-50/70">
                  <div className="space-y-1 max-w-2xl">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-extrabold text-gray-900">{item.skill_display}</span>
                      <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-purple-50 text-purple-700 border border-purple-200">
                        {item.domain}
                      </span>
                      <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 border border-emerald-200">
                        {item.source_type}
                      </span>
                      {item.jd_mentions > 0 && (
                        <span className="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded bg-indigo-50 text-indigo-700 border border-indigo-200">
                          <Briefcase size={10} /> {item.jd_mentions} Active JD{item.jd_mentions > 1 ? 's' : ''}
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-gray-600">{item.rationale}</p>
                    {item.role_titles?.length > 0 && (
                      <p className="text-[11px] text-gray-400">
                        Open JDs: {item.role_titles.join(' · ')} · Matching Candidates: {item.candidate_supply}
                      </p>
                    )}
                  </div>

                  <div className="flex items-center gap-3 shrink-0">
                    <div className="text-right">
                      <p className="text-[10px] text-gray-400">Signal Score</p>
                      <p className="text-sm font-black text-purple-700">{item.signal_score}/100</p>
                    </div>
                    <button
                      onClick={() => handlePredictLiveSkill(item.skill_display)}
                      disabled={predictingLive}
                      className="flex items-center gap-1 px-3 py-1.5 rounded-xl bg-purple-600 hover:bg-purple-700 text-white text-xs font-bold disabled:opacity-50"
                    >
                      <span>Forecast 10Y</span>
                      <ArrowRight size={12} />
                    </button>
                  </div>
                </div>
              ))}
              {(!radarData?.items || radarData.items.length === 0) && (
                <p className="p-8 text-center text-xs text-gray-400">
                  No new emerging skills detected yet. Click &ldquo;Sync Live Feeds&rdquo; or add Job Descriptions to scan.
                </p>
              )}
            </div>
          )}
        </div>
      ) : (
        <>
      {/* ── HERO: Clean 2D Multi-Skill Trend & ML Forecast Chart ── */}
      <div className="bg-white rounded-2xl border border-gray-200 shadow-xs overflow-hidden">
        <div className="px-5 py-3.5 border-b border-gray-100 flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <Sparkles size={15} className="text-purple-600" />
              <h2 className="text-sm font-black text-gray-900">
                Skill Trends &amp; Future Path ({overview?.region_profile?.label || 'Global'} · {overview?.region_profile?.standards || 'O*NET + ESCO + NCO'})
              </h2>
            </div>
            <p className="text-[11px] text-gray-500 mt-0.5">
              Normal 2D Demand Index (0–100) · Click any skill pill below or in the list to inspect its 80% confidence range &amp; year-by-year reasons
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            {plotSkills.map((s, idx) => {
              const col = LINE_PALETTE[idx % LINE_PALETTE.length];
              const isSel = activeSkill?.skill_normalized === s.skill_normalized;
              return (
                <button
                  key={s.skill_normalized}
                  onClick={() => setSelectedSkill(s.skill_normalized)}
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] font-bold border transition-all ${
                    isSel ? 'bg-purple-50 border-purple-300 text-purple-900 shadow-xs' : 'bg-white border-gray-200 text-gray-700 hover:bg-gray-50'
                  }`}
                >
                  <span className="w-2 h-2 rounded-full" style={{ backgroundColor: col }} />
                  <span>{s.skill_display}</span>
                </button>
              );
            })}
          </div>
        </div>

        <div className="w-full h-[340px] p-4">
          {comparisonChart.data.length > 0 ? (
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={comparisonChart.data} margin={{ top: 12, right: 20, bottom: 5, left: -12 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="month" type="category" tick={{ fontSize: 11, fill: '#475569' }} />
                <YAxis domain={[0, 100]} tick={{ fontSize: 11, fill: '#475569' }} />
                <RechartsTooltip content={<ComparisonTooltip />} />
                {comparisonChart.nowLabel && (
                  <ReferenceLine
                    x={comparisonChart.nowLabel}
                    stroke="#64748b"
                    strokeDasharray="4 4"
                    label={{ value: 'TODAY → ML Future', position: 'insideTopRight', fill: '#475569', fontSize: 10 }}
                  />
                )}
                {plotSkills.map((s, idx) => (
                  <Line
                    key={s.skill_normalized}
                    type="monotone"
                    dataKey={s.skill_normalized}
                    name={s.skill_display}
                    stroke={LINE_PALETTE[idx % LINE_PALETTE.length]}
                    strokeWidth={activeSkill?.skill_normalized === s.skill_normalized ? 3.5 : 2}
                    dot={{ r: 3 }}
                    activeDot={{ r: 5 }}
                    connectNulls
                  />
                ))}
              </LineChart>
            </ResponsiveContainer>
          ) : (
            <div className="h-full flex items-center justify-center text-xs text-gray-400">
              No skills match this filter. Click &ldquo;Predict Live&rdquo; to query external databases for any skill.
            </div>
          )}
        </div>
      </div>

      {/* ── Focused 2D Drill-Down + Clickable Skill List ── */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-7 bg-white rounded-2xl border border-gray-200 p-5 shadow-xs space-y-3">
          {activeSkill ? (
            <>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2">
                    <span className={`text-[10px] font-bold uppercase px-2 py-0.5 rounded-md border ${(TREND_STYLE[activeSkill.trend_status] || TREND_STYLE.stable).badge}`}>
                      {(TREND_STYLE[activeSkill.trend_status] || TREND_STYLE.stable).label}
                    </span>
                    <span className="text-[11px] text-gray-500">{activeSkill.domain}</span>
                  </div>
                  <h3 className="text-lg font-black text-gray-900 mt-1">{activeSkill.skill_display}</h3>
                </div>
                <div className="flex items-center gap-3 text-right">
                  <div>
                    <p className="text-[10px] text-gray-500">Projected Path</p>
                    <p className="text-sm font-black text-purple-700">
                      {activeSkill.current_demand_index} ➔ {activeSkill.projected_demand_index}/100
                      <span className={`ml-1.5 text-xs ${activeSkill.demand_delta_pct >= 0 ? 'text-emerald-600' : 'text-rose-600'}`}>
                        ({activeSkill.demand_delta_pct >= 0 ? '+' : ''}{activeSkill.demand_delta_pct}%)
                      </span>
                    </p>
                  </div>
                  <div className="border-l border-gray-200 pl-3">
                    <p className="text-[10px] text-gray-500">ML Accuracy</p>
                    <p className="text-sm font-black text-gray-900">{activeSkill.confidence_score}%</p>
                  </div>
                </div>
              </div>

              <div className="h-[220px] w-full bg-gray-50/70 rounded-xl p-2 border border-gray-100">
                <ResponsiveContainer width="100%" height="100%">
                  <ComposedChart data={detailChartData} margin={{ top: 10, right: 12, bottom: 0, left: -16 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="month" type="category" tick={{ fontSize: 10, fill: '#64748b' }} interval="preserveStartEnd" />
                    <YAxis domain={[0, 100]} tick={{ fontSize: 10, fill: '#64748b' }} />
                    <RechartsTooltip content={<DetailTooltip />} />
                    <Area type="monotone" dataKey="p90" stroke="none" fill="#ddd6fe" fillOpacity={0.65} />
                    <Area type="monotone" dataKey="p10" stroke="none" fill="#ffffff" fillOpacity={1} />
                    <Line type="monotone" dataKey="actual" stroke="#0f172a" strokeWidth={2.5} dot={{ r: 2.5 }} />
                    <Line type="monotone" dataKey="p50" stroke="#7c3aed" strokeWidth={2.5} strokeDasharray="5 3" dot={{ r: 3 }} />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
              <p className="text-xs text-gray-600 leading-relaxed">{activeSkill.explanation}</p>

              {activeSkill.live_databases && (
                <div className="flex flex-wrap gap-1.5 text-[10px]">
                  <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-bold border border-slate-200">
                    GitHub: {(activeSkill.live_databases.github?.total_repos || 0).toLocaleString()} repos
                  </span>
                  <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-bold border border-slate-200">
                    Stack Overflow: {(activeSkill.live_databases.stackoverflow?.count || 0).toLocaleString()} Qs
                  </span>
                  <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-bold border border-slate-200">
                    HN (6M): {(activeSkill.live_databases.hacker_news?.recent_6m_mentions || 0).toLocaleString()} mentions
                  </span>
                  <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-bold border border-slate-200">
                    arXiv: {(activeSkill.live_databases.arxiv?.total_papers || 0).toLocaleString()} papers
                  </span>
                </div>
              )}

              {(activeSkill.evolving_to?.length > 0 || activeSkill.evolving_from?.length > 0) && (
                <div className="flex flex-wrap gap-2 text-[11px]">
                  {activeSkill.evolving_to?.length > 0 && (
                    <span className="px-2.5 py-1 rounded-lg bg-rose-50 text-rose-700 border border-rose-200 font-semibold">
                      Superseded by: {activeSkill.evolving_to.join(', ')}
                    </span>
                  )}
                  {activeSkill.evolving_from?.length > 0 && (
                    <span className="px-2.5 py-1 rounded-lg bg-emerald-50 text-emerald-700 border border-emerald-200 font-semibold">
                      Replacing: {activeSkill.evolving_from.join(', ')}
                    </span>
                  )}
                </div>
              )}

              {/* Year-by-Year Causal Reasons */}
              {detailChartData.some((pt) => pt.reason) && (
                <div className="border-t border-gray-100 pt-3 space-y-2">
                  <div className="flex items-center justify-between">
                    <h4 className="text-xs font-extrabold text-gray-900 uppercase tracking-wider">
                      Year-by-Year Reasons (Upward Trend vs. Decline)
                    </h4>
                    <span className="text-[10px] text-gray-400">ML Driver &amp; Rationale per Period</span>
                  </div>
                  <div className="max-h-[230px] overflow-y-auto space-y-2 pr-1">
                    {detailChartData
                      .filter((pt) => pt.reason)
                      .map((pt) => {
                        const val = pt.actual != null ? pt.actual : pt.p50;
                        const delta = pt.delta;
                        const isUp = delta != null && delta > 0.2;
                        const isDown = delta != null && delta < -0.2;
                        return (
                          <div
                            key={`${pt.month}-${pt.type}`}
                            className={`rounded-xl border px-3 py-2 text-xs space-y-1 ${
                              pt.type === 'historical'
                                ? 'bg-slate-50/70 border-slate-200'
                                : isDown
                                ? 'bg-rose-50/40 border-rose-200/80'
                                : isUp
                                ? 'bg-emerald-50/40 border-emerald-200/80'
                                : 'bg-purple-50/30 border-purple-200/70'
                            }`}
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div className="flex items-center gap-2">
                                <span className="font-extrabold text-gray-900">{pt.month}</span>
                                <span className="text-[11px] font-bold text-gray-700">{val}/100</span>
                                {pt.driver && (
                                  <span className="text-[10px] font-bold px-2 py-0.5 rounded-md bg-white border border-gray-200 text-indigo-700">
                                    {pt.driver}
                                  </span>
                                )}
                              </div>
                              {delta != null && (
                                <span
                                  className={`text-[10px] font-extrabold px-2 py-0.5 rounded-md border ${
                                    isUp
                                      ? 'bg-emerald-100/80 text-emerald-800 border-emerald-200'
                                      : isDown
                                      ? 'bg-rose-100/80 text-rose-800 border-rose-200'
                                      : 'bg-gray-100 text-gray-700 border-gray-200'
                                  }`}
                                >
                                  {delta > 0 ? `↑ +${delta} pts` : delta < 0 ? `↓ ${delta} pts` : 'Plateau (0 pts)'}
                                </span>
                              )}
                            </div>
                            <p className="text-[11px] text-gray-700 leading-snug">{pt.reason}</p>
                          </div>
                        );
                      })}
                  </div>
                </div>
              )}
            </>
          ) : (
            <p className="text-xs text-gray-400 text-center py-12">Select a skill to inspect its ML trajectory.</p>
          )}
        </div>

        <div className="lg:col-span-5 bg-white rounded-2xl border border-gray-200 shadow-xs overflow-hidden flex flex-col max-h-[590px]">
          <div className="px-4 py-3 border-b border-gray-100 flex items-center justify-between">
            <span className="text-xs font-bold text-gray-900 flex items-center gap-1.5">
              <TrendingUp size={14} className="text-purple-600" />
              All Tracked Skills ({filteredSkills.length})
            </span>
            <span className="text-[10px] text-gray-400">Click to inspect</span>
          </div>
          <div className="overflow-y-auto divide-y divide-gray-100">
            {filteredSkills.map((s) => {
              const st = TREND_STYLE[s.trend_status] || TREND_STYLE.stable;
              const isSel = activeSkill?.skill_normalized === s.skill_normalized;
              return (
                <button
                  key={s.skill_normalized}
                  onClick={() => setSelectedSkill(s.skill_normalized)}
                  className={`w-full text-left px-4 py-2.5 flex items-center justify-between gap-3 transition-colors ${
                    isSel ? 'bg-purple-50/70' : 'hover:bg-gray-50'
                  }`}
                >
                  <div className="min-w-0">
                    <p className="text-xs font-bold text-gray-900 truncate">{s.skill_display}</p>
                    <p className="text-[10px] text-gray-400 truncate">{s.domain} · {s.confidence_score}% ML acc.</p>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <span className="text-xs font-bold text-gray-800">
                      {s.current_demand_index}➔{s.projected_demand_index}
                    </span>
                    <span className={`text-[10px] font-bold px-2 py-0.5 rounded border ${st.badge}`}>
                      {s.demand_delta_pct >= 0 ? '+' : ''}{s.demand_delta_pct}%
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      </div>
        </>
      )}
    </div>
  );
}
