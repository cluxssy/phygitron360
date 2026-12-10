import React, { useState, useEffect, useCallback, useRef, useMemo } from 'react';
import {
  Search, Upload, Trash2, MapPin, Zap, Database, Shield,
  CheckSquare, Loader2, Download, X, AlertTriangle, Mail,
  ArrowUpRight, Plus, Send, Star, Filter, Users, ChevronDown,
  RefreshCw, Briefcase, Clock, CheckCircle, UserCheck,
  TrendingUp, PieChart, Activity, Edit, XCircle, UserPlus,
  FileText, Award, User, Calendar, Building, MapPin as MapPinIcon,
  Briefcase as BriefcaseIcon, Mail as MailIcon, Phone, ExternalLink,
  ChevronRight, ChevronLeft, ChevronsLeft, ChevronsRight, BarChart, Users as UsersIcon, CheckCircle as CheckCircleIcon,
  Clock as ClockIcon, XCircle as XCircleIcon, AlertCircle,
  Archive, Pause, Play, Folder, Tag, Check, FileSpreadsheet, Copy, Globe, Code2, Paintbrush
} from 'lucide-react';
import { toast } from 'react-hot-toast';
import { useLocation, useNavigate, Link } from 'react-router-dom';
import { useAuth } from '../../../core/auth/AuthContext';
import CandidateDrawer from './CandidateDrawer';
import OfferApprovals from './OfferApprovals';
import ActiveCandidates from './ActiveCandidates';
import InviteStatus from './InviteStatus';
import ResumeRepo from './ResumeRepo';
import SkillsForecast from './SkillsForecast';
import TalentCentralSettings from './TalentCentralSettings';
import CandidateReportModal from '../components/CandidateReportModal';
import RoleDetailsModal from '../components/RoleDetailsModal';
import JobImportModal from '../components/JobImportModal';

import "../../../styles/light-theme-override.css";
import logo from "../../../assets/phy360.png";
import ewandzLogo from "../../../assets/EWANDZ.png";
import bellIcon from "../../../assets/bell.png";
import logoutIcon from "../../../assets/exit.png";
import { getHubTabs } from "../../../core/navigation/hubTabs";
import {
  MAX_FILE_SIZE,
  isNonNegativeNumber,
  validateFile,
} from '../../../core/utils/validators';

// ── Import Notification Context ──
import { useNotifications } from '../../../core/context/NotificationContext';
import useEscapeClose from '../../../core/hooks/useEscapeClose';
import useTabListKeyNav from '../../../core/hooks/useTabListKeyNav';
import { P } from '../../../core/permissions';
import { getInitials } from '../../../core/utils/nameHelpers';
import api from '../../../core/api/axios';
import axios from 'axios';

const SCORE_COLOR = (s) => {
  if (!s && s !== 0) return 'text-gray-400 bg-gray-50 border-gray-200';
  if (s >= 80) return 'text-emerald-600 bg-emerald-50 border-emerald-200';
  if (s >= 50) return 'text-amber-700 bg-amber-50 border-amber-200';
  return 'text-rose-600 bg-rose-50 border-rose-200';
};

const STATUS_STYLE = {
  active:      'bg-emerald-50 text-emerald-700 border-emerald-200',
  favourite:   'bg-purple-50 text-purple-700 border-purple-200',
  invited:     'bg-indigo-50 text-indigo-700 border-indigo-200',
  hired:       'bg-blue-50 text-blue-700 border-blue-200',
  rejected:    'bg-rose-50 text-rose-700 border-rose-200',
  new:         'bg-gray-50 text-gray-700 border-gray-200',
  archived:    'bg-gray-100 text-gray-600 border-gray-200',
};

// ── Professional tag color schemes (one color per role) ──
const TAG_COLORS = [
  { bg: 'bg-purple-50', text: 'text-purple-700', border: 'border-purple-200', dot: 'bg-purple-500' },
  { bg: 'bg-blue-50', text: 'text-blue-700', border: 'border-blue-200', dot: 'bg-blue-500' },
  { bg: 'bg-emerald-50', text: 'text-emerald-700', border: 'border-emerald-200', dot: 'bg-emerald-500' },
  { bg: 'bg-amber-50', text: 'text-amber-700', border: 'border-amber-200', dot: 'bg-amber-500' },
  { bg: 'bg-rose-50', text: 'text-rose-700', border: 'border-rose-200', dot: 'bg-rose-500' },
  { bg: 'bg-indigo-50', text: 'text-indigo-700', border: 'border-indigo-200', dot: 'bg-indigo-500' },
  { bg: 'bg-cyan-50', text: 'text-cyan-700', border: 'border-cyan-200', dot: 'bg-cyan-500' },
  { bg: 'bg-violet-50', text: 'text-violet-700', border: 'border-violet-200', dot: 'bg-violet-500' },
];

const DEGREES = ['B.Tech','M.Tech','B.E.','M.E.','B.Sc','M.Sc','BCA','MCA','BBA','MBA','B.Com','M.Com','PhD','Diploma'];
const DEFAULT_SOURCE_SETTINGS_FALLBACK = {
  scoring: {
    critical: { enabled: true, weight: 35 },
    required: { enabled: true, weight: 25 },
    preferred: { enabled: true, weight: 10 },
    education: { enabled: true, weight: 15 },
    experience: { enabled: true, weight: 15 },
  },
  education_options: DEGREES,
  auto_apply_role_filters: true,
};
const UPLOAD_MONTH_OPTIONS = [
  { value: 1, label: 'January' },
  { value: 2, label: 'February' },
  { value: 3, label: 'March' },
  { value: 4, label: 'April' },
  { value: 5, label: 'May' },
  { value: 6, label: 'June' },
  { value: 7, label: 'July' },
  { value: 8, label: 'August' },
  { value: 9, label: 'September' },
  { value: 10, label: 'October' },
  { value: 11, label: 'November' },
  { value: 12, label: 'December' },
];
const UPLOAD_DAY_OPTIONS = Array.from({ length: 31 }, (_, i) => ({
  value: i + 1,
  label: String(i + 1).padStart(2, '0'),
}));
const initFilters = { pool: 'all', location: '', min_exp: 0, exp_range: '', exp_ranges: [], education: [], intake_sources: [], uploaded_from: '', uploaded_until: '', upload_time: [], upload_years: [], upload_months: [], upload_days: [], tag: '', tags: [], sort_by: 'newest', role_id: '', limit: 20 };


