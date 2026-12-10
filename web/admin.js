(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const majors = {COMMON:'مشترك',AI:'الذكاء الاصطناعي',SEC:'الأمن السيبراني',BIO:'المعلوماتية الحيوية'};
  let section='students', page=1, requestVersion=0, detailVersion=0;
  const number = n => new Intl.NumberFormat('ar-EG').format(n);
  const money = n => number(n) + ' جنيه تجريبي';
  function node(tag, text) { const el=document.createElement(tag); if(text!=null) el.textContent=String(text); return el; }
  function error(message='') { $('error').textContent=message; $('error').hidden=!message; }
  function signedIn(on) { $('login').hidden=on; $('dashboard').hidden=!on; $('logout').hidden=!on; if(!on) { requestVersion++; detailVersion++; $('metrics').replaceChildren(); $('results').replaceChildren(); $('studentDetail').replaceChildren(); $('studentDetail').hidden=true; } }
  async function api(path, body) {
    const res=await fetch('/api/admin/'+path, {method:body===undefined?'GET':'POST', cache:'no-store', headers:body===undefined?{}:{'Content-Type':'application/json'}, body:body===undefined?undefined:JSON.stringify(body)});
    const data=await res.json();
    if(!res.ok) { if(res.status===401) signedIn(false); throw Error(typeof data.detail==='string'?data.detail:'تعذر تحميل البيانات. حاول مرة أخرى.'); }
    return data;
  }
  function table(headings, rows) {
    const wrap=node('div'); wrap.className='table-wrap';
    const t=node('table'), head=node('thead'), tr=node('tr');
    headings.forEach(h=>tr.append(node('th',h))); head.append(tr); t.append(head);
    const body=node('tbody'); rows.forEach(row=>{ const r=node('tr'); row.forEach(value=>{const cell=node('td'); cell.append(value instanceof Node?value:node('span',value));r.append(cell);});body.append(r);});t.append(body);wrap.append(t);return wrap;
  }
  async function overview() {
    const d=await api('overview'); $('metrics').replaceChildren();
    for(const [key,label] of [['students','الطلبة'],['paid','مسددون بالكامل'],['unpaid','لم يكملوا السداد'],['registered','لديهم تسجيل'],['courses','مواد مطروحة']]) {
      const card=node('div');card.className='metric';card.append(node('span',label),node('strong',number(d[key])));$('metrics').append(card);
    }
  }
  async function load() {
    const version=++requestVersion, selected=section;
    $('prev').disabled=true;$('next').disabled=true;error();
    const params=new URLSearchParams({q:$('query').value.trim(),page:String(page)});
    if(selected==='students') {params.set('year',$('year').value);params.set('track',$('track').value);}
    try {
      const d=await api(selected+'?'+params);
      if(version!==requestVersion) return;
      $('results').replaceChildren();
      if(!d.items.length) {const p=node('p','لا توجد نتائج مطابقة.');p.className='empty';$('results').append(p);}
      else if(selected==='students') {
        $('results').append(table(['الرقم الجامعي','الاسم','السنة / الترم','القسم','GPA','المتبقي','الملف'],d.items.map(s=>{
          const b=node('button','عرض الملف');b.setAttribute('aria-label','عرض ملف '+s.student_number);b.addEventListener('click',()=>detail(s.student_number));
          return [s.student_number,s.name,s.study_year+' / '+s.term,majors[s.track],s.cgpa==null?'غير محدد':s.cgpa.toFixed(2),money(s.due),b];
        })));
      } else $('results').append(table(['الكود','المقرر','الساعات','المتطلبات','الحالة'],d.items.map(c=>[c.code,c.name,c.credits,c.prerequisites.join('، ')||'بدون',c.active?'مطروحة':'غير مطروحة'])));
      const pages=Math.max(1,Math.ceil(d.total/d.page_size));
      $('pageInfo').textContent=`صفحة ${number(page)} من ${number(pages)} · ${number(d.total)} نتيجة`;
      $('prev').disabled=page<=1;$('next').disabled=page>=pages;
    } catch(e) { if(version===requestVersion) error(e.message); }
  }
  async function detail(id) {
    const version=++detailVersion;
    try {
      const d=await api('students/'+encodeURIComponent(id));if(version!==detailVersion)return;
      const box=$('studentDetail');box.replaceChildren();box.hidden=false;
      const p=d.profile;
      box.append(node('h2',p.name),node('p',`الرقم ${p.student_number} · سنة ${p.study_year} / ترم ${p.term} · ${majors[p.track]} · GPA ${p.cgpa??'غير محدد'}`));
      box.append(node('p',`حد التسجيل: ${p.max_courses} مواد و${p.max_credits} ساعة · المتبقي من المصاريف: ${money(d.account.due/100)}`));
      box.append(node('h3',`الجدول المحفوظ · ${d.schedule.courses.length} مواد · ${d.schedule.credits} ساعة`));
      const days=['الأحد','الاثنين','الثلاثاء','الأربعاء','الخميس'];
      const clock=m=>String(Math.floor(m/60)).padStart(2,'0')+':'+String(m%60).padStart(2,'0');
      box.append(d.schedule.courses.length?table(['الكود','المادة','الساعات','المواعيد'],d.schedule.courses.map(c=>[c.code,c.name,c.credits,(c.section?.meetings||[]).map(m=>`${days[m.day]} ${clock(m.start)}–${clock(m.end)}`).join('؛ ')||'غير محددة'])):node('p','لا توجد مواد مسجلة في هذا الفصل.'));
      box.append(node('h3','إيصالات السداد التجريبية'));
      box.append(d.account.receipts.length?table(['مرجع الإيصال','المبلغ'],d.account.receipts.map(r=>['PAY-'+r[0],money(r[1]/100)])):node('p','لا توجد إيصالات لهذا الفصل.'));
      box.scrollIntoView({behavior:'smooth',block:'start'});
    } catch(e) { error(e.message); }
  }
  async function refresh() {try { await overview(); await load(); } catch(e) { error(e.message); } }
  $('loginForm').addEventListener('submit',async e=>{e.preventDefault();const b=e.submitter;b.disabled=true;error();try{await api('login',{password:$('password').value});$('password').value='';signedIn(true);await refresh();}catch(err){error(err.message);}finally{b.disabled=false;}});
  $('logout').addEventListener('click',async()=>{try{await api('logout',{});signedIn(false);}catch(e){error(e.message);}});
  $('searchForm').addEventListener('submit',e=>{e.preventDefault();page=1;detailVersion++;$('studentDetail').hidden=true;load();});
  for(const name of ['students','courses']) $(name+'Tab').addEventListener('click',()=>{section=name;page=1;detailVersion++;$('studentDetail').hidden=true;for(const n of ['students','courses']){$(n+'Tab').classList.toggle('selected',n===name);$(n+'Tab').setAttribute('aria-pressed',String(n===name));}$('yearField').hidden=$('trackField').hidden=name==='courses';$('query').value='';$('query').placeholder=name==='students'?'اسم الطالب أو الرقم الجامعي':'اسم المادة أو كودها';load();});
  $('prev').addEventListener('click',()=>{page--;load();});$('next').addEventListener('click',()=>{page++;load();});$('refresh').addEventListener('click',refresh);
  api('me').then(d=>{$('setup').hidden=d.configured;$('loginForm').hidden=!d.configured;signedIn(d.authenticated);if(d.authenticated)refresh();}).catch(e=>error(e.message));
})();
