import React, { useState, useEffect, useCallback } from 'react';
import {
  Award, XCircle, Clock, Calendar, MessageSquare, Send, CheckCircle, ShieldAlert,
  Loader2, ChevronDown, ChevronUp, Bot, FileText
} from 'lucide-react';
import { toast } from 'react-hot-toast';
import { useNavigate } from 'react-router-dom';
import { isResultPassed } from '../utils/resultHelpers';
import { useAuth } from '../../../core/auth/AuthContext';

export default function ResultScreen() {
  const navigate = useNavigate();
  const { hasPermission, hasRole } = useAuth();
  const canViewFullReport = hasPermission('verify.results.view') || hasPermission('verify.results.manage') || hasRole('super_admin');
  const params = new URLSearchParams(window.location.search);
  const resultId = params.get('result_id');

  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(true);
  
  // Dispute/Query form
  const [showQuery, setShowQuery] = useState(false);
  const [querySubject, setQuerySubject] = useState('');
  const [queryMessage, setQueryMessage] = useState('');
  const [submittingQuery, setSubmittingQuery] = useState(false);

  // Expanded questions
  const [expandedQ, setExpandedQ] = useState({});
  const [existingQuery, setExistingQuery] = useState(null);
  const [loadingQuery, setLoadingQuery] = useState(false);

  const fetchExistingQuery = useCallback(async () => {
    if (!resultId) return;
    setLoadingQuery(true);
    try {
      const r = await fetch(`/api/verify/queries/result/${resultId}`, { credentials: 'include' });
      const d = await r.json();
      if (r.ok && d.success && d.data) {
        setExistingQuery(d.data);
      } else {
        setExistingQuery(null);
      }
    } catch {
      setExistingQuery(null);
    } finally {
      setLoadingQuery(false);
    }
  }, [resultId]);

  const loadResult = useCallback(async () => {
    if (!resultId) return;
    try {
      const r = await fetch(`/api/verify/submissions/results/${resultId}`, { credentials: 'include' });
      const d = await r.json();
      if (d.success) {
        const res = d.data;

        if (typeof res.feedback === 'string') {
          try { res.feedback = JSON.parse(res.feedback); } catch { res.feedback = { summary: res.feedback }; }
        }
        res.ai_summary = res.feedback?.summary || res.feedback?._ai_summary || '';
        res.strengths = Array.isArray(res.feedback?.strengths) ? res.feedback.strengths : [];
        res.improvement_areas = Array.isArray(res.feedback?.improvement_areas) ? res.feedback.improvement_areas : [];
        res.study_recommendations = Array.isArray(res.feedback?.study_recommendations) ? res.feedback.study_recommendations : [];
        res.is_grading = res.score === null && !res.result_pending_release && !res.feedback?.grading_failed;

        let answersObj = res.answers || {};
        if (typeof answersObj === 'string') {
          try { answersObj = JSON.parse(answersObj); } catch { answersObj = {}; }
        }
        res.answers = answersObj;

        if (typeof res.scores_per_question === 'string') {
          try { res.scores_per_question = JSON.parse(res.scores_per_question); } catch { res.scores_per_question = {}; }
        }
        const scoresPerQ = res.scores_per_question || {};

        const details = [];
        if (res.assessment?.questions) {
          res.assessment.questions.forEach((q, idx) => {
            const qKey = q.id !== undefined && q.id !== null ? String(q.id) : String(idx);
            const scoreObj = scoresPerQ[qKey] || scoresPerQ[q.id] || scoresPerQ[idx] || {};

            let ansProvided = scoreObj.answer_provided;
            if (ansProvided === undefined || ansProvided === null || ansProvided === '') {
              ansProvided = answersObj[qKey] ?? answersObj[q.id] ?? answersObj[idx] ?? '';
            }

            details.push({
              question_id: q.id,
              score_awarded: scoreObj.score !== undefined && scoreObj.score !== null ? scoreObj.score : null,
              status: scoreObj.status || null,
              feedback: scoreObj.feedback || '',
              code_review: scoreObj.code_review || null,
              test_results: Array.isArray(scoreObj.test_results) ? scoreObj.test_results : [],
              answer_provided: typeof ansProvided === 'object' ? JSON.stringify(ansProvided) : String(ansProvided || ''),
            });
          });
        }
        res.details = details;
        setResult(res);
      } else {
        toast.error(d.detail || 'Failed to load result');
      }
    } catch {
      toast.error('Error loading result');
    } finally {
      setLoading(false);
    }
  }, [resultId]);

  useEffect(() => {
    if (!resultId) return;
    setLoading(true);
    loadResult();
    fetchExistingQuery();
  }, [resultId, loadResult, fetchExistingQuery]);

  // Auto-poll while grading is in progress
  useEffect(() => {
    if (!result?.is_grading) return;
    const timer = setInterval(loadResult, 4000);
    return () => clearInterval(timer);
  }, [result?.is_grading, loadResult]);

  const submitQuery = async (e) => {
    e.preventDefault();
    if (!queryMessage) return toast.error('Message required');
    setSubmittingQuery(true);
    try {
      const r = await fetch('/api/verify/queries', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({
          assessment_result_id: parseInt(resultId),
          subject: querySubject || 'Result Evaluation Dispute',
          message: queryMessage
        })
      });
      const d = await r.json();
      if (r.ok && d.success) {
        toast.success('Query submitted to HR');
        setShowQuery(false);
        setQueryMessage('');
        setQuerySubject('');
        fetchExistingQuery();
      } else {
        toast.error(d.detail || 'Submission failed');
      }
    } catch {
      toast.error('Failed to submit query');
    } finally {
      setSubmittingQuery(false);
    }
  };

  const toggleQ = (idx) => {
    setExpandedQ(prev => ({ ...prev, [idx]: !prev[idx] }));
  };

  if (loading) return <div className="flex items-center justify-center p-20"><Loader2 className="animate-spin text-purple-600" /></div>;
  if (!result) return <div className="p-10 text-center text-gray-400">Result not found. It may still be grading or you lack permission.</div>;

  const isPendingRelease = Boolean(result.result_pending_release);
  const isGrading = Boolean(result.is_grading);
  const hasScore = result.score !== null && result.score !== undefined;
  const passState = isResultPassed(result);
  const passed = passState !== null ? passState : (hasScore && Number(result.score) >= Number(result.assessment?.pass_score || 70));
  const malpractice = result.is_malpractice;
  const timeTaken = Number(result.time_taken_seconds || 0);

  const scoreColor = (isPendingRelease || isGrading)
    ? 'text-purple-600'
    : malpractice
      ? 'text-rose-600'
      : passed
        ? 'text-emerald-600'
        : 'text-amber-600';
  const scoreBg = (isPendingRelease || isGrading)
    ? 'bg-purple-50 border-purple-200'
    : malpractice
      ? 'bg-rose-50 border-rose-200'
      : passed
        ? 'bg-emerald-50 border-emerald-200'
        : 'bg-amber-50 border-amber-200';

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-2xl font-bold text-gray-800">Assessment Result</h2>
          <p className="text-sm text-gray-500 mt-1">Detailed evaluation and feedback</p>
        </div>
        <button onClick={() => navigate('/verify')} className="px-4 py-2 rounded-xl bg-gray-100 text-gray-600 text-sm font-medium hover:bg-gray-200 transition-colors">
          Back to Dashboard
        </button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        {/* Main Score Card */}
        <div className={`md:col-span-2 bg-white rounded-2xl p-8 border-2 shadow-sm ${scoreBg}`}>
          <div className="flex justify-between items-start mb-6">
            <div>
              <p className="text-xs font-medium text-gray-500 mb-1">{result.assessment?.title || result.assessment_title}</p>
              <h3 className="text-xl font-bold text-gray-800">{result.user_name || 'Candidate'}</h3>
            </div>
            {isPendingRelease ? (
              <div className="px-3 py-1.5 rounded-lg bg-purple-100 text-purple-700 text-xs font-semibold flex items-center gap-2">
                <Clock size={14}/> Pending HR Release
              </div>
            ) : isGrading ? (
              <div className="px-3 py-1.5 rounded-lg bg-purple-100 text-purple-700 text-xs font-semibold flex items-center gap-2">
                <Loader2 size={14} className="animate-spin"/> Grading in Progress
              </div>
            ) : malpractice ? (
              <div className="px-3 py-1.5 rounded-lg bg-rose-100 text-rose-700 text-xs font-semibold flex items-center gap-2">
                <ShieldAlert size={14}/> Flagged
              </div>
            ) : passed ? (
              <div className="px-3 py-1.5 rounded-lg bg-emerald-100 text-emerald-700 text-xs font-semibold flex items-center gap-2">
                <Award size={14}/> Passed
              </div>
            ) : (
              <div className="px-3 py-1.5 rounded-lg bg-amber-100 text-amber-700 text-xs font-semibold flex items-center gap-2">
                <XCircle size={14}/> Failed
              </div>
            )}
          </div>

          {isPendingRelease ? (
            <div className="py-4">
              <p className="text-base font-bold text-purple-900">Your submission has been recorded.</p>
              <p className="text-sm text-gray-600 mt-1">Results and detailed feedback will appear here once released by the assessment administrator.</p>
            </div>
          ) : isGrading ? (
            <div className="py-4">
              <p className="text-base font-bold text-purple-900">Grading your responses...</p>
              <p className="text-sm text-gray-600 mt-1">This page refreshes automatically once evaluation finishes.</p>
            </div>
          ) : (
            <div className="flex items-end gap-4 mb-2">
              <span className={`text-5xl font-bold leading-none ${scoreColor}`}>
                {Math.round(result.score || 0)}%
              </span>
              <span className="text-sm font-medium text-gray-400 mb-2">
                Required: {result.assessment?.pass_score ?? 70}%
              </span>
            </div>
          )}

          <div className="grid grid-cols-2 gap-4 mt-8 pt-6 border-t border-gray-200">
            <div className="flex items-center gap-3 text-gray-600 text-sm">
              <Clock size={16} className="text-purple-400"/>
              {Math.floor(timeTaken / 60)}m {timeTaken % 60}s
            </div>
            <div className="flex items-center gap-3 text-gray-600 text-sm">
              <Calendar size={16} className="text-purple-400"/>
              {result.submitted_at || result.created_at ? new Date(result.submitted_at || result.created_at).toLocaleDateString() : '—'}
            </div>
          </div>
        </div>

        {/* AI Evaluation Card (Reviewer / Evaluator View Only) vs Candidate Info Card */}
        <div className="bg-white rounded-2xl p-6 border border-gray-200 shadow-sm flex flex-col">
          <div className="flex items-center gap-2 mb-4 text-xs font-semibold uppercase tracking-wider text-purple-600">
            <Bot size={14} /> {canViewFullReport ? 'AI Evaluation Report' : 'Submission Status & Support'}
          </div>
          {isPendingRelease ? (
            <p className="text-sm text-gray-400 italic">Evaluation summary will be visible once results are released.</p>
          ) : !canViewFullReport ? (
            <p className="text-sm text-gray-500 leading-relaxed">
              Your detailed evaluation report is shared with the hiring / assessment team. Have a question or issue with a score? Submit an appeal below.
            </p>
          ) : result.ai_summary ? (
            <div className="space-y-3 overflow-y-auto max-h-60 pr-1">
              <p className="text-sm text-gray-600 leading-relaxed">{result.ai_summary}</p>
              {result.strengths?.length > 0 && (
                <div>
                  <p className="text-[10px] font-bold uppercase tracking-wider text-emerald-700 mb-1">Strengths</p>
                  <ul className="list-disc pl-4 text-xs text-gray-600 space-y-0.5">
                    {result.strengths.map((s, idx) => <li key={idx}>{s}</li>)}
                  </ul>
                </div>
              )}
              {result.improvement_areas?.length > 0 && (
                <div>
                  <p className="text-[10px] font-bold uppercase tracking-wider text-amber-700 mb-1">Areas to Improve</p>
                  <ul className="list-disc pl-4 text-xs text-gray-600 space-y-0.5">
                    {result.improvement_areas.map((a, idx) => <li key={idx}>{a}</li>)}
                  </ul>
                </div>
              )}
              {result.study_recommendations?.length > 0 && (
                <div>
                  <p className="text-[10px] font-bold uppercase tracking-wider text-purple-700 mb-1">Recommendations</p>
                  <ul className="list-disc pl-4 text-xs text-gray-600 space-y-0.5">
                    {result.study_recommendations.map((rec, idx) => <li key={idx}>{rec}</li>)}
                  </ul>
                </div>
              )}
            </div>
          ) : (
            <p className="text-sm text-gray-400 italic">No summary generated.</p>
          )}
          
          {/* Query / Dispute Section */}
          <div className="mt-auto pt-4 border-t border-gray-200">
            {existingQuery ? (
              <div className="p-3.5 rounded-xl bg-gray-50 border border-gray-200 space-y-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-[10px] font-bold uppercase tracking-wider text-gray-400 flex items-center gap-1.5">
                    <MessageSquare size={12} className="text-purple-600" /> Query Status
                  </span>
                  <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold border ${
                    existingQuery.status === 'resolved'
                      ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                      : existingQuery.status === 'closed'
                        ? 'bg-gray-100 text-gray-600 border-gray-200'
                        : 'bg-amber-50 text-amber-700 border-amber-200'
                  }`}>
                    {existingQuery.status === 'resolved' ? 'Resolved' : existingQuery.status === 'closed' ? 'Closed' : 'Pending Review'}
                  </span>
                </div>

                <div className="space-y-1">
                  <p className="text-xs font-semibold text-gray-800 line-clamp-1">{existingQuery.subject || 'Evaluation Dispute'}</p>
                  <p className="text-[11px] text-gray-500 italic bg-white p-2 rounded-lg border border-gray-100 line-clamp-2">
                    "{existingQuery.message}"
                  </p>
                </div>

                {existingQuery.response && (
                  <div className="pt-2 border-t border-gray-200 space-y-1">
                    <p className="text-[10px] font-bold uppercase tracking-wider text-purple-700">HR Resolution Note</p>
                    <p className="text-xs text-gray-700 bg-purple-50/80 p-2.5 rounded-lg border border-purple-100 font-sans leading-relaxed">
                      {existingQuery.response}
                    </p>
                  </div>
                )}
              </div>
            ) : (
              <button onClick={() => setShowQuery(true)} className="w-full flex items-center justify-center gap-2 py-2.5 rounded-xl bg-purple-50 hover:bg-purple-100 text-purple-700 transition-colors text-xs font-semibold">
                <MessageSquare size={14} /> Raise Query / Appeal
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Query Form */}
      {showQuery && !existingQuery && (
        <div className="bg-white rounded-2xl p-6 border-2 border-purple-200 shadow-sm space-y-4 animate-fade-in">
          <div className="flex items-center justify-between border-b border-gray-100 pb-3">
            <h3 className="text-sm font-bold text-gray-800 flex items-center gap-2">
              <MessageSquare size={16} className="text-purple-600" />
              Raise a Score Dispute / Appeal
            </h3>
            <span className="text-[11px] text-gray-400">Our HR review team will evaluate your request</span>
          </div>

          <form onSubmit={submitQuery} className="space-y-4">
            <div>
              <label className="text-xs font-semibold text-gray-700 mb-1 block">Subject (Optional)</label>
              <input
                type="text"
                placeholder="e.g. Question 3 evaluation clarification"
                value={querySubject}
                onChange={e => setQuerySubject(e.target.value)}
                className="w-full bg-gray-50 border border-gray-200 rounded-xl px-4 py-2 text-xs text-gray-700 outline-none focus:border-purple-400 focus:ring-2 focus:ring-purple-100 transition-all"
              />
            </div>

            <div>
              <label className="text-xs font-semibold text-gray-700 mb-1 block">
                Detailed Concern / Explanation <span className="text-rose-500">*</span>
              </label>
              <textarea
                required
                rows={4}
                placeholder="Explain why you are requesting a score re-evaluation or clarify any technical issue..."
                value={queryMessage}
                onChange={e => setQueryMessage(e.target.value)}
                className="w-full bg-gray-50 border border-gray-200 rounded-xl px-4 py-3 text-xs text-gray-700 outline-none focus:border-purple-400 focus:ring-2 focus:ring-purple-100 transition-all resize-none min-h-[100px]"
              />
            </div>

            <div className="flex justify-end gap-3 pt-2">
              <button type="button" onClick={() => setShowQuery(false)} className="px-4 py-2 rounded-xl text-gray-500 hover:text-gray-700 text-xs font-semibold transition-colors">Cancel</button>
              <button type="submit" disabled={submittingQuery} className="px-6 py-2 rounded-xl bg-purple-600 text-white text-xs font-bold hover:bg-purple-700 transition-colors flex items-center gap-2 shadow-sm disabled:opacity-50">
                {submittingQuery ? <Loader2 size={14} className="animate-spin" /> : <Send size={14} />} Submit Query
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Breakdown (Evaluator / Reviewer View Only) */}
      {canViewFullReport && !isPendingRelease && (result.details || []).length > 0 && (
        <>
          <h3 className="text-lg font-bold text-gray-800 mt-8 mb-4">Question Breakdown</h3>
          <div className="space-y-3">
            {(result.details || []).map((detail, i) => {
              const questions = result.assessment.questions || [];
              const q = questions.find(x => x.id === detail.question_id) || {};
              const isExpanded = expandedQ[i];
              const isPendingReview = detail.status === 'pending_review' || detail.score_awarded === null;
              const scoreNum = detail.score_awarded ?? 0;
              const fullMarks = !isPendingReview && scoreNum >= (q.marks || 1);
              const partial = !isPendingReview && scoreNum > 0 && scoreNum < (q.marks || 1);

              return (
                <div key={i} className="bg-white rounded-2xl border border-gray-200 shadow-sm overflow-hidden">
                  <button onClick={() => toggleQ(i)} className="w-full p-4 flex items-center justify-between hover:bg-gray-50 transition-colors text-left">
                    <div className="flex items-center gap-4">
                      <div className={`w-8 h-8 rounded-lg flex items-center justify-center text-xs font-bold ${isPendingReview ? 'bg-gray-100 text-gray-600' : fullMarks ? 'bg-emerald-100 text-emerald-700' : partial ? 'bg-amber-100 text-amber-700' : 'bg-rose-100 text-rose-700'}`}>
                        Q{i+1}
                      </div>
                      <div>
                        <p className="text-sm text-gray-800 font-medium line-clamp-1 max-w-xl">{q.question_text || 'Question text unavailable'}</p>
                        <p className="text-xs text-gray-400 uppercase tracking-wider mt-1">{q.question_type}</p>
                      </div>
                    </div>
                    <div className="flex items-center gap-6">
                      <span className={`text-sm font-bold ${isPendingReview ? 'text-gray-500' : fullMarks ? 'text-emerald-600' : partial ? 'text-amber-600' : 'text-rose-600'}`}>
                        {isPendingReview ? `Pending (${q.marks} pts)` : `${scoreNum} / ${q.marks} pts`}
                      </span>
                      {isExpanded ? <ChevronUp size={16} className="text-gray-400" /> : <ChevronDown size={16} className="text-gray-400" />}
                    </div>
                  </button>

                  {isExpanded && (
                    <div className="p-6 bg-gray-50 border-t border-gray-200 space-y-6">
                      <div>
                        <h4 className="text-xs font-medium uppercase tracking-wider text-gray-500 mb-2">Candidate Answer</h4>
                        <div className="bg-white p-4 rounded-xl border border-gray-200 text-sm text-gray-700 whitespace-pre-wrap font-mono">
                          {detail.answer_provided || '(No answer provided)'}
                        </div>
                      </div>

                      {detail.feedback && (
                        <div>
                          <h4 className="text-xs font-medium uppercase tracking-wider text-purple-600 mb-2 flex items-center gap-2"><FileText size={12}/> AI Feedback</h4>
                          <p className="text-sm text-gray-600 leading-relaxed bg-purple-50 p-4 rounded-xl border border-purple-200">
                            {detail.feedback}
                          </p>
                        </div>
                      )}

                      {detail.code_review && (
                        <div className="bg-white p-4 rounded-xl border border-purple-200 space-y-1.5">
                          <div className="flex flex-wrap items-center gap-2 text-xs font-semibold text-purple-700">
                            <span>AI Code Review</span>
                            {detail.code_review.time_complexity && <span className="px-2 py-0.5 rounded bg-purple-50 border border-purple-100">Time: {detail.code_review.time_complexity}</span>}
                            {detail.code_review.space_complexity && <span className="px-2 py-0.5 rounded bg-purple-50 border border-purple-100">Space: {detail.code_review.space_complexity}</span>}
                            {detail.code_review.quality_score != null && <span className="px-2 py-0.5 rounded bg-purple-50 border border-purple-100">Quality: {detail.code_review.quality_score}/10</span>}
                          </div>
                          {detail.code_review.feedback && <p className="text-xs text-gray-600">{detail.code_review.feedback}</p>}
                        </div>
                      )}

                      {detail.test_results && detail.test_results.length > 0 && (
                        <div>
                          <h4 className="text-xs font-medium uppercase tracking-wider text-gray-500 mb-2">Test Cases</h4>
                          <div className="space-y-2">
                            {detail.test_results.map((tr, trIdx) => (
                              <div key={trIdx} className={`p-3 rounded-xl border text-xs font-mono flex items-center justify-between ${tr.passed ? 'bg-emerald-50 border-emerald-200 text-emerald-700' : 'bg-rose-50 border-rose-200 text-rose-700'}`}>
                                <span>Test Case {trIdx + 1}</span>
                                <span>{tr.passed ? 'PASSED' : 'FAILED'}</span>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </>
      )}

      {/* Recommended Forge Courses based on weak skills */}
      {!isPendingRelease && Array.isArray(result.recommended_courses) && result.recommended_courses.length > 0 && (
        <div className="mt-8 bg-white rounded-2xl border border-purple-200 p-6 shadow-sm space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-bold text-purple-800 uppercase tracking-wider">Recommended Courses in Learning Central</h3>
            <button
              type="button"
              onClick={() => navigate('/forge')}
              className="text-xs font-semibold text-purple-600 hover:underline"
            >
              Open Learning Central →
            </button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {result.recommended_courses.map(course => (
              <div
                key={course.id}
                onClick={() => navigate(`/forge/course/${course.id}`)}
                className="p-4 rounded-xl border border-gray-200 hover:border-purple-300 hover:bg-purple-50/40 cursor-pointer transition-colors"
              >
                <p className="text-sm font-semibold text-gray-800">{course.title}</p>
                {course.description && <p className="text-xs text-gray-500 mt-1 line-clamp-2">{course.description}</p>}
                <span className="inline-block mt-2 text-[10px] font-bold uppercase px-2 py-0.5 rounded bg-purple-100 text-purple-700">
                  {course.difficulty}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}