const InlineEmailEditor = ({ candidate, fetchCandidates }) => {
  const [isEditing, setIsEditing] = useState(false);
  const [email, setEmail] = useState(candidate.email || '');
  const [loading, setLoading] = useState(false);
  
  const handleSave = async (e) => {
    e.stopPropagation();
    if (!email.trim() || email === candidate.email) {
      setIsEditing(false);
      return;
    }
    try {
      setLoading(true);
      // PUT API call to update the candidate email
      // We will need to have a candidate update endpoint. Does it exist? Let's assume it does or we will update it.
      await api.put(`/source/candidates/${candidate.id}`, { email });
      setIsEditing(false);
      fetchCandidates();
    } catch (err) {
      console.error(err);
      alert('Failed to update email');
    } finally {
      setLoading(false);
    }
  };
  
  if (isEditing) {
    return (
      <div className="flex items-center gap-1" onClick={e => e.stopPropagation()}>
        <input 
          autoFocus
          className="text-xs border border-gray-300 rounded px-1 py-0.5 w-32"
          value={email}
          onChange={e => setEmail(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter') handleSave(e); if (e.key === 'Escape') setIsEditing(false); }}
        />
        <button onClick={handleSave} disabled={loading} className="text-green-600 hover:text-green-700">✓</button>
        <button onClick={() => setIsEditing(false)} className="text-red-500 hover:text-red-600">✕</button>
      </div>
    );
  }
  
  return (
    <div className="flex items-center gap-1 group/email">
      <p className="text-xs text-gray-500 truncate">{candidate.email}</p>
      <button 
        onClick={(e) => { e.stopPropagation(); setIsEditing(true); }}
        className="opacity-0 group-hover/email:opacity-100 text-gray-400 hover:text-purple-600 p-0.5"
      >
        ✎
      </button>
    </div>
  );
};


const MultiSelectDropdown = ({ 
  options = [], 
  selected = [], 
  onChange, 
  label, 
  placeholder = "Select...", 
  emptyText = "No options found", 
  widthClass = "w-44",
  searchable = false,
  searchPlaceholder = "Search..."
}) => {
  const [isOpen, setIsOpen] = useState(false);
  const [searchTerm, setSearchTerm] = useState('');
  const dropdownRef = useRef(null);
  const searchInputRef = useRef(null);

  useEffect(() => {
    const handleClickOutside = (event) => {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target)) {
        setIsOpen(false);
        setSearchTerm('');
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  useEffect(() => {
    if (isOpen && searchable && searchInputRef.current) {
      setTimeout(() => searchInputRef.current?.focus(), 50);
    }
    if (!isOpen) {
      setSearchTerm('');
    }
  }, [isOpen, searchable]);

  const filteredOptions = useMemo(() => {
    if (!searchable || !searchTerm.trim()) return options;
    const term = searchTerm.toLowerCase();
    return options.filter(opt =>
      (opt.label || '').toLowerCase().includes(term) ||
      (opt.value || '').toLowerCase().includes(term)
    );
  }, [options, searchable, searchTerm]);

  return (
    <div className={`relative ${widthClass.includes('w-full') ? 'w-full' : ''}`} ref={dropdownRef}>
      <button 
        type="button"
        onClick={() => setIsOpen(!isOpen)}
        className={`bg-white border border-gray-200 rounded-xl px-4 py-2.5 text-sm text-gray-700 outline-none focus:border-purple-400 transition-colors ${widthClass} flex justify-between items-center text-left cursor-pointer`}
      >
        <span className="truncate pr-2">
          {selected.length === 0 
            ? <span className="text-gray-400">{placeholder}</span> 
            : selected.length === 1 
              ? (options.find(o => 
                  o.value === selected[0] || 
                  (o.value.startsWith('job:') && selected[0] === o.value.slice(4)) ||
                  (o.value.startsWith('manual:') && selected[0] === o.value.slice(7))
                )?.label || selected[0]) 
              : `${selected.length} Selected`}
        </span>
        <ChevronDown size={14} className="text-gray-400 shrink-0" />
      </button>
      
      {isOpen && (
        <div className={`absolute z-50 mt-1 ${widthClass.includes('w-full') ? 'w-full left-0 right-0' : 'min-w-[220px] w-max max-w-xs'} bg-white border border-gray-200 rounded-xl shadow-lg max-h-60 overflow-y-auto custom-scrollbar p-2`}>
          {searchable && (
            <div className="p-1 border-b border-gray-100 mb-1.5" onClick={(e) => e.stopPropagation()}>
              <div className="flex items-center gap-2 px-2.5 py-1.5 bg-gray-50 rounded-lg border border-gray-200 focus-within:border-purple-400">
                <Search size={13} className="text-gray-400 shrink-0" />
                <input
                  ref={searchInputRef}
                  type="text"
                  className="bg-transparent text-xs text-gray-700 placeholder-gray-400 outline-none w-full"
                  placeholder={searchPlaceholder}
                  value={searchTerm}
                  onChange={(e) => setSearchTerm(e.target.value)}
                />
                {searchTerm && (
                  <button
                    type="button"
                    onClick={() => setSearchTerm('')}
                    className="text-gray-400 hover:text-gray-600 cursor-pointer"
                  >
                    <X size={12} />
                  </button>
                )}
              </div>
            </div>
          )}

          <button type="button" className="text-xs text-purple-700 px-2 py-1" onClick={() => onChange([])}>All / clear selection</button>
          {filteredOptions.length === 0 ? (
            <div className="text-xs text-gray-400 py-3 text-center">
              {searchTerm ? `No matches for "${searchTerm}"` : emptyText}
            </div>
          ) : (
            filteredOptions.map(opt => {
              const isChecked = selected.some(v => 
                v === opt.value || 
                (opt.value.startsWith('job:') && v === opt.value.slice(4)) ||
                (opt.value.startsWith('manual:') && v === opt.value.slice(7))
              );
              return (
                <label key={opt.value} className="flex items-center gap-2 cursor-pointer hover:bg-gray-50 px-2 py-1.5 rounded transition-colors">
                  <input 
                    type="checkbox" 
                    className="w-4 h-4 rounded border-gray-300 text-purple-600 focus:ring-purple-500 cursor-pointer"
                    checked={isChecked}
                    onChange={(e) => {
                      const rawVal = opt.value.startsWith('job:') ? opt.value.slice(4) : (opt.value.startsWith('manual:') ? opt.value.slice(7) : '');
                      const newSelected = e.target.checked 
                        ? [...selected, opt.value]
                        : selected.filter(v => v !== opt.value && (!rawVal || v !== rawVal));
                      onChange(newSelected);
                    }}
                  />
                  <span className="text-sm text-gray-700 select-none truncate">{opt.label}</span>
                </label>
              );
            })
          )}

          {selected.length > 0 && (
            <div className="flex justify-between items-center px-2 pt-2 border-t border-gray-100 mt-1 text-[11px] text-gray-500">
              <span>{selected.length} selected</span>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  onChange([]);
                }}
                className="text-purple-600 hover:text-purple-700 font-medium cursor-pointer"
              >
                Clear all
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
};

export default function SourceDashboard() {
  const location = useLocation();
  const navigate = useNavigate();
  const { hasRole } = useAuth();
  const query = new URLSearchParams(location.search);
  const currentTab = query.get('tab') || 'home';

  const { user, hasPermission, logout } = useAuth();
  const displayName = user?.name || user?.email?.split('@')[0] || "User";

  // ── Use Notification Context ──
  const { setShowNotifications } = useNotifications();

  const appModules = getHubTabs({ hasPermission, hasRole });

  // Dynamic role display based on actual user roles
  const getRoleDisplay = () => {
    if (hasRole?.('super_admin')) return 'Super Admin';
    if (hasRole?.('org_admin')) return 'Organization Admin';
    if (hasRole?.('manager')) return 'Manager';
    if (hasRole?.('recruiter')) return 'Recruiter';
    return 'Employee';
  };

  const isCandidate = hasRole('candidate');

  if (!hasPermission(P.MODULE_SOURCE_ACCESS) && !isCandidate) {
    return (
      <div className="flex flex-col items-center justify-center h-full gap-4 text-center bg-gray-50">
        <Shield size={48} className="text-gray-300" />
        <div>
          <h2 className="text-xl font-bold text-gray-800">Access Restricted</h2>
          <p className="text-sm text-gray-500 mt-1">You do not have access to this module.</p>
        </div>
      </div>
    );
  }

  if (isCandidate) {
    return (
      <div className="max-w-4xl mx-auto space-y-6 p-6 bg-gray-50 min-h-screen">
        <div className="bg-white rounded-2xl p-8 border border-purple-100 shadow-sm relative overflow-hidden">
          <div className="absolute top-0 right-0 w-32 h-32 bg-purple-50 rounded-full blur-2xl opacity-50"></div>
          <p className="text-xs font-medium text-purple-600 mb-2">CANDIDATE PORTAL</p>
          <h1 className="text-3xl font-bold text-gray-800">Application Status</h1>
          
          <div className="mt-6 flex items-center gap-4">
            <div className="w-14 h-14 rounded-xl bg-purple-100 border border-purple-200 flex items-center justify-center text-purple-700 font-bold text-xl">
              {user?.name?.[0] || 'C'}
            </div>
            <div>
              <p className="text-lg font-semibold text-gray-800">{user?.name}</p>
              <p className="text-sm text-gray-500 mt-0.5">Identity Verified • Application Processing</p>
            </div>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <div className="bg-white rounded-2xl p-6 border border-gray-100 shadow-sm">
            <h3 className="text-sm font-semibold text-gray-700 mb-4 flex items-center gap-2">
               <Activity size={16} className="text-purple-600" /> Active Candidates
            </h3>
            <div className="space-y-3">
               <div className="p-4 rounded-xl bg-gray-50 border border-gray-100 flex justify-between items-center">
                  <div>
                    <p className="text-sm font-medium text-gray-800">Resume Screening</p>
                    <p className="text-xs text-gray-500 mt-0.5">Stage 1</p>
                  </div>
                  <CheckCircleIcon className="text-emerald-500" size={18} />
               </div>
               <div className="p-4 rounded-xl bg-purple-50 border border-purple-200 flex justify-between items-center">
                  <div>
                    <p className="text-sm font-medium text-purple-700">Pre-Employment Assessment</p>
                    <p className="text-xs text-purple-600 mt-0.5">Stage 2 • Action Required</p>
                  </div>
                  <button onClick={() => navigate('/verify')} className="px-4 py-2 bg-purple-600 text-white text-xs font-semibold rounded-lg hover:bg-purple-700 transition-colors">
                    Start
                  </button>
               </div>
               <div className="p-4 rounded-xl bg-gray-50 border border-gray-100 flex justify-between items-center opacity-50">
                  <div>
                    <p className="text-sm font-medium text-gray-600">Technical Interview</p>
                    <p className="text-xs text-gray-400 mt-0.5">Stage 3</p>
                  </div>
                  <div className="w-5 h-5 rounded-full border-2 border-gray-300" />
               </div>
            </div>
          </div>

          <div className="bg-white rounded-2xl p-6 border border-gray-100 shadow-sm">
            <h3 className="text-sm font-semibold text-gray-700 mb-4 flex items-center gap-2">
               <Database size={16} className="text-purple-600" /> My Profile
            </h3>
            <p className="text-sm text-gray-500 leading-relaxed mb-4">
              Your profile is being reviewed to find matching opportunities. Ensure your skills are current for the best matches.
            </p>
            <div className="space-y-3">
               <div className="flex justify-between text-sm font-medium text-gray-600">
                  <span>Compatibility Score</span>
                  <span className="text-purple-600">Searching...</span>
               </div>
               <div className="h-2 w-full bg-gray-100 rounded-full overflow-hidden">
                  <div className="h-full bg-purple-300 w-1/3 animate-pulse"></div>
               </div>
            </div>
          </div>
        </div>
      </div>
    );
  }

  const [candidates, setCandidates] = useState([]);
  const [totalCandidates, setTotalCandidates] = useState(0);
  const [jobRoles, setJobRoles] = useState([]);
  const [loading, setLoading] = useState(true);
  const [filters, setFilters] = useState(initFilters);
  const [appliedFilters, setAppliedFilters] = useState(initFilters);
  const [showFilters, setShowFilters] = useState(true);
  const [selectedIds, setSelectedIds] = useState(new Set());
  const [drawerCandidate, setDrawerCandidate] = useState(null);
  
  const fileRef = useRef(null);
  const folderRef = useRef(null);

  // Search state
  const [searchTerm, setSearchTerm] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [searchBreakdown, setSearchBreakdown] = useState(null);

  // Debounce search input for backend search
  useEffect(() => {
    const handler = setTimeout(() => {
      setDebouncedSearch(searchTerm);
    }, 300);
    return () => clearTimeout(handler);
  }, [searchTerm]);

  // Directory Pagination State
  const [dirPage, setDirPage] = useState(1);
  const [dirPageSize, setDirPageSize] = useState(50);

  // Activity feed state
  const [activities, setActivities] = useState([]);
  const [loadingActivities, setLoadingActivities] = useState(false);

  // Pending offer approvals KPI state
  const [pendingOffersCount, setPendingOffersCount] = useState(0);

  // Modals
  const [showUpload, setShowUpload] = useState(false);
  const [showNewRole, setShowNewRole] = useState(false);
  const [showJobImport, setShowJobImport] = useState(false);
  const [showInvite, setShowInvite] = useState(false);
  const [showScore, setShowScore] = useState(false);
  const [autoRanking, setAutoRanking] = useState(false);

  // Invite-status tab: role selector
  const [inviteStatusRoleId, setInviteStatusRoleId] = useState('');
  const [showInviteStatus, setShowInviteStatus] = useState(false);
  const [showReportModal, setShowReportModal] = useState(false);
  const [viewingRole, setViewingRole] = useState(null);

  // Filter helpers - repository folders & tenant settings
  const [repoFolders, setRepoFolders] = useState([]);
  const [sourceSettings, setSourceSettings] = useState(DEFAULT_SOURCE_SETTINGS_FALLBACK);
  const [sourceSettingsDefaults, setSourceSettingsDefaults] = useState(DEFAULT_SOURCE_SETTINGS_FALLBACK);

  const fetchSourceSettings = useCallback(async () => {
    try {
      const r = await fetch('/api/source/settings', { credentials: 'include' });
      const d = await r.json();
      if (r.ok && d.success && d.data) {
        setSourceSettings(d.data);
        if (d.defaults) setSourceSettingsDefaults(d.defaults);
      }
    } catch {
      /* silent */
    }
  }, []);

  const educationCatalog = useMemo(() => (
    Array.isArray(sourceSettings?.education_options) ? sourceSettings.education_options : DEGREES
  ), [sourceSettings]);

  const currentRoleTitle = useMemo(() => {
    if (!appliedFilters.role_id) return '';
    const r = jobRoles.find(j => String(j.id) === String(appliedFilters.role_id));
    return r ? r.title : '';
  }, [appliedFilters.role_id, jobRoles]);

  const fetchRepoFolders = useCallback(async () => {
    try {
      const r = await fetch('/api/source/candidates/repository/folders', { credentials: 'include' });
      const d = await r.json();
      if (r.ok && d.success && Array.isArray(d.data)) {
        setRepoFolders(d.data);
      }
    } catch {
      /* silent */
    }
  }, []);

  const uploadDateOptions = useMemo(() => repoFolders.map(f => ({
    value: f.id,
    label: f.label || f.id
  })), [repoFolders]);

  const uploadYearOptions = useMemo(() => {
    const years = new Set();
    repoFolders.forEach(f => {
      if (f.year) {
        years.add(Number(f.year));
      } else {
        const m = String(f.id || '').match(/^(\d{4})-/);
        if (m) years.add(parseInt(m[1], 10));
      }
    });
    return Array.from(years)
      .filter(y => !Number.isNaN(y))
      .sort((a, b) => b - a)
      .map(y => ({ value: y, label: String(y) }));
  }, [repoFolders]);

  const handleTabKeyNav = useTabListKeyNav();

  // Form states
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [isDragging, setIsDragging] = useState(false);
  const [bulkJobId, setBulkJobId] = useState(null);
  const [bulkJobProgress, setBulkJobProgress] = useState(null);
  const [bulkUploadTriggered, setBulkUploadTriggered] = useState(false);
  const [pendingArchives, setPendingArchives] = useState([]);
  const [processingArchive, setProcessingArchive] = useState(false);
  const [newRole, setNewRole] = useState({ title: '', description: '', min_experience: 0, education_requirements: [], required_skills: [] });
  const [selectedJobRoleIds, setSelectedJobRoleIds] = useState(new Set());
  const [isDeletingJobRoles, setIsDeletingJobRoles] = useState(false);
  const [availableTags, setAvailableTags] = useState([]);

  // Job Role titles set for fast distinguishing between job role tags & manual tags
  const jobRoleTitlesSet = useMemo(() => {
    const s = new Set();
    if (Array.isArray(jobRoles)) {
      jobRoles.forEach(r => {
        if (r.title) s.add(r.title.trim().toLowerCase());
      });
    }
    return s;
  }, [jobRoles]);

  const isJobTag = useCallback((tagName) => {
    if (!tagName) return false;
    return jobRoleTitlesSet.has(tagName.trim().toLowerCase());
  }, [jobRoleTitlesSet]);

  // Tags strictly derived from active Job Roles
  const jobRoleTagOptions = useMemo(() => {
    if (!Array.isArray(jobRoles)) return [];
    const titles = jobRoles
      .map(r => (r.title || '').trim())
      .filter(Boolean);
    const unique = Array.from(new Set(titles));
    return unique.map(title => ({
      value: title,
      label: title
    }));
  }, [jobRoles]);

  const tagOptions = useMemo(() => [
    { value: '__untagged__', label: 'General Pool (Untagged)' },
    ...(Array.isArray(availableTags) ? availableTags.map(t => {
      const tagLabel = t?.name || t?.tag || (typeof t === 'string' ? t : '');
      if (!tagLabel || tagLabel === '__untagged__' || tagLabel.toLowerCase() === 'general pool') return null;
      const isJob = t?.type === 'job' || (!t?.type && isJobTag(tagLabel));
      return {
        value: (isJob ? 'job:' : 'manual:') + tagLabel,
        label: isJob ? `💼 [Role] ${tagLabel} (${t?.count ?? 0} CVs)` : `🏷️ [Tag] ${tagLabel} (${t?.count ?? 0} CVs)`
      };
    }).filter(Boolean) : [])
  ], [availableTags, isJobTag]);

  const [showBulkTagModal, setShowBulkTagModal] = useState(false);
  const [bulkTagAction, setBulkTagAction] = useState('add');
  const [bulkTagInput, setBulkTagInput] = useState('');
  const [bulkSelectedTags, setBulkSelectedTags] = useState([]);
  const [bulkTagging, setBulkTagging] = useState(false);

  // ── Upload with Tag Prompt states (Upload tab & Quick Upload) ──
  const quickUploadFileRef = useRef(null);
  const [stagedUploadFiles, setStagedUploadFiles] = useState([]);
  const [showUploadTagModal, setShowUploadTagModal] = useState(false);
  const [uploadSelectedJobTags, setUploadSelectedJobTags] = useState([]);
  const [uploadSelectedManualTags, setUploadSelectedManualTags] = useState([]);
  const [uploadTargetMonth, setUploadTargetMonth] = useState('');
  const [uploadCustomTagInput, setUploadCustomTagInput] = useState('');
  const [bulkCustomTagInput, setBulkCustomTagInput] = useState('');
  const [uploadTagFromFolders, setUploadTagFromFolders] = useState(true);
  const [uploadFolderTagMode, setUploadFolderTagMode] = useState('manual'); // 'manual' | 'job'

  const handleAddUploadCustomTag = () => {
    const tag = uploadCustomTagInput.trim();
    if (!tag) return;
    if (!uploadSelectedManualTags.some(t => t.toLowerCase() === tag.toLowerCase())) {
      setUploadSelectedManualTags(prev => [...prev, tag]);
    }
    setUploadCustomTagInput('');
  };

  const handleRemoveUploadJobTag = (tagToRemove) => {
    setUploadSelectedJobTags(prev => prev.filter(t => t.toLowerCase() !== tagToRemove.toLowerCase()));
  };

  const handleRemoveUploadManualTag = (tagToRemove) => {
    setUploadSelectedManualTags(prev => prev.filter(t => t.toLowerCase() !== tagToRemove.toLowerCase()));
  };

  const handleCancelUploadTagModal = () => {
    setShowUploadTagModal(false);
    setStagedUploadFiles([]);
    setUploadSelectedJobTags([]);
    setUploadSelectedManualTags([]);
    setUploadTargetMonth('');
    setUploadCustomTagInput('');
  };
  const [newSkillInput, setNewSkillInput] = useState({ name: '', level: 'required' });
  const [editingSkillIdx, setEditingSkillIdx] = useState(null);
  const [editingSkillName, setEditingSkillName] = useState('');
  const [scoreStatus, setScoreStatus] = useState({});
  const [inviteForm, setInviteForm] = useState({
    role_id: '',
    templateType: 'prebuilt',
    subject: '',
    custom_body: '',
  });
  const [scoreRoleId, setScoreRoleId] = useState('');
  const [scoring, setScoring] = useState(false);

  // ── Data fetching ──────────────────────────────────────────────────────────
  const fetchJobRoles = useCallback(async () => {
    try {
      const r = await fetch('/api/source/job-roles', { credentials: 'include' });
      const d = await r.json();
      setJobRoles(d.data || []);
    } catch { /* silent */ }
  }, []);

  const fetchAvailableTags = useCallback(async () => {
    try {
      const r = await fetch('/api/source/candidates/tags', { credentials: 'include' });
      if (!r.ok) return;
      const d = await r.json();
      const tagsList = Array.isArray(d.data?.tags) 
        ? d.data.tags 
        : (Array.isArray(d.data) ? d.data : []);
      setAvailableTags(tagsList);
    } catch { /* silent */ }
  }, []);

  const getJobRoleCandidateCount = useCallback((role) => {
    if (!role) return 0;
    // 1. Direct candidate_count from API
    if (typeof role.candidate_count === 'number') {
      return role.candidate_count;
    }
    const roleTitle = (role.title || '').trim().toLowerCase();
    if (!roleTitle) return 0;

    // 2. Lookup in availableTags (from /api/source/candidates/tags)
    const tagMatch = availableTags.find(t => {
      const name = (t?.name || t?.tag || (typeof t === 'string' ? t : '')).trim().toLowerCase();
      return name === roleTitle;
    });
    if (tagMatch && typeof tagMatch.count === 'number') {
      return tagMatch.count;
    }

    // 3. Fallback: match in loaded candidates array
    if (Array.isArray(candidates) && candidates.length > 0) {
      return candidates.filter(c =>
        (Array.isArray(c.tags) && c.tags.some(t => (t || '').trim().toLowerCase() === roleTitle)) ||
        c.role_id === role.id
      ).length;
    }

    return 0;
  }, [availableTags, candidates]);

  const candidateSearchRequest = useRef(null);
  useEffect(() => () => candidateSearchRequest.current?.abort(), []);
  const fetchCandidates = useCallback(async (customSearch, page) => {
    candidateSearchRequest.current?.abort();
    const controller = new AbortController();
    candidateSearchRequest.current = controller;
    setLoading(true);
    try {
      const activeSearch = typeof customSearch === 'string' ? customSearch : (typeof debouncedSearch === 'string' ? debouncedSearch : '');
      const currentPage = typeof page === 'number' ? page : dirPage;
      const params = new URLSearchParams();
      if (appliedFilters.pool !== 'all') params.set('pool', appliedFilters.pool);
      if (appliedFilters.location) params.set('location', appliedFilters.location);
      if (appliedFilters.min_exp > 0) params.set('min_exp', appliedFilters.min_exp);
      if (appliedFilters.exp_range) params.set('exp_range', appliedFilters.exp_range);
      (appliedFilters.exp_ranges || []).forEach(x => params.append('exp_ranges', x));
      (appliedFilters.intake_sources || []).forEach(x => params.append('intake_sources', x));
      (appliedFilters.education || []).forEach(x => params.append('education', x));
      if (appliedFilters.uploaded_from) params.set('uploaded_from', appliedFilters.uploaded_from + 'T00:00:00');
      if (appliedFilters.uploaded_until) {
        const next = new Date(appliedFilters.uploaded_until + 'T00:00:00Z');
        next.setUTCDate(next.getUTCDate() + 1);
        params.set('uploaded_until', next.toISOString().slice(0, 19));
      }
      if (appliedFilters.upload_time && appliedFilters.upload_time.length > 0) {
        appliedFilters.upload_time.forEach(time => params.append('upload_time', time));
      }
      (appliedFilters.upload_years || []).forEach(y => params.append('upload_years', y));
      (appliedFilters.upload_months || []).forEach(m => params.append('upload_months', m));
      (appliedFilters.upload_days || []).forEach(d => params.append('upload_days', d));
      if (appliedFilters.tags && appliedFilters.tags.length > 0) {
        appliedFilters.tags.forEach(t => params.append('tags', t));
      } else if (appliedFilters.tag) {
        params.set('tag', appliedFilters.tag);
      }
      params.set('sort_by', appliedFilters.sort_by);
      if (appliedFilters.role_id) {
        params.set('role_id', appliedFilters.role_id);
        params.set('limit', appliedFilters.limit || 50);
      } else {
        params.set('limit', dirPageSize === 'all' ? 500 : Number(dirPageSize));
        if (currentPage > 1) {
          params.set('offset', (currentPage - 1) * Number(dirPageSize));
        }
      }
      if (activeSearch && activeSearch.trim()) {
        params.set('search', activeSearch.trim());
      }

      const r = await fetch(`/api/source/candidates/search?${params}`, { credentials: 'include', signal: controller.signal });
      if (!r.ok) {
        throw new Error(`HTTP ${r.status}`);
      }
      const d = await r.json();
      if (controller.signal.aborted) return;
      setCandidates(d.data || []);
      setTotalCandidates(d.total_count ?? (d.data || []).length);
      setSearchBreakdown(d.query_breakdown || null);
    } catch (err) {
      if (controller.signal.aborted) return;
      console.error('Failed to load candidates:', err);
      toast.error('Failed to load candidates');
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, [appliedFilters, debouncedSearch, dirPage, dirPageSize]);

  const fetchActivities = useCallback(async () => {
    setLoadingActivities(true);
    try {
      const r = await fetch('/api/source/candidates/activity?limit=10', { credentials: 'include' });
      const d = await r.json();
      if (r.ok && d.success) {
        setActivities(d.data || []);
      }
    } catch { /* silent */ }
    finally { setLoadingActivities(false); }
  }, []);

  // Fetches the count of offers awaiting approval, used by the "Pending Offer Approvals" KPI card.
  // Adjust the endpoint/path below to match whatever your backend actually exposes
  // (check OfferApprovals.jsx — it likely already calls the real endpoint for this data).
  const fetchPendingOffers = useCallback(async () => {
      try {
        const r = await fetch('/api/source/offers?status=pending', { credentials: 'include' });
        const d = await r.json();
        if (r.ok) {
          setPendingOffersCount((d.data || []).length);
        }
      } catch { /* silent */ }
    }, []);

  useEffect(() => { 
    fetchJobRoles(); 
    fetchRepoFolders();
    fetchAvailableTags();
    fetchSourceSettings();
  }, [fetchJobRoles, fetchRepoFolders, fetchAvailableTags, fetchSourceSettings]);
  useEffect(() => { fetchCandidates(); }, [fetchCandidates]);

  useEffect(() => {
    if (currentTab === 'directory') {
      fetchRepoFolders();
      fetchSourceSettings();
    } else if (currentTab === 'jobs' || currentTab === 'home') {
      fetchJobRoles();
      fetchAvailableTags();
      fetchSourceSettings();
    } else if (currentTab === 'settings') {
      fetchSourceSettings();
    }
  }, [currentTab, fetchRepoFolders, fetchJobRoles, fetchAvailableTags, fetchSourceSettings]);

  // ── Prevent Accidental Tab Closure During Upload ───────────────────────────
  useEffect(() => {
    const handleBeforeUnload = (e) => {
      if (uploading) {
        e.preventDefault();
        e.returnValue = '';
      }
    };
    window.addEventListener('beforeunload', handleBeforeUnload);
    return () => window.removeEventListener('beforeunload', handleBeforeUnload);
  }, [uploading]);

  useEffect(() => {
    if (currentTab === 'home') {
      fetchActivities();
      fetchPendingOffers();
    }
  }, [currentTab, fetchActivities, fetchPendingOffers]);


  // Restore active bulk upload job on mount and listen for new jobs
  useEffect(() => {
    const fetchActiveJobOnMount = async () => {
      try {
        const res = await fetch('/api/source/candidates/bulk-upload/active', { credentials: 'include' });
        const data = await res.json();
        if (res.ok && data.success) {
          if (data.pending_archives && Array.isArray(data.pending_archives)) {
            setPendingArchives(data.pending_archives);
          }
          if (data.data && data.data.job) {
            setBulkJobId(data.data.job.id);
            setBulkJobProgress(data.data);
            setBulkUploadTriggered(true);
          }
        }
      } catch (err) {
        console.error('Failed to fetch active bulk upload job', err);
      }
    };
    fetchActiveJobOnMount();

    const handleJobStarted = (e) => {
      if (e.detail?.jobId) {
        setBulkJobId(e.detail.jobId);
        setBulkJobProgress(null);
        setBulkUploadTriggered(true);
      }
    };
    window.addEventListener('bulk-job-started', handleJobStarted);
    return () => window.removeEventListener('bulk-job-started', handleJobStarted);
  }, []);

  useEffect(() => {
    if (currentTab === 'upload') {
      const checkPending = async () => {
        try {
          const res = await fetch('/api/source/candidates/bulk-upload/active', { credentials: 'include' });
          const data = await res.json();
          if (res.ok && data.success) {
            if (data.pending_archives && Array.isArray(data.pending_archives)) {
              setPendingArchives(data.pending_archives);
            }
            if (data.data && data.data.job) {
              setBulkJobId(data.data.job.id);
              setBulkJobProgress(data.data);
              setBulkUploadTriggered(true);
            }
          }
        } catch (_) {}
      };
      checkPending();
    }
  }, [currentTab]);

  const fetchActiveJob = useCallback(async () => {
    if (!bulkJobId) return;
    try {
      const r = await fetch(`/api/source/candidates/bulk-upload/${bulkJobId}`, { credentials: 'include' });
      if (r.status === 404) {
        setBulkJobId(null);
        setBulkJobProgress(null);
        setBulkUploadTriggered(false);
        return;
      }
      const d = await r.json();
      if (r.ok && d.success) {
        setBulkJobProgress(d.data);
      }
    } catch (err) {
      console.error('Failed to refresh active bulk upload job', err);
    }
  }, [bulkJobId]);

  // Poll bulk upload progress
  useEffect(() => {
    if (!bulkJobId) return;

    let stopped = false;
    let timer;
    const fetchProgress = async () => {
      if (stopped) return;
      if (document.hidden) { timer = setTimeout(fetchProgress, 10000); return; }
      try {
        const r = await fetch(`/api/source/candidates/bulk-upload/${bulkJobId}`, { credentials: 'include' });
        if (r.status === 404) {
          setBulkJobId(null);
          setBulkJobProgress(null);
          setBulkUploadTriggered(false);
          return;
        }
        const d = await r.json();
        if (r.ok && d.success) {
          setBulkJobProgress(d.data);
          const stats = d.data.items_stats || [];
          const totalProcessed = stats
            .filter(s => s.status !== 'pending' && s.status !== 'processing')
            .reduce((acc, curr) => acc + curr.count, 0);
          const job = d.data.job;

          if (job && (job.status === 'cancelled' || job.status === 'failed' || (job.total_files > 0 && totalProcessed >= job.total_files))) {
             setBulkJobId(null);
             setBulkJobProgress(null);
             if (bulkUploadTriggered && (job.status === 'completed' || (job.total_files > 0 && totalProcessed >= job.total_files))) {
                 toast.success('Bulk processing complete');
                 fetchCandidates();
             }
             setBulkUploadTriggered(false);
             return;
          }
        }
      } catch (err) {
        console.error('Polling error', err);
      } finally {
        if (!stopped) timer = setTimeout(fetchProgress, 5000);
      }
    };

    fetchProgress();
    return () => { stopped = true; clearTimeout(timer); };
  }, [bulkJobId, bulkUploadTriggered, fetchCandidates, currentTab]);

  // ── Filter candidates client-side ──
  // Candidates are already filtered, semantically searched, and paginated by the backend API.
  const filteredCandidates = useMemo(() => {
    return candidates;
  }, [candidates]);

  // Reset Directory pagination on search or filter change
  useEffect(() => {
    setDirPage(1);
  }, [debouncedSearch, filters]);

  // When page changes (not reset to 1), re-fetch from server
  useEffect(() => {
    if (!filters.role_id) {
      fetchCandidates(undefined, dirPage);
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dirPage]);

  const totalDirPages = useMemo(() => {
    if (dirPageSize === 'all') return 1;
    return Math.max(1, Math.ceil(totalCandidates / Number(dirPageSize)));
  }, [totalCandidates, dirPageSize]);

  // For server-side pagination (no role_id): backend already returned the right slice,
  // so paginatedCandidates = filteredCandidates (which is the backend result).
  // For role_id mode: still paginate client-side since scores are all fetched at once.
  const paginatedCandidates = useMemo(() => {
    if (filters.role_id) {
      if (dirPageSize === 'all') return filteredCandidates;
      const size = Number(dirPageSize);
      const start = (dirPage - 1) * size;
      return filteredCandidates.slice(start, start + size);
    }
    return filteredCandidates; // server already paginated
  }, [filteredCandidates, dirPage, dirPageSize, filters.role_id]);

  // ── Selection helpers ──────────────────────────────────────────────────────
  const toggle = (id) => setSelectedIds(prev => {
    const s = new Set(prev);
    s.has(id) ? s.delete(id) : s.add(id);
    return s;
  });
  const allSelected = filteredCandidates.length > 0 && filteredCandidates.every(c => selectedIds.has(c.id));
  
  const toggleAll = () => {
    if (allSelected) {
      setSelectedIds(prev => {
        const next = new Set(prev);
        filteredCandidates.forEach(c => next.delete(c.id));
        return next;
      });
    } else {
      setSelectedIds(prev => {
        const next = new Set(prev);
        filteredCandidates.forEach(c => next.add(c.id));
        return next;
      });
    }
  };
  const clearSel = () => setSelectedIds(new Set());

  // ── Upload ─────────────────────────────────────────────────────────────────
  
  const handleBulkUploadDirect = async (filesArray, overrideDate = null, tagsOrLegacy = null, maybeTags = null, options = {}) => {
    if (!filesArray || filesArray.length === 0) return;

    let tags = null;
    let uploadOptions = {};

    if (Array.isArray(maybeTags) || (typeof maybeTags === 'string' && maybeTags)) {
      tags = maybeTags;
    } else if (maybeTags && typeof maybeTags === 'object') {
      uploadOptions = maybeTags;
    }

    if (!tags && (Array.isArray(tagsOrLegacy) || typeof tagsOrLegacy === 'string')) {
      tags = tagsOrLegacy;
    }

    if (options && typeof options === 'object') {
      uploadOptions = { ...uploadOptions, ...options };
    }

    const tagFromFolders = uploadOptions.tagFromFolders ?? uploadTagFromFolders;
    const folderTagMode = uploadOptions.folderTagMode ?? uploadFolderTagMode;

    setUploading(true);
    setUploadProgress(0);
    const validExtensions = ['.pdf', '.doc', '.docx', '.txt', '.zip'];
    let validFiles = [];
    let invalidFiles = [];

    for (let i = 0; i < filesArray.length; i++) {
      const file = filesArray[i];

      if (file.size < 1024) {
        invalidFiles.push(`${file.name} (too small)`);
        continue;
      }

      const ext = '.' + file.name.split('.').pop().toLowerCase();
      if (!validExtensions.includes(ext)) {
        invalidFiles.push(`${file.name} (unsupported format)`);
        continue;
      }

      validFiles.push(file);
    }

    if (invalidFiles.length > 0) {
      toast.error(`Skipped ${invalidFiles.length} invalid file(s).`);
    }

    if (validFiles.length === 0) {
      toast.error('No valid files found.');
      setUploading(false);
      return;
    }

    const parsedTags = Array.isArray(tags) ? tags : (tags ? [tags] : []);
    const manualTags = uploadOptions.manualTags || uploadOptions.manual_tags || [];
    const parsedManualTags = Array.isArray(manualTags) ? manualTags : (manualTags ? [manualTags] : []);

    try {
      // Separate archives / large files (which stream directly to S3 to bypass proxy limits) from standard files
      // When running on localhost, bypass S3 presigned checks and upload directly to local disk
      const isLocalHost = typeof window !== 'undefined' && (
        window.location.hostname === 'localhost' ||
        window.location.hostname === '127.0.0.1' ||
        window.location.hostname.endsWith('.local')
      );
      const archivesOrLarge = isLocalHost ? [] : validFiles.filter(f => f.name.toLowerCase().endsWith('.zip') || f.size > 35 * 1024 * 1024);
      const standardFiles = isLocalHost ? [...validFiles] : validFiles.filter(f => !f.name.toLowerCase().endsWith('.zip') && f.size <= 35 * 1024 * 1024);

      // ── Path 1: Archives and Large Files Direct Cloud Upload ──
      for (let i = 0; i < archivesOrLarge.length; i++) {
        const largeFile = archivesOrLarge[i];
        try {
          const presignedRes = await api.post('/source/candidates/bulk-upload/request-presigned', {
            filename: largeFile.name,
            filesize: largeFile.size,
            override_date: overrideDate,
            tags: parsedTags,
            manual_tags: parsedManualTags,
            tag_from_folders: tagFromFolders,
            folder_tag_mode: folderTagMode
          });

          if (presignedRes.data?.data?.direct_upload && presignedRes.data.data.upload_url) {
            const { job_id, upload_url, s3_key } = presignedRes.data.data;
            setBulkUploadTriggered(true);
            setBulkJobId(job_id);
            setBulkJobProgress(null);

            // Upload directly to DigitalOcean Spaces via clean native XHR (explicitly without credentials to satisfy S3 CORS)
            await new Promise((resolve, reject) => {
              const xhr = new XMLHttpRequest();
              xhr.withCredentials = false;
              xhr.open('PUT', upload_url, true);
              xhr.setRequestHeader('Content-Type', 'application/octet-stream');
              xhr.upload.onprogress = (progressEvent) => {
                if (progressEvent.lengthComputable) {
                  const percentComplete = Math.round((progressEvent.loaded / progressEvent.total) * 100);
                  setUploadProgress(percentComplete);
                }
              };
              xhr.onload = () => {
                if (xhr.status >= 200 && xhr.status < 300) {
                  resolve();
                } else {
                  reject(new Error(`Storage upload failed with status ${xhr.status}: ${xhr.statusText}`));
                }
              };
              xhr.onerror = () => reject(new Error('Network error during cloud storage upload'));
              xhr.send(largeFile);
            });

            // Notify backend that file is completely uploaded to Spaces
            await api.post('/source/candidates/bulk-upload/confirm-archive', {
              job_id,
              s3_key
            });

            toast.success(`Uploaded ${largeFile.name}! Unpacking resumes...`);
            setShowUpload(false);

            try {
              const r = await fetch(`/api/source/candidates/bulk-upload/${job_id}`, { credentials: 'include' });
              const d = await r.json();
              if (r.ok && d.success) setBulkJobProgress(d.data);
            } catch (_) { /* silent */ }
          } else {
            // S3 direct upload not active on server, fall back to standard local multipart upload
            standardFiles.push(largeFile);
          }
        } catch (directErr) {
          if (directErr.response?.status === 400 || largeFile.size > 80 * 1024 * 1024) {
            throw directErr;
          }
          console.warn('[DirectUpload] Spaces direct upload unavailable, falling back to standard upload:', directErr);
          standardFiles.push(largeFile);
        }
      }

      // ── Path 2: Multi-File Chunked Batch Upload (Prevents proxy 413 limit) ──
      if (standardFiles.length > 0) {
        const CHUNK_MAX_SIZE = 35 * 1024 * 1024; // 35 MB safe limit per chunk
        const CHUNK_MAX_COUNT = 25; // 25 files max per chunk
        const batches = [];
        let currentBatch = [];
        let currentBatchSize = 0;

        for (const file of standardFiles) {
          if (currentBatch.length >= CHUNK_MAX_COUNT || (currentBatchSize + file.size > CHUNK_MAX_SIZE && currentBatch.length > 0)) {
            batches.push(currentBatch);
            currentBatch = [];
            currentBatchSize = 0;
          }
          currentBatch.push(file);
          currentBatchSize += file.size;
        }
        if (currentBatch.length > 0) {
          batches.push(currentBatch);
        }

        let activeJobId = null;

        for (let b = 0; b < batches.length; b++) {
          const batchFiles = batches[b];
          const fd = new FormData();

          for (const file of batchFiles) {
            const cleanFile = (typeof window !== 'undefined' && typeof window.File === 'function')
              ? new window.File([file], file.name, { type: file.type })
              : file;
            fd.append('files', cleanFile);
          }

          if (b === 0) {
            if (overrideDate) fd.append('override_date', overrideDate);
            if (parsedTags.length > 0) fd.append('tags', JSON.stringify(parsedTags));
            if (parsedManualTags.length > 0) fd.append('manual_tags', JSON.stringify(parsedManualTags));
            if (tagFromFolders) {
              fd.append('tag_from_folders', 'true');
              fd.append('folder_tag_mode', folderTagMode || 'manual');
            }
          } else if (activeJobId) {
            fd.append('job_id', activeJobId);
          }

          const response = await api.post('/source/candidates/bulk-upload', fd, {
            onUploadProgress: (progressEvent) => {
              if (progressEvent.lengthComputable) {
                const batchFraction = progressEvent.loaded / progressEvent.total;
                const overallPercent = Math.round(((b + batchFraction) / batches.length) * 100);
                setUploadProgress(overallPercent);
              }
            }
          });

          const data = response.data;
          if (b === 0 && data.data?.job_id) {
            activeJobId = data.data.job_id;
            setBulkUploadTriggered(true);
            setBulkJobId(activeJobId);
            setBulkJobProgress(null);

            try {
              const r = await fetch(`/api/source/candidates/bulk-upload/${activeJobId}`, { credentials: 'include' });
              const d = await r.json();
              if (r.ok && d.success) setBulkJobProgress(d.data);
            } catch (_) { /* silent */ }
          }
        }

        toast.success(
          batches.length > 1 
            ? `Queued ${standardFiles.length} file(s) across ${batches.length} batch(es) for processing!` 
            : `Queued ${standardFiles.length} file(s) for processing!`
        );
        setShowUpload(false);
      }
    } catch (err) {
      if (err.response?.status === 413) {
        toast.error('Upload payload exceeded network proxy limit (413). Please upload files in smaller batches or as a ZIP file.');
        return;
      }
      const detail = err.response?.data?.detail || err?.message || 'Unknown';
      // Auto-recover: if blocked by an active job, reconnect to its progress
      if (err.response?.status === 400 && detail.includes('bulk upload')) {
        try {
          const res = await fetch('/api/source/candidates/bulk-upload/active', { credentials: 'include' });
          const data = await res.json();
          if (res.ok && data.success && data.data?.job) {
            const activeId = data.data.job.id;
            setBulkJobId(activeId);
            setBulkJobProgress(data.data);
            setBulkUploadTriggered(true);
            toast((t) => (
              <div className="flex items-center justify-between gap-3 w-full">
                <span className="text-xs text-gray-800 font-medium">A previous upload is active. Reconnected to its progress.</span>
                <button
                  onClick={async (e) => {
                    e.stopPropagation();
                    toast.dismiss(t.id);
                    await handleCancelQueue(activeId);
                  }}
                  className="px-2.5 py-1 bg-red-600 hover:bg-red-700 text-white rounded-md text-xs font-bold whitespace-nowrap transition-colors shadow-sm cursor-pointer"
                >
                  Cancel Old Job
                </button>
              </div>
            ), { icon: 'ℹ️', duration: 15000 });
          } else {
            // Active job was self-healed by backend — retry the upload
            toast('Previous upload completed. Please try uploading again.', { icon: '✅' });
          }
        } catch (_) {
          toast.error('Upload error: ' + detail);
        }
      } else {
        toast.error('Upload error: ' + detail);
      }
    } finally {
      setUploading(false);
      setUploadProgress(0);
    }
  };

  const handleConfirmUploadWithTags = async () => {
    if (!stagedUploadFiles || stagedUploadFiles.length === 0) return;
    const filesToUpload = [...stagedUploadFiles];
    const jobTagsToAssign = [...uploadSelectedJobTags];
    const manualTagsToAssign = [...uploadSelectedManualTags];
    const targetMonth = uploadTargetMonth || null;
    const tagFromFolders = uploadTagFromFolders;
    const folderTagMode = uploadFolderTagMode;

    setShowUploadTagModal(false);
    setStagedUploadFiles([]);
    setUploadSelectedJobTags([]);
    setUploadSelectedManualTags([]);
    setUploadTargetMonth('');

    await handleBulkUploadDirect(filesToUpload, targetMonth, jobTagsToAssign, null, {
      manualTags: manualTagsToAssign,
      tagFromFolders,
      folderTagMode
    });
  };

  const handleUpload = (e) => {
    e.preventDefault();
    const files = e.dataTransfer ? e.dataTransfer.files : e.target.files;
    if (!files || files.length === 0) return;

    setStagedUploadFiles(Array.from(files));
    setUploadSelectedJobTags([]);
    setUploadSelectedManualTags([]);
    setUploadTargetMonth('');
    setShowUpload(false);
    setShowUploadTagModal(true);

    if (e.target) e.target.value = '';
  };

  const handleDragOver = (e) => {
    e.preventDefault();
    setIsDragging(true);
  };
  const handleDragLeave = (e) => {
    e.preventDefault();
    setIsDragging(false);
  };
  const handleDrop = (e) => {
    e.preventDefault();
    setIsDragging(false);
    handleUpload(e);
  };

  const handleCancelQueue = async (overrideJobId = null) => {
    const validOverride = (typeof overrideJobId === 'string' || typeof overrideJobId === 'number') && !isNaN(Number(overrideJobId))
      ? Number(overrideJobId)
      : null;
    const idToCancel = validOverride || bulkJobId;
    try {
      let r;
      if (idToCancel) {
        r = await fetch(`/api/source/candidates/bulk-upload/${idToCancel}/cancel`, { 
          method: 'POST', 
          credentials: 'include' 
        });
      } else {
        r = await fetch('/api/source/candidates/bulk-upload/active/cancel', { 
          method: 'POST', 
          credentials: 'include' 
        });
      }
      if (r.ok) {
        toast.success('Previous upload canceled. You can upload new files now!');
        setBulkJobId(null);
        setBulkJobProgress(null);
        setBulkUploadTriggered(false);
      } else {
        // Fallback: try global active cancel if specific ID failed
        const fallback = await fetch('/api/source/candidates/bulk-upload/active/cancel', { 
          method: 'POST', 
          credentials: 'include' 
        });
        if (fallback.ok) {
          toast.success('Upload queue cleared. You can upload new files now!');
          setBulkJobId(null);
          setBulkJobProgress(null);
          setBulkUploadTriggered(false);
        } else {
          const errJson = await fallback.json().catch(() => ({}));
          toast.error(errJson.detail || 'Failed to cancel queue');
        }
      }
    } catch (err) {
      toast.error('Error canceling queue: ' + (err.message || 'Network error'));
    }
  };

  const handlePauseQueue = async () => {
    if (!bulkJobId) return;
    try {
      const r = await fetch(`/api/source/candidates/bulk-upload/${bulkJobId}/pause`, { 
        method: 'POST', 
        credentials: 'include' 
      });
      if (r.ok) {
        toast.success('Queue paused successfully');
        fetchActiveJob();
      } else {
        toast.error('Failed to pause queue');
      }
    } catch {
      toast.error('Error pausing queue');
    }
  };

  const handleResumeQueue = async () => {
    if (!bulkJobId) return;
    try {
      const r = await fetch(`/api/source/candidates/bulk-upload/${bulkJobId}/resume`, { 
        method: 'POST', 
        credentials: 'include' 
      });
      if (r.ok) {
        toast.success('Queue resumed successfully');
        fetchActiveJob();
      } else {
        toast.error('Failed to resume queue');
      }
    } catch {
      toast.error('Error resuming queue');
    }
  };

  const handleRetryFailed = async () => {
    if (!bulkJobId) return;
    try {
      const r = await fetch(`/api/source/candidates/bulk-upload/${bulkJobId}/retry-failed`, { 
        method: 'POST', 
        credentials: 'include' 
      });
      if (r.ok) {
        toast.success('Failed items queued for retry');
        fetchActiveJob();
      } else {
        toast.error('Failed to retry items');
      }
    } catch {
      toast.error('Error retrying items');
    }
  };

  const handleProcessPendingArchive = async (s3Key) => {
    setProcessingArchive(true);
    try {
      const res = await fetch('/api/source/candidates/bulk-upload/process-pending-archive', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ s3_key: s3Key })
      });
      const data = await res.json();
      if (res.ok && data.success) {
        toast.success('Unpacking cloud archive in the background!');
        setPendingArchives(prev => prev.filter(a => a.key !== s3Key));
        if (data.data?.job_id) {
          setBulkJobId(data.data.job_id);
          setBulkJobProgress({ job: { id: data.data.job_id, status: 'extracting', total_files: 0 }, items_stats: [] });
          setBulkUploadTriggered(true);
        }
      } else {
        toast.error(data.error || data.detail || 'Failed to process archive');
      }
    } catch (err) {
      console.error('Failed to process archive', err);
      toast.error('Network error while processing archive');
    } finally {
      setProcessingArchive(false);
    }
  };

  const handleDeletePendingArchive = async (s3Key) => {
    if (!window.confirm('Are you sure you want to discard this uploaded archive from cloud storage?')) return;
    try {
      const res = await fetch('/api/source/candidates/bulk-upload/delete-pending-archive', {
        method: 'DELETE',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ s3_key: s3Key })
      });
      if (res.ok) {
        toast.success('Archive discarded.');
        setPendingArchives(prev => prev.filter(a => a.key !== s3Key));
      } else {
        toast.error('Failed to discard archive');
      }
    } catch (err) {
      console.error('Failed to delete pending archive', err);
      toast.error('Network error');
    }
  };

  // ── Create / Edit job role ────────────────────────────────────────────────────────
  const handleSaveRole = async (e) => {
    e.preventDefault();
    if (!newRole.title.trim()) return toast.error('Role title is required');
    if (!isNonNegativeNumber(newRole.min_experience)) return toast.error('Minimum experience must be 0 or greater');
    const isEdit = !!newRole.id;
    const url = isEdit ? `/api/source/job-roles/${newRole.id}` : '/api/source/job-roles';
    const method = isEdit ? 'PUT' : 'POST';
    
    const payload = { ...newRole };

    try {
      const r = await fetch(url, {
        method,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (r.ok) {
        toast.success(isEdit ? 'Role updated' : 'Role created');
        setShowNewRole(false);
        setNewRole({ title: '', description: '', min_experience: 0, education_requirements: [], required_skills: [] });
        fetchJobRoles();
      } else { toast.error(`Failed to ${isEdit ? 'update' : 'create'} role`); }
    } catch { toast.error('Error saving role'); }
  };

  const openEditRole = (r) => {
    let parsedSkills = [];
    if (Array.isArray(r.required_skills)) {
      const seen = new Set();
      parsedSkills = [];
      r.required_skills.forEach(s => {
        const skillName = typeof s === 'string' ? s.trim() : (s.skill || s.name || '').trim();
        if (!skillName) return;
        const key = skillName.toLowerCase();
        if (seen.has(key)) return;
        seen.add(key);
        const lvl = typeof s === 'string' ? 'required' : (s.level || 'required').toLowerCase();
        let normalizedLevel = 'required';
        if (lvl === 'critical') {
          normalizedLevel = 'critical';
        } else if (lvl === 'preferred' || lvl === 'optional' || lvl === 'intermediate' || lvl === 'beginner') {
          normalizedLevel = 'preferred';
        } else {
          normalizedLevel = 'required';
        }
        parsedSkills.push({ skill: skillName, level: normalizedLevel });
      });
    }
    setNewRole({
      id: r.id,
      title: r.title,
      description: r.description || '',
      min_experience: r.min_experience || 0,
      education_requirements: r.education_requirements || [],
      careers_published: !!r.careers_published,
      required_skills: parsedSkills,
    });
    setEditingSkillIdx(null);
    setEditingSkillName('');
    setNewSkillInput({ name: '', level: 'required' });
    setShowNewRole(true);
  };

  const deleteJobRole = async (roleId) => {
    if (!window.confirm("Are you sure you want to delete this job role? All AI scores and applications tied to this role will also be deleted, and its tag will be removed from all candidates. This cannot be undone.")) return;
    try {
      const res = await fetch(`/api/source/job-roles/${roleId}`, {
        method: 'DELETE',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include'
      });
      if (res.ok) {
        toast.success('Job role deleted successfully');
        setSelectedJobRoleIds(prev => {
          const next = new Set(prev);
          next.delete(roleId);
          return next;
        });
        fetchJobRoles();
        fetchAvailableTags();
        fetchCandidates();
      } else {
        const errData = await res.json().catch(() => ({}));
        toast.error(errData.detail || 'Failed to delete job role');
      }
    } catch (e) {
      toast.error('Could not delete job role');
      console.error(e);
    }
  };

  const deleteSelectedJobRoles = async () => {
    if (selectedJobRoleIds.size === 0) return;
    const count = selectedJobRoleIds.size;
    if (!window.confirm(`Are you sure you want to delete ${count} selected job role(s)? All AI scores and applications tied to these roles will also be deleted, and their tags will be removed from all candidates. This cannot be undone.`)) {
      return;
    }
    setIsDeletingJobRoles(true);
    try {
      const res = await fetch('/api/source/job-roles/bulk-delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ role_ids: Array.from(selectedJobRoleIds) })
      });
      if (res.ok) {
        toast.success(`${count} job role(s) deleted successfully`);
        setSelectedJobRoleIds(new Set());
        fetchJobRoles();
        fetchAvailableTags();
        fetchCandidates();
      } else {
        const errData = await res.json().catch(() => ({}));
        toast.error(errData.detail || 'Failed to delete selected job roles');
      }
    } catch (e) {
      toast.error('Could not delete selected job roles');
      console.error(e);
    } finally {
      setIsDeletingJobRoles(false);
    }
  };

  const toggleSelectAllJobRoles = () => {
    if (selectedJobRoleIds.size === jobRoles.length) {
      setSelectedJobRoleIds(new Set());
    } else {
      setSelectedJobRoleIds(new Set(jobRoles.map(r => r.id)));
    }
  };

  const toggleSelectJobRole = (id, e) => {
    if (e) e.stopPropagation();
    setSelectedJobRoleIds(prev => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const addSkillToRole = () => {
    const name = newSkillInput.name.trim();
    if (!name) return;
    const already = newRole.required_skills.some(s => (s.name || s.skill || '').toLowerCase() === name.toLowerCase());
    if (already) { toast.error('Skill already added'); return; }
    setNewRole(r => ({ ...r, required_skills: [...r.required_skills, { skill: name, level: newSkillInput.level || 'required' }] }));
    setNewSkillInput(s => ({ ...s, name: '' }));
  };

  const toggleSkillLevel = (idx) => {
    setNewRole(r => ({
      ...r,
      required_skills: r.required_skills.map((s, i) => {
        if (i !== idx) return s;
        const currentLvl = (s.level || 'required').toLowerCase();
        let nextLvl = 'critical';
        if (currentLvl === 'critical') {
          nextLvl = 'required';
        } else if (currentLvl === 'required' || currentLvl === 'expert' || currentLvl === 'advanced') {
          nextLvl = 'preferred';
        } else {
          nextLvl = 'critical';
        }
        return { ...s, level: nextLvl };
      })
    }));
  };

  const updateSkillInRole = (idx, updated) => {
    setNewRole(r => ({
      ...r,
      required_skills: r.required_skills.map((s, i) => i === idx ? { ...s, ...updated } : s)
    }));
  };

  const removeSkillFromRole = (idx) => {
    setNewRole(r => ({ ...r, required_skills: r.required_skills.filter((_, i) => i !== idx) }));
  };

  const fetchScoreStatus = async (roleId) => {
    if (!roleId) return;
    try {
      const r = await fetch(`/api/source/job-roles/${roleId}/score-status`, { credentials: 'include' });
      const d = await r.json();
      if (d.success) setScoreStatus(prev => ({ ...prev, [roleId]: d.data }));
    } catch { /* non-fatal */ }
  };

  // ── Bulk AI score ──────────────────────────────────────────────────────────
  const handleScore = async (e) => {
    e.preventDefault();
    if (!scoreRoleId) return toast.error('Select a role');
    setScoring(true);
    try {
      const r = await fetch('/api/source/score-candidates', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ role_id: parseInt(scoreRoleId), candidate_ids: [...selectedIds] }),
      });
      const d = await r.json();
      if (r.ok) {
        toast.success(`Scored ${d.data.length} candidates`);
        setShowScore(false);
        clearSel();
        fetchCandidates();
      } else { toast.error(d.detail || 'Scoring failed'); }
    } catch { toast.error('Scoring interrupted'); }
    finally { setScoring(false); }
  };

  // ── Send invite ────────────────────────────────────────────────────────────
  const handleInvite = async (e) => {
    e.preventDefault();
    if (!inviteForm.role_id) return toast.error('Select a role');
    if (inviteForm.templateType === 'custom' && (!inviteForm.subject.trim() || !inviteForm.custom_body.trim())) {
      return toast.error('Custom invite requires both subject and email body');
    }
    const ids = [...selectedIds];
    
    const payload = {
      candidate_ids: ids,
      job_role_id: parseInt(inviteForm.role_id),
    };
    
    if (inviteForm.templateType === 'custom') {
      if (inviteForm.subject) payload.subject = inviteForm.subject;
      if (inviteForm.custom_body) payload.custom_body = inviteForm.custom_body;
    }

    const tid = toast.loading('Sending invites...');
    try {
      const r = await fetch('/api/source/send-invite', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const d = await r.json();
      if (r.ok) {
        toast.success(d.message || `Invited ${ids.length} candidate(s)!`, { id: tid });
        setShowInvite(false);
        clearSel();
        fetchCandidates();
        fetchActivities();
      } else {
        toast.error(d.detail || 'Invitation failed', { id: tid });
      }
    } catch {
      toast.error('Invitation error', { id: tid });
    }
  };

  const handleCancelInvite = async () => {
    const ids = Array.from(selectedIds);
    if (ids.length === 0) return;
    
    if (!window.confirm(`Are you sure you want to cancel the invite for ${ids.length} candidate(s)? This will unlink their user account if they are a trainee and convert them back to an active candidate.`)) return;

    const tid = toast.loading('Canceling invites...');
    try {
      const r = await fetch('/api/source/cancel-invite', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ candidate_ids: ids }),
      });
      const d = await r.json();
      if (r.ok) {
        toast.success(d.message || `Canceled invites for ${ids.length} candidate(s)!`, { id: tid });
        clearSel();
        fetchCandidates();
        fetchActivities();
      } else {
        toast.error(d.detail || 'Cancel failed', { id: tid });
      }
    } catch {
      toast.error('Cancel error', { id: tid });
    }
  };

  const handleAutoRank = async (roleId, targetTags = null) => {
    if (!roleId) return;
    setAutoRanking(true);
    let tagsArray = [];
    if (Array.isArray(targetTags)) {
      tagsArray = targetTags;
    } else if (typeof targetTags === 'string' && targetTags.trim()) {
      tagsArray = [targetTags.trim()];
    }

    let msg = 'Searching through all resumes for matches...';
    if (tagsArray.length === 1) {
      const label = tagsArray[0] === '__untagged__' ? 'General Pool' : tagsArray[0];
      msg = `Scoring candidates in "${label}"...`;
    } else if (tagsArray.length > 1) {
      msg = `Scoring candidates matching ${tagsArray.length} selected tags...`;
    }
    const tid = toast.loading(msg);
    try {
      const params = new URLSearchParams();
      tagsArray.forEach(t => params.append('tags', t));
      const url = tagsArray.length > 0 
        ? `/api/source/job-roles/${roleId}/auto-rank?${params.toString()}` 
        : `/api/source/job-roles/${roleId}/auto-rank`;
      const r = await fetch(url, { method: 'POST' });
      const d = await r.json();
      if (r.ok) {
        toast.success(d.message || 'Auto-ranking complete!', { id: tid });
        if (filters.role_id === roleId) fetchCandidates();
      } else {
        toast.error(d.detail || 'Auto-ranking failed', { id: tid });
      }
    } catch {
      toast.error('Process interrupted', { id: tid });
    } finally {
      setAutoRanking(false);
    }
  };

  const handleBulkTagSubmit = async (e) => {
    e?.preventDefault?.();
    const tagList = Array.isArray(bulkSelectedTags) && bulkSelectedTags.length > 0
      ? bulkSelectedTags
      : bulkTagInput.split(',').map(s => s.trim()).filter(Boolean);
    if (tagList.length === 0) {
      toast.error('Please select at least one job role tag');
      return;
    }
    setBulkTagging(true);
    const tid = toast.loading('Updating tags on selected candidates...');
    try {
      const res = await fetch('/api/source/candidates/bulk-tag', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          candidate_ids: Array.from(selectedIds),
          action: bulkTagAction,
          tags: tagList
        }),
        credentials: 'include'
      });
      const data = await res.json();
      if (res.ok && data.success) {
        toast.success(data.message || 'Tags updated successfully', { id: tid });
        setShowBulkTagModal(false);
        setBulkSelectedTags([]);
        setBulkTagInput('');
        fetchCandidates();
        fetchAvailableTags();
      } else {
        toast.error(data.detail || 'Failed to update tags', { id: tid });
      }
    } catch {
      toast.error('Network error updating tags', { id: tid });
    } finally {
      setBulkTagging(false);
    }
  };

  // ── Delete ─────────────────────────────────────────────────────────────────
  const handleDelete = async (id, e) => {
    e.stopPropagation();
    if (!window.confirm('Delete this candidate permanently?')) return;
    try {
      await fetch(`/api/source/candidates/${id}`, { method: 'DELETE' });
      toast.success('Deleted');
      if (drawerCandidate?.id === id) setDrawerCandidate(null);
      selectedIds.delete(id);
      setSelectedIds(new Set(selectedIds));
      fetchCandidates();
    } catch { toast.error('Delete failed'); }
  };

  const anySelected = selectedIds.size > 0;
  const setTab = (tab) => navigate(`/source?tab=${tab}`);

  // Calculate stats for dashboard
  const favouriteCount = candidates.filter(c => c.status?.toLowerCase() === 'favourite').length;
  const invitedCount = candidates.filter(c => c.status?.toLowerCase() === 'invited').length;
  const archivedCount = candidates.filter(c => c.status?.toLowerCase() === 'archived').length;
  const hiredCount = candidates.filter(c => c.status?.toLowerCase() === 'hired').length;
  const newCount = candidates.filter(c => !c.status || c.status?.toLowerCase() === 'new').length;
  const rejectedCount = candidates.filter(c => c.status?.toLowerCase() === 'rejected').length;

  // Calculate today's stats
  const today = new Date().toISOString().split('T')[0];
  const resumesUploadedToday = candidates.filter(c => c.created_at?.startsWith(today)).length;

  return (
    <div className="dashboard-page light-theme-override" style={{ backgroundColor: '#FAF8FF' }}>
      <div className="topbar">
        <div className="top-left">
          <img src={logo} className="logo" alt="logo" />
        </div>
        <div className="top-center">
          <div className="hub-tabs">
            {appModules.map((m) => (
              <button
                key={m.id}
                className={`hub-tab ${location.pathname.startsWith(m.path) ? "active" : ""}`}
                onClick={() => navigate(m.path)}
              >
                {m.name}
              </button>
            ))}
          </div>
        </div>
        <div className="top-right">
          <img 
            src={bellIcon} 
            className="icon cursor-pointer" 
            alt="bell" 
            onClick={() => setShowNotifications(true)}
          />
          <img
            src={logoutIcon}
            className="icon logout-icon"
            alt="logout"
            onClick={() => { logout(); navigate('/'); }}
          />
          <div className="profile-wrap">
            <div className="avatar">
              {user?.photo_path ? (
                <img src={`/api/employee/${user.employee_code}/document/pfp`} alt="" />
              ) : (
                getInitials(displayName)
              )}
            </div>
            <div className="profile-text">
              <h4>{displayName}</h4>
              <p>{getRoleDisplay()}</p>
            </div>
          </div>
        </div>
      </div>

      <div className="dashboard-body">
        <div className="sidebar" data-no-tooltip onKeyDown={handleTabKeyNav}>
          <button className={currentTab === 'home' ? 'active' : ''} onClick={() => setTab('home')}>Home</button>
          {hasPermission(P.SOURCE_CANDIDATES_VIEW) && <button className={currentTab === 'directory' ? 'active' : ''} onClick={() => setTab('directory')}>Directory</button>}
          {hasPermission(P.SOURCE_CANDIDATES_VIEW) && <button className={currentTab === 'repo' ? 'active' : ''} onClick={() => setTab('repo')}>Resume Repo</button>}
          {hasPermission(P.SOURCE_JOBS_VIEW) && <button className={currentTab === 'jobs' ? 'active' : ''} onClick={() => setTab('jobs')}>Jobs</button>}
          {hasPermission(P.SOURCE_CANDIDATES_MANAGE) && (
            <button className={`${currentTab === 'upload' ? 'active' : ''} flex items-center justify-between`} onClick={() => setTab('upload')}>
              <span>Upload</span>
              {pendingArchives.length > 0 && (
                <span className="w-2 h-2 rounded-full bg-amber-400 ring-2 ring-white animate-pulse" title="Cloud archive ready to unpack" />
              )}
            </button>
          )}
          {hasPermission(P.SOURCE_OFFERS_VIEW) && <button className={currentTab === 'offers' ? 'active' : ''} onClick={() => setTab('offers')}>Offer Approvals</button>}
          {hasPermission(P.SOURCE_CANDIDATES_VIEW) && <button className={currentTab === 'active' ? 'active' : ''} onClick={() => setTab('active')}>Active Candidates</button>}
          {(hasPermission(P.SOURCE_FORECAST_VIEW) || hasPermission(P.SOURCE_JOBS_VIEW)) && (
            <button className={currentTab === 'forecast' ? 'active' : ''} onClick={() => setTab('forecast')}>Skills Forecast</button>
          )}
          {(hasPermission(P.SOURCE_JOBS_MANAGE) || hasPermission(P.SOURCE_CANDIDATES_MANAGE) || hasPermission(P.SOURCE_CANDIDATES_VIEW)) && (
            <button className={currentTab === 'settings' ? 'active' : ''} onClick={() => setTab('settings')}>Settings</button>
          )}
          <div className="sidebar-brand">
            <img src={ewandzLogo} alt="Ewandz" />
          </div>
        </div>
        
        <div className="content min-w-0" style={{ backgroundColor: '#FAF8FF', padding: '24px' }}>
        <div className="flex flex-col gap-6 min-w-0">

      {/* ── Header ── */}
      <div className="flex flex-wrap items-center justify-between gap-4 shrink-0 min-w-0">
        <div>
          <p className="text-[10px] font-black uppercase tracking-[0.35em] text-[#7c3aed] mb-3">
            {currentTab === 'upload' ? 'RESUME PROCESSING' :
             currentTab === 'jobs' ? 'JOB MANAGEMENT' :
             currentTab === 'home' ? 'RECRUITMENT ANALYTICS' :
             currentTab === 'offers' ? 'OFFER MANAGEMENT' :
             currentTab === 'active' ? 'RECRUITMENT STAGES' :
             currentTab === 'invite-status' ? 'CANDIDATE INVITATIONS' :
             currentTab === 'archive' ? 'CANDIDATE ARCHIVE' :
             currentTab === 'repo' ? 'RESUME REPOSITORY' :
             currentTab === 'forecast' ? 'PREDICTIVE TALENT INTELLIGENCE' :
             currentTab === 'settings' ? 'WORKSPACE CONFIGURATION' :
             'CANDIDATE DATABASE'}
          </p>
          <h1 className="text-4xl font-black text-black tracking-tight leading-none">
            {currentTab === 'upload' ? (
              <>Resume Processing Center</>
            ) : currentTab === 'jobs' ? (
              <>Job Roles</>
            ) : currentTab === 'home' ? (
              <>Talent Central Dashboard</>
            ) : currentTab === 'offers' ? (
              <>Offer Management</>
            ) : currentTab === 'active' ? (
              <>Recruitment Stages</>
            ) : currentTab === 'repo' ? (
              <>Resume Repository</>
            ) : currentTab === 'forecast' ? (
              <>Skills Demand Forecast</>
            ) : currentTab === 'settings' ? (
              <>Talent Central Settings</>
            ) : currentTab === 'invite-status' ? (
              <>Candidate Invitations</>
            ) : (
              <>Candidate Database</>
            )}
          </h1>
          <p className="text-sm text-gray-500 mt-1">
            {currentTab === 'upload'
              ? 'Upload and process resumes for AI-powered candidate matching'
              : currentTab === 'jobs'
              ? `${jobRoles.length} active roles`
              : currentTab === 'forecast'
              ? 'Future skills demand, capability transitions, and role readiness'
              : currentTab === 'settings'
              ? `${user?.company_name || 'Source'} · Scoring Weights, Education Catalog & Filters`
              : currentTab === 'offers' || currentTab === 'active' || currentTab === 'invite-status'
              ? `${user?.company_name || 'Source'} · Talent Acquisition`
              : `${searchTerm ? `${filteredCandidates.length} of ` : ''}${candidates.length} records · ${user?.company_name || 'Source'}`}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3 min-w-0">
          {(currentTab === 'directory' || currentTab === 'home' || currentTab === 'jobs') && (
            <button
              onClick={() => { fetchCandidates(); fetchJobRoles(); fetchRepoFolders(); }}
              aria-label="Refresh"
              className="p-2.5 rounded-xl bg-white border border-gray-200 text-gray-500 hover:text-gray-700 hover:bg-gray-50 transition-colors duration-150"
            >
              <RefreshCw size={16} />
            </button>
          )}

          {currentTab === 'directory' && (
            <>
              <div className="relative w-full sm:w-64 md:w-80 min-w-0">
                <span className="absolute inset-y-0 left-0 flex items-center pl-3 pointer-events-none text-gray-400">
                  <Search size={15} />
                </span>
                <input
                  type="text"
                  placeholder="Search skills, degree, company (e.g. 'btech not in wipro')..."
                  value={searchTerm}
                  onChange={e => setSearchTerm(e.target.value)}
                  onKeyDown={e => {
                    if (e.key === 'Enter') {
                      fetchCandidates(searchTerm);
                    }
                  }}
                  className="w-full bg-white border border-gray-200 rounded-xl pl-10 pr-8 py-2.5 text-sm text-gray-700 outline-none focus:border-purple-400 focus:ring-2 focus:ring-purple-100 transition-all placeholder:text-gray-400"
                  title="Semantic search: search by education, skills, past companies, or exclusions like 'btech not in wipro'"
                />
                {searchTerm && (
                  <button onClick={() => { setSearchTerm(''); fetchCandidates(''); }} className="absolute inset-y-0 right-0 flex items-center pr-3 text-gray-400 hover:text-gray-600">
                    <X size={14} />
                  </button>
                )}
              </div>
              {searchBreakdown && (searchBreakdown.degrees?.length > 0 || searchBreakdown.exclude_companies?.length > 0 || searchBreakdown.include_companies?.length > 0) && (
                <div className="hidden lg:flex items-center gap-2 px-3 py-1.5 bg-purple-50/80 border border-purple-200 rounded-xl text-xs">
                  {searchBreakdown.degrees?.length > 0 && (
                    <span className="text-purple-700 font-medium">🎓 {searchBreakdown.degrees[0].toUpperCase()}</span>
                  )}
                  {searchBreakdown.exclude_companies?.length > 0 && (
                    <span className="text-rose-600 font-medium">🚫 Excluded: {searchBreakdown.exclude_companies.join(', ')}</span>
                  )}
                  {searchBreakdown.include_companies?.length > 0 && (
                    <span className="text-emerald-700 font-medium">🏢 {searchBreakdown.include_companies.join(', ')}</span>
                  )}
                </div>
              )}
              <button
                onClick={() => setShowFilters(f => !f)}
                className={`flex items-center gap-2 px-5 py-2.5 rounded-xl border text-sm font-medium transition-colors duration-150 ${
                  showFilters 
                    ? 'bg-purple-50 border-purple-300 text-purple-700' 
                    : 'bg-white border-gray-200 text-gray-600 hover:bg-gray-50'
                }`}
              >
                <Filter size={15} /> Filters
              </button>
              <button
                onClick={() => setShowReportModal(true)}
                className="flex items-center gap-2 px-5 py-2.5 rounded-xl border border-gray-200 bg-white text-gray-700 hover:bg-gray-50 hover:border-gray-300 text-sm font-semibold transition-colors duration-150 shadow-xs"
                title="Generate Candidate Shortlist Report (CSV, Excel, PDF)"
              >
                <FileSpreadsheet size={15} className="text-purple-600" />
                <span>Generate Report</span>
              </button>
              {/* <button
                onClick={() => setShowUpload(true)}
                className="
              px-7
              py-4
              rounded-2xl
              bg-gradient-to-r
              from-[#8b5cf6]
              to-[#c084fc]
              text-white
              text-sm
              font-black
              tracking-wide
              flex
              items-center
              gap-3
              shadow-lg
              shadow-purple-200
            "
              >
                <Upload size={15} /> Upload Resume
              </button> */}
            </>
          )}

          {currentTab === 'jobs' && hasPermission(P.SOURCE_JOBS_MANAGE) && (
            <button onClick={() => setShowJobImport(true)} className="px-4 py-3 border border-violet-300 text-violet-700 font-bold rounded-xl flex items-center gap-2"><Upload size={16}/> Bulk import</button>
          )}
          {currentTab === 'jobs' && user?.tenant_id && (
            <div className="flex items-center gap-2">
              <a
                className="px-4 py-3 border border-violet-200 bg-violet-50 hover:bg-violet-100 text-violet-700 font-semibold rounded-xl text-sm flex items-center gap-2 transition-colors"
                href={'/careers/' + encodeURIComponent(user.tenant_id)}
                target="_blank"
                rel="noreferrer"
              >
                <Globe size={15} />
                <span>Careers Portal</span>
                <ExternalLink size={13} />
              </a>
              <button
                type="button"
                title="Copy public careers link"
                onClick={() => {
                  const url = `${window.location.origin}/careers/${encodeURIComponent(user.tenant_id)}`;
                  navigator.clipboard?.writeText(url);
                  toast.success('Careers portal link copied!');
                }}
                className="p-3 border border-gray-200 bg-white hover:bg-gray-50 text-gray-600 rounded-xl transition-colors cursor-pointer"
              >
                <Copy size={15} />
              </button>
              <button
                type="button"
                title="Copy embed snippet (?embed=1) for your website"
                onClick={() => {
                  const embedUrl = `${window.location.origin}/careers/${encodeURIComponent(user.tenant_id)}?embed=1`;
                  const snippet = `<iframe src="${embedUrl}" title="${user?.company_name || 'Careers'} Open Positions" style="width:100%;min-height:760px;border:0;" loading="lazy"></iframe>`;
                  navigator.clipboard?.writeText(snippet);
                  toast.success('Careers embed snippet copied!');
                }}
                className="p-3 border border-gray-200 bg-white hover:bg-gray-50 text-gray-600 rounded-xl transition-colors cursor-pointer"
              >
                <Code2 size={15} />
              </button>
              {hasPermission(P.SOURCE_JOBS_MANAGE) && (
                <a
                  title="Edit Careers Page live"
                  href={'/careers/' + encodeURIComponent(user.tenant_id) + '?edit=1'}
                  target="_blank"
                  rel="noreferrer"
                  className="p-3 border border-purple-200 bg-purple-50 hover:bg-purple-100 text-purple-700 rounded-xl transition-colors"
                >
                  <Paintbrush size={15} />
                </a>
              )}
            </div>
          )}
          {showJobImport && <JobImportModal onClose={() => setShowJobImport(false)} onSaved={fetchJobRoles}/> }
          {currentTab === 'jobs' && hasPermission(P.SOURCE_JOBS_MANAGE) && (
            <button
              onClick={() => { setNewRole({ title: '', description: '', min_experience: 0, education_requirements: [], required_skills: [] }); setEditingSkillIdx(null); setEditingSkillName(''); setNewSkillInput({ name: '', level: 'required' }); setShowNewRole(true); }}
              className="
              px-7
              py-4
              
              bg-[#7c3aed] 
              !text-white 
              text-sm
              font-black 
              tracking-wide
              flex items-center 
              gap-3 shadow-lg 
              shadow-[#7c3aed]/20
            "
            >
              <Plus size={15} /> Add Job Role
            </button>
          )}

          {currentTab === 'invite-status' && jobRoles.length > 0 && (
            <div className="flex items-center gap-3">
              <select
                className="bg-white border border-gray-200 rounded-xl px-4 py-2.5 text-sm text-gray-700 outline-none focus:border-purple-400 transition-colors"
                value={inviteStatusRoleId}
                onChange={e => { setInviteStatusRoleId(e.target.value); setShowInviteStatus(false); }}
              >
                <option value="">Select a role...</option>
                {jobRoles.map(r => <option key={r.id} value={r.id}>{r.title}</option>)}
              </select>
              {inviteStatusRoleId && (
                <button
                  onClick={() => setShowInviteStatus(true)}
                  className="
              px-7
              py-4
              rounded-2xl
              bg-gradient-to-r
              from-[#8b5cf6]
              to-[#c084fc]
              text-white
              text-sm
              font-black
              tracking-wide
              flex
              items-center
              gap-3
              shadow-lg
              shadow-purple-200
            "
                >
                  View Invites
                </button>
              )}
            </div>
          )}
        </div>
      </div>

      {/* ── KPI CARDS ── (Purple, Yellow, Green, Pink) */}
      {currentTab === 'home' && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
        <div
          className="bg-white border border-gray-200 p-5 shadow-sm hover:shadow-md transition-all hover:-translate-y-1 cursor-pointer border-t-4 border-t-purple-600"
          onClick={() => setTab('directory')}
        >
          <div className="flex items-center justify-between mb-2">
            <UsersIcon size={20} className="text-purple-600" />
            <span className="text-xs font-medium text-purple-600">Total</span>
          </div>
          <h2 className="text-3xl font-bold text-gray-800">{totalCandidates}</h2>
          <p className="text-sm text-gray-500 mt-1">Total Candidates</p>
        </div>

          <div 
            className="bg-white p-5 border border-gray-200 shadow-sm hover:shadow-md transition-all hover:-translate-y-1 cursor-pointer border-t-4 border-t-amber-500"
            onClick={() => setTab('jobs')}
          >
            <div className="flex items-center justify-between mb-2">
              <BriefcaseIcon size={20} className="text-amber-500" />
              <span className="text-xs font-medium text-amber-500">Open</span>
            </div>
            <h2 className="text-3xl font-bold text-gray-800">{jobRoles.length}</h2>
            <p className="text-sm text-gray-500 mt-1">Active Job Openings</p>
          </div>

          <div 
            className="bg-white p-5 border border-gray-200 shadow-sm hover:shadow-md transition-all hover:-translate-y-1 cursor-pointer border-t-4 border-t-emerald-500"
            onClick={() => setTab('upload')}
          >
            <div className="flex items-center justify-between mb-2">
              <Upload size={20} className="text-emerald-500" />
              <span className="text-xs font-medium text-emerald-500">Today</span>
            </div>
            <h2 className="text-3xl font-bold text-gray-800">{resumesUploadedToday}</h2>
            <p className="text-sm text-gray-500 mt-1">Files Uploaded Today</p>
          </div>

          <div 
            className="bg-white p-5 border border-gray-200 shadow-sm hover:shadow-md transition-all hover:-translate-y-1 cursor-pointer border-t-4 border-t-pink-500"
            onClick={() => setTab('offers')}
          >
            <div className="flex items-center justify-between mb-2">
              <CheckCircleIcon size={20} className="text-pink-500" />
              <span className="text-xs font-medium text-pink-500">Pending</span>
            </div>
            <h2 className="text-3xl font-bold text-gray-800">{pendingOffersCount}</h2>
            <p className="text-sm text-gray-500 mt-1">Pending Offer Approvals</p>
          </div>
        </div>
      )}

      {/* ── Main Tab Content ── */}
      {currentTab === 'home' ? (
        <div className="flex-1 overflow-y-auto custom-scrollbar space-y-6">
          {/* Row 1: Activity and Today's Stats */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <div className="lg:col-span-2">
              <div className="bg-white rounded-2xl p-6 border border-gray-200 shadow-sm">
                <h3 className="text-sm font-semibold text-gray-700 mb-4 flex items-center gap-2">
                  <TrendingUp size={16} className="text-purple-600" /> Today's Activity
                </h3>
                <div className="grid grid-cols-2 gap-4">
                  <div className="bg-gray-50 rounded-xl p-4 border border-gray-100 text-center">
                    <p className="text-xs font-medium text-gray-500">Resumes Uploaded Today</p>
                    <p className="text-3xl font-bold text-emerald-600 mt-2">{resumesUploadedToday}</p>
                    <p className="text-xs text-gray-400 mt-1">Updated today</p>
                  </div>
                  <div className="bg-gray-50 rounded-xl p-4 border border-gray-100 text-center">
                  <p className="text-xs font-medium text-gray-500">Invitations Sent Today</p>
                  <p className="text-3xl font-bold text-amber-600 mt-2">
                    {activities.filter(act => {
                      if (!act.action?.toLowerCase().includes('invite')) return false;
                      if (!act.created_at) return false;
                      const date = new Date(act.created_at);
                      const today = new Date();
                      return date.getDate() === today.getDate() &&
                            date.getMonth() === today.getMonth() &&
                            date.getFullYear() === today.getFullYear();
                    }).length}
                  </p>
                  <p className="text-xs text-gray-400 mt-1">Updated today</p>
                </div>
                </div>
                <div className="mt-6 pt-4 border-t border-gray-100">
                <p className="text-xs font-medium text-gray-500 mb-3">Weekly Activity</p>
                <div className="space-y-2">
                  {['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((day, i) => {
                    const dayCount = candidates.filter(c => {
                      if (!c.created_at) return false;
                      const date = new Date(c.created_at);
                      return date.getDay() === i + 1;
                    }).length;
                    
                    const maxVal = Math.max(1, ...['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((_, idx) => 
                      candidates.filter(c => {
                        if (!c.created_at) return false;
                        const date = new Date(c.created_at);
                        return date.getDay() === idx + 1;
                      }).length
                    ));
                    
                    const width = maxVal > 0 ? (dayCount / maxVal) * 100 : 0;
                    const isToday = i === new Date().getDay() - 1;
                    
                    return (
                      <div key={i} className="flex items-center gap-3">
                        <span className={`text-xs font-medium w-10 ${isToday ? 'text-purple-600' : 'text-gray-400'}`}>
                          {day}
                        </span>
                        <div className="flex-1 h-5 bg-gray-100 rounded-full overflow-hidden">
                          <div 
                            className={`h-full rounded-full transition-all duration-500 ${isToday ? 'bg-purple-500' : 'bg-purple-300'}`}
                            style={{ width: `${width}%` }}
                          ></div>
                        </div>
                        <span className="text-xs text-gray-500 w-8 text-right">{dayCount}</span>
                      </div>
                    );
                  })}
                </div>
              </div>
              </div>
            </div>
            <div className="lg:col-span-1">
              <div className="bg-white rounded-2xl p-6 border border-gray-200 shadow-sm h-full">
                <h3 className="text-sm font-semibold text-gray-700 mb-4 flex items-center gap-2">
                  <Activity size={16} className="text-purple-600" /> Recent Activity
                </h3>
                
                <div className="space-y-4 max-h-[280px] overflow-y-auto">
                  {loadingActivities ? (
                    <div className="flex items-center justify-center h-32 text-gray-400 gap-2">
                      <Loader2 size={16} className="animate-spin text-purple-600" />
                      <span className="text-sm font-medium">Loading feed...</span>
                    </div>
                  ) : activities.length === 0 ? (
                    <div className="flex flex-col items-center justify-center h-32 text-center text-gray-400 gap-2">
                      <Clock size={24} className="opacity-50" />
                      <p className="text-sm font-medium">No activities logged</p>
                    </div>
                  ) : (
                    activities.slice(0, 5).map((act) => {
                      const dateStr = act.created_at ? new Date(act.created_at).toLocaleString() : 'Just now';
                      
                      let Icon = Activity;
                      let iconColor = 'bg-gray-100 text-gray-500';
                      const action = act.action?.toLowerCase();
                      if (action?.includes('invite')) {
                        Icon = MailIcon;
                        iconColor = 'bg-indigo-50 text-indigo-600';
                      } else if (action?.includes('create') || action?.includes('upload')) {
                        Icon = UserPlus;
                        iconColor = 'bg-purple-50 text-purple-600';
                      } else if (action?.includes('status') || action?.includes('shortlist') || action?.includes('archive')) {
                        Icon = Zap;
                        iconColor = 'bg-amber-50 text-amber-600';
                      } else if (action?.includes('score') || action?.includes('rank')) {
                        Icon = Star;
                        iconColor = 'bg-emerald-50 text-emerald-600';
                      }
                      
                      return (
                        <div key={act.id} className="flex gap-3 p-3 rounded-xl bg-gray-50 border border-gray-100">
                          <div className={`w-8 h-8 rounded-lg flex items-center justify-center shrink-0 ${iconColor}`}>
                            <Icon size={14} />
                          </div>
                          <div className="min-w-0 flex-1">
                            <p className="text-sm font-medium text-gray-800">{act.candidate_name}</p>
                            <p className="text-xs text-gray-500 mt-0.5">{act.detail || act.action}</p>
                            <div className="flex items-center gap-2 mt-1">
                              <span className="text-xs text-gray-400">{act.actor_name || 'System'}</span>
                              <span className="w-1 h-1 rounded-full bg-gray-300" />
                              <span className="text-xs text-gray-400">{dateStr}</span>
                            </div>
                          </div>
                        </div>
                      );
                    })
                  )}
                </div>
              </div>
            </div>
          </div>

          {/* Row 2: Job Openings and Recruitment Summary */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <div className="bg-white rounded-2xl p-6 border border-gray-200 shadow-sm">
              <h3 className="text-sm font-semibold text-gray-700 mb-4 flex items-center gap-2">
                <BriefcaseIcon size={16} className="text-purple-600" /> Job Openings
              </h3>
              <div className="space-y-3">
                {jobRoles.slice(0, 4).map(role => (
                  <div key={role.id} className="flex items-center justify-between p-3 bg-gray-50 rounded-xl border border-gray-100">
                    <div>
                      <p className="text-sm font-medium text-gray-800">{role.title}</p>
                      <p className="text-xs text-gray-500 mt-0.5">Min Exp: {role.min_experience} yrs</p>
                    </div>
                    <span className="text-sm font-medium text-purple-600">
                      {getJobRoleCandidateCount(role)} candidates
                    </span>
                  </div>
                ))}
                {jobRoles.length === 0 && (
                  <p className="text-sm text-gray-500 text-center py-8">No job roles created yet</p>
                )}
              </div>
            </div>

            <div className="bg-white rounded-2xl p-6 border border-gray-200 shadow-sm">
              <h3 className="text-sm font-semibold text-gray-700 mb-4 flex items-center gap-2">
                <BarChart size={16} className="text-purple-600" /> Recruitment Summary
              </h3>
              <div className="grid grid-cols-2 gap-4">
                <div className="bg-gray-50 rounded-xl p-4 border border-gray-100 text-center">
                  <UserPlus size={20} className="text-purple-600 mx-auto mb-2" />
                  <p className="text-2xl font-bold text-gray-800">{totalCandidates}</p>
                  <p className="text-xs text-gray-500">Candidates Added</p>
                </div>
                <div className="bg-gray-50 rounded-xl p-4 border border-gray-100 text-center">
                  <MailIcon size={20} className="text-indigo-600 mx-auto mb-2" />
                  <p className="text-2xl font-bold text-gray-800">{invitedCount}</p>
                  <p className="text-xs text-gray-500">Invitations Sent</p>
                </div>
                <div className="bg-gray-50 rounded-xl p-4 border border-gray-100 text-center">
                  <FileText size={20} className="text-emerald-600 mx-auto mb-2" />
                  <p className="text-2xl font-bold text-gray-800">{hiredCount}</p>
                  <p className="text-xs text-gray-500">Offers Issued</p>
                </div>
                <div className="bg-gray-50 rounded-xl p-4 border border-gray-100 text-center">
                  <CheckCircleIcon size={20} className="text-blue-600 mx-auto mb-2" />
                  <p className="text-2xl font-bold text-gray-800">{hiredCount}</p>
                  <p className="text-xs text-gray-500">Hires Completed</p>
                </div>
              </div>
            </div>
          </div>
        </div>
      ) : currentTab === 'jobs' ? (
        <div className="flex-1 overflow-y-auto custom-scrollbar">
          {jobRoles.length === 0 ? (
            <div className="flex flex-col items-center justify-center gap-4 py-24 text-center bg-white rounded-2xl border border-gray-200 shadow-sm">
              <Briefcase size={48} className="text-gray-300" />
              <div>
                <p className="text-lg font-semibold text-gray-800 mb-1">No active roles</p>
                <p className="text-sm text-gray-500">Click Add Role to define a job requisition</p>
              </div>
            </div>
          ) : (
            <>
              {/* Job Roles Bulk Action Toolbar */}
              <div className="flex items-center justify-between bg-white rounded-xl px-4 py-3 border border-gray-200 shadow-2xs mt-4 mb-1 flex-wrap gap-3">
                <div className="flex items-center gap-3">
                  <label className="flex items-center gap-2 cursor-pointer select-none text-xs font-semibold text-gray-700 hover:text-gray-900">
                    <input
                      type="checkbox"
                      className="w-4 h-4 rounded border-gray-300 text-purple-600 focus:ring-purple-500 cursor-pointer"
                      checked={jobRoles.length > 0 && selectedJobRoleIds.size === jobRoles.length}
                      onChange={toggleSelectAllJobRoles}
                    />
                    <span>Select All ({jobRoles.length})</span>
                  </label>
                  {selectedJobRoleIds.size > 0 && (
                    <span className="text-xs font-semibold text-purple-700 bg-purple-50 px-2.5 py-0.5 rounded-full border border-purple-200">
                      {selectedJobRoleIds.size} role{selectedJobRoleIds.size > 1 ? 's' : ''} selected
                    </span>
                  )}
                </div>

                {selectedJobRoleIds.size > 0 && (
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setSelectedJobRoleIds(new Set())}
                      className="px-3 py-1.5 text-xs font-medium text-gray-500 hover:text-gray-700 transition-colors cursor-pointer"
                    >
                      Deselect All
                    </button>
                    <button
                      type="button"
                      onClick={deleteSelectedJobRoles}
                      disabled={isDeletingJobRoles}
                      className="px-3.5 py-1.5 bg-red-600 hover:bg-red-700 text-white rounded-lg text-xs font-semibold flex items-center gap-1.5 shadow-2xs transition-colors cursor-pointer disabled:opacity-50"
                    >
                      {isDeletingJobRoles ? <Loader2 size={13} className="animate-spin" /> : <Trash2 size={13} />}
                      <span>Delete Selected ({selectedJobRoleIds.size})</span>
                    </button>
                  </div>
                )}
              </div>

              <div className="grid grid-cols-2 lg:grid-cols-3 gap-6 pb-4 mt-2">
                {jobRoles.slice().sort((a, b) => new Date(a.created_at || a.updated_at || 0) - new Date(b.created_at || b.updated_at || 0)).map((r, index) => {
                  const colors = TAG_COLORS[index % TAG_COLORS.length];
                  const candidateCount = getJobRoleCandidateCount(r);
                  const isSelected = selectedJobRoleIds.has(r.id);
                  
                  return (
                    <div 
                      key={r.id} 
                      onClick={() => setViewingRole(r)}
                      className={`bg-white rounded-2xl p-6 border transition-all hover:scale-[1.01] hover:z-10 flex flex-col cursor-pointer group ${
                        isSelected 
                          ? 'border-purple-400 ring-2 ring-purple-300 shadow-md bg-purple-50/10' 
                          : 'border-gray-200 shadow-sm hover:shadow-lg'
                      }`}
                      title="Click to view full job role description & skills"
                    >
                      <div className="flex w-full items-start justify-between mb-2">
                        <div className="flex items-center gap-2.5 min-w-0">
                          <input
                            type="checkbox"
                            checked={isSelected}
                            onClick={(e) => e.stopPropagation()}
                            onChange={(e) => toggleSelectJobRole(r.id, e)}
                            className="w-4 h-4 rounded border-gray-300 text-purple-600 focus:ring-purple-500 cursor-pointer shrink-0"
                            title="Select role for bulk actions"
                          />
                          <div className={`w-8 h-8 rounded-lg ${colors.bg} flex items-center justify-center ${colors.text} shrink-0`}>
                            <Briefcase size={16} />
                          </div>
                          <h3 className="text-lg font-semibold text-gray-800 truncate group-hover:text-purple-700 transition-colors">{r.title}</h3>
                        </div>
                      <div className="flex items-center gap-1 shrink-0">
                        <button 
                          onClick={(e) => { e.stopPropagation(); openEditRole(r); }} 
                          title="Edit role" 
                          className="p-1.5 rounded-lg bg-gray-50 border border-gray-200 text-gray-400 hover:text-gray-600 hover:bg-gray-100 transition-colors cursor-pointer"
                        >
                          <Edit size={14} />
                        </button>
                        <button 
                          onClick={(e) => { e.stopPropagation(); deleteJobRole(r.id); }} 
                          title="Delete role" 
                          className="p-1.5 rounded-lg bg-gray-50 border border-gray-200 text-gray-400 hover:text-red-600 hover:bg-red-50 transition-colors cursor-pointer"
                        >
                          <Trash2 size={14} />
                        </button>
                      </div>
                    </div>
                    
                    <div className="flex items-center gap-3 mt-1 mb-3 flex-wrap">
                      <span className={`px-2.5 py-1 rounded-full text-[10px] font-bold ${colors.bg} ${colors.text} border ${colors.border}`}>
                        Min Exp: {r.min_experience} yrs
                      </span>
                      {Array.isArray(r.education_requirements) && r.education_requirements.length > 0 && (
                        <span className="px-2.5 py-1 rounded-full text-[10px] font-bold bg-sky-50 text-sky-700 border border-sky-200">
                          Edu: {r.education_requirements.join(' / ')}
                        </span>
                      )}
                      {r.careers_published && (
                        <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[10px] font-bold bg-emerald-50 text-emerald-700 border border-emerald-200">
                          <Globe size={10} /> Careers Live
                        </span>
                      )}
                      <span className={`text-sm font-bold ${candidateCount > 0 ? 'text-gray-800' : 'text-gray-400'}`}>
                        {candidateCount} {candidateCount === 1 ? 'candidate' : 'candidates'}
                      </span>
                    </div>

                    {r.folder_name && (
                      <div className="flex items-center gap-1.5 mb-2.5">
                        <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-purple-50 text-purple-700 border border-purple-200">
                          <Folder size={11} /> Folder: {r.folder_name} {r.folder_month_year ? `(${r.folder_month_year})` : ''}
                        </span>
                      </div>
                    )}
                    
                    {/* Skills chips */}
                    {Array.isArray(r.required_skills) && r.required_skills.length > 0 && (
                      <div className="flex flex-wrap gap-1.5 mb-3">
                        {r.required_skills.slice(0, 6).map((s, i) => {
                          const skillName = s.name || s.skill || (typeof s === 'string' ? s : '');
                          const rawLvl = (s.level || 'required').toLowerCase();
                          const isCrit = rawLvl === 'critical';
                          const isReq = rawLvl === 'required' || rawLvl === 'expert' || rawLvl === 'advanced';
                          return (
                            <span 
                              key={i} 
                              className={`px-2 py-0.5 rounded-md text-[10px] font-bold border ${
                                isCrit
                                  ? 'bg-violet-50 text-violet-700 border-violet-200'
                                  : isReq 
                                  ? 'bg-rose-50 text-rose-700 border-rose-200' 
                                  : 'bg-emerald-50 text-emerald-700 border-emerald-200'
                              }`}
                            >
                              {skillName}
                            </span>
                          );
                        })}
                        {r.required_skills.length > 6 && (
                          <span className="px-2 py-0.5 rounded-md text-[10px] font-medium bg-gray-100 text-gray-500 border border-gray-200">
                            +{r.required_skills.length - 6} more
                          </span>
                        )}
                      </div>
                    )}
                    
                    <p className="text-sm text-gray-500 leading-relaxed line-clamp-2 mb-4 flex-1 group-hover:text-gray-700 transition-colors">
                      {r.description || 'No description provided.'}
                    </p>
                    
                    <div className="mt-auto pt-4 border-t border-gray-100 flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <div className={`w-2 h-2 rounded-full ${candidateCount > 0 ? 'bg-emerald-500' : 'bg-gray-300'}`} />
                        <span className="text-sm font-medium text-gray-600">
                          {candidateCount > 0 ? `${candidateCount} assigned` : '0 assigned'}
                        </span>
                      </div>
                      {candidateCount > 0 && (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            const nextFilters = {
                              ...initFilters,
                              role_id: String(r.id),
                              education: sourceSettings?.auto_apply_role_filters !== false ? (r.education_requirements || []) : [],
                              min_exp: sourceSettings?.auto_apply_role_filters !== false ? (r.min_experience || 0) : 0,
                              sort_by: 'fit_score',
                            };
                            setFilters(nextFilters);
                            setAppliedFilters(nextFilters);
                            setTab('directory');
                          }}
                          className="text-xs text-purple-600 hover:text-purple-700 font-semibold flex items-center gap-1 hover:underline cursor-pointer"
                          title={`View ${candidateCount} candidates tagged with ${r.title}`}
                        >
                          <span>View</span>
                          <ArrowUpRight size={12} />
                        </button>
                      )}
                    </div>
                    
                    {scoreStatus[r.id] && (
                      <p className="text-[10px] text-gray-400 mt-2 flex items-center gap-1">
                        <span className="w-1.5 h-1.5 rounded-full bg-purple-400" />
                        {scoreStatus[r.id].scored_count} scored
                        {scoreStatus[r.id].last_scored_at ? ` · ${new Date(scoreStatus[r.id].last_scored_at).toLocaleString()}` : ''}
                      </p>
                    )}
                  </div>
                );
              })}
              </div>
            </>
          )}
        </div>
      ) : currentTab === 'upload' ? (
        <div className="flex-1 flex items-center justify-center flex-col gap-6">
          {/* Pending Cloud Archive Banner */}
          {pendingArchives.length > 0 && (
            <div className="bg-amber-50/90 border border-amber-200 rounded-2xl p-6 w-full max-w-xl shadow-sm">
              <div className="flex items-start gap-3.5">
                <div className="w-10 h-10 rounded-xl bg-amber-100 flex items-center justify-center shrink-0 text-amber-600 mt-0.5">
                  <Archive size={20} />
                </div>
                <div className="flex-1 min-w-0">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-sm font-bold text-amber-900">
                      Cloud Resume Archive Found
                    </h3>
                    <span className="text-[11px] font-semibold bg-amber-100 text-amber-800 px-2.5 py-0.5 rounded-full">
                      {pendingArchives[0].size_mb} MB
                    </span>
                  </div>
                  <p className="text-xs text-amber-700 mt-1 truncate font-mono">
                    {pendingArchives[0].filename}
                  </p>
                  <p className="text-xs text-amber-600 mt-1">
                    An archive was uploaded directly to cloud storage and is ready to be unpacked into candidates.
                  </p>
                  <div className="flex items-center gap-2.5 mt-4">
                    <button
                      type="button"
                      disabled={processingArchive}
                      onClick={() => handleProcessPendingArchive(pendingArchives[0].key)}
                      className="px-4 py-2 bg-purple-600 hover:bg-purple-700 text-white rounded-xl text-xs font-semibold shadow-sm transition-all flex items-center gap-1.5 disabled:opacity-50 cursor-pointer"
                    >
                      {processingArchive ? (
                        <>
                          <Loader2 size={13} className="animate-spin" /> Unpacking Archive...
                        </>
                      ) : (
                        <>
                          <Play size={13} /> Process &amp; Unpack ({pendingArchives[0].size_mb} MB)
                        </>
                      )}
                    </button>
                    <button
                      type="button"
                      disabled={processingArchive}
                      onClick={() => handleDeletePendingArchive(pendingArchives[0].key)}
                      className="px-3 py-2 bg-white hover:bg-rose-50 text-rose-600 border border-rose-200 rounded-xl text-xs font-semibold transition-all flex items-center gap-1.5 disabled:opacity-50 cursor-pointer"
                    >
                      <Trash2 size={13} /> Discard
                    </button>
                  </div>
                </div>
              </div>
            </div>
          )}

          <div className="bg-white w-full max-w-xl rounded-2xl p-8 border border-gray-200 shadow-sm relative">
            <h2 className="text-2xl font-bold text-gray-800 mb-6 flex items-center gap-2">
              <Upload size={24} className="text-purple-600"/> Resume Processing Center
            </h2>
            
            {/* Upload Area - Click anywhere to upload files/folders */}
            <div 
              className={`border-2 border-dashed rounded-xl p-12 text-center transition-all group flex flex-col items-center cursor-pointer ${
                isDragging ? 'border-purple-400 bg-purple-50' : 'border-gray-300 bg-gray-50 hover:border-purple-400 hover:bg-purple-50/50'
              }`}
              onDragOver={handleDragOver}
              onDragLeave={handleDragLeave}
              onDrop={handleDrop}
              onClick={() => !uploading && fileRef.current?.click()}
            >
              {/* Hidden file inputs - supports files and folders */}
              <input 
                type="file" 
                ref={fileRef} 
                onChange={handleUpload} 
                className="hidden" 
                accept=".pdf,.doc,.docx,.txt,.zip" 
                multiple 
              />
              <input 
                type="file" 
                ref={folderRef} 
                onChange={handleUpload} 
                className="hidden" 
                webkitdirectory="true" 
                directory="true" 
                multiple 
              />
              
              {/* Upload Icon - Clickable */}
              <div className="w-20 h-20 rounded-full bg-purple-100 flex items-center justify-center mb-4 group-hover:scale-110 transition-transform cursor-pointer">
                {uploading ? (
                  <div className="relative flex items-center justify-center w-14 h-14">
                    <svg className="w-full h-full transform -rotate-90" viewBox="0 0 100 100">
                      <circle cx="50" cy="50" r="40" fill="none" stroke="#E9D5FF" strokeWidth="10" />
                      <circle 
                        cx="50" cy="50" r="40" fill="none" stroke="#9333EA" strokeWidth="10" 
                        strokeDasharray="251.2" 
                        strokeDashoffset={251.2 - (251.2 * (uploadProgress || 1)) / 100}
                        strokeLinecap="round"
                        className="transition-all duration-300 ease-out"
                      />
                    </svg>
                  </div>
                ) : (
                  <Upload size={32} className="text-purple-600" />
                )}
              </div>
              
              <p className="text-gray-800 font-semibold text-base mb-2">
                {uploading ? 'Queueing Files...' : 'Click to upload or drag & drop'}
              </p>
              <p className="text-sm text-gray-500">Supported: PDF, DOCX, TXT, ZIP · Upload files or entire folders</p>
              
              {/* Hidden hint - click the icon or the box */}
              <div className="mt-4 flex items-center gap-6 text-xs text-gray-400">
                <span className="flex items-center gap-1.5">
                  <span className="w-2 h-2 rounded-full bg-purple-400"></span> Single files
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="w-2 h-2 rounded-full bg-purple-400"></span> Entire folders
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="w-2 h-2 rounded-full bg-purple-400"></span> ZIP archives
                </span>
              </div>
            </div>
          </div>
          
          {/* Bulk Upload Progress */}
          {bulkUploadTriggered && bulkJobId && (
            <div className="bg-white w-full max-w-xl rounded-2xl p-6 border border-purple-200 shadow-sm relative overflow-hidden">
              <div className="absolute top-0 left-0 h-1 bg-purple-100 w-full">
                {bulkJobProgress?.job?.status === 'extracting' ? (
                  <div className="h-full bg-purple-400 animate-pulse" style={{ width: '100%' }} />
                ) : bulkJobProgress?.job?.total_files > 0 ? (
                  <div 
                    className={`h-full transition-all duration-500 ${
                      bulkJobProgress?.job?.status === 'paused' ? 'bg-amber-500' : 'bg-purple-600'
                    }`} 
                    style={{ width: `${((bulkJobProgress.items_stats?.filter(s => s.status !== 'pending' && s.status !== 'processing').reduce((a,b)=>a+b.count,0) || 0) / bulkJobProgress.job.total_files) * 100}%` }}
                  ></div>
                ) : null}
              </div>
              <div className="flex justify-between items-center mb-4 mt-1">
                <h3 className="text-sm font-semibold text-gray-700 flex items-center gap-2">
                  {bulkJobProgress?.job?.status === 'paused' ? (
                    <>
                      <Pause size={14} className="text-amber-500" /> Queue Paused
                    </>
                  ) : bulkJobProgress?.job?.status === 'extracting' ? (
                    <>
                      <Loader2 size={14} className="animate-spin text-purple-600" /> Scanning &amp; Queueing Files...
                    </>
                  ) : (
                    <>
                      <Loader2 size={14} className="animate-spin text-purple-600" /> Processing Candidates
                    </>
                  )}
                </h3>
                {bulkJobProgress?.job?.status === 'extracting' ? (
                  <span className="text-sm font-semibold text-purple-600">
                    {bulkJobProgress?.job?.total_files > 0 ? `${bulkJobProgress.job.total_files} queued` : 'Scanning...'}
                  </span>
                ) : bulkJobProgress?.job?.total_files > 0 ? (
                  <span className={`text-sm font-semibold ${
                    bulkJobProgress?.job?.status === 'paused' ? 'text-amber-600' : 'text-purple-600'
                  }`}>
                    {Math.round(((bulkJobProgress.items_stats?.filter(s => s.status !== 'pending' && s.status !== 'processing').reduce((a,b)=>a+b.count,0) || 0) / bulkJobProgress.job.total_files) * 100)}%
                  </span>
                ) : null}
              </div>
              {(() => {
                const failedCount = bulkJobProgress?.items_stats?.find(s => s.status === 'failed')?.count || 0;
                if (failedCount > 0) {
                  return (
                    <div className="flex items-center gap-3 mt-4 p-3 bg-red-500/10 border border-red-500/30 rounded-lg">
                      <span className="text-red-400 font-medium">
                        {failedCount} file(s) failed
                      </span>
                      <button
                        onClick={handleRetryFailed}
                        className="px-3 py-1 bg-red-500/20 hover:bg-red-500/40 text-red-300 rounded-md text-sm font-medium transition-colors"
                      >
                        Retry Failed
                      </button>
                    </div>
                  );
                }
                return null;
              })()}
              <div className="flex flex-wrap gap-3">
                {bulkJobProgress?.items_stats?.map(st => (
                  <div key={st.status} className="bg-gray-50 px-4 py-2 rounded-lg text-sm border border-gray-100 flex items-center">
                    <div className={`w-2 h-2 rounded-full mr-2 ${
                      st.status === 'success' ? 'bg-emerald-500' : 
                      st.status === 'failed' ? 'bg-rose-500' : 
                      st.status === 'pending' ? 'bg-gray-300' : 'bg-amber-500'
                    }`}></div>
                    <span className="text-gray-500 font-medium mr-2">{st.status}:</span>
                    <span className="text-gray-800 font-semibold">{st.count}</span>
                  </div>
                ))}
              </div>
              <div className="flex justify-between items-center mt-6">
                <p className="text-xs text-gray-500">Total Files Discovered: {bulkJobProgress?.job?.total_files || '...'}</p>
                <div className="flex gap-3 items-center">
                  {bulkJobProgress?.job?.status === 'paused' ? (
                    <button onClick={handleResumeQueue} className="px-3 py-1.5 bg-emerald-50 hover:bg-emerald-100 text-emerald-600 rounded-lg text-xs font-medium transition-colors flex items-center gap-1">
                      <Play size={12} /> Resume
                    </button>
                  ) : (
                    <button onClick={handlePauseQueue} className="px-3 py-1.5 bg-amber-50 hover:bg-amber-100 text-amber-600 rounded-lg text-xs font-medium transition-colors flex items-center gap-1">
                      <Pause size={12} /> Pause
                    </button>
                  )}
                  <button onClick={() => handleCancelQueue()} className="px-3 py-1.5 bg-rose-50 hover:bg-rose-100 text-rose-600 rounded-lg text-xs font-medium transition-colors">
                    Cancel Queue
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>
      ) : currentTab === 'offers' ? (
        <div className="flex-1 overflow-y-auto custom-scrollbar">
          <OfferApprovals />
        </div>
      ) : currentTab === 'active' ? (
        <div className="flex-1 overflow-y-auto custom-scrollbar">
          <ActiveCandidates onViewProfile={(c) => setDrawerCandidate(c)} />
        </div>
      ) : currentTab === 'repo' ? (
        <div className="flex-1 overflow-y-auto custom-scrollbar">
          <ResumeRepo onBulkUpload={handleBulkUploadDirect} onViewProfile={(c) => setDrawerCandidate(c)} />
        </div>
      ) : currentTab === 'forecast' ? (
        <div className="flex-1 overflow-y-auto custom-scrollbar">
          <SkillsForecast
            jobRoles={jobRoles}
            onRoleCreated={() => fetchJobRoles()}
            canManage={hasPermission(P.SOURCE_FORECAST_MANAGE) || hasPermission(P.SOURCE_JOBS_MANAGE)}
          />
        </div>
      ) : currentTab === 'settings' ? (
        <div className="flex-1 overflow-y-auto custom-scrollbar">
          <TalentCentralSettings
            settings={sourceSettings}
            defaults={sourceSettingsDefaults}
            canManage={hasPermission(P.SOURCE_JOBS_MANAGE) || hasPermission(P.SOURCE_CANDIDATES_MANAGE)}
            onSettingsUpdated={(updated) => {
              setSourceSettings(updated);
              setTimeout(() => fetchCandidates(), 600);
            }}
          />
        </div>
      ) : currentTab === 'invite-status' ? (
        <div className="flex-1 flex items-center justify-center">
          {!inviteStatusRoleId ? (
            <div className="bg-white rounded-2xl flex flex-col items-center justify-center gap-4 py-16 px-12 border border-gray-200 shadow-sm max-w-md w-full">
              <Briefcase size={40} className="text-gray-300" />
              <div>
                <p className="text-lg font-semibold text-gray-800 mb-1">Select a Job Role</p>
                <p className="text-sm text-gray-500">Choose a role from the dropdown above to view invite tracking.</p>
              </div>
              <select
                className="w-full bg-white border border-gray-200 rounded-xl px-4 py-2.5 text-sm text-gray-700 outline-none focus:border-purple-400 transition-colors mt-2"
                value={inviteStatusRoleId}
                onChange={e => { setInviteStatusRoleId(e.target.value); setShowInviteStatus(e.target.value !== ''); }}
              >
                <option value="">Select a role...</option>
                {jobRoles.map(r => <option key={r.id} value={r.id}>{r.title}</option>)}
              </select>
            </div>
          ) : (
            <div className="text-center">
              <p className="text-sm text-gray-500">Role selected. Click <span className="text-purple-600 font-semibold">View Invites</span> in the header.</p>
            </div>
          )}
          {showInviteStatus && inviteStatusRoleId && (
            <InviteStatus
              roleId={inviteStatusRoleId}
              roleName={jobRoles.find(r => String(r.id) === String(inviteStatusRoleId))?.title}
              onClose={() => setShowInviteStatus(false)}
            />
          )}
        </div>
      ) : (
        <>
          {/* ── Filter Bar ── */}
          {showFilters && (
            <div className="bg-white rounded-2xl p-5 border border-gray-200 shadow-sm grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-5 gap-4 items-end shrink-0">
              <div className="flex flex-col gap-1.5 min-w-0">
                <label className="text-xs font-medium text-gray-500">Job Role</label>
                <select
                  className="w-full bg-white border border-gray-200 rounded-xl px-3.5 py-2.5 text-sm text-gray-700 outline-none focus:border-purple-400 transition-colors"
                  value={filters.role_id}
                  onChange={e => {
                    const newRoleId = e.target.value;
                    const matchedRole = jobRoles.find(r => String(r.id) === newRoleId);
                    const autoApply = sourceSettings?.auto_apply_role_filters !== false;
                    setFilters(f => ({ 
                      ...f, 
                      role_id: newRoleId,
                      ...(autoApply ? {
                        education: matchedRole?.education_requirements || [],
                        min_exp: matchedRole?.min_experience || 0,
                      } : {}),
                      sort_by: newRoleId ? 'fit_score' : 'newest',
                    }));
                  }}
                >
                  <option value="">All Roles</option>
                  {jobRoles.map(r => <option key={r.id} value={r.id}>{r.title}</option>)}
                </select>
              </div>

              <div className="flex flex-col gap-1.5 min-w-0">
                <label className="text-xs font-medium text-gray-500">Tags</label>
                <MultiSelectDropdown
                  options={tagOptions}
                  selected={filters.tags || []}
                  onChange={(newSelected) => setFilters(f => ({ ...f, tags: newSelected, tag: '' }))}
                  placeholder="All Tags"
                  emptyText="No tags found"
                  widthClass="w-full"
                />
              </div>

              <div className="flex flex-col gap-1.5 min-w-0">
                <label className="text-xs font-medium text-gray-500">Status</label>
                <select
                  className="w-full bg-white border border-gray-200 rounded-xl px-3.5 py-2.5 text-sm text-gray-700 outline-none focus:border-purple-400 transition-colors"
                  value={filters.pool}
                  onChange={e => setFilters(f => ({ ...f, pool: e.target.value }))}
                >
                  <option value="all">All</option>
                  <option value="new">New</option>
                  <option value="favourite">Favorite</option>
                  <option value="invited">Invited</option>
                  <option value="hired">Hired</option>
                  <option value="archived">Archived</option>
                  <option value="rejected">Rejected</option>
                </select>
              </div>

              <div className="flex flex-col gap-1.5 min-w-0">
                <label className="text-xs font-medium text-gray-500">Minimum Years</label>
                <input
                  type="number"
                  min="0"
                  step="0.5"
                  className="w-full bg-white border border-gray-200 rounded-xl px-3.5 py-2.5 text-sm text-gray-700 outline-none focus:border-purple-400 transition-colors"
                  value={filters.min_exp || 0}
                  onChange={e => setFilters(f => ({ ...f, min_exp: Math.max(0, Number(e.target.value) || 0) }))}
                />
              </div>

              <div className="flex flex-col gap-1.5 min-w-0">
                <label className="text-xs font-medium text-gray-500">Education</label>
                <MultiSelectDropdown
                  options={[...new Set([...educationCatalog, ...(filters.education || [])])].map(v => ({value:v,label:v}))}
                  selected={filters.education || []}
                  onChange={v => setFilters(f => ({ ...f, education: v }))}
                  placeholder="All qualifications"
                  widthClass="w-full"
                  searchable
                />
              </div>

              <div className="flex flex-col gap-1.5 min-w-0">
                <label className="text-xs font-medium text-gray-500">Resume Source</label>
                <MultiSelectDropdown
                  options={[{value:"Manual",label:"Manual"},{value:"Careers",label:"Careers"}]}
                  selected={filters.intake_sources || []}
                  onChange={v => setFilters(f => ({...f, intake_sources: v}))}
                  placeholder="All sources"
                  widthClass="w-full"
                />
              </div>

              <div className="flex flex-col gap-1.5 min-w-0">
                <label className="text-xs font-medium text-gray-500">Uploaded Month</label>
                <MultiSelectDropdown
                  options={UPLOAD_MONTH_OPTIONS}
                  selected={filters.upload_months || []}
                  onChange={v => setFilters(f => ({ ...f, upload_months: v }))}
                  placeholder="All months"
                  widthClass="w-full"
                  searchable
                />
              </div>

              <div className="flex flex-col gap-1.5 min-w-0">
                <label className="text-xs font-medium text-gray-500">Uploaded Year</label>
                <MultiSelectDropdown
                  options={uploadYearOptions}
                  selected={filters.upload_years || []}
                  onChange={v => setFilters(f => ({ ...f, upload_years: v }))}
                  placeholder="All years"
                  widthClass="w-full"
                />
              </div>

              <div className="flex flex-col gap-1.5 min-w-0">
                <label className="text-xs font-medium text-gray-500">Uploaded Dates</label>
                <MultiSelectDropdown
                  options={UPLOAD_DAY_OPTIONS}
                  selected={filters.upload_days || []}
                  onChange={v => setFilters(f => ({ ...f, upload_days: v }))}
                  placeholder="All dates"
                  widthClass="w-full"
                  searchable
                />
              </div>

              <div className="flex flex-col gap-1.5 min-w-0">
                <label className="text-xs font-medium text-gray-500">Location</label>
                <input
                  type="text"
                  placeholder="City or Remote"
                  className="w-full bg-white border border-gray-200 rounded-xl px-3.5 py-2.5 text-sm text-gray-700 outline-none focus:border-purple-400 transition-colors"
                  value={filters.location}
                  onChange={e => setFilters(f => ({ ...f, location: e.target.value }))}
                />
              </div>

              {filters.role_id && (
                <div className="flex flex-col gap-1.5 min-w-0">
                  <label className="text-xs font-medium text-gray-500">Show</label>
                  <select
                    className="w-full bg-white border border-gray-200 rounded-xl px-3.5 py-2.5 text-sm text-gray-700 outline-none focus:border-purple-400 transition-colors"
                    value={filters.limit}
                    onChange={e => setFilters(f => ({ ...f, limit: parseInt(e.target.value) }))}
                  >
                    {[10, 20, 50, 100].map(n => <option key={n} value={n}>{n}</option>)}
                  </select>
                </div>
              )}

              <div className="col-span-full flex flex-wrap items-center gap-3 pt-3 border-t border-gray-100">
                <button
                  onClick={() => {
                    setDirPage(1);
                    setAppliedFilters({ ...filters });
                  }}
                  className="px-6 py-2.5 bg-purple-600 text-white rounded-xl text-sm font-semibold hover:bg-purple-700 transition-colors duration-150 shadow-sm"
                >
                  Apply
                </button>
                <button
                  onClick={() => {
                    setFilters(initFilters);
                    setAppliedFilters(initFilters);
                    setSearchTerm('');
                    setDirPage(1);
                  }}
                  className="px-5 py-2.5 text-gray-500 rounded-xl text-sm font-medium hover:text-gray-700 transition-colors duration-150"
                >
                  Reset
                </button>
                <button
                  onClick={() => setShowReportModal(true)}
                  className="px-5 py-2.5 bg-white border border-gray-200 text-gray-700 rounded-xl text-sm font-semibold hover:bg-gray-50 hover:border-gray-300 transition-colors duration-150 flex items-center gap-2 shadow-xs"
                  title="Generate Candidate Shortlist Report (CSV, Excel, PDF)"
                >
                  <FileSpreadsheet size={14} className="text-purple-600" />
                  <span>Generate Report</span>
                </button>
              </div>
            </div>
          )}

          {/* ── Candidate Table ── */}
          <div className="bg-white rounded-2xl border border-gray-200 shadow-sm flex-1 flex flex-col overflow-hidden min-h-0">
          <div className="overflow-x-auto flex-1 flex flex-col min-h-0">
          <div className={`${appliedFilters.role_id ? 'min-w-[1060px]' : 'min-w-[740px]'} flex-1 flex flex-col min-h-0`}>
          {/* Table header */}
          <div className={`grid ${appliedFilters.role_id ? 'grid-cols-[36px_minmax(200px,1fr)_86px_82px_82px_82px_86px_104px_88px_88px_44px]' : 'grid-cols-[40px_1fr_90px_140px_100px_100px_56px]'} gap-3 px-6 py-3 border-b border-gray-100 text-xs font-semibold text-gray-500 uppercase tracking-wider shrink-0 items-center bg-gray-50/50`}>
            <div className="flex items-center justify-center" onClick={toggleAll}>
              <div className={`w-5 h-5 rounded flex items-center justify-center border transition-colors cursor-pointer ${allSelected ? 'bg-purple-600 border-purple-600' : 'border-gray-300 hover:border-purple-400'}`}>
                {allSelected && <span className="text-white text-xs font-bold">✓</span>}
              </div>
            </div>
            <div>Candidate</div>
            {appliedFilters.role_id && (
              <>
                <div className="text-center font-bold text-purple-700">Total Score</div>
                <div className="text-center font-bold text-violet-700">Critical</div>
                <div className="text-center font-bold text-rose-700">Required</div>
                <div className="text-center font-bold text-emerald-700">Preferred</div>
              </>
            )}
            <div className="text-center">Experience</div>
            <div className="text-center">Education</div>
            <div className="text-center">Status</div>
            <div>Location</div>
            <div></div>
          </div>

          {/* Rows - Scrollable */}
          <div 
            className="flex-1 overflow-y-auto divide-y divide-gray-100" 
            style={{ 
              overscrollBehavior: 'contain',
              maxHeight: '500px',  // ← This triggers scrolling when content exceeds 600px
              minHeight: '400px'
            }}
          >
            {loading ? (
              <div className="flex items-center justify-center gap-3 py-24 text-gray-500">
                <Loader2 size={24} className="animate-spin text-purple-600" />
                <span className="text-sm font-medium">Syncing directory...</span>
              </div>
            ) : candidates.length === 0 ? (
              <div className="flex flex-col items-center justify-center gap-4 py-24 text-center">
                <Database size={48} className="text-gray-300" />
                <div>
                  {(appliedFilters.pool !== 'all' || appliedFilters.location || appliedFilters.min_exp > 0 || (appliedFilters.education?.length > 0) || (appliedFilters.intake_sources?.length > 0) || (appliedFilters.upload_years?.length > 0) || (appliedFilters.upload_months?.length > 0) || (appliedFilters.upload_days?.length > 0) || (appliedFilters.tags?.length > 0) || appliedFilters.tag || searchTerm) ? (
                    <>
                      <p className="text-lg font-semibold text-gray-800 mb-1">No matching candidates found</p>
                      <p className="text-sm text-gray-500">Try adjusting or resetting your active filters</p>
                    </>
                  ) : (
                    <>
                      <p className="text-lg font-semibold text-gray-800 mb-1">Directory is empty</p>
                      <p className="text-sm text-gray-500">Upload resumes to get started</p>
                    </>
                  )}
                </div>
              </div>
            ) : filteredCandidates.length === 0 ? (
              <div className="flex flex-col items-center justify-center gap-4 py-24 text-center">
                <Search size={48} className="text-gray-300" />
                <div>
                  <p className="text-lg font-semibold text-gray-800 mb-1">No matches found</p>
                  <p className="text-sm text-gray-500">Try adjusting your search query</p>
                </div>
              </div>
            ) : (
              paginatedCandidates.map(c => (
                <div
                  key={c.id}
                  onClick={() => setDrawerCandidate(c)}
                  className={`grid ${appliedFilters.role_id ? 'grid-cols-[36px_minmax(200px,1fr)_86px_82px_82px_82px_86px_104px_88px_88px_44px]' : 'grid-cols-[40px_1fr_90px_140px_100px_100px_56px]'} gap-3 px-6 py-4 items-center cursor-pointer transition-colors duration-150 group ${drawerCandidate?.id === c.id ? 'bg-purple-50' : 'hover:bg-gray-50'}`}
                >
                  {/* Checkbox */}
                  <div className="flex items-center justify-center" onClick={e => { e.stopPropagation(); toggle(c.id); }}>
                    <div className={`w-5 h-5 rounded flex items-center justify-center border transition-colors ${selectedIds.has(c.id) ? 'bg-purple-60 border-purple-600' : 'border-gray-300 hover:border-purple-400'}`}>
                      {selectedIds.has(c.id) && <span className="text-white text-xs font-bold">✓</span>}
                    </div>
                  </div>

                  {/* Identity */}
                  <div className="flex items-center gap-3 min-w-0">
                    <div className="w-10 h-10 rounded-xl bg-purple-100 border border-purple-200 flex items-center justify-center font-semibold text-sm text-purple-700 group-hover:border-purple-300 transition-colors shrink-0">
                      {(c.full_name || '?').split(' ').map(n => n[0]).join('').slice(0, 2)}
                    </div>
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <p className="font-semibold text-gray-800 text-sm truncate m-0">{c.full_name || '—'}</p><span className="text-xs text-violet-700">{c.intake_source || 'Manual'}</span>
                        {(c.tags && c.tags.length > 0) || (c.manual_tags && c.manual_tags.length > 0) ? (
                          <>
                            {(c.tags || []).slice(0, 3).map((t, idx) => (
                              <span 
                                key={`job-${idx}`} 
                                className="inline-flex items-center gap-1 text-[10px] px-1.5 py-0.5 rounded font-medium text-purple-700 bg-purple-50 border border-purple-200"
                                title={`Job Role Tag: ${t}`}
                              >
                                <Briefcase size={10} className="text-purple-600" /> {t}
                              </span>
                            ))}
                            {(c.manual_tags || []).slice(0, 3).map((t, idx) => (
                              <span 
                                key={`man-${idx}`} 
                                className="inline-flex items-center gap-1 text-[10px] px-1.5 py-0.5 rounded font-medium text-emerald-700 bg-emerald-50 border border-emerald-200"
                                title={`Manual Tag: ${t}`}
                              >
                                <Tag size={10} className="text-emerald-600" /> {t}
                              </span>
                            ))}
                            {((c.tags?.length || 0) + (c.manual_tags?.length || 0)) > 6 && (
                              <span className="text-[10px] text-gray-400 font-medium">+{((c.tags?.length || 0) + (c.manual_tags?.length || 0)) - 6}</span>
                            )}
                          </>
                        ) : (
                          <span className="inline-flex items-center gap-1 text-[10px] text-gray-500 bg-gray-50 border border-gray-200 px-1.5 py-0.5 rounded font-medium">
                            General Pool
                          </span>
                        )}
                      </div>
                      <InlineEmailEditor candidate={c} fetchCandidates={fetchCandidates} />
                      <div className="flex items-center gap-1.5 flex-wrap mt-0.5 text-xs text-gray-500">
                        {c.current_designation && <span className="font-medium text-gray-600 truncate max-w-[160px]">{c.current_designation}</span>}
                        {c.semantic_score != null && (
                          <span className="inline-flex items-center gap-1 text-[10px] text-purple-700 bg-purple-50 border border-purple-200 px-1.5 py-0.5 rounded font-semibold" title="Semantic Match Score">
                            ⚡ {c.semantic_score}% Match
                          </span>
                        )}
                        {c.education && c.education.length > 0 && (c.education[0].degree || c.education[0].institution) && (
                          <span className="inline-flex items-center text-[10px] text-purple-700 bg-purple-50 border border-purple-200 px-1.5 py-0.2 rounded font-medium">
                            🎓 {c.education[0].degree || c.education[0].institution}
                          </span>
                        )}
                        {c.past_companies && c.past_companies.length > 0 && (
                          <span className="inline-flex items-center text-[10px] text-gray-600 bg-gray-100 border border-gray-200 px-1.5 py-0.2 rounded">
                            Ex-{c.past_companies.slice(0, 2).join(', ')}
                          </span>
                        )}
                      </div>
                    </div>
                  </div>

                  {/* Total, Critical, Required & Preferred Scores */}
                  {appliedFilters.role_id && (() => {
                    const totalPct = c.fit_score != null ? Math.round(c.fit_score) : null;
                    const critTot = c.critical_total || 0;
                    const critMat = c.critical_matched || 0;
                    const critPct = critTot > 0 ? Math.round((critMat / critTot) * 100) : (c.critical_score != null ? Math.round(c.critical_score) : null);

                    const reqTot = c.required_total || 0;
                    const reqMat = c.required_matched || 0;
                    const reqPct = reqTot > 0 ? Math.round((reqMat / reqTot) * 100) : (c.required_score != null ? Math.round(c.required_score) : null);

                    const prefTot = c.preferred_total || 0;
                    const prefMat = c.preferred_matched || 0;
                    const prefPct = prefTot > 0 ? Math.round((prefMat / prefTot) * 100) : (c.preferred_score != null ? Math.round(c.preferred_score) : null);

                    return (
                      <>
                        {/* Total Score */}
                        <div className="flex flex-col items-center justify-center">
                          <span
                            className={`px-2.5 py-1 rounded-lg border text-xs font-extrabold ${SCORE_COLOR(totalPct)}`}
                            title="Weighted ATS Total Score (35% Critical, 25% Required, 10% Preferred, 15% Education, 15% Experience)"
                          >
                            {totalPct != null ? `${totalPct}%` : '—'}
                          </span>
                        </div>

                        {/* Critical */}
                        <div className="flex flex-col items-center justify-center">
                          <span
                            className={`px-2.5 py-1 rounded-lg border text-xs font-bold ${SCORE_COLOR(critPct)}`}
                            title={critTot > 0 ? `${critMat}/${critTot} critical skills matched` : 'No critical skills'}
                          >
                            {critPct != null ? `${critPct}%` : '—'}
                          </span>
                          {critTot > 0 && (
                            <span className="text-[10px] text-gray-400 font-medium mt-0.5">
                              {critMat}/{critTot}
                            </span>
                          )}
                        </div>

                        {/* Required */}
                        <div className="flex flex-col items-center justify-center">
                          <span 
                            className={`px-2.5 py-1 rounded-lg border text-xs font-bold ${SCORE_COLOR(reqPct)}`}
                            title={reqTot > 0 ? `${reqMat}/${reqTot} required skills matched` : 'No required skills'}
                          >
                            {reqPct != null ? `${reqPct}%` : '—'}
                          </span>
                          {reqTot > 0 && (
                            <span className="text-[10px] text-gray-400 font-medium mt-0.5">
                              {reqMat}/{reqTot}
                            </span>
                          )}
                        </div>

                        {/* Preferred */}
                        <div className="flex flex-col items-center justify-center">
                          <span 
                            className={`px-2.5 py-1 rounded-lg border text-xs font-bold ${SCORE_COLOR(prefPct)}`}
                            title={prefTot > 0 ? `${prefMat}/${prefTot} preferred skills matched` : 'No preferred skills'}
                          >
                            {prefPct != null ? `${prefPct}%` : '—'}
                          </span>
                          {prefTot > 0 && (
                            <span className="text-[10px] text-gray-400 font-medium mt-0.5">
                              {prefMat}/{prefTot}
                            </span>
                          )}
                        </div>
                      </>
                    );
                  })()}

                  {/* Exp */}
                  <div className="flex flex-col items-center justify-center text-center">
                    <span className="text-xs font-semibold text-gray-700">{c.total_experience_years ?? '—'} yrs</span>
                    {appliedFilters.role_id && c.experience_score != null && (
                      <span className={`mt-0.5 px-2 py-0.5 rounded border text-[10px] font-bold ${SCORE_COLOR(Math.round(c.experience_score))}`}>
                        {Math.round(c.experience_score)}%
                      </span>
                    )}
                  </div>

                  {/* Education */}
                  <div className="flex flex-col items-center justify-center text-center min-w-0">
                    {appliedFilters.role_id && c.education_score != null && (
                      <span className={`px-2 py-0.5 rounded border text-[10px] font-bold ${SCORE_COLOR(Math.round(c.education_score))}`}>
                        {Math.round(c.education_score)}%
                      </span>
                    )}
                    <span
                      className="text-[11px] text-gray-600 font-medium truncate max-w-full mt-0.5"
                      title={Array.isArray(c.education) && c.education.length > 0 ? c.education.map(e => e.degree || e.institution).filter(Boolean).join(', ') : 'No degree listed'}
                    >
                      {Array.isArray(c.education) && c.education.length > 0
                        ? (c.education.map(e => e.degree || e.institution).filter(Boolean).slice(0, 2).join(', ') || '—')
                        : '—'}
                    </span>
                  </div>

                  {/* Status */}
                  <div className="flex justify-center">
                    <span className={`px-3 py-1 rounded-lg border text-xs font-medium ${STATUS_STYLE[c.status?.toLowerCase()] || 'bg-gray-50 border-gray-200 text-gray-600'}`}>
                      {c.status || 'New'}
                    </span>
                  </div>

                  {/* Location */}
                  <div className="flex items-center gap-1.5 text-gray-500 min-w-0">
                    <MapPin size={12} className="shrink-0" />
                    <span className="text-xs truncate">{c.location || 'N/A'}</span>
                  </div>

                  {/* Delete */}
                  <div className="flex justify-center" onClick={e => handleDelete(c.id, e)}>
                    <button aria-label="Delete candidate permanently" className="p-2 rounded-lg text-gray-300 hover:text-rose-600 hover:bg-rose-50 transition-colors duration-150 opacity-0 group-hover:opacity-100">
                      <Trash2 size={15} />
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>

          {/* ── Directory Pagination Bar ── */}
          </div>
          </div>
          {filteredCandidates.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-3 px-6 py-3.5 border-t border-gray-100 bg-gray-50/70 text-xs text-gray-600 rounded-b-2xl">
              <div className="flex items-center gap-2">
                <span>
                  Showing <strong className="text-gray-800">{dirPageSize === 'all' ? 1 : Math.min((dirPage - 1) * Number(dirPageSize) + 1, totalCandidates)}</strong>–<strong className="text-gray-800">{dirPageSize === 'all' ? totalCandidates : Math.min(dirPage * Number(dirPageSize), totalCandidates)}</strong> of <strong className="text-gray-800">{totalCandidates}</strong> candidates
                </span>
              </div>

              <div className="flex items-center gap-4">
                <div className="flex items-center gap-1.5">
                  <span className="text-gray-500">Rows per page:</span>
                  <select
                    value={dirPageSize}
                    onChange={(e) => {
                      const val = e.target.value === 'all' ? 'all' : Number(e.target.value);
                      setDirPageSize(val);
                      setDirPage(1);
                    }}
                    className="bg-white border border-gray-200 rounded-lg px-2 py-1 text-xs text-gray-700 outline-none focus:border-purple-400 shadow-2xs"
                  >
                    <option value={25}>25</option>
                    <option value={50}>50</option>
                    <option value={100}>100</option>
                    <option value="all">All</option>
                  </select>
                </div>

                {dirPageSize !== 'all' && totalDirPages > 1 && (
                  <div className="flex items-center gap-1">
                    <button
                      onClick={() => setDirPage(1)}
                      disabled={dirPage === 1}
                      className="p-1 rounded-md border border-gray-200 bg-white text-gray-600 hover:bg-gray-100 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                      title="First page"
                    >
                      <ChevronsLeft size={14} />
                    </button>
                    <button
                      onClick={() => setDirPage(p => Math.max(1, p - 1))}
                      disabled={dirPage === 1}
                      className="p-1 rounded-md border border-gray-200 bg-white text-gray-600 hover:bg-gray-100 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                      title="Previous page"
                    >
                      <ChevronLeft size={14} />
                    </button>
                    <span className="px-2.5 py-1 font-semibold text-gray-700 bg-white border border-gray-200 rounded-md text-[11px]">
                      Page {dirPage} of {totalDirPages}
                    </span>
                    <button
                      onClick={() => setDirPage(p => Math.min(totalDirPages, p + 1))}
                      disabled={dirPage === totalDirPages}
                      className="p-1 rounded-md border border-gray-200 bg-white text-gray-600 hover:bg-gray-100 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                      title="Next page"
                    >
                      <ChevronRight size={14} />
                    </button>
                    <button
                      onClick={() => setDirPage(totalDirPages)}
                      disabled={dirPage === totalDirPages}
                      className="p-1 rounded-md border border-gray-200 bg-white text-gray-600 hover:bg-gray-100 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                      title="Last page"
                    >
                      <ChevronsRight size={14} />
                    </button>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
        </>
      )}

      {/* ── Bulk Action Bar ── */}
{anySelected && (
  <div className="fixed bottom-8 left-1/2 -translate-x-1/2 z-50 flex items-center gap-4 px-8 py-4 bg-white rounded-2xl border border-purple-200 shadow-2xl">
    <span className="text-sm font-semibold text-purple-600">{selectedIds.size} selected</span>
    <div className="w-px h-6 bg-gray-200" />
    
    {/* ── SELECT ALL BUTTON ── */}
    <button
      onClick={toggleAll}
      className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-purple-50 border border-purple-300 text-purple-700 text-sm font-medium hover:bg-purple-100 transition-colors duration-150"
    >
      <CheckSquare size={14} /> {allSelected ? 'Deselect All' : 'Select All'}
    </button>
    
    <button
      onClick={() => setShowScore(true)}
      className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-gray-50 border border-gray-200 text-gray-700 text-sm font-medium hover:bg-purple-50 hover:border-purple-300 hover:text-purple-700 transition-colors duration-150"
    >
      <Star size={14} /> Score vs Role
    </button>
    <button
      onClick={() => {
        setBulkTagInput('');
        setBulkSelectedTags([]);
        setBulkTagAction('add');
        setShowBulkTagModal(true);
      }}
      className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-gray-50 border border-gray-200 text-gray-700 text-sm font-medium hover:bg-purple-50 hover:border-purple-300 hover:text-purple-700 transition-colors duration-150"
    >
      <Tag size={14} /> Manage Tags
    </button>
    <button
      onClick={() => setShowInvite(true)}
      className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-gray-50 border border-gray-200 text-gray-700 text-sm font-medium hover:bg-indigo-50 hover:border-indigo-300 hover:text-indigo-700 transition-colors duration-150"
    >
      <Send size={14} /> Send Invite
    </button>
    <button
      onClick={async () => {
        if(!confirm('Are you sure you want to delete these candidates?')) return;
        try {
          const r = await fetch('/api/source/candidates/bulk-delete', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ candidate_ids: Array.from(selectedIds) }),
            credentials: 'include'
          });
          if(r.ok) {
            toast.success('Candidates deleted successfully');
            setSelectedIds(new Set());
            fetchCandidates();
          } else {
            toast.error('Failed to delete candidates');
          }
        } catch(e) {
          toast.error('Error deleting candidates');
        }
      }}
      className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-600 text-sm font-medium hover:bg-rose-100 hover:border-rose-300 transition-colors duration-150"
    >
      <Trash2 size={14} /> Delete
    </button>

    <button onClick={clearSel} className="p-2.5 rounded-xl text-gray-400 hover:text-gray-600 hover:bg-gray-50 transition-colors duration-150">
      <X size={16} />
    </button>
  </div>
)}

      {/* ── Candidate Profile Drawer ── */}
      <CandidateDrawer
        candidate={drawerCandidate}
        jobRoles={jobRoles}
        roleId={appliedFilters.role_id}
        onClose={() => setDrawerCandidate(null)}
        onRefresh={fetchCandidates}
      />

      {/* ── Quick Upload Modal ── */}
      {showUpload && (
        <Modal onClose={() => setShowUpload(false)} title="Upload Resume">
          <input ref={quickUploadFileRef} type="file" accept=".pdf,.doc,.docx,.txt,.zip" className="hidden" onChange={handleUpload} multiple />
          <button
            onClick={() => quickUploadFileRef.current?.click()}
            disabled={uploading}
            className="flex flex-col items-center gap-6 w-full border-2 border-dashed border-gray-300 rounded-2xl p-16 hover:border-purple-400 hover:bg-purple-50/50 transition-colors duration-150 cursor-pointer"
          >
            {uploading ? (
              <><Loader2 size={40} className="text-purple-600 animate-spin" /><p className="text-sm font-medium text-gray-700">Processing resume...</p></>
            ) : (
              <><Upload size={40} className="text-purple-400" /><div><p className="text-base font-semibold text-gray-800 mb-1">Click to select file(s)</p><p className="text-sm text-gray-500">PDF, DOC, DOCX, TXT, ZIP</p></div></>
            )}
          </button>
        </Modal>
      )}

      {/* ── Upload Tag Assignment Modal ── */}
      {showUploadTagModal && (
        <Modal onClose={handleCancelUploadTagModal} title="Upload Resumes">
          <div className="flex flex-col gap-4">
            {/* Staged Files Preview */}
            <div className="bg-gray-50 rounded-xl p-3.5 border border-gray-200/80 max-h-36 overflow-y-auto">
              <div className="text-xs font-semibold text-gray-700 mb-2 flex justify-between items-center">
                <span className="flex items-center gap-1.5 font-bold">
                  <FileText size={14} className="text-purple-600" />
                  Selected Files ({stagedUploadFiles.length})
                </span>
                <span className="text-[11px] text-gray-400 font-medium">PDF, DOCX, TXT, ZIP</span>
              </div>
              <div className="flex flex-col gap-1.5">
                {stagedUploadFiles.slice(0, 5).map((file, i) => (
                  <div key={i} className="text-xs text-gray-600 flex items-center justify-between gap-2 py-0.5 px-1.5 rounded hover:bg-gray-100">
                    <span className="truncate flex-1 font-medium">{file.name}</span>
                    <span className="text-[11px] text-gray-400 shrink-0 font-mono">{(file.size / 1024).toFixed(0)} KB</span>
                  </div>
                ))}
                {stagedUploadFiles.length > 5 && (
                  <span className="text-[11px] text-purple-600 font-medium italic mt-0.5">
                    +{stagedUploadFiles.length - 5} more files selected
                  </span>
                )}
              </div>
            </div>

            {/* Target Month Folder (Optional) */}
            {Array.isArray(repoFolders) && repoFolders.length > 0 && (
              <div>
                <label className="block text-xs font-bold text-gray-700 mb-1">
                  Target Month Folder
                </label>
                <select
                  className="form-input w-full text-xs"
                  value={uploadTargetMonth}
                  onChange={e => setUploadTargetMonth(e.target.value)}
                >
                  <option value="">Auto-Detect / Current Month Folder</option>
                  {repoFolders.map(f => (
                    <option key={f.id} value={f.id}>
                      {f.label || f.id} ({f.count || 0} resumes)
                    </option>
                  ))}
                </select>
              </div>
            )}

            {/* TAG ASSIGNMENT SECTION */}
            <div className="flex flex-col gap-3">
              {/* 1. Job Role Tags */}
              <div className="p-3 bg-purple-50/50 rounded-xl border border-purple-100 flex flex-col gap-2">
                <div className="flex items-center justify-between">
                  <label className="text-xs font-bold text-purple-900 flex items-center gap-1.5">
                    <Briefcase size={13} className="text-purple-600" />
                    Job Role Tags
                  </label>
                  <span className="text-[10px] text-purple-700 bg-purple-100/70 px-2 py-0.5 rounded-full font-semibold">
                    ATS & Match Scoring
                  </span>
                </div>
                <p className="text-[11px] text-gray-500 m-0">
                  Select job roles to evaluate ATS fit and skill matching for these resumes.
                </p>

                <MultiSelectDropdown
                  options={jobRoleTagOptions}
                  selected={uploadSelectedJobTags}
                  onChange={setUploadSelectedJobTags}
                  placeholder="Select Job Role(s)..."
                  emptyText={jobRoleTagOptions.length === 0 ? "No active job roles found. Create job roles in Roles tab." : "No matching job roles"}
                  widthClass="w-full"
                  searchable={true}
                  searchPlaceholder="Search job roles..."
                />

                {uploadSelectedJobTags.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {uploadSelectedJobTags.map(tag => (
                      <span 
                        key={tag} 
                        className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-lg text-xs font-semibold bg-purple-100 text-purple-800 border border-purple-200 shadow-2xs"
                      >
                        <Briefcase size={11} className="text-purple-700" />
                        <span>{tag}</span>
                        <button 
                          type="button" 
                          onClick={() => handleRemoveUploadJobTag(tag)}
                          className="hover:text-red-500 ml-0.5 cursor-pointer transition-colors"
                        >
                          <X size={12} />
                        </button>
                      </span>
                    ))}
                  </div>
                )}
              </div>

              {/* 2. Manual Tags */}
              <div className="p-3 bg-emerald-50/50 rounded-xl border border-emerald-100 flex flex-col gap-2">
                <div className="flex items-center justify-between">
                  <label className="text-xs font-bold text-emerald-950 flex items-center gap-1.5">
                    <Tag size={13} className="text-emerald-600" />
                    Manual Tags
                  </label>
                  <span className="text-[10px] text-emerald-700 bg-emerald-100/70 px-2 py-0.5 rounded-full font-semibold">
                    Custom Repository Filtering
                  </span>
                </div>
                <p className="text-[11px] text-gray-500 m-0">
                  Add custom tags (e.g. Referral, Immediate Joiner, Campus) without creating job roles.
                </p>

                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    placeholder="Type custom manual tag and press Enter..."
                    value={uploadCustomTagInput}
                    onChange={e => setUploadCustomTagInput(e.target.value)}
                    onKeyDown={e => {
                      if (e.key === 'Enter') {
                        e.preventDefault();
                        handleAddUploadCustomTag();
                      }
                    }}
                    className="form-input text-xs flex-1 bg-white border border-gray-200 rounded-xl px-3 py-2 text-gray-700 outline-none focus:border-emerald-400 transition-colors"
                  />
                  <button
                    type="button"
                    onClick={handleAddUploadCustomTag}
                    disabled={!uploadCustomTagInput.trim()}
                    className="px-3.5 py-2 text-xs font-semibold bg-emerald-600 hover:bg-emerald-700 text-white rounded-xl flex items-center gap-1 transition-colors disabled:opacity-40 cursor-pointer shrink-0 shadow-2xs"
                  >
                    <Plus size={13} /> Add Tag
                  </button>
                </div>

                {uploadSelectedManualTags.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {uploadSelectedManualTags.map(tag => (
                      <span 
                        key={tag} 
                        className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-lg text-xs font-semibold bg-emerald-100 text-emerald-800 border border-emerald-200 shadow-2xs"
                      >
                        <Tag size={11} className="text-emerald-700" />
                        <span>{tag}</span>
                        <button 
                          type="button" 
                          onClick={() => handleRemoveUploadManualTag(tag)}
                          className="hover:text-red-500 ml-0.5 cursor-pointer transition-colors"
                        >
                          <X size={12} />
                        </button>
                      </span>
                    ))}
                  </div>
                )}
              </div>

              {uploadSelectedJobTags.length === 0 && uploadSelectedManualTags.length === 0 && (
                <div className="px-3 py-2 bg-gray-50 border border-gray-200 rounded-xl text-[11px] text-gray-500 italic flex items-center gap-1.5">
                  No tags selected → Resumes will enter the <strong>General Pool (Untagged)</strong>
                </div>
              )}
            </div>

              {/* ── Auto-Tag from ZIP Folder Structure Toggle & Mode ── */}
              <div className="bg-gradient-to-r from-purple-50/70 via-indigo-50/40 to-emerald-50/50 border border-purple-200/90 rounded-2xl p-3.5 flex flex-col gap-3 shadow-2xs">
                <div className="flex items-center justify-between gap-3">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <div className="w-8 h-8 rounded-xl bg-purple-600 text-white flex items-center justify-center shrink-0 shadow-2xs">
                      <Folder size={16} />
                    </div>
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-xs font-bold text-gray-900">Auto-Tag by ZIP Folder Names</span>
                        <span className="text-[10px] px-2 py-0.5 rounded-full bg-purple-100 text-purple-700 font-semibold border border-purple-200">
                          Drive / Folder Structure
                        </span>
                      </div>
                      <p className="text-[11px] text-gray-600 m-0 mt-0.5 leading-tight">
                        Files inside subfolders (e.g. <code>Frontend Developer/John.pdf</code>) automatically inherit their folder name as a tag.
                      </p>
                    </div>
                  </div>
                  <label className="relative inline-flex items-center cursor-pointer shrink-0">
                    <input 
                      type="checkbox" 
                      checked={uploadTagFromFolders} 
                      onChange={e => setUploadTagFromFolders(e.target.checked)} 
                      className="sr-only peer"
                    />
                    <div className="w-10 h-5.5 bg-gray-200 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[3px] after:left-[3px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-purple-600"></div>
                  </label>
                </div>

                {uploadTagFromFolders && (
                  <div className="pt-2.5 border-t border-purple-200/70 flex flex-col gap-2">
                    <span className="text-[11px] font-semibold text-gray-700">Assign folder names as:</span>
                    <div className="grid grid-cols-2 gap-2.5">
                      <button
                        type="button"
                        onClick={() => setUploadFolderTagMode('manual')}
                        className={`flex items-start gap-2.5 p-2.5 rounded-xl border text-left transition-all cursor-pointer ${
                          uploadFolderTagMode === 'manual'
                            ? 'bg-emerald-50 border-emerald-300 text-emerald-950 font-semibold shadow-2xs ring-1 ring-emerald-400'
                            : 'bg-white border-gray-200 text-gray-600 hover:bg-gray-50'
                        }`}
                      >
                        <Tag size={15} className={`mt-0.5 shrink-0 ${uploadFolderTagMode === 'manual' ? 'text-emerald-600' : 'text-gray-400'}`} />
                        <div className="min-w-0">
                          <p className="text-xs font-bold m-0 flex items-center gap-1.5">
                            Manual Tags
                            <span className="w-2 h-2 rounded-full bg-emerald-500"></span>
                          </p>
                          <p className="text-[10px] text-gray-500 m-0 mt-0.5 font-normal leading-tight">
                            Emerald tags for candidate filtering. Does not alter your Job Roles list.
                          </p>
                        </div>
                      </button>

                      <button
                        type="button"
                        onClick={() => setUploadFolderTagMode('job')}
                        className={`flex items-start gap-2.5 p-2.5 rounded-xl border text-left transition-all cursor-pointer ${
                          uploadFolderTagMode === 'job'
                            ? 'bg-purple-100/80 border-purple-300 text-purple-950 font-semibold shadow-2xs ring-1 ring-purple-400'
                            : 'bg-white border-gray-200 text-gray-600 hover:bg-gray-50'
                        }`}
                      >
                        <Briefcase size={15} className={`mt-0.5 shrink-0 ${uploadFolderTagMode === 'job' ? 'text-purple-600' : 'text-gray-400'}`} />
                        <div className="min-w-0">
                          <p className="text-xs font-bold m-0 flex items-center gap-1.5">
                            Job Role Tags
                            <span className="w-2 h-2 rounded-full bg-purple-600"></span>
                          </p>
                          <p className="text-[10px] text-gray-500 m-0 mt-0.5 font-normal leading-tight">
                            Purple tags. Automatically creates matching Job Roles for ATS scoring.
                          </p>
                        </div>
                      </button>
                    </div>
                  </div>
                )}
              </div>

              {/* General Pool Notice */}
              <div className="bg-amber-50/80 border border-amber-200 rounded-xl p-2.5 text-[11px] text-amber-800 leading-snug">
                💡 <strong>Tip:</strong> Job role tagging is optional. Resumes without tags land in the <strong>General Pool</strong> and can be tagged, re-tagged, or filtered at any time.
              </div>

            {/* Modal Actions */}
            <div className="flex justify-end gap-2.5 pt-3 border-t border-gray-100 mt-1">
              <button 
                type="button" 
                className="px-4 py-2 text-xs font-medium text-gray-600 hover:bg-gray-100 rounded-xl transition-colors"
                onClick={handleCancelUploadTagModal}
                disabled={uploading}
              >
                Cancel
              </button>
              <button 
                type="button" 
                onClick={handleConfirmUploadWithTags}
                disabled={uploading || stagedUploadFiles.length === 0}
                className="bg-purple-600 hover:bg-purple-700 text-white font-semibold py-2 px-4 rounded-xl text-xs transition-colors flex items-center gap-1.5 disabled:opacity-50 shadow-sm"
              >
                {uploading ? <Loader2 size={14} className="animate-spin" /> : <Upload size={14} />}
                {((uploadSelectedJobTags.length + uploadSelectedManualTags.length) > 0)
                  ? `Upload ${stagedUploadFiles.length} File(s) with ${uploadSelectedJobTags.length + uploadSelectedManualTags.length} Tag(s)` 
                  : `Upload ${stagedUploadFiles.length} File(s) to General Pool`}
              </button>
            </div>
          </div>
        </Modal>
      )}

      {/* ── New / Edit Role Modal ── */}
      {showNewRole && (
        <Modal onClose={() => setShowNewRole(false)} title={newRole.id ? "Edit Job Role" : "Create Job Role"}>
          <form onSubmit={handleSaveRole} className="flex flex-col gap-5">
            <Field label="Role Title" required>
              <input required className="form-input" placeholder="e.g. Senior Backend Engineer" value={newRole.title} onChange={e => setNewRole(r => ({ ...r, title: e.target.value }))} />
            </Field>
            <Field label="Description">
              <textarea rows={3} className="form-input resize-none" placeholder="Describe requirements..." value={newRole.description} onChange={e => setNewRole(r => ({ ...r, description: e.target.value }))} />
            </Field>
            <Field label="Min. Experience (years)">
              <input type="number" min={0} className="form-input" value={newRole.min_experience} onChange={e => setNewRole(r => ({ ...r, min_experience: parseInt(e.target.value) || 0 }))} />
            </Field>



            <div>
              <label className="flex items-center gap-2 mb-3"><input type="checkbox" checked={!!newRole.careers_published} onChange={e=>setNewRole(r=>({...r,careers_published:e.target.checked}))}/> Publish to public careers portal</label>
              <label className="text-sm font-medium text-gray-700">Education requirements (any selected qualification)</label>
              <MultiSelectDropdown options={[...new Set([...educationCatalog, ...(newRole.education_requirements || [])])].map(v => ({value:v,label:v}))}
                selected={newRole.education_requirements || []} onChange={v => setNewRole(r => ({...r, education_requirements:v}))}
                placeholder="No education requirement" widthClass="w-full" searchable />
            </div>

            {/* Skills Builder */}
            <div>
              <div className="flex items-center justify-between mb-2">
                <label className="block text-xs font-semibold text-gray-700 uppercase tracking-wider">
                  Role Skills ({newRole.required_skills.length})
                </label>
                <span className="text-[11px] font-semibold flex items-center gap-1.5 flex-wrap">
                  <span className="text-violet-700 bg-violet-50 border border-violet-200 px-2.5 py-0.5 rounded-lg font-bold">
                    {newRole.required_skills.filter(s => {
                      const l = (s.level || 'required').toLowerCase();
                      return l === 'critical';
                    }).length} Critical
                  </span>
                  <span className="text-rose-700 bg-rose-50 border border-rose-200 px-2.5 py-0.5 rounded-lg font-bold">
                    {newRole.required_skills.filter(s => {
                      const l = (s.level || 'required').toLowerCase();
                      return l === 'required' || l === 'expert' || l === 'advanced';
                    }).length} Required
                  </span>
                  <span className="text-emerald-700 bg-emerald-50 border border-emerald-200 px-2.5 py-0.5 rounded-lg font-bold">
                    {newRole.required_skills.filter(s => {
                      const l = (s.level || 'required').toLowerCase();
                      return l === 'preferred' || l === 'optional' || l === 'intermediate' || l === 'beginner';
                    }).length} Preferred
                  </span>
                </span>
              </div>


              {/* Existing skill chips */}
              {newRole.required_skills.length > 0 && (
                <div className="flex flex-wrap gap-2 mb-3 max-h-48 overflow-y-auto p-2 bg-gray-50 border border-gray-100 rounded-xl">
                  {newRole.required_skills.map((s, i) => {
                    const skillName = s.name || s.skill || (typeof s === 'string' ? s : '');
                    const rawLvl = (s.level || 'required').toLowerCase();
                    const isCrit = rawLvl === 'critical';
                    const isReq = rawLvl === 'required' || rawLvl === 'expert' || rawLvl === 'advanced';
                    const isEditingThis = editingSkillIdx === i;

                    if (isEditingThis) {
                      return (
                        <div key={i} className="flex items-center gap-1.5 p-1 bg-white border-2 border-purple-400 rounded-xl shadow-xs">
                          <input
                            type="text"
                            autoFocus
                            className="text-xs px-2 py-1 border border-gray-200 rounded-lg outline-none text-gray-800 w-32"
                            value={editingSkillName}
                            onChange={e => setEditingSkillName(e.target.value)}
                            onKeyDown={e => {
                              if (e.key === 'Enter') {
                                e.preventDefault();
                                if (editingSkillName.trim()) {
                                  updateSkillInRole(i, { skill: editingSkillName.trim(), name: editingSkillName.trim() });
                                }
                                setEditingSkillIdx(null);
                              } else if (e.key === 'Escape') {
                                setEditingSkillIdx(null);
                              }
                            }}
                          />
                          <button
                            type="button"
                            onClick={() => toggleSkillLevel(i)}
                            className={`px-2.5 py-0.5 rounded-lg text-[10px] font-black uppercase tracking-wider transition-all cursor-pointer ${
                              isCrit
                                ? 'bg-violet-100 text-violet-800 border border-violet-300'
                                : isReq
                                ? 'bg-rose-100 text-rose-800 border border-rose-300'
                                : 'bg-emerald-100 text-emerald-800 border border-emerald-300'
                            }`}
                            title="Click to toggle level (Critical → Required → Preferred)"
                          >
                            {isCrit ? 'Critical' : isReq ? 'Required' : 'Preferred'}
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              if (editingSkillName.trim()) {
                                updateSkillInRole(i, { skill: editingSkillName.trim(), name: editingSkillName.trim() });
                              }
                              setEditingSkillIdx(null);
                            }}
                            className="p-1 rounded-md text-emerald-600 hover:bg-emerald-50 cursor-pointer"
                            title="Save"
                          >
                            <Check size={12} />
                          </button>
                          <button
                            type="button"
                            onClick={() => setEditingSkillIdx(null)}
                            className="p-1 rounded-md text-gray-400 hover:bg-gray-100 cursor-pointer"
                            title="Cancel"
                          >
                            <X size={12} />
                          </button>
                        </div>
                      );
                    }

                    return (
                      <div
                        key={i}
                        className={`group flex items-center gap-2 pl-3 pr-2 py-1.5 rounded-xl text-xs font-medium border transition-all ${
                          isCrit
                            ? 'bg-violet-50/80 border-violet-200 hover:border-violet-300 text-gray-900'
                            : isReq
                            ? 'bg-rose-50/80 border-rose-200 hover:border-rose-300 text-gray-900'
                            : 'bg-emerald-50/80 border-emerald-200 hover:border-emerald-300 text-gray-900'
                        }`}
                      >
                        {/* Skill Name */}
                        <span
                          onClick={() => { setEditingSkillIdx(i); setEditingSkillName(skillName); }}
                          className="cursor-pointer hover:underline font-bold text-gray-900 text-xs"
                          title="Click to edit name"
                        >
                          {skillName}
                        </span>

                        {/* Level badge (click to toggle) */}
                        <button
                          type="button"
                          onClick={() => toggleSkillLevel(i)}
                          className={`px-2 py-0.5 rounded-md text-[10px] font-black uppercase tracking-wider cursor-pointer transition-transform active:scale-95 shadow-2xs ${
                            isCrit
                              ? 'bg-violet-100 text-violet-800 border border-violet-300 hover:bg-violet-200'
                              : isReq
                              ? 'bg-rose-100 text-rose-800 border border-rose-300 hover:bg-rose-200'
                              : 'bg-emerald-100 text-emerald-800 border border-emerald-300 hover:bg-emerald-200'
                          }`}
                          title="Click to toggle level (Critical → Required → Preferred)"
                        >
                          {isCrit ? 'Critical' : isReq ? 'Required' : 'Preferred'}
                        </button>

                        {/* Edit button */}
                        <button
                          type="button"
                          onClick={() => { setEditingSkillIdx(i); setEditingSkillName(skillName); }}
                          className={`p-0.5 rounded cursor-pointer ${
                            isCrit ? 'text-gray-400 hover:text-violet-700' : isReq ? 'text-gray-400 hover:text-rose-700' : 'text-gray-400 hover:text-emerald-700'
                          }`}
                          title="Edit skill name"
                        >
                          <Edit size={11} />
                        </button>

                        {/* Remove button */}
                        <button
                          type="button"
                          onClick={() => removeSkillFromRole(i)}
                          className="p-0.5 text-gray-400 hover:text-rose-600 rounded cursor-pointer"
                          title="Remove skill"
                        >
                          <X size={11} />
                        </button>
                      </div>
                    );
                  })}
                </div>
              )}

              {/* Add new skill row */}
              <div className="flex items-center gap-2">
                <input
                  type="text"
                  className="bg-gray-50 border border-gray-200 rounded-xl px-4 py-2.5 text-sm text-gray-800 placeholder-gray-400 outline-none focus:border-purple-500 focus:bg-white transition-colors"
                  style={{ flex: '1 1 0%', minWidth: '0' }}
                  placeholder="Skill name e.g. Python"
                  value={newSkillInput.name}
                  onChange={e => setNewSkillInput(s => ({ ...s, name: e.target.value }))}
                  onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); addSkillToRole(); } }}
                />
                <select
                  className="bg-gray-50 border border-gray-200 rounded-xl px-3 py-2.5 text-sm text-gray-800 outline-none focus:border-purple-500 focus:bg-white transition-colors cursor-pointer shrink-0 font-medium"
                  style={{ width: '135px' }}
                  value={newSkillInput.level}
                  onChange={e => setNewSkillInput(s => ({ ...s, level: e.target.value }))}
                >
                  <option value="critical">Critical</option>
                  <option value="required">Required</option>
                  <option value="preferred">Preferred</option>
                </select>
                <button
                  type="button"
                  onClick={addSkillToRole}
                  className="px-4 py-2.5 rounded-xl bg-purple-600 text-white text-sm font-semibold hover:bg-purple-700 transition-colors whitespace-nowrap shrink-0 flex items-center justify-center gap-1 shadow-sm"
                >
                  + Add
                </button>
              </div>
              <p className="text-[10px] text-gray-400 mt-1.5">
                Click a skill's badge to toggle between <strong className="text-violet-700 font-bold">Critical</strong>, <strong className="text-rose-700 font-bold">Required</strong>, and <strong className="text-emerald-700 font-bold">Preferred</strong>, or click the name to edit.
              </p>
            </div>

            <div className="flex gap-3 pt-2">
              <button type="button" onClick={() => setShowNewRole(false)} className="flex-1 py-3 rounded-xl bg-gray-100 border border-gray-200 text-gray-600 text-sm font-medium hover:bg-gray-200 transition-colors">Cancel</button>
              <button
                type="submit"
                className="flex-1 py-3 rounded-xl bg-purple-600 text-white text-sm font-semibold shadow-sm transition-colors hover:bg-purple-700"
              >
                {newRole.id ? "Save Changes" : "Create Role"}
              </button>
            </div>
          </form>
        </Modal>
      )}

      {/* ── Score Modal ── */}
      {showScore && (
        <Modal onClose={() => setShowScore(false)} title={`Score ${selectedIds.size} candidate${selectedIds.size > 1 ? 's' : ''}`}>
          <form onSubmit={handleScore} className="flex flex-col gap-5">
            <p className="text-sm text-gray-500">Run AI fit analysis for selected candidates against a job role.</p>
            <Field label="Job Role" required>
              <select required className="form-input" value={scoreRoleId} onChange={e => setScoreRoleId(e.target.value)}>
                <option value="">Select role...</option>
                {jobRoles.map(r => <option key={r.id} value={r.id}>{r.title}</option>)}
              </select>
            </Field>
            <div className="flex gap-3 pt-2">
              <button type="button" onClick={() => setShowScore(false)} className="flex-1 py-3 rounded-xl bg-gray-100 border border-gray-200 text-gray-600 text-sm font-medium hover:bg-gray-200 transition-colors">Cancel</button>
              <button type="submit" disabled={scoring} className="flex-1 py-3 rounded-xl bg-purple-600 text-white text-sm font-semibold hover:bg-purple-700 transition-colors disabled:opacity-50 shadow-sm">
                {scoring ? 'Scoring...' : 'Run AI Score'}
              </button>
            </div>
          </form>
        </Modal>
      )}

      {/* ── Bulk Tag Modal ── */}
      {showBulkTagModal && (
        <Modal onClose={() => setShowBulkTagModal(false)} title={`Manage Tags (${selectedIds.size} selected)`}>
          <form onSubmit={handleBulkTagSubmit} className="flex flex-col gap-4">
            <div className="flex gap-2">
              {[
                { id: 'add', label: 'Add Tags' },
                { id: 'remove', label: 'Remove Tags' },
                { id: 'set', label: 'Replace All Tags' }
              ].map(m => (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => setBulkTagAction(m.id)}
                  className={`flex-1 py-2 px-3 text-xs font-semibold rounded-xl border transition-all ${
                    bulkTagAction === m.id
                      ? 'bg-purple-600 text-white border-purple-600 shadow-sm'
                      : 'bg-gray-50 text-gray-600 border-gray-200 hover:bg-gray-100'
                  }`}
                >
                  {m.label}
                </button>
              ))}
            </div>

            <div>
              <label className="block text-xs font-semibold text-gray-700 mb-1">
                Tag(s) to {bulkTagAction === 'remove' ? 'Remove' : bulkTagAction === 'set' ? 'Set' : 'Add'}
              </label>
              <p className="text-[11px] text-gray-500 mb-2">
                Select active job roles or add custom manual tags to {bulkTagAction === 'remove' ? 'remove from' : bulkTagAction === 'set' ? 'assign as sole tags to' : 'add to'} the {selectedIds.size} selected candidate(s).
              </p>

              {/* Multi-Select Dropdown with Search */}
              <div className="mb-2">
                <MultiSelectDropdown
                  options={jobRoleTagOptions}
                  selected={bulkSelectedTags}
                  onChange={setBulkSelectedTags}
                  placeholder={`Select Job Role(s) to ${bulkTagAction === 'remove' ? 'remove' : bulkTagAction === 'set' ? 'set' : 'add'}...`}
                  emptyText={jobRoleTagOptions.length === 0 ? "No active job roles found. Create job roles in Roles tab." : "No matching job roles"}
                  widthClass="w-full"
                  searchable={true}
                  searchPlaceholder="Search job roles..."
                />
              </div>

              {/* Custom Manual Tag Input */}
              <div className="flex items-center gap-2 mb-2.5">
                <input
                  type="text"
                  placeholder="Or type custom manual tag..."
                  value={bulkCustomTagInput}
                  onChange={e => setBulkCustomTagInput(e.target.value)}
                  onKeyDown={e => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      handleAddBulkCustomTag();
                    }
                  }}
                  className="form-input text-xs flex-1 bg-white border border-gray-200 rounded-xl px-3 py-2 text-gray-700 outline-none focus:border-purple-400 transition-colors"
                />
                <button
                  type="button"
                  onClick={handleAddBulkCustomTag}
                  disabled={!bulkCustomTagInput.trim()}
                  className="px-3.5 py-2 text-xs font-semibold bg-emerald-600 hover:bg-emerald-700 text-white rounded-xl flex items-center gap-1 transition-colors disabled:opacity-40 cursor-pointer shrink-0 shadow-2xs"
                >
                  <Plus size={13} /> Add Tag
                </button>
              </div>

              {/* Selected Tags Display */}
              <div className="flex flex-wrap gap-1.5 min-h-[34px] p-2 bg-gray-50 border border-gray-200 rounded-xl items-center">
                {bulkSelectedTags.length === 0 ? (
                  <span className="text-xs text-gray-400 italic">No tags chosen yet</span>
                ) : (
                  bulkSelectedTags.map(tag => {
                    const isJob = isJobTag(tag);
                    return (
                      <span 
                        key={tag} 
                        className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-semibold shadow-2xs border ${
                          bulkTagAction === 'remove' 
                            ? 'bg-red-100 text-red-800 border-red-200'
                            : isJob 
                              ? 'bg-purple-100 text-purple-800 border-purple-200' 
                              : 'bg-emerald-100 text-emerald-800 border-emerald-200'
                        }`}
                      >
                        {isJob ? <Briefcase size={12} className="text-purple-700" /> : <Tag size={12} className="text-emerald-700" />}
                        <span>{tag}</span>
                        <span className="text-[10px] font-normal opacity-70">({isJob ? 'Job Role' : 'Manual'})</span>
                        <button 
                          type="button" 
                          onClick={() => setBulkSelectedTags(prev => prev.filter(t => t !== tag))}
                          className="hover:text-red-500 ml-1 cursor-pointer transition-colors"
                        >
                          <X size={12} />
                        </button>
                      </span>
                    );
                  })
                )}
              </div>
            </div>

            <div className="flex gap-3 justify-end pt-2">
              <button
                type="button"
                onClick={() => setShowBulkTagModal(false)}
                className="px-4 py-2 text-sm text-gray-600 hover:text-gray-800 rounded-xl"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={bulkTagging}
                className="px-5 py-2 text-sm font-semibold text-white bg-purple-600 hover:bg-purple-700 rounded-xl disabled:opacity-50 transition-colors"
              >
                {bulkTagging ? 'Applying...' : 'Apply Tags'}
              </button>
            </div>
          </form>
        </Modal>
      )}

      {/* ── Invite Modal ── */}
      {showInvite && (
        <Modal onClose={() => setShowInvite(false)} title={`Invite ${selectedIds.size} candidate${selectedIds.size > 1 ? 's' : ''}`}>
          <form onSubmit={handleInvite} className="flex flex-col gap-5">
            <Field label="Job Role" required>
              <select required className="form-input" value={inviteForm.role_id} onChange={e => setInviteForm(f => ({ ...f, role_id: e.target.value }))}>
                <option value="">Select role...</option>
                {jobRoles.map(r => <option key={r.id} value={r.id}>{r.title}</option>)}
              </select>
            </Field>
            
            <Field label="Invitation Email Template">
              <select
                className="form-input"
                value={inviteForm.templateType}
                onChange={e => setInviteForm(f => ({ ...f, templateType: e.target.value }))}
              >
                <option value="prebuilt">Pre-built (Default Phygitron 360 Template)</option>
                <option value="custom">Custom Template</option>
              </select>
            </Field>

            {inviteForm.templateType === 'custom' && (
              <>
                <Field label="Email Subject">
                  <input
                    type="text"
                    className="form-input"
                    placeholder="Invitation to complete pre-employment assessment"
                    value={inviteForm.subject}
                    onChange={e => setInviteForm(f => ({ ...f, subject: e.target.value }))}
                  />
                </Field>
                <Field label="Email Body (Markdown supported)">
                  <textarea
                    rows={5}
                    className="form-input resize-none"
                    placeholder={`Dear {candidate_name},\n\nWe invite you to take the assessment for {role}.\nYour temporary password is: {temp_password}\nLink: {assessment_link}`}
                    value={inviteForm.custom_body}
                    onChange={e => setInviteForm(f => ({ ...f, custom_body: e.target.value }))}
                  />
                  <div className="text-xs text-gray-500 leading-relaxed mt-1">
                    <strong>Guidelines:</strong> You can use these tokens:
                    <ul className="list-disc list-inside mt-1 space-y-0.5">
                      <li><code className="text-purple-600">{`{candidate_name}`}</code> - Full name</li>
                      <li><code className="text-purple-600">{`{role}`}</code> - Job role title</li>
                      <li><code className="text-purple-600">{`{org_name}`}</code> - Organization name</li>
                      <li><code className="text-purple-600">{`{assessment_link}`}</code> - URL to access the portal</li>
                      <li><code className="text-purple-600">{`{temp_password}`}</code> - Temporary password</li>
                    </ul>
                  </div>
                </Field>
              </>
            )}

            <div className="flex gap-3 pt-2">
              <button type="button" onClick={() => setShowInvite(false)} className="flex-1 py-3 rounded-xl bg-gray-100 border border-gray-200 text-gray-600 text-sm font-medium hover:bg-gray-200 transition-colors">Cancel</button>
              <button type="submit" className="flex-1 py-3 rounded-xl bg-indigo-600 text-white text-sm font-semibold hover:bg-indigo-700 transition-colors shadow-sm">Send Invites</button>
            </div>
          </form>
        </Modal>
      )}

      {/* ── Candidate Report Modal ── */}
      <CandidateReportModal
        isOpen={showReportModal}
        onClose={() => setShowReportModal(false)}
        candidates={filteredCandidates}
        roleTitle={currentRoleTitle}
        filters={appliedFilters}
        companyName={user?.company_name || 'Phygitron 360'}
      />

      {/* ── Role Details Dialogue ── */}
      {viewingRole && (
        <RoleDetailsModal
          isOpen={Boolean(viewingRole)}
          role={viewingRole}
          onClose={() => setViewingRole(null)}
          onEdit={(role) => {
            setViewingRole(null);
            openEditRole(role);
          }}
          onViewCandidates={(role) => {
            setViewingRole(null);
            const targetRole = role && role.id ? role : viewingRole;
            const nextFilters = {
              ...initFilters,
              role_id: String(targetRole.id),
              education: sourceSettings?.auto_apply_role_filters !== false ? (targetRole.education_requirements || []) : [],
              min_exp: sourceSettings?.auto_apply_role_filters !== false ? (targetRole.min_experience || 0) : 0,
              sort_by: 'fit_score',
            };
            setFilters(nextFilters);
            setAppliedFilters(nextFilters);
            setTab('directory');
          }}
          candidateCount={getJobRoleCandidateCount(viewingRole)}
          scoreStatus={scoreStatus[viewingRole.id]}
        />
      )}

        </div>
      </div>
    </div>

      {/* Global Floating Progress Widget (when not on upload tab) */}
      {bulkUploadTriggered && (bulkJobId || uploading) && currentTab !== 'upload' && (
        <DraggableUploadWidget
          uploading={uploading}
          bulkJobId={bulkJobId}
          bulkJobProgress={bulkJobProgress}
          uploadProgress={uploadProgress}
          onOpenUpload={() => setTab('upload')}
          onCancelQueue={handleCancelQueue}
        />
      )}

    </div>
  );
}

// ── Reusable sub-components ───────────────────────────────────────────────────
function Modal({ children, title, onClose }) {
  useEscapeClose(onClose);
  return (
    <div className="fixed inset-0 z-[200] flex items-center justify-center p-3 sm:p-6 bg-black/50 backdrop-blur-sm overflow-y-auto">
      <div className="absolute inset-0" onClick={onClose} />
      <div className="relative w-full max-w-lg bg-white rounded-2xl p-5 sm:p-8 shadow-2xl border border-gray-200 my-8 max-h-[85vh] overflow-y-auto">
        <div className="relative flex items-center justify-between mb-6">
          <h2 className="text-xl font-bold text-gray-800">{title}</h2>
          <button onClick={onClose} className="p-2 rounded-lg text-gray-400 hover:text-gray-600 hover:bg-gray-100 transition-colors"><X size={18} /></button>
        </div>
        {children}
      </div>
    </div>
  );
}

function Field({ label, children, required = false }) {
  return (
    <div className="flex flex-col gap-2">
      <label className="text-xs font-medium text-gray-500">{label} {required && <span className="text-red-500">*</span>}</label>
      {children}
    </div>
  );
}

// ── Draggable Progress Widget ───────────────────────────────────────────────
function DraggableUploadWidget({
  uploading,
  bulkJobId,
  bulkJobProgress,
  uploadProgress,
  onOpenUpload,
  onCancelQueue
}) {
  const widgetRef = useRef(null);
  const [pos, setPos] = useState({ x: null, y: null });
  const isDragging = useRef(false);
  const hasMoved = useRef(false);
  const dragOffset = useRef({ startX: 0, startY: 0, elemX: 0, elemY: 0 });

  const handlePointerDown = (e) => {
    if (e.target.closest('button')) return;
    const rect = widgetRef.current?.getBoundingClientRect();
    if (!rect) return;

    dragOffset.current = {
      startX: e.clientX,
      startY: e.clientY,
      elemX: rect.left,
      elemY: rect.top,
    };
    hasMoved.current = false;
    isDragging.current = true;
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch (_) {}
  };

  const handlePointerMove = (e) => {
    if (!isDragging.current || !widgetRef.current) return;
    const dx = e.clientX - dragOffset.current.startX;
    const dy = e.clientY - dragOffset.current.startY;

    if (!hasMoved.current && Math.hypot(dx, dy) < 4) return;
    hasMoved.current = true;

    const w = widgetRef.current.offsetWidth || 320;
    const h = widgetRef.current.offsetHeight || 120;
    const maxX = window.innerWidth - w - 8;
    const maxY = window.innerHeight - h - 8;
    const nextX = Math.max(8, Math.min(maxX, dragOffset.current.elemX + dx));
    const nextY = Math.max(8, Math.min(maxY, dragOffset.current.elemY + dy));

    setPos({ x: nextX, y: nextY });
  };

  const handlePointerUp = (e) => {
    if (!isDragging.current) return;
    isDragging.current = false;
    try {
      e.currentTarget.releasePointerCapture(e.pointerId);
    } catch (_) {}
  };

  const handleClick = (e) => {
    if (hasMoved.current) {
      e.stopPropagation();
      hasMoved.current = false;
      return;
    }
    onOpenUpload?.();
  };

  const style = pos.x !== null
    ? { left: `${pos.x}px`, top: `${pos.y}px`, right: 'auto', bottom: 'auto' }
    : { right: '24px', bottom: '24px' };

  return (
    <div
      ref={widgetRef}
      style={style}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      onPointerCancel={handlePointerUp}
      onClick={handleClick}
      className="fixed z-50 w-80 bg-white rounded-xl shadow-2xl border border-purple-200 p-3.5 select-none touch-none cursor-grab active:cursor-grabbing hover:border-purple-300 transition-shadow"
    >
      {/* Visual Grab Handle Grip */}
      <div className="w-full flex items-center justify-center pb-2 cursor-grab active:cursor-grabbing">
        <div className="w-12 h-1 bg-gray-200 rounded-full hover:bg-purple-300 transition-colors" />
      </div>

      <div className="flex justify-between items-center mb-2">
        <h4 className="text-sm font-semibold text-gray-800 flex items-center gap-2">
          {uploading ? (
            <><Upload size={12} className="text-purple-600 animate-bounce" /> Uploading ZIP...</>
          ) : bulkJobProgress?.job?.status === 'paused' ? (
            <><Pause size={12} className="text-amber-500" /> Paused</>
          ) : bulkJobProgress?.job?.status === 'extracting' ? (
            <><Loader2 size={12} className="animate-spin text-purple-600" /> Scanning ZIP</>
          ) : (
            <><Loader2 size={12} className="animate-spin text-purple-600" /> Processing Resumes</>
          )}
        </h4>
        {uploading ? (
          <span className="text-xs font-bold text-purple-600">
            {Math.round(uploadProgress || 0)}%
          </span>
        ) : bulkJobProgress?.job?.status === 'extracting' ? (
          <span className="text-xs font-semibold text-purple-600">
            {bulkJobProgress?.job?.total_files > 0 ? `${bulkJobProgress.job.total_files} queued` : '...'}
          </span>
        ) : bulkJobProgress?.job?.total_files > 0 ? (
          <span className={`text-xs font-bold ${
            bulkJobProgress?.job?.status === 'paused' ? 'text-amber-600' : 'text-purple-600'
          }`}>
            {Math.round(((bulkJobProgress.items_stats?.filter(s => s.status !== 'pending' && s.status !== 'processing').reduce((a,b)=>a+b.count,0) || 0) / bulkJobProgress.job.total_files) * 100)}%
          </span>
        ) : null}
      </div>

      <div className="w-full bg-purple-100 h-1.5 rounded-full overflow-hidden">
        {uploading ? (
          <div 
            className="h-full bg-purple-600 transition-all duration-300"
            style={{ width: `${uploadProgress || 0}%` }}
          />
        ) : bulkJobProgress?.job?.status === 'extracting' ? (
          <div className="h-full bg-purple-400 animate-pulse w-full" />
        ) : bulkJobProgress?.job?.total_files > 0 ? (
          <div 
            className={`h-full transition-all duration-500 ${
              bulkJobProgress?.job?.status === 'paused' ? 'bg-amber-500' : 'bg-purple-600'
            }`} 
            style={{ width: `${((bulkJobProgress.items_stats?.filter(s => s.status !== 'pending' && s.status !== 'processing').reduce((a,b)=>a+b.count,0) || 0) / bulkJobProgress.job.total_files) * 100}%` }}
          />
        ) : null}
      </div>

      <div className="flex justify-between items-center mt-2.5">
        <p className="text-[10px] text-gray-400 font-medium">Click to view details</p>
        {bulkJobId && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onCancelQueue?.();
            }}
            className="text-[11px] font-semibold text-rose-500 hover:text-rose-700 hover:underline transition-colors"
          >
            Cancel Queue
          </button>
        )}
      </div>
    </div>
  );
}