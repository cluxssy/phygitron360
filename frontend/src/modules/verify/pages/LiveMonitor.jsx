import React, { useState, useEffect, useMemo, useRef, useCallback } from 'react';
import { createPortal } from 'react-dom';
import {
  Activity, AlertTriangle, Users, Loader2, Play, Camera, Mic, MicOff, VideoOff,
  LayoutGrid, List, Search, Volume2, VolumeX, Clock, ShieldAlert, Send, X,
  RefreshCw, ChevronLeft, ChevronRight, StopCircle, PlusCircle, CheckCircle, Eye
} from 'lucide-react';
import { toast } from 'react-hot-toast';
import { useLocation } from 'react-router-dom';
import useEscapeClose from '../../../core/hooks/useEscapeClose';

const ONLINE_THRESHOLD_MS = 45_000;
const GRID_PAGE_SIZE = 16;
const TABLE_PAGE_SIZE = 25;

function playStrikeChime() {
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return;
    const ctx = new Ctx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(880, ctx.currentTime);
    gain.gain.setValueAtTime(0.08, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.22);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.24);
    osc.onended = () => ctx.close().catch(() => {});
  } catch (_) {}
}

function formatDuration(secs) {
  if (secs == null || !Number.isFinite(secs)) return '—';
  const clamped = Math.max(0, Math.floor(secs));
  const m = Math.floor(clamped / 60);
  const s = clamped % 60;
  return `${m}:${String(s).padStart(2, '0')}`;
}

