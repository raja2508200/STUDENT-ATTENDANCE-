import React,{useEffect,useState} from 'react';
import {CalendarDays,Clock,Download,LockKeyhole,RefreshCw} from 'lucide-react';
import {api} from './api';

const formatSchedule=value=>new Date(value).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',day:'2-digit',month:'long',year:'numeric',hour:'numeric',minute:'2-digit',hour12:true})+' IST';
export default function StudentTests({batch}){
 const [tests,setTests]=useState(null),[error,setError]=useState(''),[version,setVersion]=useState(0);
 useEffect(()=>{
  let active=true,timer;
  async function refresh(){
   clearTimeout(timer);
   try{
    const result=await api('/portal/tests');
    if(!active)return;
    const assigned=result.tests.filter(t=>t.batchId===batch);
    setTests(assigned);setError('');
    const upcoming=assigned.filter(t=>!t.available).map(t=>Date.parse(t.scheduledAt)-Date.parse(result.serverTime)+100);
    timer=setTimeout(refresh,Math.max(250,Math.min(30000,...upcoming)));
   }catch(e){if(active){setError(e.message);timer=setTimeout(refresh,5000)}}
  }
  refresh();
  const onFocus=()=>refresh();
  window.addEventListener('focus',onFocus);
  return()=>{active=false;clearTimeout(timer);window.removeEventListener('focus',onFocus)};
 },[batch,version]);
 return <section className="panel"><div className="section-heading"><div><h2>My test schedule</h2><p>All times are in IST. Question papers appear automatically when the scheduled time arrives.</p></div><button className="btn secondary" onClick={()=>setVersion(v=>v+1)}><RefreshCw size={15}/>Refresh</button></div>{error&&<p role="alert" className="error">{error}</p>}{tests===null?<p className="loading">Loading scheduled tests...</p>:!tests.length?<p>No tests are assigned to this batch yet.</p>:tests.map(t=><article className="student-test" key={t.testId}><div className="section-heading"><div><h3>{t.testName}</h3><p className="student-test-time"><CalendarDays size={17}/>{formatSchedule(t.scheduledAt)}</p></div><span className={'badge '+(t.available?'green':'amber')}>{t.available?'Available now':'Scheduled'}</span></div>{!t.available?<div className="info student-test-locked"><LockKeyhole size={19}/><span>Question papers are locked until {formatSchedule(t.scheduledAt)}.</span></div>:<>{t.description&&<p>{t.description}</p>}{t.files?.length?<div className="student-test-papers">{t.files.map(f=><a className="student-file-link" key={f.fileId} href={`/api/portal/tests/${t.testId}/files/${f.fileId}`}><Download size={17}/><span>Download question paper: {f.filename}<small>{Math.ceil(f.size/1024)} KB</small></span></a>)}</div>:<p className="muted">The test is open. Your trainer has not uploaded question papers yet.</p>}</>}{t.dueDate&&<p className="muted"><Clock size={14}/> Due date: {t.dueDate}</p>}</article>)}</section>
}
