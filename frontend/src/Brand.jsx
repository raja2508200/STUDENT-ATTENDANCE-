import React from 'react';

export function PythonMark({size=38}) {
 return <svg width={size} height={size} viewBox="0 0 64 64" fill="none" aria-label="Python" role="img"><path d="M31 5C16 5 17 11 17 11v9h16v3H11S4 22 4 36s12 14 12 14h7V39s0-8 9-8h15s8 0 8-9V14s1-9-24-9Z" fill="#458AC0"/><path d="M33 59c15 0 14-6 14-6v-9H31v-3h22s7 1 7-13-12-14-12-14h-7v11s0 8-9 8H17s-8 0-8 9v8s-1 9 24 9Z" fill="#FFD34E"/><circle cx="25" cy="13" r="2.5" fill="white"/><circle cx="39" cy="51" r="2.5" fill="#172A43"/></svg>
}
export function Brand({student=false}) {
 return <div className="brand python-brand"><PythonMark/><div>RAJA K<span>PYTHON {student?'STUDENT HUB':'TRAINER HUB'}</span></div></div>
}
export function LearningBanner({student=false}) {
 return <section className="python-banner"><div><span className="eyebrow">{student?'YOUR NEXT CHAPTER STARTS HERE':'TEACH. INSPIRE. BUILD.'}</span><h2>{student?'Small steps. Real Python skills.':'Great Python journeys begin with you.'}</h2><p>{student?'Learn with RAJA K • Practice today. Build for tomorrow.':'RAJA K • Your students, their progress, one connected classroom.'}</p></div><div className="banner-code" aria-label="Python motivation"><span># keep growing</span><code> {student?'practice':'teach'}<b>(</b><em>"Python"</em><b>)</b></code><PythonMark size={54}/></div></section>
}
