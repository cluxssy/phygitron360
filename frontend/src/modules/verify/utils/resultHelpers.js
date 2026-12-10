/**
 * Shared normalization helpers for Assessment Central result statuses and multi-select answers.
 */

export function isResultPassed(record) {
  if (!record) return null;
  const raw = record.pass_status !== undefined ? record.pass_status : record.passed;
  if (raw === true || raw === 'pass' || raw === 'passed' || raw === 'true') return true;
  if (raw === false || raw === 'fail' || raw === 'failed' || raw === 'false') return false;
  if (record.status === 'passed') return true;
  if (record.status === 'failed') return false;
  return null;
}

export function parseMcqMultiAnswer(raw) {
  if (!raw) return [];
  if (Array.isArray(raw)) return raw.map((x) => String(x)).filter(Boolean);
  if (typeof raw === 'string') {
    const trimmed = raw.trim();
    if (!trimmed) return [];
    if (trimmed.startsWith('[')) {
      try {
        const parsed = JSON.parse(trimmed);
        if (Array.isArray(parsed)) return parsed.map((x) => String(x)).filter(Boolean);
      } catch {
        // fall through
      }
    }
    if (trimmed.includes('|||')) {
      return trimmed.split('|||').map((x) => x.trim()).filter(Boolean);
    }
    return trimmed.split(',').map((x) => x.trim()).filter(Boolean);
  }
  return [String(raw)];
}
