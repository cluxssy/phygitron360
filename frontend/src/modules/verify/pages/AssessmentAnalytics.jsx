import React, { useState, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { BarChart3, TrendingUp, Users, Award, ShieldAlert, CheckCircle, Clock, Loader2, AlertTriangle, Play, Image as ImageIcon, RefreshCw, Send, FileText, Save, Edit3, Wand2, X, Bot, Eye } from 'lucide-react';
import { toast } from 'react-hot-toast';
import HorizontalLoader from '../../../core/components/HorizontalLoader';
import useEscapeClose from '../../../core/hooks/useEscapeClose';
import useOverlayClose from '../../../core/hooks/useOverlayClose';
import { useAuth } from '../../../core/auth/AuthContext';
import { isResultPassed, parseMcqMultiAnswer } from '../utils/resultHelpers';


// ── Single Question Answer Block ──────────────────────────────────────────────
function AnswerBlock({ question, answer, scoreObj, editing, draftScore, draftFeedback, onDraftScoreChange, onDraftFeedbackChange }) {
  const qt = question.question_type;
  const actualScore = scoreObj != null && typeof scoreObj === 'object' ? scoreObj.score : scoreObj;
  const maxMarks = (scoreObj != null && typeof scoreObj === 'object' && scoreObj.max != null)
    ? scoreObj.max
    : (parseFloat(question.marks) || 0);
  const hasScore = actualScore !== undefined && actualScore !== null;
  const scoreColor = !hasScore ? 'text-gray-500' : actualScore > 0 ? 'text-emerald-600' : 'text-rose-600';

  return (
    <div className="bg-gray-50 rounded-xl p-4 border border-gray-200 mb-3">
      {/* Header row */}
      <div className="flex justify-between items-start gap-3 flex-wrap mb-2">
        <span className="text-[0.78rem] font-bold text-gray-500 uppercase tracking-wider">
          {qt?.replace(/_/g, ' ')}
        </span>
        {editing ? (
          <div className="flex items-center gap-2">
            <label className="text-xs font-semibold text-gray-600">Score:</label>
            <input
              type="number"
              min="0"
              max={maxMarks || undefined}
              step="0.5"
              value={draftScore ?? (hasScore ? actualScore : 0)}
              onChange={(e) => onDraftScoreChange?.(question.id, e.target.value)}
              className="w-20 px-2 py-1 text-xs border border-purple-300 rounded-lg bg-white text-gray-800 font-bold outline-none focus:border-purple-500"
            />
            <span className="text-xs text-gray-500 font-medium">/ {maxMarks}</span>
          </div>
        ) : hasScore ? (
          <span className={`font-bold text-[0.82rem] ${scoreColor}`}>
            {actualScore > 0 ? '✅' : '❌'} {actualScore}/{maxMarks} marks
          </span>
        ) : (
          <span className="text-[0.78rem] text-gray-500">{maxMarks} marks</span>
        )}
      </div>

      {/* Question text */}
      <div className="text-[0.92rem] font-medium mb-3 leading-relaxed text-gray-800">
        {question.question_text}
      </div>

      {/* MCQ */}
      {qt === 'mcq' && (
        <div className="flex flex-col gap-2">
          {(question.options || []).map((opt, i) => {
            const isSelected = answer === opt;
            const isCorrect = question.correct_answer === opt;
            let bg = 'bg-transparent', border = 'border-gray-200', icon = null;
            if (isSelected && isCorrect) { bg = 'bg-emerald-50'; border = 'border-emerald-500'; icon = '✅'; }
            else if (isSelected && !isCorrect) { bg = 'bg-rose-50'; border = 'border-rose-500'; icon = '❌'; }
            else if (!isSelected && isCorrect) { bg = 'bg-emerald-50/50'; border = 'border-emerald-500 border-dashed'; icon = '✓'; }
            return (
              <div key={i} className={`flex justify-between py-2 px-3 rounded-lg border text-[0.85rem] ${bg} ${border}`}>
                <span>{opt}</span>
                {icon && <span className="font-bold">{icon}</span>}
              </div>
            );
          })}
          {!answer && <div className="text-gray-500 text-[0.82rem] italic mt-1">Not answered</div>}
        </div>
      )}

      {/* MCQ Multi */}
      {qt === 'mcq_multi' && (() => {
        const ansArr = parseMcqMultiAnswer(answer);
        const corrArr = parseMcqMultiAnswer(question.correct_answer);
        return (
          <div className="flex flex-col gap-2">
            {(question.options || []).map((opt, i) => {
              const isSelected = ansArr.includes(opt);
              const isCorrect = corrArr.includes(opt);
              let bg = 'bg-transparent', border = 'border-gray-200', icon = null;
              if (isSelected && isCorrect) { bg = 'bg-emerald-50'; border = 'border-emerald-500'; icon = '✅'; }
              else if (isSelected && !isCorrect) { bg = 'bg-rose-50'; border = 'border-rose-500'; icon = '❌'; }
              else if (!isSelected && isCorrect) { bg = 'bg-emerald-50/50'; border = 'border-emerald-500 border-dashed'; icon = '✓'; }
              return (
                <div key={i} className={`flex justify-between items-center py-2 px-3 rounded-lg border text-[0.85rem] ${bg} ${border}`}>
                  <label className="flex items-center gap-2 m-0 cursor-default">
                    <input type="checkbox" checked={isSelected} readOnly className="pointer-events-none rounded text-purple-600" />
                    <span>{opt}</span>
                  </label>
                  {icon && <span className="font-bold">{icon}</span>}
                </div>
              );
            })}
            {ansArr.length === 0 && <div className="text-gray-500 text-[0.82rem] italic mt-1">Not answered</div>}
          </div>
        );
      })()}

      {/* Written / Fill in */}
      {(qt === 'written' || qt === 'fill_in') && (
        <div className="space-y-2">
          <div className="bg-white border border-gray-200 rounded-lg p-3 text-[0.87rem] whitespace-pre-wrap text-gray-700 min-h-[3rem]">
            {answer || <span className="text-gray-400 italic">No answer provided</span>}
          </div>
          {qt === 'fill_in' && question.correct_answer && (
            <div className="text-xs text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-lg px-3 py-1.5">
              Expected Answer: <span className="font-semibold">{question.correct_answer}</span>
            </div>
          )}
        </div>
      )}

      {/* File Upload */}
      {qt === 'file_upload' && (() => {
        const fileObj = typeof answer === 'object' && answer !== null ? answer : (typeof answer === 'string' && answer.trim() ? { file_url: answer, filename: answer.split('/').pop() } : null);
        return fileObj?.file_url ? (
          <a
            href={fileObj.file_url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-2 px-3 py-2 rounded-lg bg-white border border-purple-200 text-purple-700 text-xs font-semibold hover:bg-purple-50 transition-colors"
          >
            <FileText size={14} /> {fileObj.filename || 'Download Uploaded Submission'}
          </a>
        ) : (
          <div className="text-gray-400 text-xs italic">No file uploaded</div>
        );
      })()}

      {/* Coding */}
      {qt === 'coding' && (() => {
        let code = '';
        try { const p = typeof answer === 'string' ? JSON.parse(answer) : answer; code = p?.code || answer || ''; } catch { code = answer || ''; }
        const testResults = Array.isArray(scoreObj?.test_results) ? scoreObj.test_results : [];
        return (
          <div className="space-y-2">
            <pre className="bg-[#1E1B4B] text-[#A5B4FC] p-3 rounded-lg text-[0.78rem] overflow-x-auto m-0 font-mono max-h-[280px] overflow-y-auto">
              {code || 'No code submitted'}
            </pre>
            {testResults.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {testResults.map((tr, idx) => (
                  <span
                    key={idx}
                    className={`text-[11px] font-semibold px-2 py-0.5 rounded border ${
                      tr.passed ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-rose-50 text-rose-700 border-rose-200'
                    }`}
                  >
                    Case #{idx + 1}: {tr.passed ? 'PASS' : 'FAIL'}
                  </span>
                ))}
              </div>
            )}
            {scoreObj?.code_review && (
              <div className="bg-purple-50/70 border border-purple-200 rounded-lg p-3 text-xs space-y-1">
                <div className="flex flex-wrap items-center gap-2 font-semibold text-purple-800">
                  <span>AI Code Review:</span>
                  {scoreObj.code_review.time_complexity && <span className="px-2 py-0.5 rounded bg-white border border-purple-200">Time: {scoreObj.code_review.time_complexity}</span>}
                  {scoreObj.code_review.space_complexity && <span className="px-2 py-0.5 rounded bg-white border border-purple-200">Space: {scoreObj.code_review.space_complexity}</span>}
                  {scoreObj.code_review.quality_score != null && <span className="px-2 py-0.5 rounded bg-white border border-purple-200">Quality: {scoreObj.code_review.quality_score}/10</span>}
                  {scoreObj.code_review.boilerplate_risk && <span className="px-2 py-0.5 rounded bg-white border border-purple-200">Boilerplate Risk: {scoreObj.code_review.boilerplate_risk}</span>}
                </div>
                {scoreObj.code_review.feedback && <p className="text-gray-700">{scoreObj.code_review.feedback}</p>}
              </div>
            )}
          </div>
        );
      })()}

      {/* Grader Feedback / Override Note */}
      {editing ? (
        <div className="mt-2">
          <input
            type="text"
            value={draftFeedback ?? (scoreObj?.feedback || '')}
            onChange={(e) => onDraftFeedbackChange?.(question.id, e.target.value)}
            placeholder="Optional feedback note for candidate..."
            className="w-full px-3 py-1.5 text-xs border border-gray-300 rounded-lg bg-white text-gray-700 outline-none focus:border-purple-400"
          />
        </div>
      ) : scoreObj?.feedback ? (
        <div className="mt-2 text-xs text-gray-600 bg-white border border-gray-200 rounded-lg px-3 py-2">
          <span className="font-semibold text-gray-700">Grader Note: </span>{scoreObj.feedback}
        </div>
      ) : null}
    </div>
  );
}

export default function AssessmentAnalytics({ assessmentId: initialAssessmentId }) {
  const { hasPermission } = useAuth();
  const canViewResults = hasPermission('verify.results.view');
  const canManageResults = hasPermission('verify.results.manage');
  const [assessmentsList, setAssessmentsList] = useState([]);
  const [usersList, setUsersList] = useState([]);
  
  const [selectedView, setSelectedView] = useState(initialAssessmentId ? 'assessment' : null);
  const [selectedId, setSelectedId] = useState(initialAssessmentId || null);

  const [stats, setStats] = useState(null);
  const [leaderboard, setLeaderboard] = useState([]);
  const [userHistory, setUserHistory] = useState(null);
  const [loading, setLoading] = useState(false);
  const [expandedRowId, setExpandedRowId] = useState(null);
  const [resultDetailsCache, setResultDetailsCache] = useState({});
  const [loadingDetailsId, setLoadingDetailsId] = useState(null);
  const [actionBusyId, setActionBusyId] = useState(null);
  const [editingResultId, setEditingResultId] = useState(null);
  const [gradeDrafts, setGradeDrafts] = useState({});
  const [proctoringBriefs, setProctoringBriefs] = useState({});
  const [aiBusyId, setAiBusyId] = useState(null);
  const [lightboxImage, setLightboxImage] = useState(null);
  const [drawerTab, setDrawerTab] = useState('overview'); // 'overview' | 'responses' | 'proctoring'
  const [statusFilter, setStatusFilter] = useState('all');
  useEscapeClose(() => setLightboxImage(null), !!lightboxImage);
  useEscapeClose(() => { if (!lightboxImage) setExpandedRowId(null); }, !!expandedRowId && !lightboxImage);
  const lightboxOverlayHandlers = useOverlayClose(() => setLightboxImage(null));

  const [searchTerm, setSearchTerm] = useState('');
  const [dateFilter, setDateFilter] = useState('all');

  // Fetch dropdown lists on mount
  useEffect(() => {
    fetch('/api/verify/builder/assessments', { credentials: 'include' })
      .then(r => r.json())
      .then(d => { if (d.success) setAssessmentsList(d.data); });
      
    fetch('/api/verify/assignments/assignable-users', { credentials: 'include' })
      .then(r => r.json())
      .then(d => { if (d.success) setUsersList(d.data); });
  }, []);

  // Fetch data when selection changes
  useEffect(() => {
    if (!selectedView || !selectedId) {
      setStats(null);
      setUserHistory(null);
      return;
    }
    
    setLoading(true);
    setExpandedRowId(null);
    setSearchTerm('');
    setDateFilter('all');

    if (selectedView === 'assessment') {
      Promise.all([
        fetch(`/api/verify/builder/assessments/${selectedId}/stats`, { credentials: 'include' }).then(r => r.json()),
        fetch(`/api/verify/submissions/assessments/${selectedId}/results`, { credentials: 'include' }).then(r => r.json()),
        fetch(`/api/verify/assignments/${selectedId}/candidates`, { credentials: 'include' }).then(r => r.json())
      ]).then(([statsRes, leadRes, candRes]) => {
          if (statsRes.success) {
            const data = statsRes.data || {};
            // Keep stats around if we want base reference, but we will calculate dynamically now
            setStats({
              metrics: {
                total_assigned: candRes.success ? (candRes.data || []).length : 0,
                total_submitted: data.total_submissions || 0,
                total_passed: data.passed_count || 0,
                total_malpractice: data.malpractice_count || 0
              },
              performance: {
                pass_rate_pct: data.total_submissions > 0 ? ((data.passed_count || 0) / data.total_submissions) * 100 : 0,
                average_score: data.average_score || 0,
                average_time_taken: 0 // Not available in current backend query
              }
            });
            setLeaderboard(leadRes.success ? leadRes.data : []);
          } else toast.error('Failed to load assessment analytics');
        })
        .catch(() => toast.error('Error loading analytics'))
        .finally(() => setLoading(false));
    } else if (selectedView === 'user') {
      fetch(`/api/verify/submissions/user/${selectedId}/results`, { credentials: 'include' })
        .then(r => r.json())
        .then(d => {
          if (d.success) setUserHistory(d.data);
          else toast.error('Failed to load user history');
        })
        .catch(() => toast.error('Error loading history'))
        .finally(() => setLoading(false));
    }
  }, [selectedView, selectedId]);

  const handleAssessmentChange = (e) => {
    const val = e.target.value;
    if (val) {
      setSelectedView('assessment');
      setSelectedId(val);
    } else {
      setSelectedView(null);
      setSelectedId(null);
    }
  };

  const handleUserChange = (e) => {
    const val = e.target.value;
    if (val) {
      setSelectedView('user');
      setSelectedId(val);
    } else {
      setSelectedView(null);
      setSelectedId(null);
    }
  };

  const syncUpdatedResult = (rId, updatedData) => {
    setResultDetailsCache(prev => {
      const existing = prev[rId];
      if (!existing) return prev;
      return { ...prev, [rId]: { ...existing, ...updatedData } };
    });
    setLeaderboard(prev => prev.map(row => ((row.id || row.result_id) === rId ? { ...row, ...updatedData } : row)));
    setUserHistory(prev => (Array.isArray(prev) ? prev.map(row => ((row.result_id || row.id) === rId ? { ...row, ...updatedData } : row)) : prev));
  };

  const handleReleaseResult = async (rId) => {
    setActionBusyId(rId);
    try {
      const res = await fetch(`/api/verify/submissions/results/${rId}/release`, {
        method: 'POST',
        credentials: 'include',
      });
      const d = await res.json().catch(() => ({}));
      if (res.ok && d.success) {
        toast.success('Result released to candidate');
        const currentFb = resultDetailsCache[rId]?.feedback;
        let parsedFb = {};
        try { parsedFb = typeof currentFb === 'string' ? JSON.parse(currentFb) : (currentFb || {}); } catch (_) {}
        syncUpdatedResult(rId, { feedback: { ...parsedFb, _is_released: true } });
      } else {
        toast.error(d.detail || d.message || 'Failed to release result');
      }
    } catch (_) {
      toast.error('Failed to release result');
    } finally {
      setActionBusyId(null);
    }
  };

  const handleRegradeResult = async (rId) => {
    setActionBusyId(rId);
    try {
      const res = await fetch(`/api/verify/submissions/results/${rId}/regrade`, {
        method: 'POST',
        credentials: 'include',
      });
      const d = await res.json().catch(() => ({}));
      if (res.ok && d.success) {
        toast.success('Re-grading queued! Refreshing details shortly...');
        setTimeout(async () => {
          try {
            const refreshRes = await fetch(`/api/verify/submissions/results/${rId}`, { credentials: 'include' });
            const refreshData = await refreshRes.json().catch(() => ({}));
            if (refreshRes.ok && refreshData.success && refreshData.data) {
              syncUpdatedResult(rId, refreshData.data);
            }
          } catch (_) {}
        }, 2000);
      } else {
        toast.error(d.detail || d.message || 'Failed to trigger re-grade');
      }
    } catch (_) {
      toast.error('Failed to trigger re-grade');
    } finally {
      setActionBusyId(null);
    }
  };

  const startManualGrading = (rId, details) => {
    let scoresObj = {};
    try { scoresObj = typeof details.scores_per_question === 'string' ? JSON.parse(details.scores_per_question) : (details.scores_per_question || {}); } catch (_) {}
    let fbObj = {};
    try { fbObj = typeof details.feedback === 'string' ? JSON.parse(details.feedback) : (details.feedback || {}); } catch (_) {}
    const questions = details.assessment?.questions || [];
    const questionScores = {};
    const questionFeedback = {};
    questions.forEach((q, idx) => {
      const qid = String(q.id ?? idx);
      const entry = scoresObj[qid] || scoresObj[q.id] || {};
      questionScores[qid] = entry.score != null ? Number(entry.score) : 0;
      questionFeedback[qid] = entry.feedback || '';
    });
    setGradeDrafts(prev => ({
      ...prev,
      [rId]: {
        question_scores: questionScores,
        question_feedback: questionFeedback,
        summary_note: fbObj?.summary || '',
      },
    }));
    setEditingResultId(rId);
  };

  const handleSaveManualGrades = async (rId) => {
    const draft = gradeDrafts[rId];
    if (!draft) return;
    setActionBusyId(rId);
    try {
      const res = await fetch(`/api/verify/submissions/results/${rId}/grade`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({
          question_scores: draft.question_scores,
          question_feedback: draft.question_feedback,
          summary_note: draft.summary_note,
        }),
      });
      const d = await res.json().catch(() => ({}));
      if (res.ok && d.success && d.data) {
        toast.success('Grades saved');
        setEditingResultId(null);
        syncUpdatedResult(rId, {
          score: d.data.score,
          pass_status: d.data.pass_status,
          scores_per_question: d.data.scores_per_question,
        });
      } else {
        toast.error(d.detail || d.message || 'Failed to save grades');
      }
    } catch (_) {
      toast.error('Failed to save grades');
    } finally {
      setActionBusyId(null);
    }
  };

  const toggleRow = async (resultId) => {
    if (expandedRowId === resultId) {
      setExpandedRowId(null);
      return;
    }
    setDrawerTab('overview');
    setExpandedRowId(resultId);
    
    if (!resultDetailsCache[resultId]) {
      setLoadingDetailsId(resultId);
      try {
        const res = await fetch(`/api/verify/submissions/results/${resultId}`, { credentials: 'include' });
        const data = await res.json();
        if (data.success) {
          setResultDetailsCache(prev => ({ ...prev, [resultId]: data.data }));
        }
      } catch (err) {
        toast.error('Failed to load proctoring evidence');
      } finally {
        setLoadingDetailsId(null);
      }
    }
  };

  // --- Render Functions ---

  const renderAssessmentStats = () => {
    if (loading) return <div className="flex justify-center p-20"><Loader2 className="animate-spin text-purple-600" /></div>;
    if (!stats) return <div className="p-10 text-center text-gray-400">No data available</div>;

    // Apply filters
    const now = new Date();
    const filteredSubmissions = leaderboard.filter(item => {
      const name = item.display_name || item.user_name || `User ${item.user_id}`;
      if (searchTerm && !name.toLowerCase().includes(searchTerm.toLowerCase())) return false;

      if (statusFilter === 'passed' && isResultPassed(item) !== true) return false;
      if (statusFilter === 'failed' && isResultPassed(item) !== false) return false;
      if (statusFilter === 'flagged' && !item.is_malpractice) return false;
      if (statusFilter === 'pending' && item.score != null) return false;

      if (dateFilter !== 'all' && item.submitted_at) {
        const subDate = new Date(item.submitted_at);
        if (dateFilter === 'today') {
          if (subDate.toDateString() !== now.toDateString()) return false;
        } else if (dateFilter === '7days') {
          const sevenDaysAgo = new Date(now);
          sevenDaysAgo.setDate(sevenDaysAgo.getDate() - 7);
          if (subDate < sevenDaysAgo) return false;
        } else if (dateFilter === '30days') {
          const thirtyDaysAgo = new Date(now);
          thirtyDaysAgo.setDate(thirtyDaysAgo.getDate() - 30);
          if (subDate < thirtyDaysAgo) return false;
        }
      }
      return true;
    });

    // Dynamically calculate metrics
    const totalAssigned = stats.metrics.total_assigned;
    const filteredSubmitted = filteredSubmissions.length;
    const filteredPassed = filteredSubmissions.filter(s => isResultPassed(s) === true).length;
    const filteredMalpractice = filteredSubmissions.filter(s => s.is_malpractice).length;
    const gradedSubs = filteredSubmissions.filter(s => s.score != null);
    const filteredAvgScore = gradedSubs.length > 0 ? gradedSubs.reduce((acc, s) => acc + Number(s.score || 0), 0) / gradedSubs.length : 0;
    const filteredPassRate = filteredSubmitted > 0 ? (filteredPassed / filteredSubmitted) * 100 : 0;

    const validTimes = filteredSubmissions.filter(s => s.time_taken_seconds && s.time_taken_seconds > 0);
    const filteredAvgTime = validTimes.length > 0 ? validTimes.reduce((acc, s) => acc + s.time_taken_seconds, 0) / validTimes.length : 0;

    return (
      <div className="space-y-6 animate-fade-in-up">
        {/* Top KPI Strip */}
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-4">
          <div className="bg-white rounded-2xl p-4 border border-gray-200 shadow-sm">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-gray-400 flex items-center gap-1.5">
              <Users size={13} className="text-purple-500" /> Assigned
            </p>
            <p className="text-2xl font-bold text-gray-800 mt-1">{totalAssigned}</p>
          </div>
          <div className="bg-white rounded-2xl p-4 border border-gray-200 shadow-sm">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-gray-400 flex items-center gap-1.5">
              <TrendingUp size={13} className="text-purple-500" /> Submitted
            </p>
            <p className="text-2xl font-bold text-gray-800 mt-1">{filteredSubmitted}</p>
          </div>
          <div className="bg-white rounded-2xl p-4 border border-gray-200 shadow-sm">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-gray-400 flex items-center gap-1.5">
              <Award size={13} className="text-emerald-500" /> Pass Rate
            </p>
            <p className="text-2xl font-bold text-emerald-600 mt-1">{filteredPassRate.toFixed(1)}%</p>
            <p className="text-[11px] text-gray-400">{filteredPassed} passed</p>
          </div>
          <div className="bg-white rounded-2xl p-4 border border-gray-200 shadow-sm">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-gray-400">Avg Score</p>
            <p className="text-2xl font-bold text-purple-600 mt-1">{filteredAvgScore.toFixed(1)}%</p>
          </div>
          <div className="bg-white rounded-2xl p-4 border border-gray-200 shadow-sm">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-gray-400 flex items-center gap-1.5">
              <Clock size={13} className="text-gray-400" /> Avg Time
            </p>
            <p className="text-2xl font-bold text-gray-800 mt-1">{Math.floor(filteredAvgTime / 60)}m {Math.floor(filteredAvgTime % 60)}s</p>
          </div>
          <div className="bg-white rounded-2xl p-4 border border-gray-200 shadow-sm">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-gray-400 flex items-center gap-1.5">
              <ShieldAlert size={13} className="text-rose-500" /> Flagged
            </p>
            <p className="text-2xl font-bold text-rose-600 mt-1">{filteredMalpractice}</p>
          </div>
        </div>

        {/* Full-Width Submissions Table */}
        <div className="bg-white rounded-2xl border border-gray-200 shadow-sm overflow-hidden">
          <div className="p-4 border-b border-gray-200 flex flex-col lg:flex-row items-start lg:items-center justify-between gap-3">
            <div>
              <h4 className="text-sm font-bold text-gray-800 flex items-center gap-2">
                <BarChart3 size={16} className="text-purple-600" /> Assessment Submissions
              </h4>
              <p className="text-xs text-gray-400 mt-0.5">Click any submission to open the full evaluation report, manual grading, and proctoring evidence.</p>
            </div>

            <div className="flex flex-wrap items-center gap-2 w-full lg:w-auto">
              <input
                type="text"
                placeholder="Search candidate..."
                value={searchTerm}
                onChange={e => setSearchTerm(e.target.value)}
                className="px-3 py-2 text-xs border border-gray-300 rounded-xl focus:ring-purple-500 focus:border-purple-500 w-full sm:w-48 outline-none"
              />
              <select
                value={statusFilter}
                onChange={e => setStatusFilter(e.target.value)}
                className="px-3 py-2 text-xs border border-gray-300 rounded-xl focus:ring-purple-500 focus:border-purple-500 outline-none bg-white"
              >
                <option value="all">All Statuses</option>
                <option value="passed">Passed</option>
                <option value="failed">Failed</option>
                <option value="flagged">Flagged</option>
                <option value="pending">Pending Grading</option>
              </select>
              <select
                value={dateFilter}
                onChange={e => setDateFilter(e.target.value)}
                className="px-3 py-2 text-xs border border-gray-300 rounded-xl focus:ring-purple-500 focus:border-purple-500 outline-none bg-white"
              >
                <option value="all">All Time</option>
                <option value="today">Today</option>
                <option value="7days">Last 7 Days</option>
                <option value="30days">Last 30 Days</option>
              </select>
            </div>
          </div>

          {filteredSubmissions.length === 0 ? (
            <div className="flex items-center justify-center h-36 text-sm text-gray-400 italic">No submissions match your filters</div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm min-w-[760px]">
                <thead className="bg-gray-50 text-gray-500 font-semibold text-xs uppercase tracking-wider border-b border-gray-200">
                  <tr>
                    <th className="px-5 py-3.5">Candidate</th>
                    <th className="px-5 py-3.5">Score</th>
                    <th className="px-5 py-3.5">Status</th>
                    <th className="px-5 py-3.5">Duration</th>
                    <th className="px-5 py-3.5">Submitted</th>
                    <th className="px-5 py-3.5 text-center">Proctoring</th>
                    <th className="px-5 py-3.5 text-right">Evaluation</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {filteredSubmissions.map(item => {
                    const passState = isResultPassed(item);
                    const secs = Number(item.time_taken_seconds || 0);
                    return (
                      <tr
                        key={item.id}
                        onClick={() => toggleRow(item.id)}
                        className={`cursor-pointer hover:bg-purple-50/40 transition-colors ${expandedRowId === item.id ? 'bg-purple-50/70' : ''}`}
                      >
                        <td className="px-5 py-3.5">
                          <p className="font-semibold text-gray-800">{item.display_name || item.user_name || `User ${item.user_id}`}</p>
                          {item.email && <p className="text-[11px] text-gray-400">{item.email}</p>}
                        </td>
                        <td className="px-5 py-3.5">
                          <span className="font-bold text-purple-700 text-base">
                            {item.score != null ? `${Math.round(item.score)}%` : '—'}
                          </span>
                        </td>
                        <td className="px-5 py-3.5">
                          {passState === true ? (
                            <span className="text-emerald-700 text-xs font-semibold bg-emerald-50 border border-emerald-200 px-2.5 py-1 rounded-full">Passed</span>
                          ) : passState === false ? (
                            <span className="text-rose-700 text-xs font-semibold bg-rose-50 border border-rose-200 px-2.5 py-1 rounded-full">Failed</span>
                          ) : (
                            <span className="text-amber-700 text-xs font-semibold bg-amber-50 border border-amber-200 px-2.5 py-1 rounded-full">Grading</span>
                          )}
                        </td>
                        <td className="px-5 py-3.5 text-gray-600 text-xs font-mono">
                          {Math.floor(secs / 60)}m {secs % 60}s
                        </td>
                        <td className="px-5 py-3.5 text-gray-500 text-xs">
                          {item.submitted_at ? new Date(item.submitted_at).toLocaleString() : '—'}
                        </td>
                        <td className="px-5 py-3.5 text-center">
                          {item.is_malpractice ? (
                            <span className="inline-flex items-center gap-1 text-xs font-semibold text-rose-700 bg-rose-50 border border-rose-200 px-2 py-0.5 rounded-full">
                              <ShieldAlert size={13} /> Flagged
                            </span>
                          ) : (
                            <span className="text-xs font-medium text-emerald-600">Clean</span>
                          )}
                        </td>
                        <td className="px-5 py-3.5 text-right">
                          <button
                            type="button"
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-purple-50 text-purple-700 hover:bg-purple-600 hover:text-white text-xs font-semibold transition-colors"
                          >
                            <Eye size={13} /> View Report
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    );
  };

  const renderUserHistory = () => {
    if (loading) return <div className="flex justify-center p-20"><Loader2 className="animate-spin text-purple-600" /></div>;
    if (!userHistory || userHistory.length === 0) return <div className="p-10 text-center text-gray-400 border border-dashed border-gray-300 rounded-xl">No test history available for this user.</div>;

    // Calculate user aggregates
    const totalTaken = userHistory.length;
    const passed = userHistory.filter(h => isResultPassed(h) === true).length;
    const gradedHistory = userHistory.filter(h => h.score != null);
    const avgScore = gradedHistory.length > 0 ? gradedHistory.reduce((acc, h) => acc + Number(h.score || 0), 0) / gradedHistory.length : 0;
    const totalFlags = userHistory.filter(h => h.is_malpractice).length;

    return (
      <div className="space-y-6 animate-fade-in-up">
        {/* User Summary Cards */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          <div className="bg-white rounded-2xl p-5 border border-gray-200 shadow-sm">
            <p className="text-xs font-medium text-gray-500 mb-1">Assessments Taken</p>
            <p className="text-2xl font-bold text-gray-800">{totalTaken}</p>
          </div>
          <div className="bg-white rounded-2xl p-5 border border-gray-200 shadow-sm">
            <p className="text-xs font-medium text-gray-500 mb-1">Average Score</p>
            <p className="text-2xl font-bold text-purple-600">{avgScore.toFixed(1)}%</p>
          </div>
          <div className="bg-white rounded-2xl p-5 border border-gray-200 shadow-sm">
            <p className="text-xs font-medium text-gray-500 mb-1">Pass Rate</p>
            <p className="text-2xl font-bold text-emerald-600">{((passed/totalTaken)*100).toFixed(1)}%</p>
          </div>
          <div className="bg-white rounded-2xl p-5 border border-gray-200 shadow-sm">
            <p className="text-xs font-medium text-gray-500 mb-1">Malpractice Flags</p>
            <p className="text-2xl font-bold text-rose-600">{totalFlags}</p>
          </div>
        </div>

        {/* History Table */}
        <div className="bg-white rounded-2xl border border-gray-200 shadow-sm overflow-x-auto">
          <table className="w-full text-left text-sm min-w-[680px]">
            <thead className="bg-gray-50 text-gray-500 font-medium border-b border-gray-200">
              <tr>
                <th className="px-4 py-3">Assessment</th>
                <th className="px-4 py-3">Score</th>
                <th className="px-4 py-3">Passed?</th>
                <th className="px-4 py-3">Date</th>
                <th className="px-4 py-3 text-center">Flagged</th>
                <th className="px-4 py-3"></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {userHistory.map(item => (
                <React.Fragment key={item.result_id}>
                  <tr 
                    onClick={() => toggleRow(item.result_id)}
                    className={`cursor-pointer hover:bg-gray-50 transition-colors ${expandedRowId === item.result_id ? 'bg-gray-50' : ''}`}
                  >
                    <td className="px-4 py-3 font-medium text-gray-800">{item.title}</td>
                    <td className="px-4 py-3 font-bold text-purple-600">{item.score != null ? `${Math.round(item.score)}%` : '—'}</td>
                    <td className="px-4 py-3">
                      {isResultPassed(item) === true ? <span className="text-emerald-600 font-semibold bg-emerald-50 px-2 py-0.5 rounded">Yes</span> : 
                       isResultPassed(item) === false ? <span className="text-rose-600 font-semibold bg-rose-50 px-2 py-0.5 rounded">No</span> : 
                       <span className="text-amber-600 text-xs font-medium bg-amber-50 px-2 py-0.5 rounded">Pending</span>}
                    </td>
                    <td className="px-4 py-3 text-gray-500">{new Date(item.submitted_at).toLocaleDateString()}</td>
                    <td className="px-4 py-3 text-center">
                      {item.is_malpractice ? <ShieldAlert size={16} className="text-rose-500 inline" /> : <span className="text-gray-300">—</span>}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <button
                        type="button"
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-purple-50 text-purple-700 hover:bg-purple-600 hover:text-white text-xs font-semibold transition-colors"
                      >
                        <Eye size={13} /> View Report
                      </button>
                    </td>
                  </tr>
                </React.Fragment>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    );
  };

  const renderEvidencePanel = (details) => {
    if (!details) return <div className="text-rose-500 text-sm">Failed to load details</div>;

    const rId = details.id || details.result_id;
    let answersObj = {};
    let scoresObj = {};
    let feedbackObj = {};
    try { answersObj = typeof details.answers === 'string' ? JSON.parse(details.answers) : (details.answers || {}); } catch(e) {}
    try { scoresObj = typeof details.scores_per_question === 'string' ? JSON.parse(details.scores_per_question) : (details.scores_per_question || {}); } catch(e) {}
    try { feedbackObj = typeof details.feedback === 'string' ? JSON.parse(details.feedback) : (details.feedback || {}); } catch(e) {}

    const questions = details.assessment?.questions || [];
    const isReleased = Boolean(feedbackObj?._is_released || details.show_result_immediately || details.assessment?.show_result_immediately);
    const isEditing = editingResultId === rId;
    const draft = gradeDrafts[rId] || { question_scores: {}, question_feedback: {}, summary_note: '' };
    const isBusy = actionBusyId === rId;
    
    // Proctoring Data
    const flags = details.flags || [];
    const hasProctoring = flags.length > 0 || details.is_malpractice;
    
    const screenshots = flags.filter(f => f.flag_type === 'screenshot');
    const audioClips = flags.filter(f => f.flag_type === 'audio_snippet');
    const violations = flags.filter(f => f.flag_type !== 'screenshot' && f.flag_type !== 'audio_snippet');

    const aiSummaryText = feedbackObj?.summary || feedbackObj?._ai_summary || '';
    const aiStrengths = Array.isArray(feedbackObj?.strengths) ? feedbackObj.strengths : [];
    const aiImprovements = Array.isArray(feedbackObj?.improvement_areas) ? feedbackObj.improvement_areas : [];
    const aiRecommendations = Array.isArray(feedbackObj?.study_recommendations) ? feedbackObj.study_recommendations : [];

    return (
      <div className="space-y-6">
        {/* Reviewer Action Bar */}
        {canManageResults && (
          <div className="bg-gray-50 rounded-xl border border-gray-200 p-3.5 flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className={`px-2.5 py-1 rounded-full font-semibold ${isReleased ? 'bg-emerald-50 text-emerald-700 border border-emerald-200' : 'bg-amber-50 text-amber-700 border border-amber-200'}`}>
                {isReleased ? 'Visible to Candidate' : 'Pending HR Release'}
              </span>
              {feedbackObj?._grading_status === 'failed' && (
                <span className="px-2.5 py-1 rounded-full font-semibold bg-rose-50 text-rose-700 border border-rose-200">
                  Auto-Grading Failed
                </span>
              )}
              {details.score == null && feedbackObj?._grading_status !== 'failed' && (
                <span className="px-2.5 py-1 rounded-full font-semibold bg-blue-50 text-blue-700 border border-blue-200">
                  Grading Pending
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {!isReleased && (
                <button
                  type="button"
                  disabled={isBusy}
                  onClick={() => handleReleaseResult(rId)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700 transition-colors disabled:opacity-50"
                >
                  <Send size={13} /> Release Result
                </button>
              )}
              <button
                type="button"
                disabled={isBusy}
                onClick={() => handleRegradeResult(rId)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white text-gray-700 border border-gray-200 text-xs font-semibold hover:bg-gray-100 transition-colors disabled:opacity-50"
              >
                <RefreshCw size={13} className={isBusy ? 'animate-spin' : ''} /> Re-grade
              </button>
              {isEditing ? (
                <>
                  <button
                    type="button"
                    disabled={aiBusyId === `grade_${rId}`}
                    onClick={async () => {
                      setAiBusyId(`grade_${rId}`);
                      try {
                        const res = await fetch(`/api/verify/submissions/results/${rId}/ai-review-assistant`, {
                          method: 'POST',
                          credentials: 'include',
                        });
                        const d = await res.json().catch(() => ({}));
                        if (res.ok && d.success && d.data) {
                          const sugg = d.data.suggested_scores || {};
                          setGradeDrafts(prev => {
                            const curr = prev[rId] || draft;
                            const nextScores = { ...curr.question_scores };
                            const nextFb = { ...curr.question_feedback };
                            Object.entries(sugg).forEach(([qid, val]) => {
                              if (val && typeof val === 'object') {
                                if (val.score != null) nextScores[qid] = Number(val.score);
                                if (val.feedback) nextFb[qid] = val.feedback;
                              }
                            });
                            return {
                              ...prev,
                              [rId]: {
                                question_scores: nextScores,
                                question_feedback: nextFb,
                                summary_note: d.data.summary_note || curr.summary_note,
                              },
                            };
                          });
                          setDrawerTab('responses');
                          toast.success('AI suggested grades populated — review and save.');
                        } else {
                          toast.error(d.detail || 'AI grade suggestion failed');
                        }
                      } catch (_) {
                        toast.error('AI grade suggestion failed');
                      } finally {
                        setAiBusyId(null);
                      }
                    }}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-purple-50 text-purple-700 border border-purple-200 text-xs font-semibold hover:bg-purple-100 transition-colors disabled:opacity-50"
                  >
                    <Wand2 size={13} /> {aiBusyId === `grade_${rId}` ? 'Analyzing...' : 'AI Suggest Grades'}
                  </button>
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => handleSaveManualGrades(rId)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-purple-600 text-white text-xs font-semibold hover:bg-purple-700 transition-colors disabled:opacity-50"
                  >
                    <Save size={13} /> Save Grades
                  </button>
                  <button
                    type="button"
                    onClick={() => setEditingResultId(null)}
                    className="px-3 py-1.5 rounded-lg bg-white text-gray-600 border border-gray-200 text-xs font-medium hover:bg-gray-50"
                  >
                    Cancel
                  </button>
                </>
              ) : (
                <button
                  type="button"
                  disabled={questions.length === 0}
                  onClick={() => { startManualGrading(rId, details); setDrawerTab('responses'); }}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-purple-50 text-purple-700 border border-purple-200 text-xs font-semibold hover:bg-purple-100 transition-colors disabled:opacity-40"
                >
                  <Edit3 size={13} /> Manual Grade / Override
                </button>
              )}
            </div>
          </div>
        )}

        {/* Drawer Navigation Tabs */}
        <div className="flex gap-2 border-b border-gray-200 pb-3">
          {[
            { id: 'overview', label: 'AI Evaluation Report' },
            { id: 'responses', label: `Question Responses (${questions.length})` },
            { id: 'proctoring', label: `Proctoring (${violations.length + screenshots.length})` },
          ].map(tabItem => (
            <button
              key={tabItem.id}
              type="button"
              onClick={() => setDrawerTab(tabItem.id)}
              className={`px-4 py-2 rounded-xl text-xs font-semibold transition-colors ${
                drawerTab === tabItem.id
                  ? 'bg-purple-600 text-white shadow-sm'
                  : 'bg-gray-100 text-gray-600 hover:bg-gray-200'
              }`}
            >
              {tabItem.label}
            </button>
          ))}
        </div>

        {/* TAB 1: Overview & AI Report */}
        {drawerTab === 'overview' && (
          <div className="space-y-5">
            <div className="grid grid-cols-3 gap-4">
              <div className="p-4 rounded-xl border border-gray-200 bg-gray-50">
                <p className="text-[11px] font-semibold uppercase text-gray-400">Overall Score</p>
                <p className="text-2xl font-bold text-purple-700 mt-1">{details.score != null ? `${Math.round(details.score)}%` : 'Pending'}</p>
              </div>
              <div className="p-4 rounded-xl border border-gray-200 bg-gray-50">
                <p className="text-[11px] font-semibold uppercase text-gray-400">Outcome</p>
                <p className={`text-xl font-bold mt-1 ${isResultPassed(details) === true ? 'text-emerald-600' : isResultPassed(details) === false ? 'text-rose-600' : 'text-amber-600'}`}>
                  {isResultPassed(details) === true ? 'Passed' : isResultPassed(details) === false ? 'Failed' : 'Pending'}
                </p>
              </div>
              <div className="p-4 rounded-xl border border-gray-200 bg-gray-50">
                <p className="text-[11px] font-semibold uppercase text-gray-400">Integrity</p>
                <p className={`text-xl font-bold mt-1 ${details.is_malpractice ? 'text-rose-600' : 'text-emerald-600'}`}>
                  {details.is_malpractice ? 'Malpractice Flagged' : 'Clean'}
                </p>
              </div>
            </div>

            <div className="bg-white rounded-2xl border border-purple-200 p-5 space-y-4">
              <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-purple-700">
                <Bot size={15} /> AI Evaluation Summary
              </div>
              {aiSummaryText ? (
                <div className="space-y-4 text-sm text-gray-700">
                  <p className="leading-relaxed">{aiSummaryText}</p>
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                    {aiStrengths.length > 0 && (
                      <div className="p-3.5 rounded-xl bg-emerald-50/70 border border-emerald-200">
                        <p className="text-[11px] font-bold uppercase text-emerald-700 mb-1.5">Strengths</p>
                        <ul className="list-disc pl-4 text-xs text-gray-700 space-y-1">
                          {aiStrengths.map((s, idx) => <li key={idx}>{s}</li>)}
                        </ul>
                      </div>
                    )}
                    {aiImprovements.length > 0 && (
                      <div className="p-3.5 rounded-xl bg-amber-50/70 border border-amber-200">
                        <p className="text-[11px] font-bold uppercase text-amber-700 mb-1.5">Areas to Improve</p>
                        <ul className="list-disc pl-4 text-xs text-gray-700 space-y-1">
                          {aiImprovements.map((a, idx) => <li key={idx}>{a}</li>)}
                        </ul>
                      </div>
                    )}
                    {aiRecommendations.length > 0 && (
                      <div className="p-3.5 rounded-xl bg-purple-50/70 border border-purple-200">
                        <p className="text-[11px] font-bold uppercase text-purple-700 mb-1.5">Recommendations</p>
                        <ul className="list-disc pl-4 text-xs text-gray-700 space-y-1">
                          {aiRecommendations.map((rec, idx) => <li key={idx}>{rec}</li>)}
                        </ul>
                      </div>
                    )}
                  </div>
                </div>
              ) : (
                <p className="text-sm text-gray-400 italic">No AI evaluation summary generated for this submission yet.</p>
              )}
            </div>
          </div>
        )}

        {/* TAB 2: Submissions Review (Candidate Answers) */}
        {drawerTab === 'responses' && (
          <div className="space-y-4">
            {isEditing && (
              <div className="bg-white rounded-xl border border-purple-200 p-3">
                <label className="block text-xs font-semibold text-gray-600 mb-1">Overall Review Summary Note</label>
                <textarea
                  rows={2}
                  value={draft.summary_note}
                  onChange={(e) => setGradeDrafts(prev => ({
                    ...prev,
                    [rId]: { ...draft, summary_note: e.target.value }
                  }))}
                  placeholder="Summary feedback visible to candidate upon release..."
                  className="w-full px-3 py-2 text-xs border border-gray-300 rounded-lg outline-none focus:border-purple-400"
                />
              </div>
            )}

            {questions.length === 0 ? (
              <p className="text-sm text-gray-500 italic">No question details available.</p>
            ) : (
              <div className="space-y-3">
                {questions.map(q => {
                  const qid = String(q.id);
                  return (
                    <AnswerBlock
                      key={q.id}
                      question={q}
                      answer={answersObj[q.id] ?? answersObj[qid]}
                      scoreObj={scoresObj[q.id] ?? scoresObj[qid]}
                      editing={isEditing}
                      draftScore={draft.question_scores?.[qid]}
                      draftFeedback={draft.question_feedback?.[qid]}
                      onDraftScoreChange={(id, val) => setGradeDrafts(prev => ({
                        ...prev,
                        [rId]: {
                          ...draft,
                          question_scores: { ...draft.question_scores, [String(id)]: val === '' ? 0 : Number(val) }
                        }
                      }))}
                      onDraftFeedbackChange={(id, val) => setGradeDrafts(prev => ({
                        ...prev,
                        [rId]: {
                          ...draft,
                          question_feedback: { ...draft.question_feedback, [String(id)]: val }
                        }
                      }))}
                    />
                  );
                })}
              </div>
            )}
          </div>
        )}

        {/* TAB 3: Proctoring Evidence */}
        {drawerTab === 'proctoring' && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="font-bold text-gray-800 flex items-center gap-2 text-sm">
                <ShieldAlert className="text-purple-600" size={18} /> Proctoring Evidence Report
              </h4>
              {hasProctoring && (
                <button
                  type="button"
                  disabled={aiBusyId === `proc_${rId}`}
                  onClick={async () => {
                    setAiBusyId(`proc_${rId}`);
                    try {
                      const res = await fetch(`/api/verify/submissions/results/${rId}/proctoring-summary`, {
                        method: 'POST',
                        credentials: 'include',
                      });
                      const d = await res.json().catch(() => ({}));
                      if (res.ok && d.success && d.data) {
                        setProctoringBriefs(prev => ({ ...prev, [rId]: d.data }));
                      } else {
                        toast.error(d.detail || 'AI proctoring triage failed');
                      }
                    } catch (_) {
                      toast.error('AI proctoring triage failed');
                    } finally {
                      setAiBusyId(null);
                    }
                  }}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-purple-50 text-purple-700 border border-purple-200 text-xs font-semibold hover:bg-purple-100 transition-colors disabled:opacity-50"
                >
                  <Wand2 size={13} /> {aiBusyId === `proc_${rId}` ? 'Summarizing...' : 'AI Risk Brief'}
                </button>
              )}
            </div>

            {proctoringBriefs[rId] && (
              <div className="bg-white rounded-xl border border-purple-200 p-4 space-y-2 text-xs">
                <div className="flex items-center gap-2">
                  <span className="font-bold text-purple-800">AI Integrity Triage</span>
                  <span className={`px-2 py-0.5 rounded-full font-bold uppercase text-[10px] ${
                    proctoringBriefs[rId].risk_level === 'high' ? 'bg-rose-100 text-rose-700' :
                    proctoringBriefs[rId].risk_level === 'medium' ? 'bg-amber-100 text-amber-700' :
                    'bg-emerald-100 text-emerald-700'
                  }`}>
                    {proctoringBriefs[rId].risk_level || 'low'} risk
                  </span>
                </div>
                <p className="text-gray-700">{proctoringBriefs[rId].summary}</p>
                {Array.isArray(proctoringBriefs[rId].key_findings) && proctoringBriefs[rId].key_findings.length > 0 && (
                  <ul className="list-disc pl-4 text-gray-600 space-y-0.5">
                    {proctoringBriefs[rId].key_findings.map((kf, idx) => <li key={idx}>{kf}</li>)}
                  </ul>
                )}
              </div>
            )}

            {!hasProctoring ? (
              <div className="text-center py-8 bg-gray-50 rounded-xl border border-emerald-100">
                <Award size={32} className="text-emerald-400 mx-auto mb-2" />
                <p className="text-gray-600 text-sm font-medium">Clean session. No proctoring events recorded.</p>
              </div>
            ) : (
              <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
                <div className="lg:col-span-1 bg-white rounded-xl border border-rose-100 shadow-sm p-4">
                  <h5 className="text-xs font-semibold text-rose-700 uppercase tracking-wider mb-3 flex items-center gap-2">
                    <AlertTriangle size={14} /> Violation Log
                  </h5>
                  {violations.length === 0 ? (
                    <p className="text-xs text-gray-500 italic">No direct violations flagged.</p>
                  ) : (
                    <ul className="space-y-3">
                      {violations.map(v => {
                        let data = {};
                        if (typeof v.details === 'string') {
                          try { data = v.details.trim().startsWith('{') ? JSON.parse(v.details) : { violation: v.details }; }
                          catch { data = { violation: v.details }; }
                        } else if (v.details && typeof v.details === 'object') {
                          data = v.details;
                        }
                        const eventName = String(data.violation || data.details || v.flag_type || 'violation');
                        const timeStr = data.timestamp ? new Date(data.timestamp).toLocaleTimeString() : new Date(v.created_at).toLocaleTimeString();
                        return (
                          <li key={v.id} className="text-sm p-2 bg-rose-50 rounded-lg border border-rose-100">
                            <div className="flex justify-between items-start mb-1">
                              <span className="font-bold text-rose-800 uppercase text-xs">{eventName.replace(/_/g, ' ')}</span>
                            </div>
                            <p className="text-xs text-rose-600">{timeStr}</p>
                          </li>
                        );
                      })}
                    </ul>
                  )}
                </div>

                <div className="lg:col-span-2 space-y-4">
                  <div className="bg-white rounded-xl border border-gray-200 shadow-sm p-4">
                    <h5 className="text-xs font-semibold text-gray-600 uppercase tracking-wider mb-3 flex items-center gap-2">
                      <ImageIcon size={14} /> Screen Captures
                    </h5>
                    {screenshots.length === 0 ? (
                      <p className="text-xs text-gray-500 italic">No screenshots available.</p>
                    ) : (
                      <div className="grid grid-cols-3 sm:grid-cols-4 gap-3">
                        {screenshots.map(s => {
                          let src = '';
                          if (typeof s.details === 'string') {
                            try {
                              const parsed = s.details.trim().startsWith('{') ? JSON.parse(s.details) : s.details;
                              src = parsed?.image || parsed;
                            } catch { src = s.details; }
                          } else if (s.details && typeof s.details === 'object') {
                            src = s.details.image || '';
                          }
                          return (
                            <div
                              key={s.id}
                              className="aspect-video bg-gray-900 rounded-lg overflow-hidden cursor-pointer hover:ring-2 hover:ring-purple-500 transition-all group relative"
                              onClick={() => setLightboxImage({ src, type: 'Screenshot', time: s.created_at })}
                            >
                              <img src={src} alt="Snapshot" className="w-full h-full object-cover opacity-80 group-hover:opacity-100" />
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  <div className="bg-white rounded-xl border border-gray-200 shadow-sm p-4">
                    <h5 className="text-xs font-semibold text-gray-600 uppercase tracking-wider mb-3 flex items-center gap-2">
                      <Play size={14} /> Audio Recordings
                    </h5>
                    {audioClips.length === 0 ? (
                      <p className="text-xs text-gray-500 italic">No audio recorded.</p>
                    ) : (
                      <div className="space-y-3">
                        {audioClips.map(a => {
                          let src = '';
                          if (typeof a.details === 'string') {
                            try {
                              const parsed = a.details.trim().startsWith('{') ? JSON.parse(a.details) : a.details;
                              src = parsed?.audio || parsed;
                            } catch { src = a.details; }
                          } else if (a.details && typeof a.details === 'object') {
                            src = a.details.audio || '';
                          }
                          return (
                            <div key={a.id} className="flex items-center gap-3 p-2 bg-gray-50 rounded-lg border border-gray-100">
                              <audio controls src={src} className="h-8 w-full max-w-sm" />
                              <span className="text-xs text-gray-400 whitespace-nowrap">{new Date(a.created_at).toLocaleTimeString()}</span>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="space-y-6">
      {/* Search Header */}
      <div className="bg-white p-4 rounded-2xl border border-gray-200 shadow-sm flex flex-col md:flex-row items-center gap-4">
        <div className="flex-1 w-full">
          <label className="block text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1">Search by Assessment</label>
          <select 
            value={selectedView === 'assessment' ? selectedId || '' : ''}
            onChange={handleAssessmentChange}
            className="w-full border-gray-300 rounded-xl shadow-sm focus:border-purple-500 focus:ring-purple-500 text-sm"
          >
            <option value="">-- Select Assessment --</option>
            {assessmentsList.map(a => (
              <option key={a.id} value={a.id}>{a.title} ({a.status})</option>
            ))}
          </select>
        </div>
        
        <div className="hidden md:block text-gray-300 font-bold">OR</div>
        
        <div className="flex-1 w-full">
          <label className="block text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1">Search by Test Giver</label>
          <select 
            value={selectedView === 'user' ? selectedId || '' : ''}
            onChange={handleUserChange}
            className="w-full border-gray-300 rounded-xl shadow-sm focus:border-purple-500 focus:ring-purple-500 text-sm"
          >
            <option value="">-- Select Candidate/Employee --</option>
            {usersList.map(u => (
              <option key={u.id} value={u.id}>{u.name || u.email || u.username} ({u.role})</option>
            ))}
          </select>
        </div>
      </div>

      {/* Main Content Area */}
      {!selectedView && (
        <div className="flex flex-col items-center justify-center p-20 text-center border border-dashed border-gray-300 rounded-2xl bg-gray-50">
          <BarChart3 size={48} className="text-gray-300 mb-4" />
          <h3 className="text-lg font-bold text-gray-700">Reports Overview</h3>
          <p className="text-gray-500 max-w-sm mt-2 text-sm">Select an assessment to view overall performance metrics, or select a specific user to review their testing history and proctoring evidence.</p>
        </div>
      )}

      {selectedView === 'assessment' && renderAssessmentStats()}
      {selectedView === 'user' && renderUserHistory()}

      {/* Spacious Slide-Over Evaluation Report Drawer */}
      {expandedRowId && createPortal(
        <div
          className="fixed inset-0 z-50 flex justify-end bg-black/45 backdrop-blur-xs"
          onClick={() => setExpandedRowId(null)}
        >
          <div
            className="w-full max-w-5xl bg-white h-full shadow-2xl border-l border-gray-200 flex flex-col overflow-hidden"
            onClick={e => e.stopPropagation()}
          >
            {/* Sticky Drawer Header */}
            <div className="px-6 py-4 border-b border-gray-200 bg-gray-50 flex items-center justify-between gap-4 shrink-0">
              <div>
                <p className="text-[11px] font-bold uppercase tracking-wider text-purple-600">
                  Submission Evaluation Report
                </p>
                <h3 className="text-lg font-bold text-gray-900">
                  {resultDetailsCache[expandedRowId]?.user_name
                    || leaderboard.find(r => r.id === expandedRowId)?.display_name
                    || leaderboard.find(r => r.id === expandedRowId)?.user_name
                    || `Submission #${expandedRowId}`}
                </h3>
                {resultDetailsCache[expandedRowId]?.assessment?.title && (
                  <p className="text-xs text-gray-500">{resultDetailsCache[expandedRowId].assessment.title}</p>
                )}
              </div>
              <button
                type="button"
                onClick={() => setExpandedRowId(null)}
                className="p-2 rounded-xl text-gray-400 hover:text-gray-700 hover:bg-gray-200 transition-colors"
                title="Close report"
              >
                <X size={20} />
              </button>
            </div>

            {/* Scrollable Report Body */}
            <div className="flex-1 overflow-y-auto p-6">
              {loadingDetailsId === expandedRowId ? (
                <div className="flex flex-col items-center justify-center py-24 gap-3 text-gray-400">
                  <Loader2 size={28} className="animate-spin text-purple-600" />
                  <span className="text-xs font-medium">Loading submission report & evidence...</span>
                </div>
              ) : (
                renderEvidencePanel(resultDetailsCache[expandedRowId])
              )}
            </div>
          </div>
        </div>,
        document.body
      )}

      {/* Lightbox Modal */}
      {lightboxImage && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/90 p-4" {...lightboxOverlayHandlers}>
          <div className="max-w-5xl w-full flex flex-col items-center" onClick={e => e.stopPropagation()}>
            <img src={lightboxImage.src} alt="Evidence" className="max-h-[85vh] object-contain rounded-lg shadow-2xl border border-gray-800" />
            <div className="mt-4 flex justify-between w-full max-w-lg text-white font-medium">
              <span>{lightboxImage.type}</span>
              <span>{new Date(lightboxImage.time).toLocaleString()}</span>
            </div>
            <button 
              className="mt-6 px-6 py-2 bg-gray-800 hover:bg-gray-700 text-white rounded-xl transition-colors"
              onClick={() => setLightboxImage(null)}
            >
              Close
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
