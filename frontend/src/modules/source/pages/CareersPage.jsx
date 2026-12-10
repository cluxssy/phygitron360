import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import {
  AlertCircle,
  ArrowRight,
  BookOpen,
  Briefcase,
  Calendar,
  Check,
  CheckCircle2,
  ChevronRight,
  Clock,
  FileText,
  GraduationCap,
  Image as ImageIcon,
  Loader2,
  Paintbrush,
  Palette,
  RotateCcw,
  Save,
  Search,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Target,
  Upload,
  X,
  Zap,
} from 'lucide-react';
import { toast } from 'react-hot-toast';
import { useAuth } from '../../../core/auth/AuthContext';
import {
  CAREERS_TEMPLATES,
  DEFAULT_CAREERS_BRANDING,
  TemplateMiniPreview,
} from '../utils/careersTemplates';
import logo from '../../../assets/talent_hub_black.png';
import tile1 from '../../../assets/careers_tile_1.jpg';
import tile2 from '../../../assets/careers_tile_2.jpg';
import tileHeroChip from '../../../assets/hero5.png';
import tileTowers from '../../../assets/hero7.png';
import tileOffice from '../../../assets/hero8.png';
import '../styles/careers.css';

const MAX_RESUME_BYTES = 5 * 1024 * 1024;
const ALLOWED_EXTENSIONS = ['.pdf', '.docx', '.txt'];

function formatSkillName(item) {
  if (!item) return '';
  if (typeof item === 'string') return item.trim();
  return String(item.skill || item.name || item.title || '').trim();
}

function formatSkillLevel(item) {
  const raw = typeof item === 'string' ? 'required' : String(item?.level || 'required').toLowerCase();
  if (raw === 'critical') return 'critical';
  if (raw === 'preferred' || raw === 'optional' || raw === 'intermediate' || raw === 'beginner') return 'preferred';
  return 'required';
}

function skillBadgeStyle(level) {
  if (level === 'critical') {
    return 'bg-violet-50 text-violet-800 border-violet-200';
  }
  if (level === 'preferred') {
    return 'bg-emerald-50 text-emerald-700 border-emerald-200';
  }
  return 'bg-slate-100 text-slate-700 border-slate-200';
}

