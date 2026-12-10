import React, { useState, useEffect, useMemo } from 'react';
import {
  Sliders,
  GraduationCap,
  RotateCcw,
  Save,
  Plus,
  X,
  CheckCircle2,
  AlertTriangle,
  Sparkles,
  Loader2,
  Filter,
  Info,
  Globe,
  Code2,
  Copy,
  ExternalLink,
  Upload,
  Palette,
  Image as ImageIcon,
  Paintbrush,
  LayoutTemplate,
} from 'lucide-react';
import { toast } from 'react-hot-toast';
import { useAuth } from '../../../core/auth/AuthContext';
import { CAREERS_TEMPLATES, TemplateMiniPreview } from '../utils/careersTemplates';

const CRITERIA_META = [
  {
    key: 'critical',
    label: 'Critical Skills',
    description: 'Dealbreaker / non-negotiable skills explicitly required by the role.',
    accent: 'text-violet-700',
    badgeBg: 'bg-violet-50 border-violet-200 text-violet-700',
    barBg: 'bg-violet-500',
  },
  {
    key: 'required',
    label: 'Required Skills',
    description: 'Core technical and domain skills expected for day-to-day execution.',
    accent: 'text-rose-700',
    badgeBg: 'bg-rose-50 border-rose-200 text-rose-700',
    barBg: 'bg-rose-500',
  },
  {
    key: 'preferred',
    label: 'Preferred Skills',
    description: 'Bonus, secondary, or nice-to-have skills and tools.',
    accent: 'text-emerald-700',
    badgeBg: 'bg-emerald-50 border-emerald-200 text-emerald-700',
    barBg: 'bg-emerald-500',
  },
  {
    key: 'education',
    label: 'Education Requirements',
    description: 'Degree qualification match against the job role requirements.',
    accent: 'text-sky-700',
    badgeBg: 'bg-sky-50 border-sky-200 text-sky-700',
    barBg: 'bg-sky-500',
  },
  {
    key: 'experience',
    label: 'Experience Requirements',
    description: 'Candidate years of experience compared against minimum years.',
    accent: 'text-amber-700',
    badgeBg: 'bg-amber-50 border-amber-200 text-amber-700',
    barBg: 'bg-amber-500',
  },
];

