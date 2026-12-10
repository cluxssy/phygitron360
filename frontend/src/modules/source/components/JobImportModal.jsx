import React, {useState} from 'react';
import { Upload, X, Loader2 } from 'lucide-react';
import { toast } from 'react-hot-toast';

export default function JobImportModal({onClose, onSaved}) {
  const [files, setFiles] = useState([]);
  const [drafts, setDrafts] = useState([]);
  const [errors, setErrors] = useState([]);
  const [busy, setBusy] = useState(false);
  const update = (i, patch) => setDrafts(rows => rows.map((r,j) => i === j ? {...r,...patch} : r));
  const preview = async () => {
    setBusy(true); setErrors([]); setDrafts([]);
    try {
      const data = new FormData(); files.forEach(f=>data.append('files',f));
      const res = await fetch('/api/source/job-roles/import-preview',{method:'POST',credentials:'include',body:data});
      if(!res.ok) throw Error('Import preview failed');
      const result = await res.json(); setDrafts(result.data || []); setErrors(result.errors || []);
      if(!result.data?.length) toast.error('No roles extracted. Try a clearer document.');
    } catch(e) {toast.error(e.message);} finally {setBusy(false);}
  };
  const save = async () => {
    setBusy(true); const failed=[]; let count=0;
    for(const role of drafts) {
      try {
        if(!role.title.trim()) throw Error('Title is required');
        const r=await fetch('/api/source/job-roles',{method:'POST',credentials:'include',headers:{'Content-Type':'application/json'},body:JSON.stringify(role)});
        if(!r.ok) throw Error('Save failed'); count++;
      } catch {failed.push(role);}
    }
    setDrafts(failed); setBusy(false); onSaved();
    if(count) toast.success(`${count} job roles created`);
    if(failed.length) toast.error(`${failed.length} roles failed and remain for retry`); else onClose();
  };
  return <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/40 p-4"><section role="dialog" aria-modal="true" aria-label="Import job roles" className="bg-white rounded-2xl shadow-xl p-6 w-full max-w-3xl max-h-[90vh] overflow-auto space-y-4">
    <div className="flex justify-between items-start"><div><h2 className="text-xl font-bold text-gray-900">Bulk import job roles</h2><p className="text-sm text-gray-500">Extract role drafts and review before publishing internally.</p></div><button disabled={busy} onClick={onClose} aria-label="Close"><X/></button></div>
    <input type="file" multiple accept=".pdf,.docx,.xlsx,.txt" disabled={busy} onChange={e=>setFiles(Array.from(e.target.files))}/>
    <p className="text-xs text-gray-500">Up to 10 files, 5 MB each. PDF, DOCX, XLSX, TXT.</p>
    <button disabled={busy || !files.length || files.length>10 || files.some(f=>f.size>5*1024*1024)} onClick={preview} className="bg-violet-700 text-white rounded-xl px-4 py-2 disabled:opacity-50">{busy?'Processing…':'Extract drafts'}</button>
    {errors.map((e,i)=><p key={i} className="text-sm text-red-700">{e.file}: {e.error}</p>)}
    {drafts.map((r,i)=><div key={i} className="border rounded-xl p-4 space-y-3"><div className="flex justify-between"><b>Role {i+1}</b><button disabled={busy} onClick={()=>setDrafts(rows=>rows.filter((_,j)=>j!==i))}>Remove</button></div>
    <label className="block text-sm">Title<input className="form-input w-full" value={r.title} disabled={busy} onChange={e=>update(i,{title:e.target.value})}/></label>
    <label className="block text-sm">Description<textarea className="form-input w-full" rows={4} value={r.description||''} disabled={busy} onChange={e=>update(i,{description:e.target.value})}/></label>
    <label className="flex items-center gap-2"><input type="checkbox" checked={!!r.careers_published} onChange={e=>update(i,{careers_published:e.target.checked})}/> Publish to careers</label>
    <label className="block text-sm">Minimum years<input type="number" min="0" className="form-input" value={r.min_experience||0} disabled={busy} onChange={e=>update(i,{min_experience:Math.max(0,parseInt(e.target.value)||0)})}/></label>
    <label className="block text-sm">Education (comma separated)<input className="form-input w-full" value={(r.education_requirements||[]).join(',')} disabled={busy} onChange={e=>update(i,{education_requirements:e.target.value.split(',')})}/></label>
    <label className="block text-sm font-medium text-gray-700">Extracted skills (name and level)</label>
    {(r.required_skills||[]).map((skill,j)=>{
      const skillName = typeof skill === 'string' ? skill : (skill?.skill || skill?.name || skill?.title || '');
      const skillLevel = typeof skill === 'string' ? 'required' : (skill?.level || 'required');
      return (
        <div key={j} className="grid grid-cols-[minmax(0,1fr)_9rem_auto] items-center gap-2">
          <input
            disabled={busy}
            placeholder="Skill name"
            className="form-input min-w-0"
            value={skillName}
            onChange={e=>update(i,{required_skills:r.required_skills.map((s,k)=>k===j?(typeof s==='string'?{skill:e.target.value,level:'required'}:{...s,skill:e.target.value}):s)})}
          />
          <select
            disabled={busy}
            className="form-input"
            value={skillLevel}
            onChange={e=>update(i,{required_skills:r.required_skills.map((s,k)=>k===j?(typeof s==='string'?{skill:s,level:e.target.value}:{...s,level:e.target.value}):s)})}
          >
            <option value="critical">critical</option>
            <option value="required">required</option>
            <option value="preferred">preferred</option>
          </select>
          <button
            type="button"
            disabled={busy}
            className="px-2.5 py-2 text-sm text-gray-700 hover:text-red-600 rounded-lg whitespace-nowrap"
            onClick={()=>update(i,{required_skills:r.required_skills.filter((_,k)=>k!==j)})}
          >
            Remove
          </button>
        </div>
      );
    })}
    <button disabled={busy} className="text-violet-700 text-sm" onClick={()=>update(i,{required_skills:[...(r.required_skills||[]),{skill:'',level:'required'}]})}>+ Add skill</button></div>)}
    {!!drafts.length && <button disabled={busy} onClick={save} className="bg-violet-700 text-white rounded-xl px-4 py-2 disabled:opacity-50">Create {drafts.length} reviewed roles</button>}
  </section></div>;
}
