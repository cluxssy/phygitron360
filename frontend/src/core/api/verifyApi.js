import api from './axios.js';

export const verifyApi = {
  // Assessment Builder
  createAssessment: (data) => api.post('/verify/builder/assessments', data),
  getAssessments: () => api.get('/verify/builder/assessments'),
  getAssessment: (id) => api.get(`/verify/builder/assessments/${id}`),
  updateAssessment: (id, data) => api.put(`/verify/builder/assessments/${id}`, data),
  deleteAssessment: (id) => api.delete(`/verify/builder/assessments/${id}`),
  publishAssessment: (id) => api.post(`/verify/builder/assessments/${id}/publish`),
  importQuestions: (formData) => api.post('/verify/builder/import-questions', formData, { headers: { 'Content-Type': 'multipart/form-data' } }),
  importFromUrl: (data) => api.post('/verify/builder/import-url', data),
  uploadQuestionImage: (formData) => api.post('/verify/builder/questions/upload-image', formData, { headers: { 'Content-Type': 'multipart/form-data' } }),
  aiGenerateCode: (data) => api.post('/verify/builder/ai-generate-code', data),
  randomizeAssessment: (data) => api.post('/verify/builder/randomize-assessment', data),

  // Question Bank
  createBankItem: (data) => api.post('/verify/question-bank', data),
  getBankItems: () => api.get('/verify/question-bank'),
  updateBankItem: (id, data) => api.put(`/verify/question-bank/${id}`, data),
  deleteBankItem: (id) => api.delete(`/verify/question-bank/${id}`),
  importBankFile: (formData) => api.post('/verify/question-bank/import-file', formData, { headers: { 'Content-Type': 'multipart/form-data' } }),
  importBankUrl: (data) => api.post('/verify/question-bank/import-url', data),
  bulkSaveBank: (data) => api.post('/verify/question-bank/bulk', data),

  // Assignments
  assignAssessment: (id, data) => api.post(`/verify/assignments/${id}/assign`, data),
  myAssessments: () => api.get('/verify/assignments/my-tests'),
  recordStrike: (id, data) => api.post(`/verify/assignments/${id}/record-strike`, data),
  startSession: (id) => api.post(`/verify/assignments/${id}/start-session`),

  // Submissions & Results
  submitAssessment: (data) => api.post('/verify/submissions/submit', data),
  myResults: () => api.get('/verify/submissions/my-results'),
  getResult: (id) => api.get(`/verify/submissions/results/${id}`),
  leaderboard: (id) => api.get(`/verify/submissions/assessments/${id}/leaderboard`),
  analytics: (id) => api.get(`/verify/submissions/assessments/${id}/analytics`),
  userResults: (userId) => api.get(`/verify/submissions/user/${userId}/results`),
  releaseResult: (id) => api.post(`/verify/submissions/results/${id}/release`),
  manualGradeResult: (id, data) => api.patch(`/verify/submissions/results/${id}/grade`, data),
  regradeResult: (id) => api.post(`/verify/submissions/results/${id}/regrade`),
  assessmentSubmissions: (id) => api.get(`/verify/submissions/assessments/${id}/results`),
  uploadSubmissionFile: (formData) => api.post('/verify/submissions/upload-file', formData, { headers: { 'Content-Type': 'multipart/form-data' } }),

  // Queries
  appealResult: (data) => api.post('/verify/queries', data),
  listQueries: (status) => api.get('/verify/queries', { params: status ? { status } : {} }),
  myQueries: () => api.get('/verify/queries/my'),
  getQueryForResult: (resultId) => api.get(`/verify/queries/result/${resultId}`),
  updateQuery: (id, data) => api.patch(`/verify/queries/${id}`, data),

  // Sandbox
  runCode: (data) => api.post('/verify/sandbox/execute', data),
};