export default function TalentCentralSettings({
  settings,
  defaults,
  onSettingsUpdated,
  canManage = true,
}) {
  const { user } = useAuth();
  const tenantSlug = user?.tenant_id || 'public';
  const [draft, setDraft] = useState(settings);
  const [newDegree, setNewDegree] = useState('');
  const [saving, setSaving] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [uploadingLogo, setUploadingLogo] = useState(false);

  const brandingDefaults = defaults?.careers_branding || {};
  const branding = {
    ...brandingDefaults,
    ...(draft?.careers_branding || {}),
  };

  const updateBranding = (patch) => {
    if (!canManage) return;
    setDraft((prev) => ({
      ...prev,
      careers_branding: {
        ...brandingDefaults,
        ...(prev?.careers_branding || {}),
        ...patch,
      },
    }));
  };

  const updateValueCard = (idx, patch) => {
    if (!canManage) return;
    const cards = Array.isArray(branding.values) ? branding.values : [];
    const nextCards = cards.map((c, i) => (i === idx ? { ...c, ...patch } : c));
    updateBranding({ values: nextCards });
  };

  const handleLogoUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file || !canManage) return;
    setUploadingLogo(true);
    try {
      const fd = new FormData();
      fd.append('file', file);
      const res = await fetch('/api/source/settings/careers-logo', {
        method: 'POST',
        credentials: 'include',
        body: fd,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || 'Logo upload failed');
      }
      updateBranding({ logo_url: data.logo_url });
      toast.success('Logo uploaded — click Save Changes to publish');
    } catch (err) {
      toast.error(err.message || 'Could not upload logo');
    } finally {
      setUploadingLogo(false);
      e.target.value = '';
    }
  };

  const origin = typeof window !== 'undefined' ? window.location.origin : '';
  const hostedCareersUrl = `${origin}/careers/${encodeURIComponent(tenantSlug)}`;
  const embedCareersUrl = `${hostedCareersUrl}?embed=1`;
  const iframeSnippet = `<iframe src="${embedCareersUrl}" title="${branding.brand_name || user?.company_name || 'Careers'} Open Positions" style="width:100%;min-height:760px;border:0;" loading="lazy"></iframe>`;

  useEffect(() => {
    setDraft(settings);
  }, [settings]);

  const activeWeightTotal = useMemo(() => {
    const scoring = draft?.scoring || {};
    const sum = CRITERIA_META.reduce((acc, c) => {
      const item = scoring[c.key];
      if (item?.enabled) {
        acc += Number(item.weight) || 0;
      }
      return acc;
    }, 0);
    return Math.round(sum * 10) / 10;
  }, [draft]);

  const enabledCount = useMemo(() => {
    const scoring = draft?.scoring || {};
    return CRITERIA_META.filter((c) => scoring[c.key]?.enabled).length;
  }, [draft]);

  const isWeightValid = enabledCount > 0 && Math.abs(activeWeightTotal - 100) <= 0.2;

  const toggleCriterion = (key) => {
    if (!canManage) return;
    setDraft((prev) => ({
      ...prev,
      scoring: {
        ...prev.scoring,
        [key]: {
          ...prev.scoring[key],
          enabled: !prev.scoring[key]?.enabled,
        },
      },
    }));
  };

  const updateWeight = (key, rawVal) => {
    if (!canManage) return;
    const parsed = Math.max(0, Math.min(100, Number(rawVal) || 0));
    setDraft((prev) => ({
      ...prev,
      scoring: {
        ...prev.scoring,
        [key]: {
          ...prev.scoring[key],
          weight: Math.round(parsed * 10) / 10,
        },
      },
    }));
  };

  const autoBalanceWeights = () => {
    if (!canManage) return;
    const scoring = draft?.scoring || {};
    const enabledKeys = CRITERIA_META.map((c) => c.key).filter((k) => scoring[k]?.enabled);
    if (enabledKeys.length === 0) {
      toast.error('Enable at least one criterion first');
      return;
    }

    const currentSum = enabledKeys.reduce((acc, k) => acc + (Number(scoring[k]?.weight) || 0), 0);
    const nextScoring = { ...scoring };

    if (currentSum <= 0) {
      const equal = Math.round((100 / enabledKeys.length) * 10) / 10;
      let running = 0;
      enabledKeys.forEach((k, idx) => {
        const w = idx === enabledKeys.length - 1 ? Math.round((100 - running) * 10) / 10 : equal;
        running += w;
        nextScoring[k] = { ...nextScoring[k], weight: w };
      });
    } else {
      let running = 0;
      enabledKeys.forEach((k, idx) => {
        if (idx === enabledKeys.length - 1) {
          nextScoring[k] = { ...nextScoring[k], weight: Math.round((100 - running) * 10) / 10 };
        } else {
          const scaled = Math.round(((Number(scoring[k]?.weight) || 0) / currentSum) * 1000) / 10;
          running += scaled;
          nextScoring[k] = { ...nextScoring[k], weight: scaled };
        }
      });
    }

    setDraft((prev) => ({ ...prev, scoring: nextScoring }));
    toast.success('Enabled weights balanced to 100%');
  };

  const addDegreeOption = () => {
    if (!canManage) return;
    const val = newDegree.trim();
    if (!val) return;
    const existing = draft?.education_options || [];
    if (existing.some((d) => d.toLowerCase() === val.toLowerCase())) {
      toast.error('Qualification already exists');
      return;
    }
    setDraft((prev) => ({
      ...prev,
      education_options: [...(prev.education_options || []), val],
    }));
    setNewDegree('');
  };

  const removeDegreeOption = (deg) => {
    if (!canManage) return;
    setDraft((prev) => ({
      ...prev,
      education_options: (prev.education_options || []).filter((d) => d !== deg),
    }));
  };

  const handleSave = async () => {
    if (!canManage) return;
    if (!isWeightValid) {
      toast.error('Enabled scoring weights must sum to 100%');
      return;
    }
    setSaving(true);
    try {
      const res = await fetch('/api/source/settings', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify(draft),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || 'Failed to save settings');
      }
      onSettingsUpdated(data.data);
      toast.success(data.message || 'Settings saved');
    } catch (err) {
      toast.error(err.message || 'Could not save settings');
    } finally {
      setSaving(false);
    }
  };

  const handleReset = async () => {
    if (!canManage) return;
    if (!window.confirm('Reset Talent Central scoring weights, education catalog, and filter preferences to defaults?')) {
      return;
    }
    setResetting(true);
    try {
      const res = await fetch('/api/source/settings/reset', {
        method: 'POST',
        credentials: 'include',
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || 'Failed to reset settings');
      }
      setDraft(data.data);
      onSettingsUpdated(data.data);
      toast.success(data.message || 'Settings reset to defaults');
    } catch (err) {
      toast.error(err.message || 'Could not reset settings');
    } finally {
      setResetting(false);
    }
  };

  return (
    <div className="space-y-6 pb-8">
      {/* Top Action Bar */}
      <div className="bg-white rounded-2xl p-5 border border-gray-200 shadow-sm flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-purple-100 text-purple-700 flex items-center justify-center border border-purple-200">
            <Sliders size={18} />
          </div>
          <div>
            <h2 className="text-base font-bold text-gray-900 m-0">Workspace ATS & Filter Configuration</h2>
            <p className="text-xs text-gray-500 m-0">
              Changes apply strictly to your organization workspace and do not affect other tenants.
            </p>
          </div>
        </div>

        {canManage && (
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={handleReset}
              disabled={resetting || saving}
              className="px-4 py-2.5 rounded-xl border border-gray-200 bg-white text-gray-700 hover:bg-gray-50 text-xs font-semibold flex items-center gap-1.5 transition-colors cursor-pointer disabled:opacity-50"
            >
              {resetting ? <Loader2 size={14} className="animate-spin" /> : <RotateCcw size={14} />}
              Reset to Default
            </button>
            <button
              type="button"
              onClick={handleSave}
              disabled={saving || resetting || !isWeightValid}
              className="px-5 py-2.5 rounded-xl bg-purple-600 hover:bg-purple-700 text-white text-xs font-semibold flex items-center gap-1.5 shadow-sm transition-colors cursor-pointer disabled:opacity-50"
            >
              {saving ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />}
              Save Changes
            </button>
          </div>
        )}
      </div>

      {/* Scoring Formula & Weightage Guide Note */}
      <div className="bg-gradient-to-br from-purple-50 via-white to-indigo-50/70 rounded-2xl p-6 border border-purple-200/80 shadow-xs space-y-4">
        <div className="flex items-start gap-3.5">
          <div className="w-9 h-9 rounded-xl bg-purple-100 text-purple-700 flex items-center justify-center border border-purple-200 shrink-0 mt-0.5">
            <Info size={18} />
          </div>
          <div className="min-w-0 flex-1 space-y-4">
            <div>
              <h3 className="text-base font-bold text-gray-900 m-0">How Candidate Scoring Works (Out of 100 Points)</h3>
              <p className="text-xs text-gray-600 mt-1 mb-0 leading-relaxed">
                Think of a candidate&apos;s <strong>Total Score</strong> as <strong>100 points</strong> divided across the categories you enable below. Every time a candidate is evaluated against a Job Role, each category awards its share of points based on how closely their resume matches what the role asks for—producing the exact same, unbiased score every time.
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 text-xs">
              <div className="bg-white border border-violet-100 rounded-xl p-3.5 shadow-2xs">
                <span className="inline-block px-2 py-0.5 rounded-md text-[10px] font-bold bg-violet-50 text-violet-700 border border-violet-200 mb-1.5">
                  Critical Skills
                </span>
                <p className="text-gray-600 m-0 leading-relaxed">
                  Your non-negotiable &ldquo;must-haves.&rdquo; Matching all of them earns the full points; matching half earns half.
                </p>
              </div>
              <div className="bg-white border border-rose-100 rounded-xl p-3.5 shadow-2xs">
                <span className="inline-block px-2 py-0.5 rounded-md text-[10px] font-bold bg-rose-50 text-rose-700 border border-rose-200 mb-1.5">
                  Required Skills
                </span>
                <p className="text-gray-600 m-0 leading-relaxed">
                  Core day-to-day job skills. Points are awarded fairly based on how many required skills the candidate has.
                </p>
              </div>
              <div className="bg-white border border-emerald-100 rounded-xl p-3.5 shadow-2xs">
                <span className="inline-block px-2 py-0.5 rounded-md text-[10px] font-bold bg-emerald-50 text-emerald-700 border border-emerald-200 mb-1.5">
                  Preferred Skills
                </span>
                <p className="text-gray-600 m-0 leading-relaxed">
                  Bonus &ldquo;nice-to-have&rdquo; tools. Missing these won&apos;t hurt a strong candidate much, while having them adds an extra boost.
                </p>
              </div>
              <div className="bg-white border border-sky-100 rounded-xl p-3.5 shadow-2xs">
                <span className="inline-block px-2 py-0.5 rounded-md text-[10px] font-bold bg-sky-50 text-sky-700 border border-sky-200 mb-1.5">
                  Education
                </span>
                <p className="text-gray-600 m-0 leading-relaxed">
                  Earns full points if the candidate holds any degree accepted by the role (e.g., <em>Bachelor of Technology</em> matches <em>B.Tech</em>).
                </p>
              </div>
              <div className="bg-white border border-amber-100 rounded-xl p-3.5 shadow-2xs">
                <span className="inline-block px-2 py-0.5 rounded-md text-[10px] font-bold bg-amber-50 text-amber-700 border border-amber-200 mb-1.5">
                  Experience
                </span>
                <p className="text-gray-600 m-0 leading-relaxed">
                  Meeting or exceeding the minimum years earns full points. Having half the years earns half the points, so strong juniors aren&apos;t zeroed out.
                </p>
              </div>
            </div>

            <div className="bg-white/95 border border-purple-100 rounded-xl p-4 space-y-2.5 text-xs text-gray-700">
              <div className="flex flex-wrap items-center gap-2">
                <span className="px-2 py-0.5 rounded-md bg-purple-100 text-purple-800 font-bold text-[10px] uppercase tracking-wider">
                  Quick Example
                </span>
                <span className="text-gray-700">
                  With default weights (35 / 25 / 10 / 15 / 15): if a candidate has <strong>all Critical skills</strong> (+35 pts), <strong>half of Required skills</strong> (+12.5 pts), <strong>no Preferred skills</strong> (+0 pts), the <strong>right Degree</strong> (+15 pts), and <strong>2 of 4 required years</strong> (+7.5 pts), their <strong>Total Score is 70%</strong>.
                </span>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 pt-1 text-[11px] text-gray-500 border-t border-gray-100">
                <p className="m-0 leading-relaxed">
                  <strong className="text-gray-700">Smart Recognition:</strong> Common variations like <em>ReactJS = React</em>, <em>Postgres = PostgreSQL</em>, and skills mentioned inside work history are recognized automatically.
                </p>
                <p className="m-0 leading-relaxed">
                  <strong className="text-gray-700">Never Penalizes Blank Fields:</strong> If a Job Role leaves a section blank (like 0 min years or no degree listed), or you turn a category off below, the remaining active categories automatically scale up to still total 100 points.
                </p>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Card 1: ATS Scoring Criteria */}
      <div className="bg-white rounded-2xl p-6 border border-gray-200 shadow-sm space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-gray-100 pb-4">
          <div>
            <h3 className="text-sm font-bold text-gray-900 flex items-center gap-2 m-0">
              <Sparkles size={16} className="text-purple-600" />
              ATS Scoring Criteria & Weights
            </h3>
            <p className="text-xs text-gray-500 mt-1 mb-0">
              Enable, disable, or adjust the weight of each scoring criterion. Enabled weights must total 100%.
            </p>
          </div>

          <div className="flex items-center gap-2.5">
            <span
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-bold border ${
                isWeightValid
                  ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                  : 'bg-rose-50 text-rose-700 border-rose-200'
              }`}
            >
              {isWeightValid ? <CheckCircle2 size={14} /> : <AlertTriangle size={14} />}
              Total Enabled Weight: {activeWeightTotal}%
            </span>
            {canManage && !isWeightValid && (
              <button
                type="button"
                onClick={autoBalanceWeights}
                className="px-3 py-1.5 rounded-xl bg-purple-50 hover:bg-purple-100 text-purple-700 border border-purple-200 text-xs font-semibold transition-colors cursor-pointer"
              >
                Auto-Balance to 100%
              </button>
            )}
          </div>
        </div>

        <div className="space-y-3">
          {CRITERIA_META.map((c) => {
            const cfg = draft?.scoring?.[c.key] || { enabled: true, weight: 0 };
            const defCfg = defaults?.scoring?.[c.key] || { enabled: true, weight: 0 };
            return (
              <div
                key={c.key}
                className={`p-4 rounded-xl border transition-all flex flex-wrap items-center justify-between gap-4 ${
                  cfg.enabled
                    ? 'bg-white border-gray-200'
                    : 'bg-gray-50/80 border-gray-200/70 opacity-70'
                }`}
              >
                <div className="flex items-start gap-3 min-w-[240px] flex-1">
                  <button
                    type="button"
                    disabled={!canManage}
                    onClick={() => toggleCriterion(c.key)}
                    aria-label={`Toggle ${c.label}`}
                    className={`mt-0.5 w-11 h-6 rounded-full transition-colors p-0.5 cursor-pointer shrink-0 ${
                      cfg.enabled ? 'bg-purple-600' : 'bg-gray-300'
                    } disabled:cursor-not-allowed`}
                  >
                    <div
                      className={`w-5 h-5 rounded-full bg-white shadow-xs transition-transform ${
                        cfg.enabled ? 'translate-x-5' : 'translate-x-0'
                      }`}
                    />
                  </button>
                  <div>
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className={`text-sm font-bold ${cfg.enabled ? 'text-gray-900' : 'text-gray-500'}`}>
                        {c.label}
                      </span>
                      <span className={`px-2 py-0.5 rounded-md text-[10px] font-bold border ${c.badgeBg}`}>
                        Default: {defCfg.weight}%
                      </span>
                      {!cfg.enabled && (
                        <span className="px-2 py-0.5 rounded-md text-[10px] font-bold bg-gray-100 text-gray-500 border border-gray-200">
                          Disabled
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-gray-500 mt-0.5 mb-0">{c.description}</p>
                  </div>
                </div>

                <div className="flex items-center gap-3 w-full sm:w-auto sm:min-w-[240px]">
                  <div className="flex-1 bg-gray-100 h-2 rounded-full overflow-hidden">
                    <div
                      className={`h-full rounded-full transition-all duration-300 ${cfg.enabled ? c.barBg : 'bg-gray-300'}`}
                      style={{ width: `${cfg.enabled ? Math.min(Number(cfg.weight) || 0, 100) : 0}%` }}
                    />
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <input
                      type="number"
                      min="0"
                      max="100"
                      step="0.5"
                      disabled={!canManage || !cfg.enabled}
                      value={cfg.weight}
                      onChange={(e) => updateWeight(c.key, e.target.value)}
                      className="w-20 bg-white border border-gray-200 rounded-xl px-3 py-1.5 text-sm font-bold text-gray-800 text-right outline-none focus:border-purple-400 disabled:bg-gray-100 disabled:text-gray-400"
                    />
                    <span className="text-xs font-bold text-gray-500">%</span>
                  </div>
                </div>
              </div>
            );
          })}
        </div>

        <p className="text-[11px] text-gray-500 bg-purple-50/60 border border-purple-100 rounded-xl px-4 py-2.5 m-0">
          Note: If an enabled criterion (such as Critical Skills or Education) is left empty on a specific Job Role, its weight automatically redistributes proportionally across the remaining active criteria for that role. Saving weight changes automatically recalculates ATS scores for your workspace.
        </p>
      </div>

      {/* Card 2: Education Qualifications Catalog */}
      <div className="bg-white rounded-2xl p-6 border border-gray-200 shadow-sm space-y-4">
        <div className="border-b border-gray-100 pb-4">
          <h3 className="text-sm font-bold text-gray-900 flex items-center gap-2 m-0">
            <GraduationCap size={16} className="text-sky-600" />
            Education Qualifications List ({(draft?.education_options || []).length})
          </h3>
          <p className="text-xs text-gray-500 mt-1 mb-0">
            Customize the degree options shown in the Directory Education filter and when creating or editing Job Roles.
          </p>
        </div>

        {canManage && (
          <div className="flex items-center gap-2.5">
            <input
              type="text"
              placeholder="Add degree or qualification (e.g. B.Des, CA, LLB, M.Sc Data Science)..."
              value={newDegree}
              onChange={(e) => setNewDegree(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  addDegreeOption();
                }
              }}
              className="flex-1 bg-white border border-gray-200 rounded-xl px-4 py-2.5 text-sm text-gray-700 outline-none focus:border-purple-400"
            />
            <button
              type="button"
              onClick={addDegreeOption}
              disabled={!newDegree.trim()}
              className="px-4 py-2.5 rounded-xl bg-purple-600 hover:bg-purple-700 text-white text-xs font-semibold flex items-center gap-1.5 transition-colors cursor-pointer disabled:opacity-40 shrink-0"
            >
              <Plus size={14} /> Add Qualification
            </button>
          </div>
        )}

        <div className="flex flex-wrap gap-2 p-3.5 bg-gray-50 border border-gray-100 rounded-xl min-h-[56px]">
          {(draft?.education_options || []).length === 0 ? (
            <span className="text-xs text-gray-400 italic">No qualifications configured.</span>
          ) : (
            (draft?.education_options || []).map((deg) => (
              <span
                key={deg}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white border border-sky-200 text-xs font-semibold text-sky-900 shadow-2xs"
              >
                <GraduationCap size={13} className="text-sky-600" />
                <span>{deg}</span>
                {canManage && (
                  <button
                    type="button"
                    onClick={() => removeDegreeOption(deg)}
                    aria-label={`Remove ${deg}`}
                    className="text-gray-400 hover:text-rose-600 ml-0.5 cursor-pointer transition-colors"
                  >
                    <X size={13} />
                  </button>
                )}
              </span>
            ))
          )}
        </div>
      </div>

      {/* Card 3: Directory Filter Behavior */}
      <div className="bg-white rounded-2xl p-6 border border-gray-200 shadow-sm flex items-center justify-between gap-4">
        <div className="flex items-start gap-3">
          <div className="w-9 h-9 rounded-xl bg-purple-50 text-purple-600 flex items-center justify-center border border-purple-100 shrink-0">
            <Filter size={16} />
          </div>
          <div>
            <h3 className="text-sm font-bold text-gray-900 m-0">Auto-apply Job Role Filters in Directory</h3>
            <p className="text-xs text-gray-500 mt-0.5 mb-0">
              When enabled, selecting a Job Role in Directory automatically selects that role's Education and Minimum Years filters.
            </p>
          </div>
        </div>
        <button
          type="button"
          disabled={!canManage}
          onClick={() =>
            setDraft((prev) => ({
              ...prev,
              auto_apply_role_filters: !prev.auto_apply_role_filters,
            }))
          }
          className={`w-11 h-6 rounded-full transition-colors p-0.5 cursor-pointer shrink-0 ${
            draft?.auto_apply_role_filters ? 'bg-purple-600' : 'bg-gray-300'
          } disabled:cursor-not-allowed`}
        >
          <div
            className={`w-5 h-5 rounded-full bg-white shadow-xs transition-transform ${
              draft?.auto_apply_role_filters ? 'translate-x-5' : 'translate-x-0'
            }`}
          />
        </button>
      </div>

      {/* Card 4: Careers Portal Rebranding & Website Integration */}
      <div className="bg-white rounded-2xl p-6 border border-gray-200 shadow-sm space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-gray-100 pb-4">
          <div>
            <h3 className="text-sm font-bold text-gray-900 flex items-center gap-2 m-0">
              <Globe size={16} className="text-purple-600" />
              Careers Portal Rebranding &amp; Website Integration
            </h3>
            <p className="text-xs text-gray-500 mt-1 mb-0">
              Customize how your public Careers Portal looks to applicants, or embed live openings into your existing company website.
            </p>
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            {canManage && (
              <a
                href={`/careers/${encodeURIComponent(tenantSlug)}?edit=1`}
                target="_blank"
                rel="noreferrer"
                className="px-3.5 py-2 rounded-xl bg-purple-600 hover:bg-purple-700 text-white text-xs font-semibold flex items-center gap-1.5 shadow-2xs transition-colors"
              >
                <Paintbrush size={13} />
                <span>Live Edit on Page</span>
                <ExternalLink size={12} />
              </a>
            )}
            <a
              href={`/careers/${encodeURIComponent(tenantSlug)}`}
              target="_blank"
              rel="noreferrer"
              className="px-3.5 py-2 rounded-xl bg-purple-50 hover:bg-purple-100 text-purple-700 border border-purple-200 text-xs font-semibold flex items-center gap-1.5 transition-colors"
            >
              <span>Preview Careers Page</span>
              <ExternalLink size={13} />
            </a>
          </div>
        </div>

        {/* 5 Website Templates Picker */}
        <div className="space-y-3">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <label className="text-xs font-bold text-gray-800 flex items-center gap-1.5">
              <LayoutTemplate size={14} className="text-purple-600" />
              Choose a Careers Website Template
            </label>
            <span className="text-[11px] text-gray-500">
              All your roles, logo, colors, and values copy carry over cleanly across templates.
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
            {CAREERS_TEMPLATES.map((tpl) => {
              const active = (branding.template || 'mosaic') === tpl.id;
              return (
                <div
                  key={tpl.id}
                  onClick={() => canManage && updateBranding({ template: tpl.id })}
                  className={`rounded-xl border p-2.5 transition-all flex flex-col gap-2 ${
                    canManage ? 'cursor-pointer' : ''
                  } ${
                    active
                      ? 'border-purple-600 ring-2 ring-purple-200 bg-purple-50/40'
                      : 'border-gray-200 bg-white hover:border-purple-300'
                  }`}
                >
                  <TemplateMiniPreview templateId={tpl.id} accent={active ? (branding.accent_color || tpl.recommendedAccent) : tpl.recommendedAccent} />
                  <div>
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-xs font-bold text-gray-900">{tpl.name}</span>
                      <span
                        className={`px-1.5 py-0.5 rounded text-[9px] font-bold uppercase ${
                          active ? 'bg-purple-600 text-white' : 'bg-gray-100 text-gray-600'
                        }`}
                      >
                        {active ? 'Active' : tpl.badge}
                      </span>
                    </div>
                    <p className="text-[10.5px] text-gray-500 mt-0.5 mb-0 leading-snug">{tpl.tagline}</p>
                    {canManage && active && (branding.accent_color || '').toLowerCase() !== tpl.recommendedAccent && (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          updateBranding({ accent_color: tpl.recommendedAccent });
                        }}
                        className="mt-1.5 text-[10px] font-semibold text-purple-700 hover:underline cursor-pointer"
                      >
                        Apply preset color ({tpl.recommendedAccent})
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* Option 1 & Option 2: Hosted URL + Embed Code */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="p-4 rounded-xl bg-purple-50/40 border border-purple-200/80 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-bold text-purple-900 flex items-center gap-1.5">
                <Globe size={14} className="text-purple-600" />
                Option 1: Hosted Careers Page
              </span>
              <span className="px-2 py-0.5 rounded-md bg-white border border-purple-200 text-[10px] font-semibold text-purple-700">
                Link-Out
              </span>
            </div>
            <p className="text-[11px] text-gray-600 m-0 leading-relaxed">
              Share directly or link your website&apos;s &ldquo;Careers&rdquo; / &ldquo;Apply&rdquo; button here. Fully branded for your organization.
            </p>
            <div className="flex items-center gap-2">
              <input
                type="text"
                readOnly
                value={hostedCareersUrl}
                className="flex-1 bg-white border border-gray-200 rounded-xl px-3 py-2 text-xs text-gray-700 font-mono outline-none"
              />
              <button
                type="button"
                onClick={() => {
                  navigator.clipboard?.writeText(hostedCareersUrl);
                  toast.success('Hosted careers URL copied!');
                }}
                className="px-3 py-2 rounded-xl bg-white hover:bg-purple-50 border border-purple-200 text-purple-700 text-xs font-semibold flex items-center gap-1.5 cursor-pointer shrink-0"
              >
                <Copy size={13} /> Copy URL
              </button>
            </div>
          </div>

          <div className="p-4 rounded-xl bg-gray-50 border border-gray-200 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-bold text-gray-900 flex items-center gap-1.5">
                <Code2 size={14} className="text-gray-700" />
                Option 2: Embed on Existing Website
              </span>
              <span className="px-2 py-0.5 rounded-md bg-white border border-gray-200 text-[10px] font-semibold text-gray-600">
                1-Line Snippet
              </span>
            </div>
            <p className="text-[11px] text-gray-600 m-0 leading-relaxed">
              Paste this inside your existing company site (<code className="text-purple-700">?embed=1</code> shows only live jobs + resume apply).
            </p>
            <div className="flex items-center gap-2">
              <input
                type="text"
                readOnly
                value={iframeSnippet}
                className="flex-1 bg-white border border-gray-200 rounded-xl px-3 py-2 text-xs text-gray-700 font-mono outline-none"
              />
              <button
                type="button"
                onClick={() => {
                  navigator.clipboard?.writeText(iframeSnippet);
                  toast.success('Embed snippet copied!');
                }}
                className="px-3 py-2 rounded-xl bg-white hover:bg-gray-100 border border-gray-200 text-gray-700 text-xs font-semibold flex items-center gap-1.5 cursor-pointer shrink-0"
              >
                <Copy size={13} /> Copy Embed
              </button>
            </div>
          </div>
        </div>

        {/* Brand Identity: Name, Logo, Color */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-5 pt-2">
          <div>
            <label className="block text-xs font-bold text-gray-700 mb-1.5">
              Display Company Name (optional override)
            </label>
            <input
              type="text"
              disabled={!canManage}
              placeholder={user?.company_name || 'Uses your workspace company name'}
              value={branding.brand_name || ''}
              onChange={(e) => updateBranding({ brand_name: e.target.value })}
              className="w-full bg-white border border-gray-200 rounded-xl px-3.5 py-2.5 text-sm text-gray-800 outline-none focus:border-purple-400 disabled:bg-gray-100"
            />
            <p className="text-[11px] text-gray-400 mt-1 mb-0">
              Leave blank to use your account&apos;s registered company name.
            </p>
          </div>

          <div>
            <label className="block text-xs font-bold text-gray-700 mb-1.5 flex items-center gap-1.5">
              <Palette size={13} className="text-purple-600" />
              Brand Accent Color
            </label>
            <div className="flex items-center gap-2.5 flex-wrap">
              <input
                type="color"
                disabled={!canManage}
                value={/^#[0-9a-fA-F]{6}$/.test(branding.accent_color || '') ? branding.accent_color : '#7c3aed'}
                onChange={(e) => updateBranding({ accent_color: e.target.value })}
                className="w-10 h-10 p-0.5 bg-white border border-gray-200 rounded-xl cursor-pointer disabled:opacity-50"
              />
              <input
                type="text"
                disabled={!canManage}
                value={branding.accent_color || '#7c3aed'}
                onChange={(e) => updateBranding({ accent_color: e.target.value })}
                className="w-28 bg-white border border-gray-200 rounded-xl px-3 py-2 text-xs font-mono font-bold text-gray-800 outline-none focus:border-purple-400 disabled:bg-gray-100"
              />
              <div className="flex items-center gap-1.5">
                {['#7c3aed', '#2563eb', '#059669', '#0f172a', '#e11d48'].map((preset) => (
                  <button
                    key={preset}
                    type="button"
                    disabled={!canManage}
                    onClick={() => updateBranding({ accent_color: preset })}
                    title={preset}
                    style={{ backgroundColor: preset }}
                    className={`w-6 h-6 rounded-full border-2 transition-transform cursor-pointer ${
                      (branding.accent_color || '').toLowerCase() === preset
                        ? 'border-gray-900 scale-110'
                        : 'border-white shadow-xs'
                    }`}
                  />
                ))}
              </div>
            </div>
          </div>

          {/* Company Logo */}
          <div className="md:col-span-2">
            <label className="block text-xs font-bold text-gray-700 mb-1.5 flex items-center gap-1.5">
              <ImageIcon size={13} className="text-purple-600" />
              Company Logo (replaces default monogram on Careers Portal)
            </label>
            <div className="flex flex-wrap items-center gap-3">
              {branding.logo_url && (
                <div className="h-11 px-3 rounded-xl border border-gray-200 bg-gray-50 flex items-center justify-center shrink-0">
                  <img
                    src={branding.logo_url}
                    alt="Company logo preview"
                    className="max-h-7 w-auto object-contain"
                  />
                </div>
              )}
              <input
                type="text"
                disabled={!canManage}
                placeholder="Paste HTTPS logo URL or upload PNG / JPG / WebP..."
                value={branding.logo_url || ''}
                onChange={(e) => updateBranding({ logo_url: e.target.value })}
                className="flex-1 min-w-[220px] bg-white border border-gray-200 rounded-xl px-3.5 py-2.5 text-sm text-gray-800 outline-none focus:border-purple-400 disabled:bg-gray-100"
              />
              {canManage && (
                <label className="px-4 py-2.5 rounded-xl border border-purple-200 bg-purple-50 hover:bg-purple-100 text-purple-700 text-xs font-semibold flex items-center gap-1.5 cursor-pointer shrink-0">
                  {uploadingLogo ? <Loader2 size={14} className="animate-spin" /> : <Upload size={14} />}
                  <span>{uploadingLogo ? 'Uploading...' : 'Upload Logo'}</span>
                  <input
                    type="file"
                    accept="image/png,image/jpeg,image/webp"
                    className="hidden"
                    disabled={uploadingLogo}
                    onChange={handleLogoUpload}
                  />
                </label>
              )}
              {canManage && branding.logo_url && (
                <button
                  type="button"
                  onClick={() => updateBranding({ logo_url: '' })}
                  className="px-3 py-2.5 rounded-xl border border-gray-200 bg-white hover:bg-rose-50 hover:text-rose-600 text-xs font-semibold text-gray-600 cursor-pointer"
                >
                  Clear
                </button>
              )}
            </div>
          </div>
        </div>

        {/* Hero Copy */}
        <div className="border-t border-gray-100 pt-5 space-y-4">
          <div className="text-xs font-bold uppercase tracking-wider text-gray-500">Hero Section Content</div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-semibold text-gray-700 mb-1">Hero Headline</label>
              <textarea
                rows={2}
                disabled={!canManage}
                value={branding.hero_title || ''}
                onChange={(e) => updateBranding({ hero_title: e.target.value })}
                className="w-full bg-white border border-gray-200 rounded-xl px-3.5 py-2 text-sm text-gray-800 outline-none focus:border-purple-400 disabled:bg-gray-100"
              />
            </div>
            <div className="space-y-3">
              <div>
                <label className="block text-xs font-semibold text-gray-700 mb-1">Script Accent Subline</label>
                <input
                  type="text"
                  disabled={!canManage}
                  value={branding.hero_accent || ''}
                  onChange={(e) => updateBranding({ hero_accent: e.target.value })}
                  className="w-full bg-white border border-gray-200 rounded-xl px-3.5 py-2 text-sm text-gray-800 outline-none focus:border-purple-400 disabled:bg-gray-100"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-gray-700 mb-1">Button Label</label>
                <input
                  type="text"
                  disabled={!canManage}
                  value={branding.cta_text || ''}
                  onChange={(e) => updateBranding({ cta_text: e.target.value })}
                  className="w-full bg-white border border-gray-200 rounded-xl px-3.5 py-2 text-sm text-gray-800 outline-none focus:border-purple-400 disabled:bg-gray-100"
                />
              </div>
            </div>
            <div className="md:col-span-2">
              <label className="block text-xs font-semibold text-gray-700 mb-1">Hero Intro Description</label>
              <textarea
                rows={2}
                disabled={!canManage}
                value={branding.hero_subtitle || ''}
                onChange={(e) => updateBranding({ hero_subtitle: e.target.value })}
                className="w-full bg-white border border-gray-200 rounded-xl px-3.5 py-2 text-sm text-gray-800 outline-none focus:border-purple-400 disabled:bg-gray-100"
              />
            </div>
          </div>
        </div>

        {/* White-label & Values Toggles + Values Editor */}
        <div className="border-t border-gray-100 pt-5 space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <label className="flex items-center justify-between gap-3 p-3.5 rounded-xl bg-gray-50 border border-gray-200 cursor-pointer">
              <div>
                <div className="text-xs font-bold text-gray-800">Show &ldquo;Our values&rdquo; Section</div>
                <div className="text-[11px] text-gray-500">Display company culture &amp; values Bento cards above open roles.</div>
              </div>
              <input
                type="checkbox"
                disabled={!canManage}
                checked={branding.show_values_section !== false}
                onChange={(e) => updateBranding({ show_values_section: e.target.checked })}
                className="w-4 h-4 rounded text-purple-600 focus:ring-purple-500 cursor-pointer"
              />
            </label>

            <label className="flex items-center justify-between gap-3 p-3.5 rounded-xl bg-gray-50 border border-gray-200 cursor-pointer">
              <div>
                <div className="text-xs font-bold text-gray-800">Show &ldquo;Powered by Phygitron 360&rdquo;</div>
                <div className="text-[11px] text-gray-500">Uncheck for full white-label branding without platform attribution.</div>
              </div>
              <input
                type="checkbox"
                disabled={!canManage}
                checked={branding.show_powered_by !== false}
                onChange={(e) => updateBranding({ show_powered_by: e.target.checked })}
                className="w-4 h-4 rounded text-purple-600 focus:ring-purple-500 cursor-pointer"
              />
            </label>
          </div>

          {branding.show_values_section !== false && (
            <div className="space-y-3 pt-1">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-gray-700 mb-1">Values Section Title</label>
                  <input
                    type="text"
                    disabled={!canManage}
                    value={branding.values_heading || ''}
                    onChange={(e) => updateBranding({ values_heading: e.target.value })}
                    className="w-full bg-white border border-gray-200 rounded-xl px-3.5 py-2 text-sm text-gray-800 outline-none focus:border-purple-400 disabled:bg-gray-100"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-gray-700 mb-1">Values Section Subtitle</label>
                  <input
                    type="text"
                    disabled={!canManage}
                    value={branding.values_subheading || ''}
                    onChange={(e) => updateBranding({ values_subheading: e.target.value })}
                    className="w-full bg-white border border-gray-200 rounded-xl px-3.5 py-2 text-sm text-gray-800 outline-none focus:border-purple-400 disabled:bg-gray-100"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {(branding.values || []).map((card, idx) => (
                  <div key={idx} className="p-3.5 rounded-xl bg-gray-50 border border-gray-200 space-y-2">
                    <input
                      type="text"
                      disabled={!canManage}
                      value={card.title || ''}
                      onChange={(e) => updateValueCard(idx, { title: e.target.value })}
                      placeholder={`Value ${idx + 1} title`}
                      className="w-full bg-white border border-gray-200 rounded-lg px-3 py-1.5 text-xs font-bold text-gray-800 outline-none focus:border-purple-400"
                    />
                    <textarea
                      rows={3}
                      disabled={!canManage}
                      value={Array.isArray(card.paragraphs) ? card.paragraphs.join('\n') : ''}
                      onChange={(e) =>
                        updateValueCard(idx, {
                          paragraphs: e.target.value.split('\n'),
                        })
                      }
                      placeholder="One short sentence per line..."
                      className="w-full bg-white border border-gray-200 rounded-lg px-3 py-1.5 text-xs text-gray-700 outline-none focus:border-purple-400"
                    />
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
