// „Studento planuoklis“, Android 0.1.24, assets/timetable.js
'use strict';

const anchor='2031-02-03', last='2031-08-31', DAY=86400000;
const iso=t=>new Date(t).toISOString().slice(0,10);
const fail=()=>{throw new Error('Nepavyko patikrinti tvarkaraščio datos.');};
function day(y,m,d){
  const t=Date.UTC(y,m-1,d), dt=new Date(t);
  if(dt.getUTCMonth()!==m-1||dt.getUTCDate()!==d)fail();
  return iso(t);
}
function dates(s){
  let a=s.valid_from,b=s.valid_to;
  if(!a||!b){
    const m=s.title.match(/\((\d{1,2})\.\s*(\d{1,2})\.\s*(?:[-–—]|to|iki)\s*(\d{1,2})\.\s*(\d{1,2})\.\s*(20\d\d)\)/i);
    if(!m)return {};
    const [,d1,m1,d2,m2,y]=m.map(Number);
    a=day(y-(m1>m2),m1,d1);b=day(y,m2,d2);
    const f=s.title.match(/(?:nuo|from)[\s/]*(?:from\s*)?(\d{1,2})\.(\d{1,2})/i);
    if(f){const since=day(y-(+f[1]>m2),+f[1],+f[2]);if(since>a)a=since;}
  }
  const slots={};
  for(let t=Math.max(Date.parse(anchor),Date.parse(a));t<=Math.min(Date.parse(b),Date.parse(last));t+=DAY){
    const n=(t-Date.parse(anchor))/DAY, id='AB'[Math.floor(n/7)%2]+n%7;
    (slots[id]||(slots[id]=[])).push(iso(t));
  }
  return slots;
}
const compare=(a,b)=>a<b?-1:a>b?1:0;
function sub(r){
  const m=(r.subgroup||'').trim().toLowerCase().match(/^(pirma|antra|trečia|ketvirta|\d+)\s*(?:gr\.?|grupė|group|sp\.?)$/);
  return m&&({pirma:'1',antra:'2',trečia:'3',ketvirta:'4'}[m[1]]||m[1]);
}
const mins=s=>Number(s.slice(0,2))*60+Number(s.slice(-2));
function events(data,group){
  const sources=new Map(data.schedules.map(s=>[s.id,s])), weeks=new Map(), out=[];
  for(const r of data.lessons){
    if(r.group!==group)continue;
    const s=sources.get(r.schedule_id||'regular');if(!s)continue;
    if(!r.date&&!weeks.has(s.id))weeks.set(s.id,dates(s));
    const fields=[r.subgroup,r.activity_label,r.subject];
    const qualified=fields.map(text=>(text||'').match(/(?:^|[^\p{L}\p{N}_])(\p{L}+[.\s–—-]+egz(?:aminas|\.)?)(?![\p{L}\p{N}_])/iu)).find(Boolean);
    const examMarker=fields.some(text=>/(?:^|[^\p{L}\p{N}_])egz(?:aminas|\.)?(?![\p{L}\p{N}_])/iu.test(text||''));
    const markedExam=examMarker&&(!r.activity_type||r.activity_type==='other'||r.activity_type==='exam');
    const kind=qualified?'unconfirmed':markedExam?'exam':({exam:'exam',defence:'exam',consultation:'consultation'})[r.activity_type]||(s.kind==='part_time'&&/konsult|consult/i.test(s.title||'')&&!/pask\.|egz|exam/i.test(s.title||'')?'consultation':'lesson');
    for(const date of r.date?[r.date]:weeks.get(s.id)[r.week+r.day]||[])out.push({...r,...(qualified?{activity_type:'unconfirmed',activity_label:qualified[1]}:markedExam?{activity_type:'exam',activity_label:'Egzaminas'}:{}),date,kind,overlaps:[]});
  }
  out.sort((a,b)=>compare(a.date,b.date)||compare(a.start,b.start)||compare(a.subject,b.subject));
  for(let i=0;i<out.length;i++){
    const a=out[i];
    for(let j=i+1;j<out.length;j++){
      const b=out[j];
      if(b.date!==a.date||b.start>=a.end)break;
      if(sub(a)&&sub(b)&&sub(a)!==sub(b))continue;
      const minutes=Math.min(mins(a.end),mins(b.end))-mins(b.start);
      if(minutes>0){a.overlaps.push({subject:b.subject,minutes});b.overlaps.push({subject:a.subject,minutes});}
    }
  }
  return out;
}

function changes(d,g){
  const kinds=new Map(d.schedules.map(s=>[s.id,s.kind])), map=new Map();
  for(const r of d.lessons)if(r.group===g){
    const k=JSON.stringify([r.subject,r.subgroup||'',kinds.get(r.schedule_id)||'regular']);
    if(!map.has(k))map.set(k,new Set());
    map.get(k).add(JSON.stringify([r.date||'',r.week||'',r.day||0,r.start,r.end,r.remote?'Nuotoliu':r.room||'',(r.teachers?.length?r.teachers.slice():[r.teacher||'']).sort().join(', ')]));
  }
  return map;
}
function diff(before,after,g){
  const a=changes(before,g),b=changes(after,g),out=[];
  const minus=(s,t)=>Array.from(s).filter(v=>!t.has(v)).sort().map(v=>JSON.parse(v));
  for(const k of Array.from(new Set([...a.keys(),...b.keys()])).sort()){
    const [subject,subgroup]=JSON.parse(k),x=a.get(k)||new Set(),y=b.get(k)||new Set(),removed=minus(x,y),added=minus(y,x);
    if(removed.length||added.length)out.push({subject,subgroup,removed,added});
  }
  const index=rows=>{
    const m=new Map();
    for(const r of rows){
      const k=JSON.stringify([g,r.date,r.start,r.subject,r.subgroup||'',r.kind]);
      m.set(k,m.has(k)?null:r.remote);
    }
    return m;
  };
  const prev=index(events(before,g)),current=index(events(after,g)),mode_notices=[];
  const saved=new Set((before.mode_notices||[]).map(r=>JSON.stringify(r)));
  for(const [k,v] of current){
    const id=JSON.parse(k).concat(v);
    if(v!=null&&((prev.get(k)!=null&&prev.get(k)!==v)||saved.has(JSON.stringify(id))))mode_notices.push(id);
  }
  return {changes:{[g]:out},mode_notices,compared_with:before.updated_at};
}

module.exports = { events, diff };
