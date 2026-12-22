import React,{useRef} from 'react';
import {Sparkles,ArrowUpRight,X,Code2,Zap,Orbit} from 'lucide-react';

export function PythonMark({size=38}) {
 return <span className="nova-mark" style={{width:size,height:size}} aria-hidden="true"><Orbit size={size*.72}/></span>
}
export function Brand({student=false}) {
 return <div className="brand python-brand"><PythonMark/><div>RAJA K<span>{student?'STUDENT SPACE':'LEARNING SPACE'}</span></div></div>
}
export function LearningBanner({student=false}) {
 const dialog=useRef(null);
 return <><section className="python-banner"><div><span className="eyebrow"><Sparkles size={13}/> YOUR LEARNING UNIVERSE</span><h2>{student?'Big ideas start with a little curiosity.':'Build a classroom full of possibility.'}</h2><p>{student?'Explore your notes, take on a challenge and keep your momentum.':'Connect the dots between your learners, lessons and progress.'}</p><button className="banner-tip" onClick={()=>dialog.current.showModal()}>{student?'Find your focus':'Plan your next session'}<ArrowUpRight size={16}/></button></div><div className="orbit-art" aria-hidden="true"><div className="orbit-ring"/><div className="orbit-ring second"/><div className="orbit-core"><Sparkles size={34}/></div><span className="orbit-chip chip-one"><Code2 size={14}/> Python</span><span className="orbit-chip chip-two"><Zap size={14}/> Keep exploring</span></div></section><dialog className="focus-dialog modal" ref={dialog} onClick={e=>{if(e.target===dialog.current)dialog.current.close()}}><div className="section-heading"><span className="eyebrow">A MOMENT OF FOCUS</span><button className="icon-btn" aria-label="Close focus guide" onClick={()=>dialog.current.close()}><X size={20}/></button></div><div className="focus-icon"><Sparkles size={28}/></div><h2>{student?'Make your next 25 minutes count.':'Set up a great learning session.'}</h2><p className="muted">{student?'A simple routine to turn practice into progress.':'A little preparation goes a long way.'}</p><ol className="focus-steps">{(student?['Open your Notes and pick one Python concept.','Write a small example from memory, then run it.','Upload your practice in Homework when you are ready.']:['Choose your batch and review recent attendance.','Share the notes your students will need.','Set a small challenge and review their submissions.']).map((step,i)=><li key={step}><span>0{i+1}</span>{step}</li>)}</ol><button className="btn" onClick={()=>dialog.current.close()}>Let’s get started<ArrowUpRight size={17}/></button></dialog></>
}