function formatPostedDate(iso) {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

function formatFileSize(bytes) {
  if (!bytes) return '0 KB';
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function hexToRgba(hex, alpha) {
  const clean = /^#[0-9a-fA-F]{6}$/.test(hex || '') ? hex : '#7c3aed';
  const r = parseInt(clean.slice(1, 3), 16);
  const g = parseInt(clean.slice(3, 5), 16);
  const b = parseInt(clean.slice(5, 7), 16);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

/**
 * Click-to-edit inline text block active only during authenticated Live Edit Mode.
 */
function EditableText({
  editing,
  value,
  onChange,
  multiline = false,
  className = '',
  inputClassName = '',
  placeholder = 'Click to edit...',
  renderDisplay,
}) {
  const [active, setActive] = useState(false);

  if (!editing) {
    return renderDisplay ? renderDisplay(value) : <span className={className}>{value}</span>;
  }

  if (active) {
    if (multiline) {
      return (
        <textarea
          autoFocus
          rows={Math.max(2, Math.min(6, String(value || '').split('\n').length + 1))}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onBlur={() => setActive(false)}
          onKeyDown={(e) => {
            if (e.key === 'Escape') setActive(false);
          }}
          className={`w-full bg-white/95 text-slate-900 border-2 border-violet-500 px-3 py-2 text-sm shadow-sm outline-none ${inputClassName}`}
        />
      );
    }
    return (
      <input
        autoFocus
        type="text"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onBlur={() => setActive(false)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === 'Escape') setActive(false);
        }}
        className={`w-full bg-white/95 text-slate-900 border-2 border-violet-500 px-2.5 py-1 text-sm shadow-sm outline-none ${inputClassName}`}
      />
    );
  }

  return (
    <div
      role="button"
      tabIndex={0}
      title="Click to edit text inline"
      onClick={(e) => {
        e.stopPropagation();
        setActive(true);
      }}
      onKeyDown={(e) => {
        if (e.key === 'Enter') setActive(true);
      }}
      className="careers-editable-wrap"
    >
      {renderDisplay ? renderDisplay(value || placeholder) : <span className={className}>{value || placeholder}</span>}
    </div>
  );
}

export default function CareersPage() {
  const { slug } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const isEmbed = searchParams.get('embed') === '1' || searchParams.get('embed') === 'true';
  const wantsEdit = searchParams.get('edit') === '1' || searchParams.get('edit') === 'true';
  const root = '/api/careers/' + encodeURIComponent(slug || '');

  const auth = useAuth() || {};
  const user = auth.user;
  const hasPermission = auth.hasPermission;

  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [pageError, setPageError] = useState('');

  const [searchQuery, setSearchQuery] = useState('');
  const [expFilter, setExpFilter] = useState('all');

  const [detailRole, setDetailRole] = useState(null);
  const [applyRole, setApplyRole] = useState(null);

  const [file, setFile] = useState(null);
  const [dragActive, setDragActive] = useState(false);
  const [consent, setConsent] = useState(false);

  const [submitting, setSubmitting] = useState(false);
  const [modalError, setModalError] = useState('');
  const [submittedApplication, setSubmittedApplication] = useState(null);

  // Live Edit states
  const [draftBranding, setDraftBranding] = useState(null);
  const [inspectorOpen, setInspectorOpen] = useState(true);
  const [publishing, setPublishing] = useState(false);
  const [uploadingLogo, setUploadingLogo] = useState(false);

  const fileInputRef = useRef(null);
  const valuesSectionRef = useRef(null);
  const rolesSectionRef = useRef(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setPageError('');
    fetch(root + '/jobs')
      .then(async (res) => {
        const payload = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(typeof payload.detail === 'string' ? payload.detail : 'Careers page unavailable');
        }
        if (!cancelled) setData(payload);
      })
      .catch((err) => {
        if (!cancelled) setPageError(err.message || 'Careers page unavailable');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [root]);

  const savedBranding = useMemo(() => {
    const raw = data?.branding && typeof data.branding === 'object' ? data.branding : {};
    return {
      ...DEFAULT_CAREERS_BRANDING,
      ...raw,
      values: Array.isArray(raw.values) && raw.values.length > 0 ? raw.values : DEFAULT_CAREERS_BRANDING.values,
    };
  }, [data]);

  const canLiveEdit = useMemo(() => {
    if (isEmbed || !user || !data?.slug) return false;
    const sameTenant = user.tenant_id === data.slug || user.tenant_id === slug;
    const permOk = hasPermission?.('source.jobs.manage') || hasPermission?.('source.candidates.manage');
    return Boolean(sameTenant && permOk);
  }, [isEmbed, user, data, slug, hasPermission]);

  const isLiveEditing = Boolean(wantsEdit && canLiveEdit);

  useEffect(() => {
    if (isLiveEditing) {
      setDraftBranding(savedBranding);
    } else {
      setDraftBranding(null);
    }
  }, [isLiveEditing, savedBranding]);

  const branding = isLiveEditing && draftBranding ? draftBranding : savedBranding;
  const templateId = branding.template || 'mosaic';
  const accentHex = /^#[0-9a-fA-F]{6}$/.test(branding.accent_color || '') ? branding.accent_color : '#7c3aed';

  const portalVars = useMemo(
    () => ({
      '--careers-accent': accentHex,
      '--careers-accent-soft': hexToRgba(accentHex, 0.08),
      '--careers-accent-border': hexToRgba(accentHex, 0.32),
    }),
    [accentHex]
  );

  const patchDraftBranding = (patch) => {
    setDraftBranding((prev) => ({
      ...(prev || savedBranding),
      ...patch,
    }));
  };

  const patchDraftValueCard = (idx, patch) => {
    setDraftBranding((prev) => {
      const base = prev || savedBranding;
      const cards = Array.isArray(base.values) ? base.values : [];
      return {
        ...base,
        values: cards.map((c, i) => (i === idx ? { ...c, ...patch } : c)),
      };
    });
  };

  const hasUnsavedEdits = useMemo(() => {
    if (!isLiveEditing || !draftBranding) return false;
    return JSON.stringify(draftBranding) !== JSON.stringify(savedBranding);
  }, [isLiveEditing, draftBranding, savedBranding]);

  const handlePublishLive = async () => {
    if (!canLiveEdit || !draftBranding || publishing) return;
    setPublishing(true);
    try {
      const res = await fetch('/api/source/settings', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ careers_branding: draftBranding }),
      });
      const result = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(result.detail || 'Failed to publish changes');
      }
      const nextBranding = result?.data?.careers_branding || draftBranding;
      setData((prev) => (prev ? { ...prev, branding: nextBranding } : prev));
      setDraftBranding(nextBranding);
      toast.success('Careers page changes published live!');
    } catch (err) {
      toast.error(err.message || 'Could not publish changes');
    } finally {
      setPublishing(false);
    }
  };

  const handleLiveLogoUpload = async (e) => {
    const selected = e.target.files?.[0];
    if (!selected || !canLiveEdit) return;
    setUploadingLogo(true);
    try {
      const fd = new FormData();
      fd.append('file', selected);
      const res = await fetch('/api/source/settings/careers-logo', {
        method: 'POST',
        credentials: 'include',
        body: fd,
      });
      const result = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(result.detail || 'Logo upload failed');
      }
      patchDraftBranding({ logo_url: result.logo_url });
      toast.success('Logo updated — click Publish Live to save');
    } catch (err) {
      toast.error(err.message || 'Could not upload logo');
    } finally {
      setUploadingLogo(false);
      e.target.value = '';
    }
  };

  const enterEditMode = () => {
    const next = new URLSearchParams(searchParams);
    next.set('edit', '1');
    setSearchParams(next);
  };

  const exitEditMode = () => {
    const next = new URLSearchParams(searchParams);
    next.delete('edit');
    setSearchParams(next);
  };

  const jobs = useMemo(() => (Array.isArray(data?.jobs) ? data.jobs : []), [data]);

  const filteredJobs = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return jobs.filter((job) => {
      const minExp = Number(job.min_experience || 0);
      if (expFilter === 'entry' && minExp > 2) return false;
      if (expFilter === 'mid' && (minExp < 3 || minExp > 5)) return false;
      if (expFilter === 'senior' && minExp < 6) return false;

      if (!q) return true;
      const skillText = (job.required_skills || []).map(formatSkillName).join(' ').toLowerCase();
      const eduText = (job.education_requirements || []).join(' ').toLowerCase();
      return (
        String(job.title || '').toLowerCase().includes(q) ||
        String(job.description || '').toLowerCase().includes(q) ||
        skillText.includes(q) ||
        eduText.includes(q)
      );
    });
  }, [jobs, searchQuery, expFilter]);

  function openApplyModal(role) {
    setDetailRole(null);
    setApplyRole(role);
    setFile(null);
    setConsent(false);
    setModalError('');
    setSubmittedApplication(null);
  }

  function closeApplyModal() {
    if (submitting) return;
    setApplyRole(null);
    setModalError('');
  }

  function validateAndSelectFile(selected) {
    if (!selected) return;
    const lowerName = (selected.name || '').toLowerCase();
    const validExt = ALLOWED_EXTENSIONS.some((ext) => lowerName.endsWith(ext));
    if (!validExt) {
      setModalError('Please upload a PDF, DOCX, or TXT resume.');
      return;
    }
    if (selected.size > MAX_RESUME_BYTES) {
      setModalError('Resume file must be under 5 MB.');
      return;
    }
    setModalError('');
    setFile(selected);
  }

  async function postForm(path, fd) {
    const res = await fetch(root + path, { method: 'POST', body: fd });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(typeof payload.detail === 'string' ? payload.detail : 'Request failed');
    }
    return payload;
  }

  async function handleSubmitApplication(e) {
    e.preventDefault();
    if (!applyRole || !file || !consent || submitting) return;
    setSubmitting(true);
    setModalError('');
    try {
      const fd = new FormData();
      fd.append('role_id', String(applyRole.id));
      fd.append('consent', String(consent));
      fd.append('file', file);

      await postForm('/apply', fd);
      setSubmittedApplication({
        roleTitle: applyRole.title,
        fileName: file.name,
      });
      setApplyRole(null);
      setFile(null);
    } catch (err) {
      setModalError(err.message || 'Unable to submit application. Please try again.');
    } finally {
      setSubmitting(false);
    }
  }

  const companyName = branding.brand_name?.trim() || data?.company || 'Careers';
  const intakeEnabled = data?.intake_enabled !== false;

  const valueCards = branding.values || DEFAULT_CAREERS_BRANDING.values;
  const leftValues = valueCards.filter((_, idx) => idx % 2 === 1);
  const rightValues = valueCards.filter((_, idx) => idx % 2 === 0);
  const valueIcons = [Target, BookOpen, Zap, Sparkles];
  const valueCardClasses = [
    'careers-value-card--goal',
    'careers-value-card--open',
    'careers-value-card--resp',
    'careers-value-card--potential',
  ];

  const renderHeroTitleLines = (txt) =>
    String(txt || '')
      .split('\n')
      .map((line) => line.trim())
      .filter(Boolean)
      .map((line, idx) => (
        <React.Fragment key={idx}>
          {idx > 0 && <br />}
          {line}
        </React.Fragment>
      ));

  const rolesContainerClass =
    templateId === 'gradient' || templateId === 'board' ? 'careers-roles-grid-2col' : 'space-y-4';

  return (
    <div
      className={`careers-portal ${isEmbed ? 'careers-portal--embed' : ''} ${isLiveEditing ? 'careers-portal--editing' : ''}`}
      style={portalVars}
    >
      {/* Floating Live Editor Bar (Authorized tenant HR/Admin with ?edit=1 only) */}
      {isLiveEditing && (
        <div className="careers-editor-bar">
          <div className="flex items-center gap-3 shrink-0">
            <span className="careers-pill inline-flex items-center gap-1.5 px-2.5 py-1 bg-violet-600 text-white text-[11px] font-bold">
              <Paintbrush size={12} />
              LIVE EDITOR
            </span>
            <span className="text-xs text-slate-300 careers-hide-mobile">
              Click any text on the page to edit inline
            </span>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            {CAREERS_TEMPLATES.map((tpl) => (
              <button
                key={tpl.id}
                type="button"
                onClick={() => patchDraftBranding({ template: tpl.id })}
                className={`px-2.5 py-1.5 text-[11px] font-semibold cursor-pointer transition-colors ${
                  templateId === tpl.id
                    ? 'bg-white text-slate-900'
                    : 'bg-white/10 text-slate-200 hover:bg-white/20'
                }`}
              >
                {tpl.name}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => setInspectorOpen((v) => !v)}
              className="px-3 py-1.5 bg-white/10 hover:bg-white/20 text-white text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
            >
              <SlidersHorizontal size={13} />
              <span>{inspectorOpen ? 'Hide Panel' : 'Style & Logo'}</span>
            </button>

            {hasUnsavedEdits && (
              <button
                type="button"
                disabled={publishing}
                onClick={() => setDraftBranding(savedBranding)}
                className="px-3 py-1.5 bg-white/10 hover:bg-white/20 text-slate-200 text-xs font-semibold cursor-pointer"
              >
                Discard
              </button>
            )}

            <button
              type="button"
              disabled={publishing}
              onClick={handlePublishLive}
              className="px-3.5 py-1.5 bg-emerald-500 hover:bg-emerald-600 text-white text-xs font-bold inline-flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
            >
              {publishing ? <Loader2 size={13} className="animate-spin" /> : <Save size={13} />}
              <span>{publishing ? 'Publishing...' : hasUnsavedEdits ? 'Publish Live *' : 'Published'}</span>
            </button>

            <button
              type="button"
              onClick={exitEditMode}
              className="px-3 py-1.5 bg-white/10 hover:bg-white/20 text-slate-300 text-xs font-semibold cursor-pointer"
            >
              Done
            </button>
          </div>
        </div>
      )}

      {/* Docked Live Style & Template Inspector */}
      {isLiveEditing && inspectorOpen && (
        <aside
          style={{
            position: 'fixed',
            top: '72px',
            right: '16px',
            zIndex: 44,
            width: '320px',
            maxHeight: 'calc(100vh - 92px)',
          }}
          className="careers-modal bg-white border border-slate-200 shadow-2xl flex flex-col overflow-hidden"
        >
          <div className="px-4 py-3 border-b border-slate-100 bg-slate-50 flex items-center justify-between">
            <span className="text-xs font-bold text-slate-900 flex items-center gap-1.5">
              <Palette size={14} className="careers-accent-text" />
              Page Style &amp; Branding
            </span>
            <button
              type="button"
              onClick={() => setInspectorOpen(false)}
              className="p-1 text-slate-400 hover:text-slate-700 cursor-pointer"
            >
              <X size={15} />
            </button>
          </div>

          <div className="p-4 overflow-y-auto space-y-4 text-xs">
            {/* Template Selector */}
            <div>
              <div className="font-bold text-slate-700 mb-2">Template Layout</div>
              <div className="grid grid-cols-2 gap-2">
                {CAREERS_TEMPLATES.map((tpl) => {
                  const active = templateId === tpl.id;
                  return (
                    <button
                      key={tpl.id}
                      type="button"
                      onClick={() => patchDraftBranding({ template: tpl.id })}
                      className={`p-1.5 border text-left transition-all cursor-pointer ${
                        active
                          ? 'border-violet-600 ring-2 ring-violet-200 bg-violet-50/40'
                          : 'border-slate-200 bg-white hover:border-slate-300'
                      }`}
                    >
                      <TemplateMiniPreview templateId={tpl.id} accent={active ? accentHex : tpl.recommendedAccent} />
                      <div className="mt-1.5 font-bold text-[11px] text-slate-900 flex items-center justify-between">
                        <span className="truncate">{tpl.name}</span>
                        {active && <Check size={11} className="text-violet-700 shrink-0" />}
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Company Name Override */}
            <div>
              <label className="block font-bold text-slate-700 mb-1">Display Company Name</label>
              <input
                type="text"
                value={branding.brand_name || ''}
                placeholder={data?.company || 'Company Name'}
                onChange={(e) => patchDraftBranding({ brand_name: e.target.value })}
                className="w-full border border-slate-200 px-3 py-2 text-xs text-slate-900 outline-none focus:border-violet-500"
              />
            </div>

            {/* Accent Color */}
            <div>
              <label className="block font-bold text-slate-700 mb-1.5">Brand Accent Color</label>
              <div className="flex items-center gap-2 flex-wrap">
                <input
                  type="color"
                  value={accentHex}
                  onChange={(e) => patchDraftBranding({ accent_color: e.target.value })}
                  className="w-9 h-9 p-0.5 border border-slate-200 cursor-pointer"
                />
                <input
                  type="text"
                  value={branding.accent_color || '#7c3aed'}
                  onChange={(e) => patchDraftBranding({ accent_color: e.target.value })}
                  className="w-24 border border-slate-200 px-2.5 py-1.5 font-mono font-bold text-slate-800 outline-none"
                />
                <div className="flex items-center gap-1.5">
                  {['#7c3aed', '#2563eb', '#059669', '#0f172a', '#e11d48'].map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      onClick={() => patchDraftBranding({ accent_color: preset })}
                      style={{ backgroundColor: preset }}
                      className="careers-pill w-5 h-5 border border-white shadow-xs cursor-pointer"
                      title={preset}
                    />
                  ))}
                </div>
              </div>
            </div>

            {/* Logo Upload / URL */}
            <div>
              <label className="block font-bold text-slate-700 mb-1.5 flex items-center gap-1">
                <ImageIcon size={12} /> Company Logo
              </label>
              <div className="flex items-center gap-2 mb-2">
                <label className="flex-1 py-2 px-3 bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold text-center cursor-pointer flex items-center justify-center gap-1.5">
                  {uploadingLogo ? <Loader2 size={12} className="animate-spin" /> : <Upload size={12} />}
                  <span>{uploadingLogo ? 'Uploading...' : 'Upload Logo'}</span>
                  <input
                    type="file"
                    accept="image/png,image/jpeg,image/webp"
                    style={{ display: 'none' }}
                    onChange={handleLiveLogoUpload}
                  />
                </label>
                {branding.logo_url && (
                  <button
                    type="button"
                    onClick={() => patchDraftBranding({ logo_url: '' })}
                    className="px-3 py-2 border border-slate-200 text-slate-600 hover:text-red-600 font-semibold cursor-pointer"
                  >
                    Clear
                  </button>
                )}
              </div>
              <input
                type="text"
                value={branding.logo_url || ''}
                placeholder="Or paste https:// logo URL"
                onChange={(e) => patchDraftBranding({ logo_url: e.target.value })}
                className="w-full border border-slate-200 px-3 py-1.5 text-[11px] text-slate-700 outline-none"
              />
            </div>

            {/* Toggles */}
            <div className="space-y-2 pt-1 border-t border-slate-100">
              <label className="flex items-center justify-between gap-2 cursor-pointer">
                <span className="font-semibold text-slate-700">Show Values Section</span>
                <input
                  type="checkbox"
                  checked={branding.show_values_section !== false}
                  onChange={(e) => patchDraftBranding({ show_values_section: e.target.checked })}
                  className="w-4 h-4 cursor-pointer"
                />
              </label>
              <label className="flex items-center justify-between gap-2 cursor-pointer">
                <span className="font-semibold text-slate-700">Show &ldquo;Powered by Phygitron 360&rdquo;</span>
                <input
                  type="checkbox"
                  checked={branding.show_powered_by !== false}
                  onChange={(e) => patchDraftBranding({ show_powered_by: e.target.checked })}
                  className="w-4 h-4 cursor-pointer"
                />
              </label>
            </div>
          </div>
        </aside>
      )}

      {/* Full-Portal Header & Selected Template Hero + Values (hidden in ?embed=1) */}
      {!isEmbed && (
        <>
          <header className="careers-header">
            <div className="careers-container careers-header-inner">
              <div className="flex items-center gap-3 min-w-0">
                {branding.logo_url ? (
                  <img src={branding.logo_url} alt={companyName} className="careers-company-logo shrink-0" />
                ) : (
                  <div
                    className="w-8 h-8 rounded-lg text-white flex items-center justify-center font-extrabold text-sm shrink-0"
                    style={{ backgroundColor: accentHex }}
                  >
                    {companyName.slice(0, 1).toUpperCase()}
                  </div>
                )}
                <span className="font-extrabold text-slate-900 text-base tracking-tight uppercase truncate">
                  {companyName}
                </span>
              </div>

              <nav className="careers-nav-links careers-hide-mobile">
                {branding.show_values_section !== false && (
                  <button
                    type="button"
                    onClick={() => valuesSectionRef.current?.scrollIntoView({ behavior: 'smooth' })}
                    className="careers-nav-link"
                  >
                    {branding.values_heading || 'Our values'}
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => rolesSectionRef.current?.scrollIntoView({ behavior: 'smooth' })}
                  className="careers-nav-link"
                >
                  Open positions
                </button>
              </nav>

              <div className="flex items-center gap-3 shrink-0">
                {branding.show_powered_by !== false && (
                  <img src={logo} alt="Phygitron 360" className="careers-brand-logo careers-hide-mobile" />
                )}
                {!pageError && (
                  <button
                    type="button"
                    onClick={() => rolesSectionRef.current?.scrollIntoView({ behavior: 'smooth' })}
                    className="careers-accent-btn px-4 py-2 text-xs font-semibold cursor-pointer shadow-2xs"
                  >
                    {loading ? 'Open positions' : `See ${jobs.length} open ${jobs.length === 1 ? 'role' : 'roles'}`}
                  </button>
                )}
              </div>
            </div>
          </header>

          {/* ── TEMPLATE 1: EDITORIAL MOSAIC ── */}
          {templateId === 'mosaic' && (
            <>
              <section className="careers-hero">
                <div className="careers-container careers-hero-grid">
                  <div>
                    <EditableText
                      editing={isLiveEditing}
                      multiline
                      value={branding.hero_title}
                      onChange={(val) => patchDraftBranding({ hero_title: val })}
                      renderDisplay={(val) => <h1 className="careers-hero-title">{renderHeroTitleLines(val)}</h1>}
                    />
                    {(branding.hero_accent || isLiveEditing) && (
                      <div className="mt-2">
                        <EditableText
                          editing={isLiveEditing}
                          value={branding.hero_accent}
                          onChange={(val) => patchDraftBranding({ hero_accent: val })}
                          placeholder="Add script accent line..."
                          renderDisplay={(val) => <div className="careers-script-accent">{val}</div>}
                        />
                      </div>
                    )}
                    <div className="mt-5 max-w-[470px]">
                      <EditableText
                        editing={isLiveEditing}
                        multiline
                        value={branding.hero_subtitle}
                        onChange={(val) => patchDraftBranding({ hero_subtitle: val })}
                        renderDisplay={(val) => (
                          <p className="text-[15.5px] text-slate-600 leading-relaxed m-0">{val}</p>
                        )}
                      />
                    </div>
                    {!pageError && (
                      <div className="mt-7 flex items-center gap-4 flex-wrap">
                        {isLiveEditing ? (
                          <EditableText
                            editing
                            value={branding.cta_text}
                            onChange={(val) => patchDraftBranding({ cta_text: val })}
                            renderDisplay={(val) => (
                              <span className="careers-hero-cta">
                                <span>{val}</span>
                                <ArrowRight size={15} />
                              </span>
                            )}
                          />
                        ) : (
                          <button
                            type="button"
                            onClick={() => rolesSectionRef.current?.scrollIntoView({ behavior: 'smooth' })}
                            className="careers-hero-cta"
                          >
                            <span>{branding.cta_text || 'See open positions'}</span>
                            <ArrowRight size={15} />
                          </button>
                        )}
                        {!loading && (
                          <span className="text-xs font-medium text-slate-500">
                            {jobs.length} active {jobs.length === 1 ? 'opportunity' : 'opportunities'} open
                          </span>
                        )}
                      </div>
                    )}
                  </div>

                  <div className="careers-mosaic" aria-hidden="true">
                    <div className="careers-mosaic-col">
                      <div className="careers-mosaic-tile careers-tile-1">
                        <img src={tileHeroChip} alt="" />
                      </div>
                    </div>
                    <div className="careers-mosaic-col">
                      <div className="careers-mosaic-tile careers-tile-2">
                        <img src={tile2} alt="" />
                      </div>
                      <div className="careers-mosaic-tile careers-tile-3">
                        <img src={tileOffice} alt="" />
                      </div>
                    </div>
                    <div className="careers-mosaic-col">
                      <div className="careers-mosaic-tile careers-tile-4">
                        <img src={tileTowers} alt="" />
                      </div>
                      <div className="careers-mosaic-tile careers-tile-5">
                        <img src={tile1} alt="" />
                      </div>
                    </div>
                  </div>
                </div>
              </section>

              {branding.show_values_section !== false && (
                <section ref={valuesSectionRef} className="careers-values-section">
                  <div className="careers-container">
                    <div className="careers-values-grid">
                      <div className="careers-values-col">
                        <div className="pt-2 pb-2">
                          <EditableText
                            editing={isLiveEditing}
                            value={branding.values_heading}
                            onChange={(val) => patchDraftBranding({ values_heading: val })}
                            renderDisplay={(val) => (
                              <h2 className="text-3xl font-bold text-slate-900 tracking-tight m-0">{val}</h2>
                            )}
                          />
                          <div className="mt-2">
                            <EditableText
                              editing={isLiveEditing}
                              value={branding.values_subheading}
                              onChange={(val) => patchDraftBranding({ values_subheading: val })}
                              renderDisplay={(val) => <p className="text-sm text-slate-500 m-0">{val}</p>}
                            />
                          </div>
                        </div>

                        {leftValues.map((card, i) => {
                          const origIdx = i * 2 + 1;
                          const Icon = valueIcons[origIdx % valueIcons.length];
                          const styleCls = valueCardClasses[origIdx % valueCardClasses.length];
                          return (
                            <div key={origIdx} className={`careers-value-card ${styleCls}`}>
                              <div className="careers-value-icon">
                                <Icon size={20} />
                              </div>
                              <EditableText
                                editing={isLiveEditing}
                                value={card.title}
                                onChange={(val) => patchDraftValueCard(origIdx, { title: val })}
                                renderDisplay={(val) => <h3 className="text-xl font-bold text-slate-900 m-0">{val}</h3>}
                              />
                              <div className="mt-4">
                                <EditableText
                                  editing={isLiveEditing}
                                  multiline
                                  value={(card.paragraphs || []).join('\n')}
                                  onChange={(val) =>
                                    patchDraftValueCard(origIdx, { paragraphs: val.split('\n') })
                                  }
                                  renderDisplay={(val) => (
                                    <div className="space-y-3 text-sm text-slate-600 leading-relaxed">
                                      {String(val)
                                        .split('\n')
                                        .filter(Boolean)
                                        .map((p, pIdx) => (
                                          <p key={pIdx} className="m-0">
                                            {p}
                                          </p>
                                        ))}
                                    </div>
                                  )}
                                />
                              </div>
                            </div>
                          );
                        })}
                      </div>

                      <div className="careers-values-col">
                        {rightValues.map((card, i) => {
                          const origIdx = i * 2;
                          const Icon = valueIcons[origIdx % valueIcons.length];
                          const styleCls = valueCardClasses[origIdx % valueCardClasses.length];
                          return (
                            <div key={origIdx} className={`careers-value-card ${styleCls}`}>
                              <div className="careers-value-icon">
                                <Icon size={20} />
                              </div>
                              <EditableText
                                editing={isLiveEditing}
                                value={card.title}
                                onChange={(val) => patchDraftValueCard(origIdx, { title: val })}
                                renderDisplay={(val) => <h3 className="text-xl font-bold text-slate-900 m-0">{val}</h3>}
                              />
                              <div className="mt-4">
                                <EditableText
                                  editing={isLiveEditing}
                                  multiline
                                  value={(card.paragraphs || []).join('\n')}
                                  onChange={(val) =>
                                    patchDraftValueCard(origIdx, { paragraphs: val.split('\n') })
                                  }
                                  renderDisplay={(val) => (
                                    <div className="space-y-3 text-sm text-slate-600 leading-relaxed">
                                      {String(val)
                                        .split('\n')
                                        .filter(Boolean)
                                        .map((p, pIdx) => (
                                          <p key={pIdx} className="m-0">
                                            {p}
                                          </p>
                                        ))}
                                    </div>
                                  )}
                                />
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  </div>
                </section>
              )}
            </>
          )}

          {/* ── TEMPLATE 2: EXECUTIVE MINIMAL ── */}
          {templateId === 'minimal' && (
            <>
              <section className="careers-hero--minimal">
                <div className="careers-container max-w-3xl">
                  <span
                    className="careers-pill inline-flex items-center gap-2 px-3.5 py-1 text-xs font-semibold mb-5"
                    style={{ backgroundColor: 'var(--careers-accent-soft)', color: accentHex }}
                  >
                    Careers at {companyName}
                  </span>
                  <EditableText
                    editing={isLiveEditing}
                    multiline
                    value={branding.hero_title}
                    onChange={(val) => patchDraftBranding({ hero_title: val })}
                    renderDisplay={(val) => <h1 className="careers-hero-title">{renderHeroTitleLines(val)}</h1>}
                  />
                  <div className="mt-4 max-w-2xl mx-auto">
                    <EditableText
                      editing={isLiveEditing}
                      multiline
                      value={branding.hero_subtitle}
                      onChange={(val) => patchDraftBranding({ hero_subtitle: val })}
                      renderDisplay={(val) => <p className="text-base text-slate-600 leading-relaxed m-0">{val}</p>}
                    />
                  </div>
                  {!pageError && (
                    <div className="mt-7 flex items-center justify-center gap-4 flex-wrap">
                      <button
                        type="button"
                        onClick={() => rolesSectionRef.current?.scrollIntoView({ behavior: 'smooth' })}
                        className="careers-hero-cta"
                      >
                        <span>{branding.cta_text || 'See open positions'}</span>
                        <ArrowRight size={15} />
                      </button>
                    </div>
                  )}
                </div>
              </section>

              {branding.show_values_section !== false && (
                <section ref={valuesSectionRef} className="bg-white py-14 border-b border-slate-200">
                  <div className="careers-container">
                    <div className="mb-10 max-w-xl">
                      <EditableText
                        editing={isLiveEditing}
                        value={branding.values_heading}
                        onChange={(val) => patchDraftBranding({ values_heading: val })}
                        renderDisplay={(val) => <h2 className="text-2xl font-bold text-slate-900 m-0">{val}</h2>}
                      />
                      <EditableText
                        editing={isLiveEditing}
                        value={branding.values_subheading}
                        onChange={(val) => patchDraftBranding({ values_subheading: val })}
                        renderDisplay={(val) => <p className="text-sm text-slate-500 mt-1.5 m-0">{val}</p>}
                      />
                    </div>
                    <div className="careers-minimal-values-grid">
                      {valueCards.map((card, idx) => (
                        <div key={idx} className="careers-minimal-value">
                          <EditableText
                            editing={isLiveEditing}
                            value={card.title}
                            onChange={(val) => patchDraftValueCard(idx, { title: val })}
                            renderDisplay={(val) => <h3 className="text-base font-bold text-slate-900 m-0">{val}</h3>}
                          />
                          <div className="mt-2.5">
                            <EditableText
                              editing={isLiveEditing}
                              multiline
                              value={(card.paragraphs || []).join('\n')}
                              onChange={(val) => patchDraftValueCard(idx, { paragraphs: val.split('\n') })}
                              renderDisplay={(val) => (
                                <p className="text-xs text-slate-600 leading-relaxed m-0">
                                  {String(val).replace(/\n+/g, ' ')}
                                </p>
                              )}
                            />
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                </section>
              )}
            </>
          )}

          {/* ── TEMPLATE 3: MODERN TECH GRADIENT ── */}
          {templateId === 'gradient' && (
            <>
              <section className="careers-hero--gradient">
                <div className="careers-container">
                  <div className="max-w-3xl">
                    <span className="careers-pill inline-flex items-center gap-2 px-3 py-1 bg-white/15 border border-white/20 text-white text-xs font-semibold mb-5">
                      <Sparkles size={13} />
                      {companyName} Careers
                    </span>
                    <EditableText
                      editing={isLiveEditing}
                      multiline
                      value={branding.hero_title}
                      onChange={(val) => patchDraftBranding({ hero_title: val })}
                      renderDisplay={(val) => (
                        <h1 className="text-3xl md:text-5xl font-extrabold text-white tracking-tight leading-tight m-0">
                          {renderHeroTitleLines(val)}
                        </h1>
                      )}
                    />
                    <div className="mt-4 max-w-2xl">
                      <EditableText
                        editing={isLiveEditing}
                        multiline
                        value={branding.hero_subtitle}
                        onChange={(val) => patchDraftBranding({ hero_subtitle: val })}
                        renderDisplay={(val) => (
                          <p className="text-base text-white/85 leading-relaxed m-0">{val}</p>
                        )}
                      />
                    </div>
                    {!pageError && (
                      <div className="mt-7 flex items-center gap-4 flex-wrap">
                        <button
                          type="button"
                          onClick={() => rolesSectionRef.current?.scrollIntoView({ behavior: 'smooth' })}
                          className="px-5 py-3 bg-white text-slate-900 hover:bg-slate-100 font-bold text-sm inline-flex items-center gap-2 cursor-pointer"
                        >
                          <span>{branding.cta_text || 'See open positions'}</span>
                          <ArrowRight size={15} />
                        </button>
                        {!loading && (
                          <span className="text-xs text-white/80 font-medium">
                            {jobs.length} open {jobs.length === 1 ? 'role' : 'roles'}
                          </span>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              </section>

              {branding.show_values_section !== false && (
                <section ref={valuesSectionRef} className="bg-white py-14 border-b border-slate-200">
                  <div className="careers-container">
                    <div className="mb-8">
                      <EditableText
                        editing={isLiveEditing}
                        value={branding.values_heading}
                        onChange={(val) => patchDraftBranding({ values_heading: val })}
                        renderDisplay={(val) => <h2 className="text-2xl font-bold text-slate-900 m-0">{val}</h2>}
                      />
                      <EditableText
                        editing={isLiveEditing}
                        value={branding.values_subheading}
                        onChange={(val) => patchDraftBranding({ values_subheading: val })}
                        renderDisplay={(val) => <p className="text-sm text-slate-500 mt-1.5 m-0">{val}</p>}
                      />
                    </div>
                    <div className="careers-outlined-values-grid">
                      {valueCards.map((card, idx) => {
                        const Icon = valueIcons[idx % valueIcons.length];
                        return (
                          <div key={idx} className="careers-value-card careers-value-card--goal p-6">
                            <div className="careers-value-icon">
                              <Icon size={18} />
                            </div>
                            <EditableText
                              editing={isLiveEditing}
                              value={card.title}
                              onChange={(val) => patchDraftValueCard(idx, { title: val })}
                              renderDisplay={(val) => <h3 className="text-lg font-bold text-slate-900 m-0">{val}</h3>}
                            />
                            <div className="mt-2.5">
                              <EditableText
                                editing={isLiveEditing}
                                multiline
                                value={(card.paragraphs || []).join('\n')}
                                onChange={(val) => patchDraftValueCard(idx, { paragraphs: val.split('\n') })}
                                renderDisplay={(val) => (
                                  <p className="text-sm text-slate-600 leading-relaxed m-0">
                                    {String(val).replace(/\n+/g, ' ')}
                                  </p>
                                )}
                              />
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                </section>
              )}
            </>
          )}

          {/* ── TEMPLATE 4: SPLIT STUDIO SHOWCASE ── */}
          {templateId === 'split' && (
            <>
              <section className="careers-hero--split">
                <div className="careers-container careers-hero-grid">
                  <div>
                    <span
                      className="text-xs font-bold uppercase tracking-widest block mb-3 careers-accent-text"
                    >
                      Join {companyName}
                    </span>
                    <EditableText
                      editing={isLiveEditing}
                      multiline
                      value={branding.hero_title}
                      onChange={(val) => patchDraftBranding({ hero_title: val })}
                      renderDisplay={(val) => <h1 className="careers-hero-title">{renderHeroTitleLines(val)}</h1>}
                    />
                    {(branding.hero_accent || isLiveEditing) && (
                      <div className="mt-2">
                        <EditableText
                          editing={isLiveEditing}
                          value={branding.hero_accent}
                          onChange={(val) => patchDraftBranding({ hero_accent: val })}
                          renderDisplay={(val) => <div className="careers-script-accent">{val}</div>}
                        />
                      </div>
                    )}
                    <div className="mt-5">
                      <EditableText
                        editing={isLiveEditing}
                        multiline
                        value={branding.hero_subtitle}
                        onChange={(val) => patchDraftBranding({ hero_subtitle: val })}
                        renderDisplay={(val) => (
                          <p className="text-[15.5px] text-slate-600 leading-relaxed m-0">{val}</p>
                        )}
                      />
                    </div>
                    {!pageError && (
                      <div className="mt-7">
                        <button
                          type="button"
                          onClick={() => rolesSectionRef.current?.scrollIntoView({ behavior: 'smooth' })}
                          className="careers-hero-cta"
                        >
                          <span>{branding.cta_text || 'See open positions'}</span>
                          <ArrowRight size={15} />
                        </button>
                      </div>
                    )}
                  </div>

                  <div className="careers-split-frame">
                    <img src={tile2} alt={`${companyName} team collaboration`} />
                  </div>
                </div>
              </section>

              {branding.show_values_section !== false && (
                <section ref={valuesSectionRef} className="bg-slate-50/70 py-14 border-b border-slate-200">
                  <div className="careers-container">
                    <div className="mb-8">
                      <EditableText
                        editing={isLiveEditing}
                        value={branding.values_heading}
                        onChange={(val) => patchDraftBranding({ values_heading: val })}
                        renderDisplay={(val) => <h2 className="text-2xl font-bold text-slate-900 m-0">{val}</h2>}
                      />
                      <EditableText
                        editing={isLiveEditing}
                        value={branding.values_subheading}
                        onChange={(val) => patchDraftBranding({ values_subheading: val })}
                        renderDisplay={(val) => <p className="text-sm text-slate-500 mt-1.5 m-0">{val}</p>}
                      />
                    </div>
                    <div className="careers-outlined-values-grid">
                      {valueCards.map((card, idx) => (
                        <div key={idx} className="careers-outlined-value">
                          <EditableText
                            editing={isLiveEditing}
                            value={card.title}
                            onChange={(val) => patchDraftValueCard(idx, { title: val })}
                            renderDisplay={(val) => <h3 className="text-lg font-bold text-slate-900 m-0">{val}</h3>}
                          />
                          <div className="mt-2.5">
                            <EditableText
                              editing={isLiveEditing}
                              multiline
                              value={(card.paragraphs || []).join('\n')}
                              onChange={(val) => patchDraftValueCard(idx, { paragraphs: val.split('\n') })}
                              renderDisplay={(val) => (
                                <p className="text-sm text-slate-600 leading-relaxed m-0">
                                  {String(val).replace(/\n+/g, ' ')}
                                </p>
                              )}
                            />
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                </section>
              )}
            </>
          )}

          {/* ── TEMPLATE 5: DIRECT JOB BOARD ── */}
          {templateId === 'board' && (
            <section ref={valuesSectionRef} className="careers-hero--board">
              <div className="careers-container space-y-6">
                <div className="careers-card p-6 md:p-8 flex flex-col md:flex-row md:items-center justify-between gap-6">
                  <div className="max-w-2xl">
                    <EditableText
                      editing={isLiveEditing}
                      multiline
                      value={branding.hero_title}
                      onChange={(val) => patchDraftBranding({ hero_title: val })}
                      renderDisplay={(val) => (
                        <h1 className="text-2xl md:text-3xl font-extrabold text-slate-900 tracking-tight m-0">
                          {renderHeroTitleLines(val)}
                        </h1>
                      )}
                    />
                    <div className="mt-2.5">
                      <EditableText
                        editing={isLiveEditing}
                        multiline
                        value={branding.hero_subtitle}
                        onChange={(val) => patchDraftBranding({ hero_subtitle: val })}
                        renderDisplay={(val) => <p className="text-sm text-slate-600 leading-relaxed m-0">{val}</p>}
                      />
                    </div>
                  </div>

                  {!pageError && (
                    <div className="shrink-0">
                      <button
                        type="button"
                        onClick={() => rolesSectionRef.current?.scrollIntoView({ behavior: 'smooth' })}
                        className="careers-hero-cta"
                      >
                        <span>{branding.cta_text || 'See open positions'}</span>
                        <ArrowRight size={15} />
                      </button>
                    </div>
                  )}
                </div>

                {branding.show_values_section !== false && (
                  <div className="careers-board-values-strip">
                    {valueCards.map((card, idx) => (
                      <div key={idx} className="bg-white border border-slate-200 rounded-xl p-4">
                        <EditableText
                          editing={isLiveEditing}
                          value={card.title}
                          onChange={(val) => patchDraftValueCard(idx, { title: val })}
                          renderDisplay={(val) => <div className="text-sm font-bold text-slate-900">{val}</div>}
                        />
                        <div className="mt-1.5">
                          <EditableText
                            editing={isLiveEditing}
                            multiline
                            value={(card.paragraphs || []).join('\n')}
                            onChange={(val) => patchDraftValueCard(idx, { paragraphs: val.split('\n') })}
                            renderDisplay={(val) => (
                              <p className="text-xs text-slate-500 leading-relaxed m-0 line-clamp-3">
                                {String(val).replace(/\n+/g, ' ')}
                              </p>
                            )}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </section>
          )}
        </>
      )}

      {/* Open Positions Section (Rendered in all 5 templates + ?embed=1 mode) */}
      <main ref={rolesSectionRef} className="careers-jobs-section">
        <div className="careers-container">
          <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
            <div>
              <h2 className="text-2xl md:text-3xl font-bold text-slate-900 tracking-tight">Open positions</h2>
              <p className="text-sm text-slate-500 mt-1.5">
                {isEmbed
                  ? `Explore live openings at ${companyName} and apply directly with your resume.`
                  : 'Find the role that fits your experience and upload your resume to apply directly.'}
              </p>
            </div>
            {isEmbed && branding.show_powered_by !== false && (
              <span className="text-[11px] text-slate-400 font-medium">
                Powered by <strong className="text-slate-600">Phygitron 360</strong>
              </span>
            )}
          </div>

          {/* Search + Filter Row */}
          {!pageError && (
            <div className="mb-6">
              <div className="careers-search-row">
                <div className="careers-search-box">
                  <Search
                    size={16}
                    style={{
                      position: 'absolute',
                      left: '14px',
                      top: '50%',
                      transform: 'translateY(-50%)',
                      color: '#94a3b8',
                      pointerEvents: 'none',
                    }}
                  />
                  <input
                    type="text"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="Search by job title, skill, or qualification..."
                    className="careers-search-input"
                  />
                  {searchQuery && (
                    <button
                      type="button"
                      onClick={() => setSearchQuery('')}
                      aria-label="Clear search"
                      style={{
                        position: 'absolute',
                        right: '10px',
                        top: '50%',
                        transform: 'translateY(-50%)',
                        padding: '4px',
                        color: '#94a3b8',
                        background: 'transparent',
                        border: 'none',
                        cursor: 'pointer',
                      }}
                    >
                      <X size={15} />
                    </button>
                  )}
                </div>

                <select
                  aria-label="Filter by experience level"
                  value={expFilter}
                  onChange={(e) => setExpFilter(e.target.value)}
                  style={{
                    height: '44px',
                    minWidth: '180px',
                    padding: '0 14px',
                    background: '#ffffff',
                    border: '1px solid #cbd5e1',
                    color: '#0f172a',
                    fontSize: '14px',
                    fontWeight: 500,
                    cursor: 'pointer',
                  }}
                >
                  <option value="all">All Experience Levels</option>
                  <option value="entry">0 – 2 years</option>
                  <option value="mid">3 – 5 years</option>
                  <option value="senior">6+ years</option>
                </select>
              </div>
            </div>
          )}

          {/* Unavailable / 404 State */}
          {pageError && (
            <div className="careers-card p-10 text-center max-w-lg mx-auto">
              <div className="w-11 h-11 rounded-xl bg-red-50 text-red-600 flex items-center justify-center mx-auto mb-4">
                <AlertCircle size={22} />
              </div>
              <h3 className="text-lg font-bold text-slate-900">Careers Portal Unavailable</h3>
              <p className="text-sm text-slate-600 mt-1.5">{pageError}</p>
            </div>
          )}

          {/* Intake disabled notice */}
          {!loading && !pageError && !intakeEnabled && (
            <div className="mb-6 bg-amber-50 border border-amber-200 rounded-xl p-4 flex items-start gap-3 text-sm text-amber-900">
              <AlertCircle size={18} className="text-amber-600 shrink-0 mt-0.5" />
              <div>
                <span className="font-semibold">Online applications are currently paused.</span>{' '}
                You can browse open roles below; please contact the recruitment team directly to apply.
              </div>
            </div>
          )}

          {/* Loading Skeleton */}
          {loading && (
            <div className="space-y-4">
              {[1, 2].map((n) => (
                <div key={n} className="careers-card p-6 space-y-3 animate-pulse">
                  <div className="h-5 w-1/3 bg-slate-200 rounded" />
                  <div className="h-4 w-1/2 bg-slate-100 rounded" />
                  <div className="h-4 w-4/5 bg-slate-100 rounded" />
                </div>
              ))}
            </div>
          )}

          {/* Role List */}
          {!loading && !pageError && (
            <>
              <div className="careers-toolbar mb-5">
                <div className="text-xs font-medium text-slate-500">
                  Showing <span className="font-bold text-slate-900">{filteredJobs.length}</span> of{' '}
                  <span className="font-bold text-slate-900">{jobs.length}</span> open{' '}
                  {jobs.length === 1 ? 'position' : 'positions'}
                </div>

                {(searchQuery || expFilter !== 'all') && (
                  <button
                    type="button"
                    onClick={() => {
                      setSearchQuery('');
                      setExpFilter('all');
                    }}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-slate-600 hover:text-slate-900 bg-white border border-slate-200 hover:border-slate-300 cursor-pointer"
                  >
                    <RotateCcw size={12} />
                    <span>Reset Filters</span>
                  </button>
                )}
              </div>

              {jobs.length === 0 ? (
                <div className="careers-card p-12 text-center">
                  <div
                    className="w-11 h-11 rounded-xl flex items-center justify-center mx-auto mb-4 careers-accent-text"
                    style={{ backgroundColor: 'var(--careers-accent-soft)' }}
                  >
                    <Briefcase size={20} />
                  </div>
                  <h3 className="text-base font-bold text-slate-900">No open positions right now</h3>
                  <p className="text-sm text-slate-500 mt-1.5 max-w-md mx-auto">
                    {companyName} has no published openings at the moment. Please check back soon.
                  </p>
                </div>
              ) : filteredJobs.length === 0 ? (
                <div className="careers-card p-10 text-center">
                  <Search size={22} className="mx-auto text-slate-400 mb-3" />
                  <h3 className="text-base font-bold text-slate-900">No matching roles found</h3>
                  <p className="text-sm text-slate-500 mt-1">
                    Try adjusting your search keywords or experience filter.
                  </p>
                  <button
                    type="button"
                    onClick={() => {
                      setSearchQuery('');
                      setExpFilter('all');
                    }}
                    className="careers-accent-btn mt-4 px-4 py-2 text-xs font-semibold cursor-pointer"
                  >
                    Clear Filters
                  </button>
                </div>
              ) : (
                <div className={rolesContainerClass}>
                  {filteredJobs.map((job) => {
                    const skills = Array.isArray(job.required_skills) ? job.required_skills : [];
                    const edus = Array.isArray(job.education_requirements) ? job.education_requirements : [];
                    const posted = formatPostedDate(job.created_at);

                    return (
                      <article key={job.id} className="careers-card p-6 md:p-7 flex flex-col justify-between">
                        <div>
                          <div className="careers-role-header">
                            <div className="min-w-0 flex-1">
                              <div className="flex items-center gap-2.5 flex-wrap">
                                <h3 className="text-xl font-bold text-slate-900 leading-snug">{job.title}</h3>
                                <span className="careers-pill inline-flex items-center gap-1.5 px-2.5 py-0.5 text-[11px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
                                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                                  Open
                                </span>
                              </div>

                              <div className="flex flex-wrap items-center gap-x-5 gap-y-2 mt-2.5 text-xs font-medium text-slate-600">
                                <span className="inline-flex items-center gap-1.5">
                                  <Clock size={14} className="careers-accent-text" />
                                  {Number(job.min_experience) > 0
                                    ? `${job.min_experience}+ yrs experience`
                                    : 'Experience flexible'}
                                </span>
                                {edus.length > 0 && (
                                  <span className="inline-flex items-center gap-1.5">
                                    <GraduationCap size={14} className="careers-accent-text" />
                                    {edus.slice(0, 3).join(' / ')}
                                    {edus.length > 3 ? ` +${edus.length - 3}` : ''}
                                  </span>
                                )}
                                {posted && (
                                  <span className="inline-flex items-center gap-1.5 text-slate-500">
                                    <Calendar size={14} className="text-slate-400" />
                                    Posted {posted}
                                  </span>
                                )}
                              </div>
                            </div>

                            {templateId !== 'gradient' && templateId !== 'board' && (
                              <div className="careers-role-actions">
                                <button
                                  type="button"
                                  onClick={() => setDetailRole(job)}
                                  className="px-4 py-2.5 border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 font-semibold text-sm inline-flex items-center justify-center gap-1.5 transition-colors cursor-pointer"
                                >
                                  <span>View Role</span>
                                  <ChevronRight size={15} />
                                </button>
                                <button
                                  type="button"
                                  onClick={() => openApplyModal(job)}
                                  className="careers-accent-btn px-5 py-2.5 font-semibold text-sm inline-flex items-center justify-center gap-1.5 shadow-2xs cursor-pointer"
                                >
                                  <span>Apply</span>
                                  <ArrowRight size={15} />
                                </button>
                              </div>
                            )}
                          </div>

                          {job.description && (
                            <p className="text-sm text-slate-600 mt-4 leading-relaxed line-clamp-2 whitespace-pre-line">
                              {job.description}
                            </p>
                          )}

                          {skills.length > 0 && (
                            <div className="mt-4 pt-4 border-t border-slate-100 flex flex-wrap items-center gap-2">
                              <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 mr-1">
                                Skills:
                              </span>
                              {skills.slice(0, 6).map((s, idx) => {
                                const name = formatSkillName(s);
                                const level = formatSkillLevel(s);
                                if (!name) return null;
                                return (
                                  <span
                                    key={idx}
                                    className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md border text-xs font-medium ${skillBadgeStyle(level)}`}
                                  >
                                    <span>{name}</span>
                                    {level === 'critical' && (
                                      <span className="text-[10px] font-bold uppercase careers-accent-text">Must</span>
                                    )}
                                  </span>
                                );
                              })}
                              {skills.length > 6 && (
                                <button
                                  type="button"
                                  onClick={() => setDetailRole(job)}
                                  className="px-2.5 py-1 bg-slate-50 hover:bg-slate-100 border border-slate-200 text-xs font-medium text-slate-600 cursor-pointer"
                                >
                                  +{skills.length - 6} more
                                </button>
                              )}
                            </div>
                          )}
                        </div>

                        {(templateId === 'gradient' || templateId === 'board') && (
                          <div className="mt-5 pt-4 border-t border-slate-100 flex items-center gap-3">
                            <button
                              type="button"
                              onClick={() => setDetailRole(job)}
                              className="flex-1 px-4 py-2.5 border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 font-semibold text-sm inline-flex items-center justify-center gap-1.5 transition-colors cursor-pointer"
                            >
                              <span>View Role</span>
                              <ChevronRight size={15} />
                            </button>
                            <button
                              type="button"
                              onClick={() => openApplyModal(job)}
                              className="careers-accent-btn flex-1 px-5 py-2.5 font-semibold text-sm inline-flex items-center justify-center gap-1.5 shadow-2xs cursor-pointer"
                            >
                              <span>Apply</span>
                              <ArrowRight size={15} />
                            </button>
                          </div>
                        )}
                      </article>
                    );
                  })}
                </div>
              )}
            </>
          )}
        </div>
      </main>

      {/* Role Details Modal */}
      {detailRole && (
        <div
          className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4"
          onClick={() => setDetailRole(null)}
        >
          <section
            role="dialog"
            aria-modal="true"
            aria-label={detailRole.title}
            className="careers-modal bg-white shadow-2xl border border-slate-200 w-full max-w-2xl max-h-[88vh] flex flex-col overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div
              className="px-6 py-5 border-b border-slate-200 flex items-start justify-between gap-4"
              style={{ backgroundColor: 'var(--careers-accent-soft)' }}
            >
              <div>
                <div className="text-xs font-semibold uppercase tracking-wider careers-accent-text">
                  {companyName} · Open Role
                </div>
                <h2 className="text-2xl font-bold text-slate-900 mt-1">{detailRole.title}</h2>
                <div className="flex flex-wrap items-center gap-4 mt-2.5 text-xs font-medium text-slate-600">
                  <span className="inline-flex items-center gap-1.5">
                    <Clock size={14} className="careers-accent-text" />
                    {Number(detailRole.min_experience) > 0
                      ? `${detailRole.min_experience}+ years experience`
                      : 'Experience flexible'}
                  </span>
                  {Array.isArray(detailRole.education_requirements) && detailRole.education_requirements.length > 0 && (
                    <span className="inline-flex items-center gap-1.5">
                      <GraduationCap size={14} className="careers-accent-text" />
                      {detailRole.education_requirements.join(' / ')}
                    </span>
                  )}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setDetailRole(null)}
                aria-label="Close role details"
                className="p-2 text-slate-400 hover:text-slate-700 hover:bg-white cursor-pointer"
              >
                <X size={18} />
              </button>
            </div>

            <div className="p-6 overflow-y-auto space-y-6">
              {Array.isArray(detailRole.required_skills) && detailRole.required_skills.length > 0 && (
                <div>
                  <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 mb-3">
                    Skills &amp; Competencies
                  </h3>
                  <div className="flex flex-wrap gap-2">
                    {detailRole.required_skills.map((s, idx) => {
                      const name = formatSkillName(s);
                      const level = formatSkillLevel(s);
                      if (!name) return null;
                      return (
                        <span
                          key={idx}
                          className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border text-xs font-semibold ${skillBadgeStyle(level)}`}
                        >
                          <span>{name}</span>
                          <span className="text-[10px] uppercase opacity-75">({level})</span>
                        </span>
                      );
                    })}
                  </div>
                </div>
              )}

              <div>
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 mb-2">Role Description</h3>
                <div className="text-sm text-slate-700 leading-relaxed whitespace-pre-wrap bg-slate-50 border border-slate-200 rounded-xl p-4">
                  {detailRole.description || 'No additional description provided.'}
                </div>
              </div>
            </div>

            <div className="px-6 py-4 border-t border-slate-200 bg-slate-50 flex items-center justify-end gap-3">
              <button
                type="button"
                onClick={() => setDetailRole(null)}
                className="px-4 py-2.5 border border-slate-300 bg-white text-slate-700 text-sm font-semibold hover:bg-slate-100 cursor-pointer"
              >
                Close
              </button>
              <button
                type="button"
                onClick={() => openApplyModal(detailRole)}
                className="careers-accent-btn px-5 py-2.5 text-sm font-semibold inline-flex items-center gap-2 shadow-2xs cursor-pointer"
              >
                <span>Apply for this Role</span>
                <ArrowRight size={16} />
              </button>
            </div>
          </section>
        </div>
      )}

      {/* Resume-Only Application Modal */}
      {applyRole && (
        <div
          className="fixed inset-0 z-50 bg-slate-900/55 backdrop-blur-xs flex items-center justify-center p-4"
          onClick={closeApplyModal}
        >
          <section
            role="dialog"
            aria-modal="true"
            aria-label={`Apply for ${applyRole.title}`}
            className="careers-modal bg-white shadow-2xl border border-slate-200 w-full max-w-lg max-h-[90vh] flex flex-col overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div
              className="px-6 py-5 border-b border-slate-200 flex items-start justify-between gap-4"
              style={{ backgroundColor: 'var(--careers-accent-soft)' }}
            >
              <div>
                <div className="text-xs font-bold uppercase tracking-wider careers-accent-text">Apply · {companyName}</div>
                <h2 className="text-xl font-bold text-slate-900 mt-1">{applyRole.title}</h2>
                <div className="flex flex-wrap items-center gap-2 mt-1.5 text-xs text-slate-600">
                  <span>
                    {Number(applyRole.min_experience) > 0
                      ? `${applyRole.min_experience}+ yrs min. experience`
                      : 'Experience flexible'}
                  </span>
                  {Array.isArray(applyRole.education_requirements) && applyRole.education_requirements.length > 0 && (
                    <span>· {applyRole.education_requirements.join(' / ')}</span>
                  )}
                </div>
              </div>
              <button
                type="button"
                onClick={closeApplyModal}
                disabled={submitting}
                aria-label="Close application modal"
                className="p-2 text-slate-400 hover:text-slate-700 hover:bg-white cursor-pointer disabled:opacity-50"
              >
                <X size={18} />
              </button>
            </div>

            <form onSubmit={handleSubmitApplication} className="p-6 overflow-y-auto space-y-5">
              {!intakeEnabled && (
                <div className="p-3.5 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-900 flex items-start gap-2.5">
                  <AlertCircle size={16} className="text-amber-600 shrink-0 mt-0.5" />
                  <span>Online application intake is currently disabled for this portal.</span>
                </div>
              )}

              {modalError && (
                <div
                  role="alert"
                  className="p-3.5 rounded-xl bg-red-50 border border-red-200 text-sm text-red-800 flex items-start gap-2.5"
                >
                  <AlertCircle size={18} className="text-red-600 shrink-0 mt-0.5" />
                  <span>{modalError}</span>
                </div>
              )}

              <div>
                <div className="flex items-center justify-between mb-2">
                  <label className="text-sm font-semibold text-slate-800">
                    1. Upload Your Resume <span className="text-red-500">*</span>
                  </label>
                  <span className="text-xs text-slate-400">PDF, DOCX, or TXT · Max 5 MB</span>
                </div>

                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".pdf,.docx,.txt"
                  style={{ display: 'none' }}
                  onChange={(e) => validateAndSelectFile(e.target.files?.[0])}
                />

                {!file ? (
                  <div
                    onDragOver={(e) => {
                      e.preventDefault();
                      setDragActive(true);
                    }}
                    onDragLeave={() => setDragActive(false)}
                    onDrop={(e) => {
                      e.preventDefault();
                      setDragActive(false);
                      validateAndSelectFile(e.dataTransfer.files?.[0]);
                    }}
                    onClick={() => fileInputRef.current?.click()}
                    className={`border-2 border-dashed rounded-xl p-7 text-center cursor-pointer transition-colors ${
                      dragActive
                        ? 'border-violet-500 bg-violet-50/70'
                        : 'border-slate-300 bg-slate-50/60 hover:border-violet-400 hover:bg-violet-50/30'
                    }`}
                  >
                    <div
                      className="w-11 h-11 rounded-xl flex items-center justify-center mx-auto mb-3 careers-accent-text"
                      style={{ backgroundColor: 'var(--careers-accent-soft)' }}
                    >
                      <Upload size={20} />
                    </div>
                    <p className="text-sm font-semibold text-slate-800">Click to select resume or drag and drop</p>
                    <p className="text-xs text-slate-500 mt-1">
                      Contact details, skills, education, and experience are automatically extracted from your resume.
                    </p>
                  </div>
                ) : (
                  <div
                    className="border rounded-xl p-4 flex items-center justify-between gap-3"
                    style={{
                      backgroundColor: 'var(--careers-accent-soft)',
                      borderColor: 'var(--careers-accent-border)',
                    }}
                  >
                    <div className="flex items-center gap-3 min-w-0">
                      <div className="w-10 h-10 rounded-lg bg-white flex items-center justify-center shrink-0 careers-accent-text">
                        <FileText size={18} />
                      </div>
                      <div className="min-w-0">
                        <div className="text-sm font-semibold text-slate-900 truncate">{file.name}</div>
                        <div className="text-xs text-slate-500">{formatFileSize(file.size)} · Ready to submit</div>
                      </div>
                    </div>

                    <button
                      type="button"
                      disabled={submitting}
                      onClick={() => {
                        setFile(null);
                        if (fileInputRef.current) fileInputRef.current.value = '';
                      }}
                      aria-label="Remove resume file"
                      className="p-2 text-slate-400 hover:text-red-600 hover:bg-white cursor-pointer shrink-0"
                    >
                      <X size={16} />
                    </button>
                  </div>
                )}
              </div>

              <div>
                <div className="text-sm font-semibold text-slate-800 mb-2">
                  2. Application Consent <span className="text-red-500">*</span>
                </div>
                <label className="flex items-start gap-3 p-4 rounded-xl bg-slate-50 border border-slate-200 cursor-pointer">
                  <input
                    required
                    type="checkbox"
                    checked={consent}
                    onChange={(e) => setConsent(e.target.checked)}
                    className="mt-0.5 w-4 h-4 border-slate-300 text-violet-700 focus:ring-violet-500 cursor-pointer shrink-0"
                  />
                  <div className="text-xs text-slate-600 leading-relaxed">
                    <span className="font-semibold text-slate-800 inline-flex items-center gap-1 mr-1">
                      <ShieldCheck size={13} className="careers-accent-text" />
                      Privacy &amp; Processing Consent:
                    </span>
                    I consent to {companyName} storing and processing my resume for recruitment evaluation, including automated skill parsing and role matching.
                  </div>
                </label>
              </div>

              <div className="pt-3 flex items-center justify-end gap-3 border-t border-slate-100">
                <button
                  type="button"
                  disabled={submitting}
                  onClick={closeApplyModal}
                  className="px-4 py-2.5 border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 text-sm font-semibold cursor-pointer disabled:opacity-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={submitting || !file || !consent || !intakeEnabled}
                  className="careers-accent-btn px-6 py-2.5 text-sm font-semibold inline-flex items-center gap-2 shadow-2xs disabled:opacity-50 cursor-pointer"
                >
                  {submitting ? <Loader2 size={16} className="animate-spin" /> : <CheckCircle2 size={16} />}
                  <span>{submitting ? 'Submitting Application...' : 'Submit Application'}</span>
                </button>
              </div>
            </form>
          </section>
        </div>
      )}

      {/* Submission Confirmation Modal */}
      {submittedApplication && (
        <div
          className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4"
          onClick={() => setSubmittedApplication(null)}
        >
          <section
            role="dialog"
            aria-modal="true"
            aria-label="Application Received"
            className="careers-modal bg-white shadow-2xl border border-slate-200 w-full max-w-md p-7 text-center"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="w-14 h-14 rounded-2xl bg-emerald-50 border border-emerald-200 text-emerald-600 flex items-center justify-center mx-auto mb-4">
              <CheckCircle2 size={28} />
            </div>
            <h2 className="text-2xl font-bold text-slate-900">Application Received</h2>
            <p className="text-sm text-slate-600 mt-2 leading-relaxed">
              Your application for{' '}
              <span className="font-semibold careers-accent-text">{submittedApplication.roleTitle}</span> at {companyName} has been submitted.
            </p>
            <div className="mt-4 p-3.5 rounded-xl bg-slate-50 border border-slate-200 text-xs text-slate-600">
              Submitted resume: <span className="font-semibold text-slate-800">{submittedApplication.fileName}</span>. Our recruitment team will review your profile and reach out regarding next steps.
            </div>
            <button
              type="button"
              onClick={() => setSubmittedApplication(null)}
              className="careers-accent-btn mt-6 w-full py-3 text-sm font-semibold cursor-pointer"
            >
              Browse More Roles
            </button>
          </section>
        </div>
      )}

      {/* Footer (hidden in ?embed=1 mode) */}
      {!isEmbed && (
        <footer className="border-t border-slate-200 bg-white mt-auto">
          <div className="careers-container careers-toolbar py-6 text-xs text-slate-500">
            <span>© {new Date().getFullYear()} {companyName}. Equal opportunity employer.</span>
            {branding.show_powered_by !== false && (
              <span>
                Powered by <strong className="text-slate-700">Phygitron 360 · Talent Central</strong>
              </span>
            )}
          </div>
        </footer>
      )}

      {/* Subtle Floating Live-Edit Launcher (visible ONLY to authorized tenant HR/Admin when not editing) */}
      {canLiveEdit && !isLiveEditing && (
        <button
          type="button"
          onClick={enterEditMode}
          style={{ position: 'fixed', bottom: '20px', right: '20px', zIndex: 42 }}
          className="careers-pill px-4 py-2.5 bg-slate-900 hover:bg-slate-800 text-white text-xs font-bold shadow-xl border border-white/15 inline-flex items-center gap-2 cursor-pointer"
        >
          <Paintbrush size={14} />
          <span>Edit Careers Page Live</span>
        </button>
      )}
    </div>
  );
}