export default function LiveMonitor() {
  const location = useLocation();
  const params = new URLSearchParams(location.search);
  const initialAsmId = params.get('asm_id');

  const [assessmentsList, setAssessmentsList] = useState([]);
  const [selectedId, setSelectedId] = useState(initialAsmId || '');

  const [candidates, setCandidates] = useState([]);
  const [events, setEvents] = useState([]);
  const [telemetryMap, setTelemetryMap] = useState({});
  const [thumbnailMap, setThumbnailMap] = useState({});
  const [loading, setLoading] = useState(false);
  const [wsConnected, setWsConnected] = useState(false);
  const [error, setError] = useState('');

  // UI controls
  const [viewMode, setViewMode] = useState('grid'); // 'grid' | 'table'
  const [searchTerm, setSearchTerm] = useState('');
  const [statusFilter, setStatusFilter] = useState('all'); // 'all' | 'in_progress' | 'online' | 'flagged' | 'terminated' | 'submitted'
  const [sortBy, setSortBy] = useState('risk'); // 'risk' | 'online' | 'time_left' | 'name'
  const [page, setPage] = useState(1);
  const [soundEnabled, setSoundEnabled] = useState(true);
  const [nowTs, setNowTs] = useState(() => Date.now());

  // Inspect Drawer + Proctor Controls
  const [inspectedUserId, setInspectedUserId] = useState(null);
  const [warningMsg, setWarningMsg] = useState('');
  const [actionBusy, setActionBusy] = useState(false);

  const wsRef = useRef(null);
  const soundEnabledRef = useRef(soundEnabled);
  soundEnabledRef.current = soundEnabled;

  // Buffers for 100-student batched updates (~800ms flush)
  const pendingTelemetryRef = useRef({});
  const pendingThumbsRef = useRef({});

  useEscapeClose(() => setInspectedUserId(null), inspectedUserId !== null);

  // Live 1s clock tick for candidate countdowns & online status
  useEffect(() => {
    const id = setInterval(() => setNowTs(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  // Load assessment list (active first)
  useEffect(() => {
    fetch('/api/verify/builder/assessments', { credentials: 'include' })
      .then(r => r.json())
      .then(d => {
        if (d.success && Array.isArray(d.data)) {
          const sorted = [...d.data].sort((a, b) => {
            const aActive = String(a.status || '').toLowerCase() === 'active' ? 0 : 1;
            const bActive = String(b.status || '').toLowerCase() === 'active' ? 0 : 1;
            return aActive - bActive;
          });
          setAssessmentsList(sorted);
        }
      })
      .catch(() => {});
  }, []);

  const loadSnapshot = useCallback(async (asmId) => {
    if (!asmId) return;
    setLoading(true);
    setError('');
    try {
      const r = await fetch(`/api/verify/live-monitor/${asmId}/snapshot`, { credentials: 'include' });
      const d = await r.json().catch(() => ({}));
      if (r.ok && d.success && d.data) {
        const snap = d.data;
        setCandidates(snap.candidates || []);
        setTelemetryMap(snap.telemetry || {});
        setThumbnailMap(snap.thumbnails || {});

        // Seed initial Live Activity Feed from historical proctoring_strikes
        const histEvents = (snap.strike_history || []).map(s => ({
          event_type: s.flag_type === 'proctor_terminated' ? 'proctor_terminated' : 'strike_recorded',
          user_id: s.user_id,
          timestamp: s.created_at,
          details: {
            strike_count: s.strike_index,
            violation_name: s.violation_name,
            flag_type: s.flag_type,
          },
        }));
        setEvents(histEvents.slice(0, 100));
      } else {
        setError(d.detail || 'Failed to load live monitor data');
      }
    } catch (_) {
      setError('Failed to connect to live monitor snapshot endpoint');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setPage(1);
    setInspectedUserId(null);
    setCandidates([]);
    setEvents([]);
    setTelemetryMap({});
    setThumbnailMap({});
    if (selectedId) {
      loadSnapshot(selectedId);
    }
  }, [selectedId, loadSnapshot]);

  // Batch high-frequency heartbeats & thumbnails every 800ms so 100 concurrent updates stay smooth
  useEffect(() => {
    const timer = setInterval(() => {
      if (Object.keys(pendingTelemetryRef.current).length > 0) {
        const batch = pendingTelemetryRef.current;
        pendingTelemetryRef.current = {};
        setTelemetryMap(prev => ({ ...prev, ...batch }));
      }
      if (Object.keys(pendingThumbsRef.current).length > 0) {
        const batch = pendingThumbsRef.current;
        pendingThumbsRef.current = {};
        setThumbnailMap(prev => ({ ...prev, ...batch }));
      }
    }, 800);
    return () => clearInterval(timer);
  }, []);

  // Resilient auto-reconnecting Monitor WebSocket
  useEffect(() => {
    if (!selectedId) return;
    let active = true;
    let reconnectTimer = null;

    const connect = () => {
      if (!active) return;
      const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const ws = new WebSocket(`${protocol}//${window.location.host}/api/verify/live-monitor/${selectedId}`);
      wsRef.current = ws;

      ws.onopen = () => {
        if (!active) return;
        setWsConnected(true);
        setError('');
      };

      ws.onmessage = (msg) => {
        try {
          const event = JSON.parse(msg.data);
          const et = event.event_type;
          const uid = event.user_id;

          if (et === 'candidate_heartbeat') {
            pendingTelemetryRef.current[uid] = event.details;
            return;
          }
          if (et === 'snapshot_updated') {
            pendingThumbsRef.current[uid] = event.details;
            return;
          }
          if (et === 'candidate_online' || et === 'candidate_offline') {
            pendingTelemetryRef.current[uid] = {
              ...(pendingTelemetryRef.current[uid] || telemetryMap[uid] || {}),
              user_id: uid,
              last_seen: et === 'candidate_online' ? (event.timestamp || new Date().toISOString()) : null,
            };
            return;
          }

          setEvents(prev => [event, ...prev].slice(0, 100));

          if (et === 'session_started') {
            setCandidates(prev => prev.map(c =>
              c.user_id === uid ? { ...c, status: 'in_progress', started_at: c.started_at || event.timestamp || new Date().toISOString() } : c
            ));
          } else if (et === 'strike_recorded') {
            if (soundEnabledRef.current) playStrikeChime();
            setCandidates(prev => prev.map(c =>
              c.user_id === uid ? {
                ...c,
                strike_count: event.details?.strike_count ?? ((c.strike_count || 0) + 1),
                status: event.details?.terminated_by_proctor ? 'terminated' : c.status,
                terminated_by_proctor: Boolean(event.details?.terminated_by_proctor || c.terminated_by_proctor),
              } : c
            ));
          } else if (et === 'submission_completed') {
            setCandidates(prev => prev.map(c =>
              c.user_id === uid ? {
                ...c,
                status: event.details?.is_malpractice ? 'terminated' : 'submitted',
              } : c
            ));
          } else if (et === 'time_extended') {
            setCandidates(prev => prev.map(c =>
              c.user_id === uid ? {
                ...c,
                extra_time_seconds: event.details?.extra_time_seconds ?? ((c.extra_time_seconds || 0) + (event.details?.added_seconds || 0)),
              } : c
            ));
          } else if (et === 'proctor_terminated') {
            if (soundEnabledRef.current) playStrikeChime();
            setCandidates(prev => prev.map(c =>
              c.user_id === uid ? { ...c, status: 'terminated', terminated_by_proctor: true } : c
            ));
          }
        } catch (_) {}
      };

      ws.onerror = () => {
        if (active) setWsConnected(false);
      };

      ws.onclose = () => {
        if (!active) return;
        setWsConnected(false);
        reconnectTimer = setTimeout(connect, 3500);
      };
    };

    connect();

    return () => {
      active = false;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      setWsConnected(false);
      if (wsRef.current) {
        try { wsRef.current.close(); } catch (_) {}
        wsRef.current = null;
      }
    };
  }, [selectedId]);

  // Option A on-demand focus signal: ask inspected candidate's WS to stream at 1.5s while drawer is open
  useEffect(() => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN || !inspectedUserId) return;
    try {
      ws.send(JSON.stringify({ action: 'focus_candidate', user_id: inspectedUserId, focused: true }));
    } catch (_) {}
    return () => {
      if (ws.readyState === WebSocket.OPEN) {
        try {
          ws.send(JSON.stringify({ action: 'focus_candidate', user_id: inspectedUserId, focused: false }));
        } catch (_) {}
      }
    };
  }, [inspectedUserId, wsConnected]);

  const sendProctorAction = async (userId, action, payload = {}) => {
    if (!selectedId || !userId) return;
    if (action === 'terminate' && !window.confirm('Force-terminate this candidate session and submit immediately?')) {
      return;
    }
    setActionBusy(true);
    try {
      const r = await fetch(`/api/verify/assignments/${selectedId}/proctor-action`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ user_id: userId, action, ...payload }),
      });
      const d = await r.json().catch(() => ({}));
      if (r.ok && d.success) {
        toast.success(d.message || 'Proctor action sent');
        if (action === 'warn') setWarningMsg('');
      } else {
        toast.error(d.detail || 'Proctor action failed');
      }
    } catch (_) {
      toast.error('Network error sending proctor action');
    } finally {
      setActionBusy(false);
    }
  };

  // Enrich candidates with live telemetry, thumbnails, online state, and countdown
  const enrichedCandidates = useMemo(() => {
    return candidates.map(c => {
      const tel = telemetryMap[c.user_id] || telemetryMap[String(c.user_id)] || {};
      const thumb = thumbnailMap[c.user_id] || thumbnailMap[String(c.user_id)] || null;
      const lastSeenMs = tel.last_seen ? new Date(tel.last_seen).getTime() : 0;
      const isOnline = c.status === 'in_progress' && lastSeenMs > 0 && (nowTs - lastSeenMs) <= ONLINE_THRESHOLD_MS;

      let timeLeftSecs = null;
      if (c.status === 'in_progress' && c.time_limit_minutes && c.started_at) {
        const startedMs = new Date(c.started_at).getTime();
        const totalAllow = Number(c.time_limit_minutes) * 60 + Number(c.extra_time_seconds || 0);
        timeLeftSecs = Math.max(0, Math.floor(totalAllow - (nowTs - startedMs) / 1000));
      }

      return {
        ...c,
        telemetry: tel,
        thumbnail: thumb,
        isOnline,
        timeLeftSecs,
      };
    });
  }, [candidates, telemetryMap, thumbnailMap, nowTs]);

  const kpis = useMemo(() => {
    const total = enrichedCandidates.length;
    const online = enrichedCandidates.filter(c => c.isOnline).length;
    const inProgress = enrichedCandidates.filter(c => c.status === 'in_progress').length;
    const flagged = enrichedCandidates.filter(c => (c.strike_count || 0) > 0).length;
    const terminated = enrichedCandidates.filter(c => c.status === 'terminated' || c.terminated_by_proctor).length;
    const submitted = enrichedCandidates.filter(c => ['submitted', 'graded', 'completed'].includes(String(c.status || '').toLowerCase())).length;
    return { total, online, inProgress, flagged, terminated, submitted };
  }, [enrichedCandidates]);

  const filteredCandidates = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    const list = enrichedCandidates.filter(c => {
      if (q) {
        const nameMatch = (c.name || '').toLowerCase().includes(q);
        const emailMatch = (c.email || '').toLowerCase().includes(q);
        if (!nameMatch && !emailMatch) return false;
      }
      const st = String(c.status || '').toLowerCase();
      if (statusFilter === 'in_progress' && st !== 'in_progress') return false;
      if (statusFilter === 'online' && !c.isOnline) return false;
      if (statusFilter === 'flagged' && (c.strike_count || 0) <= 0) return false;
      if (statusFilter === 'terminated' && st !== 'terminated' && !c.terminated_by_proctor) return false;
      if (statusFilter === 'submitted' && !['submitted', 'graded', 'completed'].includes(st)) return false;
      return true;
    });

    list.sort((a, b) => {
      if (sortBy === 'risk') {
        const diffStrike = (b.strike_count || 0) - (a.strike_count || 0);
        if (diffStrike !== 0) return diffStrike;
        return (b.isOnline ? 1 : 0) - (a.isOnline ? 1 : 0);
      }
      if (sortBy === 'online') {
        const diffOn = (b.isOnline ? 1 : 0) - (a.isOnline ? 1 : 0);
        if (diffOn !== 0) return diffOn;
        return (b.strike_count || 0) - (a.strike_count || 0);
      }
      if (sortBy === 'time_left') {
        const ta = a.timeLeftSecs ?? Number.MAX_SAFE_INTEGER;
        const tb = b.timeLeftSecs ?? Number.MAX_SAFE_INTEGER;
        return ta - tb;
      }
      return (a.name || a.email || '').localeCompare(b.name || b.email || '');
    });

    return list;
  }, [enrichedCandidates, searchTerm, statusFilter, sortBy]);

  const pageSize = viewMode === 'grid' ? GRID_PAGE_SIZE : TABLE_PAGE_SIZE;
  const totalPages = Math.max(1, Math.ceil(filteredCandidates.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const pagedCandidates = filteredCandidates.slice((safePage - 1) * pageSize, safePage * pageSize);

  const inspectedCandidate = useMemo(
    () => enrichedCandidates.find(c => c.user_id === inspectedUserId) || null,
    [enrichedCandidates, inspectedUserId]
  );

  const inspectedEvents = useMemo(
    () => events.filter(ev => ev.user_id === inspectedUserId),
    [events, inspectedUserId]
  );

  return (
    <div className="flex flex-col gap-5">
      {/* Header & Controls */}
      <div className="bg-white p-4 rounded-2xl border border-gray-200 shadow-sm flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <h2 className="text-xl font-bold text-gray-800 flex items-center gap-2">
              <Activity className="text-rose-500 animate-pulse" size={22} /> Live Monitor
            </h2>
            {selectedId && (
              <span className={`text-[10px] font-bold px-2.5 py-0.5 rounded-full border flex items-center gap-1.5 ${
                wsConnected ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-amber-50 text-amber-700 border-amber-200'
              }`}>
                <span className={`w-1.5 h-1.5 rounded-full ${wsConnected ? 'bg-emerald-500 animate-pulse' : 'bg-amber-500'}`} />
                {wsConnected ? 'LIVE STREAM CONNECTED' : 'RECONNECTING...'}
              </span>
            )}
          </div>
          <p className="text-xs text-gray-500 mt-1">
            Scalable proctoring console supporting 100+ concurrent candidates, live camera thumbnails, telemetry, and proctor actions.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            value={selectedId}
            onChange={e => setSelectedId(e.target.value)}
            className="w-full sm:w-72 px-3 py-2 text-xs font-medium border border-gray-300 rounded-xl shadow-sm focus:border-purple-500 focus:ring-purple-500 outline-none bg-white"
          >
            <option value="">-- Select Assessment to Monitor --</option>
            {assessmentsList.map(a => (
              <option key={a.id} value={a.id}>{a.title} ({a.status})</option>
            ))}
          </select>

          {selectedId && (
            <>
              <button
                type="button"
                onClick={() => setSoundEnabled(s => !s)}
                title={soundEnabled ? 'Mute strike chime' : 'Enable strike chime'}
                className={`p-2 rounded-xl border text-xs font-semibold transition-colors ${
                  soundEnabled ? 'bg-purple-50 border-purple-200 text-purple-700' : 'bg-gray-50 border-gray-200 text-gray-500'
                }`}
              >
                {soundEnabled ? <Volume2 size={16} /> : <VolumeX size={16} />}
              </button>
              <button
                type="button"
                onClick={() => loadSnapshot(selectedId)}
                className="p-2 rounded-xl border border-gray-200 bg-white text-gray-600 hover:bg-gray-50 transition-colors"
                title="Refresh snapshot"
              >
                <RefreshCw size={16} />
              </button>
            </>
          )}
        </div>
      </div>

      {error && <div className="text-xs text-rose-700 font-medium bg-rose-50 px-4 py-3 rounded-xl border border-rose-200">{error}</div>}

      {!selectedId ? (
        <div className="flex flex-col items-center justify-center p-20 text-center border border-dashed border-gray-300 rounded-2xl bg-gray-50">
          <Activity size={48} className="text-gray-300 mb-4" />
          <h3 className="text-lg font-bold text-gray-700">Live Monitor Idle</h3>
          <p className="text-gray-500 max-w-md mt-2 text-sm">
            Select an assessment above to connect to the live WebSocket hub, inspect camera tiles, track progress, and manage active exam sessions.
          </p>
        </div>
      ) : loading ? (
        <div className="p-20 flex justify-center"><Loader2 className="animate-spin text-purple-600" size={32} /></div>
      ) : (
        <>
          {/* KPI Summary Strip */}
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
            {[
              { id: 'all', label: 'Assigned', value: kpis.total, color: 'text-gray-800' },
              { id: 'online', label: 'Online Live', value: kpis.online, color: 'text-emerald-600' },
              { id: 'in_progress', label: 'In Progress', value: kpis.inProgress, color: 'text-amber-600' },
              { id: 'flagged', label: 'With Strikes', value: kpis.flagged, color: 'text-rose-600' },
              { id: 'terminated', label: 'Terminated', value: kpis.terminated, color: 'text-rose-700' },
              { id: 'submitted', label: 'Submitted', value: kpis.submitted, color: 'text-purple-700' },
            ].map(card => (
              <button
                key={card.id}
                type="button"
                onClick={() => { setStatusFilter(card.id); setPage(1); }}
                className={`text-left p-3.5 rounded-2xl border transition-all bg-white shadow-xs ${
                  statusFilter === card.id ? 'border-purple-400 ring-2 ring-purple-100' : 'border-gray-200 hover:border-gray-300'
                }`}
              >
                <p className="text-[11px] font-semibold uppercase tracking-wider text-gray-400">{card.label}</p>
                <p className={`text-2xl font-bold mt-1 ${card.color}`}>{card.value}</p>
              </button>
            ))}
          </div>

          {/* Filter, Sort & Grid/Table Toggle */}
          <div className="bg-white rounded-2xl border border-gray-200 p-3.5 shadow-xs flex flex-col md:flex-row md:items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2 flex-1">
              <div className="relative flex-1 min-w-[200px] max-w-xs">
                <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
                <input
                  type="text"
                  value={searchTerm}
                  onChange={e => { setSearchTerm(e.target.value); setPage(1); }}
                  placeholder="Search student name or email..."
                  className="w-full pl-8 pr-3 py-1.5 text-xs border border-gray-300 rounded-xl outline-none focus:border-purple-500"
                />
              </div>

              <select
                value={sortBy}
                onChange={e => setSortBy(e.target.value)}
                className="px-3 py-1.5 text-xs border border-gray-300 rounded-xl bg-white outline-none focus:border-purple-500"
              >
                <option value="risk">Sort: Highest Strikes First</option>
                <option value="online">Sort: Online First</option>
                <option value="time_left">Sort: Lowest Time Left</option>
                <option value="name">Sort: Name A–Z</option>
              </select>
            </div>

            <div className="flex items-center justify-between md:justify-end gap-3">
              <span className="text-xs text-gray-500">
                Showing <strong>{pagedCandidates.length}</strong> of <strong>{filteredCandidates.length}</strong>
              </span>
              <div className="flex rounded-xl bg-gray-100 p-0.5 border border-gray-200">
                <button
                  type="button"
                  onClick={() => { setViewMode('grid'); setPage(1); }}
                  className={`flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-semibold transition-colors ${
                    viewMode === 'grid' ? 'bg-white text-purple-700 shadow-xs' : 'text-gray-500 hover:text-gray-700'
                  }`}
                >
                  <LayoutGrid size={13} /> Camera Grid
                </button>
                <button
                  type="button"
                  onClick={() => { setViewMode('table'); setPage(1); }}
                  className={`flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-semibold transition-colors ${
                    viewMode === 'table' ? 'bg-white text-purple-700 shadow-xs' : 'text-gray-500 hover:text-gray-700'
                  }`}
                >
                  <List size={13} /> Table
                </button>
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
            {/* Main Roster / Camera Grid */}
            <div className="xl:col-span-2 space-y-4">
              {pagedCandidates.length === 0 ? (
                <div className="bg-white rounded-2xl border border-gray-200 p-12 text-center text-sm text-gray-400">
                  No candidates match your current filter.
                </div>
              ) : viewMode === 'grid' ? (
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3.5">
                  {pagedCandidates.map(c => {
                    const strikes = c.strike_count || 0;
                    const st = String(c.status || '').toLowerCase();
                    return (
                      <div
                        key={c.assignment_id || c.user_id}
                        onClick={() => setInspectedUserId(c.user_id)}
                        className={`bg-white rounded-2xl border overflow-hidden shadow-xs hover:shadow-md transition-all cursor-pointer flex flex-col ${
                          st === 'terminated' ? 'border-rose-300 ring-1 ring-rose-200' :
                          strikes >= 2 ? 'border-amber-300' :
                          'border-gray-200 hover:border-purple-300'
                        }`}
                      >
                        {/* Camera Thumbnail */}
                        <div className="aspect-video bg-gray-900 relative flex items-center justify-center overflow-hidden">
                          {c.thumbnail?.image ? (
                            <img src={c.thumbnail.image} alt={c.name || c.email} className="w-full h-full object-cover" />
                          ) : (
                            <div className="text-center text-gray-500 space-y-1">
                              <Camera size={22} className="mx-auto opacity-50" />
                              <p className="text-[10px]">
                                {st === 'in_progress' ? 'Awaiting frame...' : st.toUpperCase()}
                              </p>
                            </div>
                          )}

                          {/* Top badges */}
                          <div className="absolute top-2 left-2 flex items-center gap-1.5">
                            <span className={`px-2 py-0.5 rounded-full text-[9px] font-bold uppercase tracking-wider flex items-center gap-1 backdrop-blur-sm ${
                              c.isOnline ? 'bg-emerald-500/90 text-white' :
                              st === 'in_progress' ? 'bg-amber-500/90 text-white' :
                              st === 'terminated' ? 'bg-rose-600/90 text-white' :
                              'bg-gray-800/80 text-gray-200'
                            }`}>
                              <span className={`w-1.5 h-1.5 rounded-full ${c.isOnline ? 'bg-white animate-pulse' : 'bg-white/60'}`} />
                              {c.isOnline ? 'LIVE' : st}
                            </span>
                          </div>

                          {strikes > 0 && (
                            <span className="absolute top-2 right-2 px-2 py-0.5 rounded-full bg-rose-600 text-white text-[10px] font-bold flex items-center gap-1 shadow">
                              <AlertTriangle size={10} /> {strikes}
                            </span>
                          )}

                          {c.telemetry?.question_index && (
                            <span className="absolute bottom-2 left-2 px-2 py-0.5 rounded bg-black/65 text-white text-[10px] font-mono">
                              Q {c.telemetry.question_index}/{c.telemetry.total_questions || '?'}
                            </span>
                          )}

                          {c.timeLeftSecs != null && (
                            <span className={`absolute bottom-2 right-2 px-2 py-0.5 rounded text-[10px] font-mono font-bold ${
                              c.timeLeftSecs < 300 ? 'bg-rose-600 text-white' : 'bg-black/65 text-white'
                            }`}>
                              {formatDuration(c.timeLeftSecs)}
                            </span>
                          )}
                        </div>

                        {/* Card Footer */}
                        <div className="p-3 flex items-center justify-between gap-2">
                          <div className="min-w-0">
                            <p className="text-xs font-bold text-gray-800 truncate">{c.name || c.email}</p>
                            <p className="text-[10px] text-gray-400 truncate">{c.email}</p>
                          </div>
                          <div className="flex items-center gap-1 shrink-0 text-gray-400">
                            {c.telemetry?.camera_ok === false && <VideoOff size={12} className="text-rose-500" />}
                            {c.telemetry?.mic_ok === false && <MicOff size={12} className="text-rose-500" />}
                            {c.resume_count > 0 && (
                              <span className="text-[10px] font-semibold bg-amber-50 text-amber-700 px-1.5 py-0.5 rounded" title="Session resumes">
                                ↻{c.resume_count}
                              </span>
                            )}
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="bg-white rounded-2xl border border-gray-200 shadow-sm overflow-x-auto">
                  <table className="w-full text-left text-xs min-w-[720px]">
                    <thead className="bg-gray-50 text-gray-500 font-semibold uppercase tracking-wider border-b border-gray-200">
                      <tr>
                        <th className="px-4 py-3">Candidate</th>
                        <th className="px-4 py-3">Status</th>
                        <th className="px-4 py-3">Progress</th>
                        <th className="px-4 py-3">Time Left</th>
                        <th className="px-4 py-3">Strikes</th>
                        <th className="px-4 py-3">Resumes</th>
                        <th className="px-4 py-3 text-right">Inspect</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-100">
                      {pagedCandidates.map(c => (
                        <tr
                          key={c.assignment_id || c.user_id}
                          onClick={() => setInspectedUserId(c.user_id)}
                          className="cursor-pointer hover:bg-purple-50/40 transition-colors"
                        >
                          <td className="px-4 py-3">
                            <div className="flex items-center gap-2">
                              <span className={`w-2 h-2 rounded-full shrink-0 ${c.isOnline ? 'bg-emerald-500 animate-pulse' : 'bg-gray-300'}`} />
                              <div>
                                <p className="font-semibold text-gray-800">{c.name || c.email}</p>
                                <p className="text-[11px] text-gray-400">{c.email}</p>
                              </div>
                            </div>
                          </td>
                          <td className="px-4 py-3">
                            <span className={`px-2 py-0.5 rounded-full text-[11px] font-semibold uppercase ${
                              c.status === 'in_progress' ? 'bg-amber-50 text-amber-700' :
                              c.status === 'terminated' ? 'bg-rose-50 text-rose-700' :
                              ['submitted', 'graded', 'completed'].includes(String(c.status || '').toLowerCase()) ? 'bg-emerald-50 text-emerald-700' :
                              'bg-gray-100 text-gray-600'
                            }`}>
                              {c.status}
                            </span>
                          </td>
                          <td className="px-4 py-3 font-mono text-gray-700">
                            {c.telemetry?.question_index ? `Q ${c.telemetry.question_index}/${c.telemetry.total_questions || '?'}` : '—'}
                          </td>
                          <td className="px-4 py-3 font-mono font-semibold text-gray-700">
                            {formatDuration(c.timeLeftSecs)}
                          </td>
                          <td className="px-4 py-3">
                            {c.strike_count > 0 ? (
                              <span className="inline-flex items-center gap-1 text-rose-600 font-bold"><AlertTriangle size={13} /> {c.strike_count}</span>
                            ) : (
                              <span className="text-gray-400">0</span>
                            )}
                          </td>
                          <td className="px-4 py-3 font-mono text-gray-500">{c.resume_count || 0}</td>
                          <td className="px-4 py-3 text-right">
                            <button
                              type="button"
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-purple-50 text-purple-700 hover:bg-purple-600 hover:text-white font-semibold transition-colors"
                            >
                              <Eye size={12} /> Inspect
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {/* Pagination Controls */}
              {totalPages > 1 && (
                <div className="flex items-center justify-between bg-white px-4 py-2.5 rounded-xl border border-gray-200 text-xs">
                  <span className="text-gray-500">Page <strong>{safePage}</strong> of <strong>{totalPages}</strong></span>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      disabled={safePage <= 1}
                      onClick={() => setPage(p => Math.max(1, p - 1))}
                      className="px-3 py-1 rounded-lg border border-gray-200 hover:bg-gray-50 disabled:opacity-40 flex items-center gap-1"
                    >
                      <ChevronLeft size={14} /> Prev
                    </button>
                    <button
                      type="button"
                      disabled={safePage >= totalPages}
                      onClick={() => setPage(p => Math.min(totalPages, p + 1))}
                      className="px-3 py-1 rounded-lg border border-gray-200 hover:bg-gray-50 disabled:opacity-40 flex items-center gap-1"
                    >
                      Next <ChevronRight size={14} />
                    </button>
                  </div>
                </div>
              )}
            </div>

            {/* Right-Side Live Activity Feed */}
            <div className="space-y-3">
              <h3 className="text-sm font-semibold text-gray-700 flex items-center gap-2">
                <Activity size={16} className="text-rose-500" /> Live Proctoring Feed ({events.length})
              </h3>
              <div className="bg-gray-900 rounded-2xl border border-gray-800 shadow-sm p-4 h-[580px] overflow-y-auto font-mono text-xs flex flex-col gap-2">
                {events.length === 0 ? (
                  <div className="text-gray-500 text-center py-12 italic">No strikes or session events recorded yet...</div>
                ) : (
                  events.map((ev, i) => {
                    const et = ev.event_type;
                    const isStrike = et === 'strike_recorded' || et === 'proctor_terminated';
                    const isWarning = et === 'proctor_warning';
                    const isTime = et === 'time_extended';
                    const cand = candidates.find(c => c.user_id === ev.user_id);
                    const cName = cand?.name || cand?.email || `User ${ev.user_id}`;
                    const tsLabel = ev.timestamp ? new Date(ev.timestamp).toLocaleTimeString() : new Date().toLocaleTimeString();

                    return (
                      <div
                        key={i}
                        onClick={() => ev.user_id && setInspectedUserId(ev.user_id)}
                        className={`p-2.5 rounded-xl border cursor-pointer transition-colors ${
                          isStrike ? 'bg-rose-950/40 border-rose-900/60 text-rose-300 hover:bg-rose-950/60' :
                          isWarning ? 'bg-amber-950/40 border-amber-800/60 text-amber-300' :
                          isTime ? 'bg-purple-950/40 border-purple-800/60 text-purple-300' :
                          'bg-gray-800/60 border-gray-700/60 text-emerald-300'
                        }`}
                      >
                        <div className="flex justify-between mb-1 opacity-75 text-[10px]">
                          <span>{tsLabel}</span>
                          <span className="uppercase">{et}</span>
                        </div>
                        <div className="leading-snug">
                          {et === 'strike_recorded' ? (
                            <span>
                              <AlertTriangle size={12} className="inline mr-1" />
                              <strong>{cName}</strong> — {ev.details?.violation_name || ev.details?.flag_type || 'Violation'} (Strike #{ev.details?.strike_count})
                            </span>
                          ) : et === 'proctor_terminated' ? (
                            <span>
                              <StopCircle size={12} className="inline mr-1" />
                              <strong>{cName}</strong> terminated by proctor
                            </span>
                          ) : et === 'proctor_warning' ? (
                            <span>
                              <ShieldAlert size={12} className="inline mr-1" />
                              Warned <strong>{cName}</strong>: "{ev.details?.message}"
                            </span>
                          ) : et === 'time_extended' ? (
                            <span>
                              <Clock size={12} className="inline mr-1" />
                              Extended time for <strong>{cName}</strong> (+{Math.round((ev.details?.added_seconds || 0) / 60)}m)
                            </span>
                          ) : et === 'submission_completed' ? (
                            <span>
                              <CheckCircle size={12} className="inline mr-1" />
                              <strong>{cName}</strong> {ev.details?.is_malpractice ? 'terminated for malpractice' : 'submitted the assessment'}.
                            </span>
                          ) : (
                            <span>
                              <Play size={12} className="inline mr-1" />
                              <strong>{cName}</strong> started the assessment.
                            </span>
                          )}
                        </div>
                      </div>
                    );
                  })
                )}
              </div>
            </div>
          </div>
        </>
      )}

      {/* Candidate Inspect & Proctor Control Drawer (Option A fast camera refresh) */}
      {inspectedCandidate && createPortal(
        <div
          className="fixed inset-0 z-50 flex justify-end bg-black/45 backdrop-blur-xs"
          onClick={() => setInspectedUserId(null)}
        >
          <div
            className="w-full max-w-xl bg-white h-full shadow-2xl border-l border-gray-200 flex flex-col overflow-hidden"
            onClick={e => e.stopPropagation()}
          >
            {/* Header */}
            <div className="px-6 py-4 border-b border-gray-200 bg-gray-50 flex items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className={`w-2.5 h-2.5 rounded-full ${inspectedCandidate.isOnline ? 'bg-emerald-500 animate-pulse' : 'bg-gray-400'}`} />
                  <h3 className="text-base font-bold text-gray-900 truncate">{inspectedCandidate.name || inspectedCandidate.email}</h3>
                </div>
                <p className="text-xs text-gray-500 truncate">{inspectedCandidate.email}</p>
              </div>
              <button
                type="button"
                onClick={() => setInspectedUserId(null)}
                className="p-2 rounded-xl text-gray-400 hover:text-gray-700 hover:bg-gray-200 transition-colors"
              >
                <X size={18} />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-6 space-y-5">
              {/* Live Feed Frame (1.5s rapid refresh while drawer is open) */}
              <div className="space-y-2">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-bold text-gray-700 uppercase tracking-wider flex items-center gap-1.5">
                    <Camera size={14} className="text-purple-600" /> Live Camera Feed (Focus Mode)
                  </span>
                  {inspectedCandidate.thumbnail?.timestamp && (
                    <span className="text-gray-400 font-mono text-[11px]">
                      Updated {new Date(inspectedCandidate.thumbnail.timestamp).toLocaleTimeString()}
                    </span>
                  )}
                </div>
                <div className="aspect-video bg-gray-900 rounded-2xl overflow-hidden flex items-center justify-center border border-gray-200">
                  {inspectedCandidate.thumbnail?.image ? (
                    <img src={inspectedCandidate.thumbnail.image} alt="Candidate feed" className="w-full h-full object-cover" />
                  ) : (
                    <div className="text-center text-gray-400 text-xs space-y-1">
                      <Camera size={28} className="mx-auto opacity-40" />
                      <p>Waiting for candidate camera frame...</p>
                    </div>
                  )}
                </div>
              </div>

              {/* Telemetry Stats */}
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
                <div className="p-3 rounded-xl bg-gray-50 border border-gray-200">
                  <p className="text-[10px] font-bold uppercase text-gray-400">Progress</p>
                  <p className="font-bold text-gray-800 mt-0.5 font-mono">
                    {inspectedCandidate.telemetry?.question_index ? `Q ${inspectedCandidate.telemetry.question_index}/${inspectedCandidate.telemetry.total_questions || '?'}` : '—'}
                  </p>
                </div>
                <div className="p-3 rounded-xl bg-gray-50 border border-gray-200">
                  <p className="text-[10px] font-bold uppercase text-gray-400">Time Left</p>
                  <p className="font-bold text-purple-700 mt-0.5 font-mono">{formatDuration(inspectedCandidate.timeLeftSecs)}</p>
                </div>
                <div className="p-3 rounded-xl bg-gray-50 border border-gray-200">
                  <p className="text-[10px] font-bold uppercase text-gray-400">Strikes</p>
                  <p className="font-bold text-rose-600 mt-0.5">{inspectedCandidate.strike_count || 0}</p>
                </div>
                <div className="p-3 rounded-xl bg-gray-50 border border-gray-200">
                  <p className="text-[10px] font-bold uppercase text-gray-400">Sensors</p>
                  <div className="flex items-center gap-2 mt-1">
                    <Camera size={14} className={inspectedCandidate.telemetry?.camera_ok !== false ? 'text-emerald-600' : 'text-rose-500'} />
                    {inspectedCandidate.telemetry?.mic_ok !== false ? (
                      <Mic size={14} className="text-emerald-600" />
                    ) : (
                      <MicOff size={14} className="text-rose-500" />
                    )}
                    <span className="text-[11px] text-gray-500">↻{inspectedCandidate.resume_count || 0}</span>
                  </div>
                </div>
              </div>

              {/* Proctor Controls */}
              <div className="bg-gray-50 rounded-2xl border border-gray-200 p-4 space-y-3">
                <h4 className="text-xs font-bold uppercase tracking-wider text-gray-700">Live Proctor Controls</h4>

                <div className="flex gap-2">
                  <input
                    type="text"
                    value={warningMsg}
                    onChange={e => setWarningMsg(e.target.value)}
                    placeholder="Send live warning message to candidate..."
                    className="flex-1 bg-white border border-gray-300 rounded-xl px-3 py-2 text-xs outline-none focus:border-purple-500"
                  />
                  <button
                    type="button"
                    disabled={actionBusy}
                    onClick={() => sendProctorAction(inspectedCandidate.user_id, 'warn', { message: warningMsg || 'Please keep your face centered and avoid switching tabs.' })}
                    className="px-3.5 py-2 rounded-xl bg-amber-600 text-white text-xs font-semibold hover:bg-amber-700 disabled:opacity-50 flex items-center gap-1.5"
                  >
                    <Send size={13} /> Warn
                  </button>
                </div>

                <div className="flex flex-wrap gap-2 pt-1">
                  <button
                    type="button"
                    disabled={actionBusy}
                    onClick={() => sendProctorAction(inspectedCandidate.user_id, 'extend_time', { add_minutes: 5 })}
                    className="px-3 py-1.5 rounded-xl bg-purple-50 text-purple-700 border border-purple-200 text-xs font-semibold hover:bg-purple-100 disabled:opacity-50 flex items-center gap-1.5"
                  >
                    <PlusCircle size={13} /> +5 Min Time
                  </button>
                  <button
                    type="button"
                    disabled={actionBusy}
                    onClick={() => sendProctorAction(inspectedCandidate.user_id, 'extend_time', { add_minutes: 10 })}
                    className="px-3 py-1.5 rounded-xl bg-purple-50 text-purple-700 border border-purple-200 text-xs font-semibold hover:bg-purple-100 disabled:opacity-50 flex items-center gap-1.5"
                  >
                    <PlusCircle size={13} /> +10 Min Time
                  </button>
                  <button
                    type="button"
                    disabled={actionBusy || inspectedCandidate.status === 'terminated'}
                    onClick={() => sendProctorAction(inspectedCandidate.user_id, 'terminate', { message: 'Session terminated by live proctor.' })}
                    className="ml-auto px-3.5 py-1.5 rounded-xl bg-rose-600 text-white text-xs font-semibold hover:bg-rose-700 disabled:opacity-40 flex items-center gap-1.5"
                  >
                    <StopCircle size={13} /> Force Terminate
                  </button>
                </div>
              </div>

              {/* Per-Student Violation Timeline */}
              <div className="space-y-2">
                <h4 className="text-xs font-bold uppercase tracking-wider text-gray-700">Student Activity & Violations</h4>
                {inspectedEvents.length === 0 ? (
                  <p className="text-xs text-gray-400 italic py-4 text-center bg-gray-50 rounded-xl border border-gray-200">No events recorded for this candidate yet.</p>
                ) : (
                  <div className="space-y-2">
                    {inspectedEvents.map((ev, idx) => (
                      <div key={idx} className="p-3 rounded-xl border border-gray-200 bg-white flex items-center justify-between text-xs">
                        <div>
                          <p className="font-semibold text-gray-800">
                            {ev.details?.violation_name || ev.details?.message || ev.event_type}
                          </p>
                          <p className="text-[11px] text-gray-400">{ev.event_type}</p>
                        </div>
                        <span className="text-[11px] font-mono text-gray-500">
                          {ev.timestamp ? new Date(ev.timestamp).toLocaleTimeString() : ''}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>,
        document.body
      )}
    </div>
  );
}
